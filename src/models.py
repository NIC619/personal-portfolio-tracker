"""Shared data types. Parsers produce Transactions; everything else consumes them."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Kind(Enum):
    BUY = "buy"
    SELL = "sell"
    SPLIT = "split"        # quantity = additional shares received
    TRANSFER = "transfer"  # cash moved in or out of the account by you
    INCOME = "income"      # dividends, interest, account fees


@dataclass(frozen=True)
class Transaction:
    day: date
    kind: Kind
    broker: str
    symbol: str = ""
    quantity: float = 0.0  # always positive; direction comes from kind
    price: float = 0.0
    fees: float = 0.0
    amount: float = 0.0    # signed cash effect on the account, net of fees


@dataclass
class ParsedExport:
    broker: str
    transactions: list[Transaction]
    warnings: list[str] = field(default_factory=list)


@dataclass
class Position:
    symbol: str
    broker: str
    quantity: float
    cost_basis: float                 # includes purchase fees
    incomplete_history: bool = False  # sells exceeded known buys

    @property
    def avg_cost(self) -> float:
        return self.cost_basis / self.quantity


@dataclass(frozen=True)
class RealizedTrade:
    """One sell matched against one FIFO lot. Prices are per share, net of fees."""
    symbol: str
    broker: str
    quantity: float
    buy_price: float
    sell_price: float
    buy_date: date
    sell_date: date

    @property
    def realized_pnl(self) -> float:
        return (self.sell_price - self.buy_price) * self.quantity
