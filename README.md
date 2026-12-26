# Personal Portfolio Tracker

A self-hosted CLI tool that aggregates positions and transactions from **Charles Schwab** and **Firstrade** into a single P&L view. Runs fully locally — no cloud subscriptions, no recurring cost.

## Features

- Realized and unrealized P&L across both brokers, with FIFO cost basis including fees
- Dividends, interest and account fees counted in total P&L
- Cash balance, net deposits and money-weighted annual return (XIRR)
- Portfolio snapshots on any past date, at that day's prices
- Prices from Yahoo Finance (free, no API key), cached for 15 minutes
- Warnings for missing history, outdated exports and unsupported share changes

## Setup

### 1. Install dependencies

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

To see it work before exporting anything, run `python main.py --demo`.

### 2. Configure (optional)

Exports in `data/` are found automatically. To keep them elsewhere, copy
`config.yaml.template` to `config.yaml` and edit the paths.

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

# Use cached prices only, without going online
python main.py --no-prices

# Filter by date range
python main.py --from 2024-01-01 --to 2024-12-31

# Portfolio on a specific date, at that day's closing prices
python main.py --to 2025-05-31

# Realized P&L from a start date onward
python main.py --from 2025-01-01

# Add an incremental broker export (Firstrade or Schwab, detected from its header)
python main.py --merge ~/Downloads/recent_transactions.csv
```

### Merging incremental exports

After the first full-history export, you can export only the recent months. Include
some overlap with the existing file. `--merge` detects the broker from the CSV
header and updates that broker's existing export.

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

The previous export is backed up beside it as `<broker>_export.YYYY-MM-DD.csv` before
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
| `--demo` | Use the bundled mock exports |
| `--from YYYY-MM-DD` | Count realized P&L and income from this date (inclusive) |
| `--to YYYY-MM-DD` | Show the portfolio as of this date, at that day's prices |
| `--no-prices` | Cached prices only, never go online |
| `--refresh` | Refetch prices even if cached under 15 minutes ago |
| `--merge NEW.csv` | Merge a new broker CSV export into the existing one |
| `--force` | Permit a merge despite a date range warning (requires `--merge`) |
| `--config PATH` | Path to config file (default: `config.yaml`, if present) |

## Project Structure

```
main.py                    # CLI: load exports, replay, price, render
src/
├── models.py              # Transaction, Position, RealizedTrade
├── firstrade_parser.py    # Firstrade CSV -> Transactions
├── schwab_parser.py       # Schwab CSV -> Transactions
├── csv_utils.py           # Number parsing shared by the parsers
├── ledger.py              # Transactions -> positions, realized trades, cash (all FIFO logic)
├── pnl_engine.py          # Ledger + prices -> P&L and XIRR
├── price_fetcher.py       # Yahoo Finance prices with local cache
├── export_merger.py       # --merge
└── display.py             # Terminal tables
tests/                     # unittest, no network needed
data/                      # Exports and price cache (gitignored), mock exports
```

To add a broker, write a parser that returns a `ParsedExport` and add it to
`PARSERS` in `main.py`. For `--merge`, also teach `export_merger.py` its header.

## Running Tests

```bash
python -m unittest discover tests
```

## How the numbers work

- **Total P&L** is unrealized + realized + dividends, interest and fees. If every deposit is in the export, it equals account value minus net deposits.
- **Annualized return (XIRR)** accounts for when you moved money in and out. It is hidden with `--from`, with under a year of history, if a price is missing, or if cash ever goes negative (which means deposits are missing or margin was used).
- **`--from`** limits realized P&L and income only. Unrealized P&L always covers the whole holding period.

## Known Limitations

- **CSV history:** If your export doesn't reach back to your first trade in a symbol, the position is marked `*` and a warning shows how many shares are unaccounted for.
- **Same-day trades:** Exports have no timestamps, so buys are assumed to come before sells.
- **Splits:** Schwab `Stock Split` rows are applied. Reverse splits, transferred shares, short sales and options are not supported; other rows that change a share count print a warning.
- **Taxes:** Wash sales are not adjusted for, so realized P&L may differ from your 1099-B.
- **Prices:** Yahoo data can be delayed or missing. Positions without a price show `—` and are left out of totals.
