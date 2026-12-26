"""Yahoo Finance prices with a local JSON cache.

Current prices are reused for 15 minutes. Historical closes never change, so
they are cached permanently.
"""

from __future__ import annotations

import json
import os
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yfinance as yf

DEFAULT_CACHE_PATH = Path(__file__).parent.parent / "data" / "cache.json"
TTL = timedelta(minutes=15)


def fetch(
    symbols: list[str],
    as_of: date | None = None,
    cache_path: Path | str = DEFAULT_CACHE_PATH,
    refresh: bool = False,
    offline: bool = False,
) -> dict[str, float]:
    """Return {symbol: price}. Symbols without a price are omitted with a warning.

    as_of:   use the last close on or before this date instead of the current price
    refresh: ignore the 15-minute cache for current prices
    offline: use only cached prices, however old, and never touch the network
    """
    cache_path = Path(cache_path)
    cache = _load_cache(cache_path)
    historical = as_of is not None and as_of < date.today()
    section = cache.setdefault("history" if historical else "prices", {})
    now = datetime.now(timezone.utc)
    prices: dict[str, float] = {}
    changed = False

    for symbol in symbols:
        key = f"{symbol}@{as_of}" if historical else symbol
        entry = section.get(key)
        fresh = entry and (historical or (not refresh and now - _fetched_at(entry) < TTL))
        if not fresh and not offline:
            price = _historical_close(symbol, as_of) if historical else _current_price(symbol)
            if price is not None:
                entry = section[key] = {"price": price, "fetched_at": now.isoformat()}
                changed = fresh = True
        if not entry:
            where = "cached price" if offline else "price"
            warnings.warn(f"No {where} for {symbol}{f' on {as_of}' if historical else ''}; left out of totals.")
            continue
        if not fresh:
            warnings.warn(f"{symbol}: using cached price from {_fetched_at(entry):%Y-%m-%d %H:%M} UTC.")
        prices[symbol] = entry["price"]

    if changed:
        _save_cache(cache_path, cache)
    return prices


def _yahoo_symbol(symbol: str) -> str:
    """Brokers write BRK.B or BRK/B; Yahoo writes BRK-B."""
    return symbol.replace(".", "-").replace("/", "-")


def _current_price(symbol: str) -> float | None:
    ticker = yf.Ticker(_yahoo_symbol(symbol))
    try:
        closes = ticker.history(period="5d", auto_adjust=False)["Close"].dropna()
        if not closes.empty:
            return float(closes.iloc[-1])
    except Exception as exc:
        warnings.warn(f"Yahoo history failed for {symbol} ({exc}); trying quote.")
    try:
        price = ticker.fast_info.last_price
        return float(price) if price else None
    except Exception as exc:
        warnings.warn(f"Yahoo quote failed for {symbol}: {exc}")
        return None


def _historical_close(symbol: str, day: date) -> float | None:
    """The price as it actually traded that day.

    Yahoo restates old closes for later splits. The share count on that day is
    pre-split, so later splits have to be multiplied back in.
    """
    try:
        history = yf.Ticker(_yahoo_symbol(symbol)).history(
            start=day - timedelta(days=10), end=date.today() + timedelta(days=1), auto_adjust=False
        )
        history = history[history["Close"].notna()]
        on_or_before = [stamp.date() <= day for stamp in history.index]
        closes = history["Close"][on_or_before]
        if closes.empty:
            return None
        price = float(closes.iloc[-1])
        for ratio in history["Stock Splits"][[not past for past in on_or_before]]:
            if ratio:
                price *= float(ratio)
        return price
    except Exception as exc:
        warnings.warn(f"Yahoo history failed for {symbol} on {day}: {exc}")
        return None


def _fetched_at(entry: dict) -> datetime:
    stamp = datetime.fromisoformat(entry["fetched_at"])
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _load_cache(path: Path) -> dict:
    try:
        cache = json.loads(path.read_text())
        return cache if isinstance(cache, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(cache, indent=2))
    os.replace(temp, path)
