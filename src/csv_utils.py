"""Small helpers shared by the broker parsers."""

from __future__ import annotations


def parse_number(value: str | None) -> float:
    """Parse '-$1,234.50', '($1,234.50)' or '' (zero)."""
    text = (value or "").strip().replace("$", "").replace(",", "")
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    return float(text) if text else 0.0
