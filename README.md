# Personal Portfolio Tracker

A self-hosted CLI tool that aggregates positions and transactions from **Charles Schwab** and **Firstrade** into a single P&L view. Runs fully locally — no cloud subscriptions, no recurring cost.

## Features

- Realized and unrealized P&L across both brokers in one table
- FIFO cost basis from CSV exports (both Firstrade and Schwab)
- Live prices via Yahoo Finance (free, no API key)
- Local price cache (15-min TTL) to avoid redundant fetches
- Date range filtering — snapshot your portfolio at any point in time
- Flags positions where CSV history is incomplete

## Setup

### 1. Install dependencies

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure

```bash
cp config.yaml.template config.yaml
```

The defaults work out of the box if you place your exports in `data/`. No credentials needed.

### 3. Export your transaction history

**Firstrade:**
1. Log in at [invest.firstrade.com](https://invest.firstrade.com)
2. Go to **Accounts → History → Transaction History**
3. Select the **maximum available date range**
4. Click **Download CSV** → save to `data/firstrade_export.csv`

**Schwab:**
1. Log in at [schwab.com](https://schwab.com)
2. Go to **Accounts → History → Export**
3. Select the **maximum available date range**
4. Save to `data/schwab_export.csv`

> Export the maximum date range each time — FIFO cost basis requires the full trade history from your first purchase in each symbol.

## Usage

```bash
# Both brokers (default)
python main.py

# Single broker
python main.py --firstrade
python main.py --schwab-csv

# Use cached prices instead of fetching live
python main.py --no-prices

# Filter by date range
python main.py --from 2024-01-01 --to 2024-12-31

# Portfolio state as of a specific date
python main.py --to 2025-05-31

# Realized P&L from a start date onward
python main.py --from 2025-01-01

# Add an incremental broker export (Firstrade or Schwab, detected from its header)
python main.py --merge ~/Downloads/recent_transactions.csv
```

### Merging incremental exports

After the first full-history export, you can export only the recent months. Include
some overlap with the existing file. `--merge` detects the broker from the CSV
header and updates `data/firstrade_export.csv` or `data/schwab_export.csv`.

The merge keeps existing rows **before the new file's first transaction day** and
then appends **every** row from the new file, including identical trades. The new
file replaces the entire overlapping period; make sure it covers all transactions
from its first day onward. Rows retain the broker's CSV columns and date format.

Before writing, the command prints the old, new and merged date ranges. It stops
without changing files if the new range starts before the old range, starts more
than 3 calendar days after the old range ends, or ends before the old range ends.
Use `--force` to proceed after reviewing a warning:

```bash
python main.py --merge ~/Downloads/recent_transactions.csv --force
```

The previous export is backed up as `data/<broker>_export.YYYY-MM-DD.csv` before
the merged file is written. If that day's backup already exists, the merge stops
without overwriting it. If no export exists yet, `--merge` saves the new file as
the initial export. To preserve FIFO cost basis, the first export still needs
the full available trade history.

### All flags

| Flag | Description |
|------|-------------|
| *(none)* | Both Firstrade and Schwab CSVs |
| `--firstrade` | Firstrade CSV only |
| `--schwab-csv` | Schwab CSV only |
| `--from YYYY-MM-DD` | Realized P&L start date (inclusive) |
| `--to YYYY-MM-DD` | Portfolio snapshot and P&L end date (inclusive) |
| `--no-prices` | Skip yfinance fetch, use cached prices |
| `--merge NEW.csv` | Merge a new broker CSV export into the existing one |
| `--force` | Permit a merge despite a date range warning (requires `--merge`) |
| `--config PATH` | Path to config file (default: `config.yaml`) |

## Project Structure

```
portfolio-tracker/
├── main.py                  # Entry point
├── config.yaml              # Your paths (gitignored)
├── config.yaml.template     # Safe-to-commit config template
├── data/
│   ├── firstrade_export.csv # Firstrade CSV export (gitignored)
│   ├── schwab_export.csv    # Schwab CSV export (gitignored)
│   ├── firstrade_mock.csv   # Mock data for tests
│   └── cache.json           # Local price cache (gitignored)
├── src/
│   ├── firstrade_parser.py  # Parses Firstrade CSV, FIFO cost basis
│   ├── schwab_parser.py     # Parses Schwab CSV, FIFO cost basis
│   ├── schwab_fetcher.py    # Schwab API client (for future use)
│   ├── price_fetcher.py     # Yahoo Finance prices with local cache
│   ├── aggregator.py        # Merges positions from multiple brokers
│   ├── pnl_engine.py        # Unrealized + realized P&L calculations
│   └── display.py           # Rich terminal table rendering
└── tests/
    └── test_pnl.py          # P&L validation against known mock data
```

## Running Tests

```bash
python tests/test_pnl.py
```

Validates FIFO matching, partial lot consumption, dividend skipping, and all portfolio-level metrics against hand-calculated expected values.

## Known Limitations

- **CSV ordering:** Neither Firstrade nor Schwab exports include timestamps. Same-day trades are assumed buy-then-sell. Genuine same-day sell-then-buy sequences may produce slightly different cost basis.
- **CSV history:** If your export doesn't go back to your first trade in a symbol, that position is flagged with `*` and the cost basis will be understated. Re-export with the maximum date range to fix.
- **Schwab cost basis:** Reflects what Schwab records — may differ for positions transferred in from another broker.
- **Prices:** Yahoo Finance data is delayed ~15 min and occasionally unavailable for thinly traded symbols. Those positions are excluded from the unrealized P&L calculation with a warning.
