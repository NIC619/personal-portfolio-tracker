"""Render the portfolio to the terminal with rich. Fits an 80-column window."""

from __future__ import annotations

from datetime import date

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from src.pnl_engine import PortfolioSummary, PositionPnL


def render(
    summary: PortfolioSummary, as_of: date, start: date | None = None,
    snapshot: bool = False, console: Console | None = None,
) -> None:
    console = console or Console()
    console.print()
    if summary.positions:
        console.print(_positions_table(summary.positions, as_of, snapshot))
        if any(p.position.incomplete_history for p in summary.positions):
            console.print("  [yellow]*[/yellow] Buys are missing from the export, so cost basis is unreliable.")
    else:
        console.print("  No open positions.")
    console.print()
    console.print(_summary_table(summary, as_of, start, snapshot))
    console.print()


def _positions_table(positions: list[PositionPnL], as_of: date, snapshot: bool) -> Table:
    table = Table(
        title=f"Positions at close of {as_of}" if snapshot else "Open positions",
        box=box.SIMPLE_HEAD, header_style="bold cyan", title_style="bold", show_edge=False, pad_edge=False, collapse_padding=True,
    )
    show_broker = len({p.position.broker for p in positions}) > 1
    for name in ("Symbol", "Broker") if show_broker else ("Symbol",):
        table.add_column(name, no_wrap=True)
    for name in ("Qty", "Avg cost", "Price", "Value", "P&L", "P&L %"):
        table.add_column(name, justify="right", no_wrap=True)

    for p in sorted(positions, key=lambda p: (p.position.symbol, p.position.broker)):
        symbol = Text(p.position.symbol, style="bold")
        if p.position.incomplete_history:
            symbol.append("*", style="yellow")
        table.add_row(
            symbol, *([p.position.broker.capitalize()] if show_broker else []),
            f"{p.position.quantity:,.4f}".rstrip("0").rstrip("."),
            _money(p.position.avg_cost), _money(p.price), _money(p.market_value),
            _signed_money(p.unrealized_pnl), _signed_pct(p.unrealized_pct),
        )
    return table


def _summary_table(summary: PortfolioSummary, as_of: date, start: date | None, snapshot: bool) -> Table:
    table = Table(box=box.SIMPLE, show_header=False, title="Summary", title_style="bold")
    table.add_column(style="dim")
    table.add_column(justify="right")

    table.add_row("Holdings", _money(summary.market_value))
    if summary.cash is not None:
        table.add_row("Cash", _money(summary.cash))
        table.add_row("Account value", _money(summary.market_value + summary.cash))
    table.add_row("Cost basis", _money(summary.cost_basis))
    table.add_section()
    table.add_row("Unrealized P&L", _signed_money(summary.unrealized_pnl))
    if start:
        table.add_row(f"From {start} to {as_of if snapshot else 'now'}:", "")
    table.add_row("Realized P&L", _signed_money(summary.realized_pnl))
    table.add_row("Dividends, interest & fees", _signed_money(summary.income))
    if start is None:
        table.add_row(
            "Total P&L", _signed_money(summary.unrealized_pnl + summary.realized_pnl + summary.income)
        )
        table.add_section()
        if summary.net_deposits is not None:
            table.add_row("Net deposits", _money(summary.net_deposits))
        if summary.annualized_return_pct is not None:
            table.add_row("Annualized return (XIRR)", _signed_pct(summary.annualized_return_pct))
    return table


def _money(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{'-' if value < 0 else ''}${abs(value):,.2f}"


def _signed(value: float | None, text: str) -> Text:
    if value is None:
        return Text("—", style="dim")
    return Text(f"+{text}" if value > 0 else text, style="green" if value > 0 else "red" if value < 0 else "")


def _signed_money(value: float | None) -> Text:
    return _signed(value, _money(value))


def _signed_pct(value: float | None) -> Text:
    return _signed(value, "" if value is None else f"{value:.1f}%")
