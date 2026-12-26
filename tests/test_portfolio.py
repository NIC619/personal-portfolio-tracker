"""Parsers, ledger and P&L, checked against hand-calculated values."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from src import firstrade_parser, schwab_parser
from src.ledger import replay
from src.models import Kind, Transaction
from src.pnl_engine import calculate, xirr

DATA = Path(__file__).parent.parent / "data"
SCHWAB_HEADER = '"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"\n'


def tx(day, kind, symbol="X", quantity=0.0, price=0.0, fees=0.0, amount=0.0, broker="b"):
    return Transaction(date.fromisoformat(day), kind, broker, symbol, quantity, price, fees, amount)


def parse_schwab(body):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "s.csv"
        path.write_text(SCHWAB_HEADER + body)
        return schwab_parser.parse(path)


class FirstradeMock(unittest.TestCase):
    """AAPL: 10@150 + 5@160 - 8@180 (2c fee). MSFT: 5@380 - 2@400 (2c fee) + 3@390. NVDA: 3@800."""

    def setUp(self):
        self.ledger = replay(firstrade_parser.parse(DATA / "firstrade_mock.csv").transactions)

    def test_positions(self):
        got = {p.symbol: (p.quantity, round(p.cost_basis, 2)) for p in self.ledger.positions}
        self.assertEqual(got, {"AAPL": (7, 1100), "MSFT": (6, 2310), "NVDA": (3, 2400)})

    def test_summary(self):
        s = calculate(self.ledger, {"AAPL": 185, "MSFT": 420, "NVDA": 875}, date(2024, 7, 1))
        self.assertAlmostEqual(s.market_value, 6440)
        self.assertAlmostEqual(s.unrealized_pnl, 630)
        self.assertAlmostEqual(s.realized_pnl, 279.96)  # 240 + 40, less 4c of fees
        self.assertAlmostEqual(s.income, 25)
        self.assertIsNone(s.cash)  # the mock has buys but no deposits

    def test_start_date_limits_realized_and_income_only(self):
        s = calculate(self.ledger, {"AAPL": 185, "MSFT": 420, "NVDA": 875}, date(2024, 7, 1), date(2024, 5, 1))
        self.assertAlmostEqual(s.realized_pnl, 39.98)
        self.assertAlmostEqual(s.income, 0)
        self.assertAlmostEqual(s.unrealized_pnl, 630)

    def test_missing_price_is_kept_but_not_totalled(self):
        s = calculate(self.ledger, {"AAPL": 185}, date(2024, 7, 1))
        self.assertEqual(len(s.positions), 3)
        self.assertAlmostEqual(s.cost_basis, 1100)


class FirstradeActions(unittest.TestCase):
    def test_wires_are_transfers_but_wire_fees_are_not(self):
        header = (DATA / "firstrade_mock.csv").read_text().splitlines()[0]
        descriptions = ["Wire Funds Received FedRef 1", "WIRE TRANSFER Fed#1", "INTL WIRE FEE SEN(1)", "REBATE FOR WIRE"]
        rows = [f",0.00,,Other,{d},2024-01-02,2024-01-02,0,5,0,0,,Financial" for d in descriptions]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "f.csv"
            path.write_text("\n".join([header, *rows]))
            kinds = [t.kind for t in firstrade_parser.parse(path).transactions]
        self.assertEqual(kinds, [Kind.TRANSFER, Kind.TRANSFER, Kind.INCOME, Kind.INCOME])


class SchwabRows(unittest.TestCase):
    def test_mock_positions(self):
        ledger = replay(schwab_parser.parse(DATA / "schwab_mock.csv").transactions)
        got = {p.symbol: p.quantity for p in ledger.positions}
        self.assertEqual(got, {"GOOGL": 6, "AMZN": 8, "MSFT": 4, "NVDA": 6})

    def test_thousands_drip_as_of_and_footer(self):
        export = parse_schwab(
            '"01/02/2024","Buy","F","x","1,000","$10","$5.00","-$10005"\n'
            '"02/02/2024 as of 02/01/2024","Reinvest Shares","F","x","5","$10","","-$50"\n'
            '"Transactions Total","","","","","","","-$10055"\n'
        )
        (position,) = replay(export.transactions).positions
        self.assertEqual(position.quantity, 1005)
        self.assertAlmostEqual(position.cost_basis, 10055)

    def test_split_keeps_cost_basis(self):
        export = parse_schwab(
            '"01/02/2024","Buy","F","x","5","$100","","-$500"\n'
            '"02/02/2024","Stock Split","F","x","45","","",""\n'
        )
        (position,) = replay(export.transactions).positions
        self.assertEqual(position.quantity, 50)
        self.assertAlmostEqual(position.avg_cost, 10)

    def test_unsupported_share_change_warns(self):
        export = parse_schwab('"01/02/2024","Stock Plan Activity","F","x","5","","",""\n')
        self.assertIn("not supported", export.warnings[0])


class LedgerRules(unittest.TestCase):
    def test_oversell_warns_even_when_position_is_closed(self):
        ledger = replay([
            tx("2024-01-01", Kind.BUY, quantity=5, price=100),
            tx("2024-02-01", Kind.SELL, quantity=50, price=200),
        ])
        self.assertEqual(ledger.positions, [])
        self.assertIn("sold 45 more X", ledger.warnings[0])

    def test_brokers_do_not_share_lots(self):
        ledger = replay([
            tx("2024-01-01", Kind.BUY, quantity=5, price=100, broker="a"),
            tx("2024-01-02", Kind.BUY, quantity=5, price=200, broker="b"),
            tx("2024-02-01", Kind.SELL, quantity=5, price=300, broker="b"),
        ])
        self.assertEqual([(p.broker, p.quantity) for p in ledger.positions], [("a", 5)])
        self.assertAlmostEqual(ledger.realized[0].realized_pnl, 500)

    def test_end_date_ignores_later_activity(self):
        ledger = replay([
            tx("2024-01-01", Kind.BUY, quantity=5, price=100),
            tx("2024-02-01", Kind.SELL, quantity=5, price=300),
        ], end=date(2024, 1, 31))
        self.assertEqual(ledger.positions[0].quantity, 5)
        self.assertEqual(ledger.realized, [])

    def test_total_pnl_equals_value_minus_deposits(self):
        ledger = replay([
            tx("2023-01-01", Kind.TRANSFER, "", amount=1000),
            tx("2023-01-02", Kind.BUY, quantity=5, price=100, fees=1, amount=-501),
            tx("2023-06-01", Kind.INCOME, amount=7),
            tx("2023-07-01", Kind.SELL, quantity=2, price=150, fees=1, amount=299),
            tx("2023-08-01", Kind.TRANSFER, "", amount=-200),
        ])
        s = calculate(ledger, {"X": 120}, date(2024, 7, 1))
        self.assertAlmostEqual(
            s.unrealized_pnl + s.realized_pnl + s.income, s.market_value + s.cash - s.net_deposits
        )


class Xirr(unittest.TestCase):
    def test_known_rate(self):
        self.assertAlmostEqual(xirr([(date(2023, 1, 1), -100), (date(2024, 1, 1), 110)]), 0.10, places=6)

    def test_undefined_cases(self):
        self.assertIsNone(xirr([(date(2023, 1, 1), 100)]))
        self.assertIsNone(xirr([(date(2023, 1, 1), -100), (date(2023, 2, 1), 110)]))


if __name__ == "__main__":
    unittest.main()
