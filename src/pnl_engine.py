"""Value a Ledger at given prices and compute portfolio-level returns."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from src.ledger import Ledger
from src.models import Position


@dataclass
class PositionPnL:
    position: Position
    price: float | None  # None if no price was available

    @property
    def market_value(self) -> float | None:
        return None if self.price is None else self.position.quantity * self.price

    @property
    def unrealized_pnl(self) -> float | None:
        return None if self.price is None else self.market_value - self.position.cost_basis

    @property
    def unrealized_pct(self) -> float | None:
        if self.price is None or not self.position.cost_basis:
            return None
        return self.unrealized_pnl / self.position.cost_basis * 100


@dataclass
class PortfolioSummary:
    positions: list[PositionPnL]
    market_value: float            # priced positions only
    cost_basis: float              # priced positions only
    unrealized_pnl: float
    realized_pnl: float            # within the requested period
    income: float                  # within the requested period
    cash: float | None             # None if the cash history is incomplete
    net_deposits: float | None
    annualized_return_pct: float | None


def calculate(
    ledger: Ledger, prices: dict[str, float], as_of: date, start: date | None = None
) -> PortfolioSummary:
    """`start` limits realized P&L and income; positions always reflect all history."""
    positions = [PositionPnL(p, prices.get(p.symbol)) for p in ledger.positions]
    priced = [p for p in positions if p.price is not None]
    market_value = sum(p.market_value for p in priced)
    cost_basis = sum(p.position.cost_basis for p in priced)

    annualized = None
    if ledger.cash_complete and len(priced) == len(positions) and start is None:
        flows = [(t.day, -t.amount) for t in ledger.transfers]
        rate = xirr(flows + [(as_of, market_value + ledger.cash)])
        annualized = None if rate is None else rate * 100

    return PortfolioSummary(
        positions=positions,
        market_value=market_value,
        cost_basis=cost_basis,
        unrealized_pnl=market_value - cost_basis,
        realized_pnl=sum(t.realized_pnl for t in ledger.realized if start is None or t.sell_date >= start),
        income=sum(t.amount for t in ledger.income if start is None or t.day >= start),
        cash=ledger.cash if ledger.cash_complete else None,
        net_deposits=sum(t.amount for t in ledger.transfers) if ledger.cash_complete else None,
        annualized_return_pct=annualized,
    )


def xirr(flows: list[tuple[date, float]]) -> float | None:
    """Money-weighted annual return: the rate at which dated cash flows net to zero.

    Money paid in is negative, money received (including final value) positive.
    Returns None for under a year of history, where annualizing misleads.
    """
    if not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    first = min(day for day, _ in flows)
    if (max(day for day, _ in flows) - first).days < 365:
        return None

    def npv(rate: float) -> float:
        return sum(a / (1 + rate) ** ((day - first).days / 365) for day, a in flows)

    low, high = -0.99, 100.0
    if npv(low) * npv(high) > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        if npv(low) * npv(mid) <= 0:
            high = mid
        else:
            low = mid
    return (low + high) / 2
