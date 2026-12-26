"""Portfolio tracker CLI. Run `python main.py --help` for usage."""

from __future__ import annotations

import argparse
import sys
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from src import firstrade_parser, schwab_parser
from src.display import render
from src.ledger import replay
from src.models import ParsedExport
from src.pnl_engine import calculate

ROOT = Path(__file__).parent
PARSERS = {"firstrade": firstrade_parser, "schwab": schwab_parser}
STALE_AFTER = timedelta(days=30)


def _date(value: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not a YYYY-MM-DD date") from None


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Personal portfolio P&L tracker for Schwab and Firstrade")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--firstrade", action="store_true", help="Firstrade only")
    source.add_argument("--schwab-csv", action="store_true", help="Schwab only")
    source.add_argument("--demo", action="store_true", help="use the bundled mock exports")
    parser.add_argument("--from", dest="start", type=_date, metavar="YYYY-MM-DD",
                        help="count realized P&L and income from this date (inclusive)")
    parser.add_argument("--to", dest="end", type=_date, metavar="YYYY-MM-DD",
                        help="show the portfolio as it stood on this date, at that day's prices")
    prices = parser.add_mutually_exclusive_group()
    prices.add_argument("--no-prices", action="store_true", help="use cached prices only; never go online")
    prices.add_argument("--refresh", action="store_true", help="refetch prices even if under 15 minutes old")
    parser.add_argument("--merge", metavar="NEW.csv", help="merge a new broker export into the existing one")
    parser.add_argument("--force", action="store_true", help="merge despite a date range warning")
    parser.add_argument("--config", help="path to config file (default: config.yaml, if present)")
    args = parser.parse_args(argv)
    if args.force and not args.merge:
        parser.error("--force requires --merge")
    if args.start and args.end and args.start > args.end:
        parser.error("--from must not be after --to")
    if args.end and args.end > date.today():
        parser.error("--to must not be in the future")
    return args


def _csv_paths(config_path: str | None) -> dict[str, Path]:
    """Export location per broker. Relative paths are relative to the config file."""
    path = Path(config_path) if config_path else ROOT / "config.yaml"
    config = {}
    if path.exists():
        config = yaml.safe_load(path.read_text()) or {}
    elif config_path:
        sys.exit(f"Error: config file not found: {path}")
    return {
        broker: path.parent / Path(
            (config.get(broker) or {}).get("csv_path") or f"data/{broker}_export.csv"
        ).expanduser()
        for broker in PARSERS
    }


def _load(args: argparse.Namespace, paths: dict[str, Path]) -> list[ParsedExport]:
    if args.demo:
        paths = {broker: ROOT / "data" / f"{broker}_mock.csv" for broker in PARSERS}
    selected = ["firstrade"] if args.firstrade else ["schwab"] if args.schwab_csv else list(PARSERS)
    exports = []
    for broker in selected:
        path = paths[broker]
        if not path.exists():
            print(f"{broker.capitalize()}: no export at {path}, skipped")
            continue
        export = PARSERS[broker].parse(path)
        if not export.transactions:
            print(f"{broker.capitalize()}: export is empty, skipped")
            continue
        last = max(t.day for t in export.transactions)
        print(f"{broker.capitalize()}: {len(export.transactions)} transactions through {last}")
        if not args.demo and (args.end or date.today()) - last > STALE_AFTER:
            export.warnings.append(
                f"{broker.capitalize()} data ends {last}; anything after that is missing. "
                "Add a newer export with --merge."
            )
        exports.append(export)
    return exports


def main(argv: list[str] | None = None) -> None:
    warnings.showwarning = lambda message, *_: print(f"Warning: {message}", file=sys.stderr)
    args = _parse_args(argv)
    paths = _csv_paths(args.config)

    try:
        if args.merge:
            from src.export_merger import merge_export
            merge_export(args.merge, paths, force=args.force)
            return
        exports = _load(args, paths)
    except (OSError, ValueError) as exc:
        sys.exit(f"Error: {exc}")
    if not exports:
        sys.exit("No transactions loaded; nothing to display.")

    ledger = replay((t for export in exports for t in export.transactions), end=args.end)
    for message in [w for export in exports for w in export.warnings] + ledger.warnings:
        warnings.warn(message)

    prices = {}
    if ledger.positions:
        from src.price_fetcher import fetch  # slow import
        symbols = sorted({p.symbol for p in ledger.positions})
        prices = fetch(symbols, as_of=args.end, refresh=args.refresh, offline=args.no_prices)

    as_of = args.end or date.today()
    render(calculate(ledger, prices, as_of, args.start), as_of, args.start, snapshot=args.end is not None)


if __name__ == "__main__":
    main()
