"""Translate a Schwab CSV export into Transactions.

Schwab uses MM/DD/YYYY dates (sometimes "MM/DD/YYYY as of MM/DD/YYYY"),
$-prefixed money, positive quantities for sells, and may end with a
"Transactions Total" row.
"""

from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path

from src.csv_utils import parse_number
from src.models import Kind, ParsedExport, Transaction

BROKER = "schwab"
DATE_COLUMN = "Date"

_POSITION_KINDS = {
    "buy": Kind.BUY,
    "reinvest shares": Kind.BUY,
    "sell": Kind.SELL,
    "stock split": Kind.SPLIT,
}
_TRANSFER = re.compile(r"^(moneylink|wire (funds|received|sent)|funds (received|paid)|journal)", re.I)
_DATE = re.compile(r"^(\d{1,2}/\d{1,2}/\d{4})(?:\s+as of\s+\d{1,2}/\d{1,2}/\d{4})?$", re.I)


def is_footer(row: dict) -> bool:
    return (row.get(DATE_COLUMN) or "").strip().lower().startswith("transactions total")


def parse_date(value: str) -> date:
    match = _DATE.match(value.strip())
    try:
        if match:
            return datetime.strptime(match.group(1), "%m/%d/%Y").date()
    except ValueError:
        pass
    raise ValueError(f"Invalid Schwab date: {value!r} (expected MM/DD/YYYY)")


def parse(csv_path: str | Path) -> ParsedExport:
    result = ParsedExport(BROKER, [])
    with open(csv_path, newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if is_footer(row) or not (row.get(DATE_COLUMN) or "").strip():
                continue
            day = parse_date(row[DATE_COLUMN])
            action = row["Action"].strip()
            symbol = row["Symbol"].strip().upper()
            quantity = abs(parse_number(row["Quantity"]))

            kind = _POSITION_KINDS.get(action.lower())
            if kind is None:
                kind = Kind.TRANSFER if _TRANSFER.match(action) else Kind.INCOME
                if quantity:
                    result.warnings.append(
                        f"Schwab {day}: '{action}' changes {symbol or 'an unknown symbol'} "
                        f"by {quantity:g} shares but is not supported, so that position may be wrong."
                    )
            result.transactions.append(Transaction(
                day=day, kind=kind, broker=BROKER, symbol=symbol, quantity=quantity,
                price=parse_number(row["Price"]),
                fees=abs(parse_number(row["Fees & Comm"])),
                amount=parse_number(row["Amount"]),
            ))
    return result
