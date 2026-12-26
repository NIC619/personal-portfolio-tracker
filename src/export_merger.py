"""Merge overlapping broker CSV exports without deduplicating trades."""

from __future__ import annotations

import csv
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import Mapping

from src import firstrade_parser, schwab_parser


GAP_DAYS = 3
_PARSERS = {"firstrade": firstrade_parser, "schwab": schwab_parser}


class MergeError(ValueError):
    """An export cannot be merged safely without correction or --force."""


def _broker(header: list[str]) -> tuple[str, str]:
    if header[:4] == ["Symbol", "Quantity", "Price", "Action"] and "TradeDate" in header and header[-1] == "RecordType":
        return "firstrade", "TradeDate"
    if header[:3] == ["Date", "Action", "Symbol"] and {"Quantity", "Price"}.issubset(header):
        return "schwab", "Date"
    raise MergeError("Unrecognized broker CSV header; expected a Firstrade or Schwab export.")


def _read(path: Path) -> tuple[str, str, list[str], list[tuple[date, dict[str, str]]]]:
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        header = reader.fieldnames or []
        broker, date_column = _broker(header)
        rows = []
        for line, row in enumerate(reader, start=2):
            if broker == "schwab" and schwab_parser.is_footer(row):
                continue  # a total for the old range would be wrong after merging
            if None in row or any(value is None for value in row.values()):
                raise MergeError(f"Malformed CSV row at {path}:{line}")
            try:
                day = _PARSERS[broker].parse_date(row[date_column])
            except ValueError as exc:
                raise MergeError(f"{exc} at {path}:{line}") from exc
            rows.append((day, row))
    if not rows:
        raise MergeError(f"No dated rows in {path}")
    return broker, date_column, header, rows


def _range(rows: list[tuple[date, dict[str, str]]]) -> tuple[date, date]:
    dates = [day for day, _ in rows]
    return min(dates), max(dates)


def merge_export(new_path: str | Path, destinations: Mapping[str, Path], force: bool = False) -> Path:
    """Replace the overlap from its first day onward, preserving every new row.

    `destinations` maps each broker to its existing export. The new file's
    header decides which one is updated.
    """
    new_path = Path(new_path)
    broker, _, header, new_rows = _read(new_path)
    destination = Path(destinations[broker])
    if new_path.resolve() == destination.resolve():
        raise MergeError("The new file is already the destination export.")

    new_start, new_end = _range(new_rows)
    old_rows = []
    if destination.exists():
        old_broker, _, old_header, old_rows = _read(destination)
        if old_broker != broker or old_header != header:
            raise MergeError("Existing and new export headers do not match.")
    old_range = _range(old_rows) if old_rows else None
    merged_rows = [item for item in old_rows if item[0] < new_start] + new_rows
    merged_start, merged_end = _range(merged_rows)

    print(f"Old range: {old_range[0]} to {old_range[1]}" if old_range else "Old range: none")
    print(f"New range: {new_start} to {new_end}")
    print(f"Merged range: {merged_start} to {merged_end}")

    issues = []
    if old_range:
        old_start, old_end = old_range
        if new_start < old_start:
            issues.append("new export starts before the existing export")
        if (new_start - old_end).days > GAP_DAYS:
            issues.append(f"gap exceeds {GAP_DAYS} days")
        if new_end < old_end:
            issues.append("new export ends before the existing export")
    if issues and not force:
        raise MergeError("Merge stopped: " + "; ".join(issues) + ". Use --force to proceed.")
    if issues:
        print("Forcing merge despite: " + "; ".join(issues))

    if destination.exists():
        backup = destination.with_name(f"{destination.stem}.{date.today():%Y-%m-%d}.csv")
        if backup.exists():
            raise MergeError(f"Backup already exists: {backup}; no files changed.")
        shutil.copy2(destination, backup)
        print(f"Backup: {backup}")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)

    # Write to a temporary file so a failed write cannot truncate the export.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", newline="", encoding="utf-8", dir=destination.parent,
                                         prefix=f".{broker}_export.", suffix=".tmp", delete=False) as file:
            temp_path = Path(file.name)
            writer = csv.DictWriter(file, fieldnames=header,
                                    quoting=csv.QUOTE_ALL if broker == "schwab" else csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(row for _, row in merged_rows)
        os.replace(temp_path, destination)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print(f"Saved {len(merged_rows)} rows to {destination}")
    return destination
