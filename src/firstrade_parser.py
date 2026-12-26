"""Translate a Firstrade CSV export into Transactions.

Firstrade uses YYYY-MM-DD dates and negative quantities for sells. Wires, wire
fees and rebates all share the action "Other", so only the description tells
money you moved apart from account fees.
"""

from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path

from src.csv_utils import parse_number
from src.models import Kind, ParsedExport, Transaction

BROKER = "firstrade"
DATE_COLUMN = "TradeDate"

_TRADES = {"buy": Kind.BUY, "sell": Kind.SELL}
_TRANSFER = re.compile(
    r"^(wire funds (received|sent)|wire transfer|ach |electronic funds|funds (received|paid))", re.I
)


def parse_date(value: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"Invalid Firstrade date: {value!r} (expected YYYY-MM-DD)") from None


def parse(csv_path: str | Path) -> ParsedExport:
    result = ParsedExport(BROKER, [])
    with open(csv_path, newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if not (row.get(DATE_COLUMN) or "").strip():
                continue
            day = parse_date(row[DATE_COLUMN])
            action = row["Action"].strip().lower()
            symbol = row["Symbol"].strip().upper()
            description = row["Description"].strip()
            quantity = abs(parse_number(row["Quantity"]))

            kind = _TRADES.get(action)
            if kind is None:
                kind = Kind.TRANSFER if _TRANSFER.match(description) else Kind.INCOME
                if quantity:
                    result.warnings.append(
                        f"Firstrade {day}: '{row['Action'].strip()}' changes {symbol or 'an unknown symbol'} "
                        f"by {quantity:g} shares but is not supported, so that position may be wrong."
                    )
            result.transactions.append(Transaction(
                day=day, kind=kind, broker=BROKER, symbol=symbol, quantity=quantity,
                price=parse_number(row["Price"]),
                fees=abs(parse_number(row["Commission"])) + abs(parse_number(row["Fee"])),
                amount=parse_number(row["Amount"]),
            ))
    return result
