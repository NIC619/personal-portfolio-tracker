"""Replay transactions into open positions, realized trades and cash.

This is the only place FIFO accounting happens. Lots are matched per broker,
oldest first. Exports carry no timestamps, so within a day splits are applied
first, then buys, then sells.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

from src.models import Kind, Position, RealizedTrade, Transaction

EPSILON = 1e-6
_DAY_ORDER = {Kind.SPLIT: 0, Kind.BUY: 1, Kind.SELL: 2}


@dataclass
class _Lot:
    quantity: float
    cost: float  # per share, including fees
    day: date


@dataclass
class Ledger:
    positions: list[Position] = field(default_factory=list)
    realized: list[RealizedTrade] = field(default_factory=list)
    income: list[Transaction] = field(default_factory=list)
    transfers: list[Transaction] = field(default_factory=list)
    cash: float = 0.0
    cash_complete: bool = True  # False if any broker's cash went negative
    warnings: list[str] = field(default_factory=list)


def replay(transactions: Iterable[Transaction], end: date | None = None) -> Ledger:
    """Build the account state at the close of `end` (default: everything)."""
    ordered = sorted(
        (t for t in transactions if end is None or t.day <= end),
        key=lambda t: (t.day, _DAY_ORDER.get(t.kind, 3)),
    )
    ledger = Ledger()
    lots: dict[tuple[str, str], deque[_Lot]] = defaultdict(deque)
    unmatched: dict[tuple[str, str], float] = defaultdict(float)
    daily_cash: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))

    for t in ordered:
        key = (t.symbol, t.broker)
        ledger.cash += t.amount
        daily_cash[t.broker][t.day] += t.amount

        if t.kind is Kind.INCOME:
            ledger.income.append(t)
        elif t.kind is Kind.TRANSFER:
            ledger.transfers.append(t)
        elif t.quantity < EPSILON:
            ledger.warnings.append(f"{t.broker} {t.day}: ignored {t.kind.value} of {t.symbol} with no quantity.")
        elif t.kind is Kind.BUY:
            lots[key].append(_Lot(t.quantity, t.price + t.fees / t.quantity, t.day))
        elif t.kind is Kind.SELL:
            unmatched[key] += _sell(t, lots[key], ledger.realized)
        elif t.kind is Kind.SPLIT:
            _split(t, lots[key], ledger.warnings)

    for (symbol, broker), quantity in unmatched.items():
        if quantity > EPSILON:
            ledger.warnings.append(
                f"{broker}: sold {quantity:g} more {symbol} than the export shows buying. "
                "That realized P&L is missing; the export may start too late or omit a split."
            )

    for (symbol, broker), open_lots in lots.items():
        quantity = sum(lot.quantity for lot in open_lots)
        if quantity > EPSILON:
            ledger.positions.append(Position(
                symbol=symbol, broker=broker, quantity=quantity,
                cost_basis=sum(lot.quantity * lot.cost for lot in open_lots),
                incomplete_history=unmatched[(symbol, broker)] > EPSILON,
            ))

    # Negative cash means deposits are missing from the export (or margin was used).
    for days in daily_cash.values():
        balance = 0.0
        for day in sorted(days):
            balance += days[day]
            if balance < -1.0:
                ledger.cash_complete = False
    return ledger


def _sell(t: Transaction, lots: deque[_Lot], realized: list[RealizedTrade]) -> float:
    """Consume lots oldest-first; return the quantity with no matching buy."""
    remaining = t.quantity
    net_price = t.price - t.fees / t.quantity
    while remaining > EPSILON and lots:
        lot = lots[0]
        consumed = min(lot.quantity, remaining)
        realized.append(RealizedTrade(
            symbol=t.symbol, broker=t.broker, quantity=consumed,
            buy_price=lot.cost, sell_price=net_price, buy_date=lot.day, sell_date=t.day,
        ))
        lot.quantity -= consumed
        remaining -= consumed
        if lot.quantity <= EPSILON:
            lots.popleft()
    return max(remaining, 0.0)


def _split(t: Transaction, lots: deque[_Lot], warnings: list[str]) -> None:
    held = sum(lot.quantity for lot in lots)
    if held < EPSILON:
        warnings.append(f"{t.broker} {t.day}: split of {t.symbol} ignored because no shares are on record.")
        return
    ratio = (held + t.quantity) / held
    for lot in lots:
        lot.quantity *= ratio
        lot.cost /= ratio
