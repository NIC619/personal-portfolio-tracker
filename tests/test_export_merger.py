"""Merging overlapping exports must give the same result as one full export."""

import contextlib
import csv
import io
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from src import firstrade_parser, schwab_parser
from src.export_merger import MergeError, merge_export
from src.ledger import replay

DATA = Path(__file__).parent.parent / "data"


def read(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        return reader.fieldnames, list(reader)


def write(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


class Merge(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.incoming = self.root / "new.csv"
        # A custom filename, to prove configured paths are respected.
        self.paths = {b: self.root / "mine" / f"{b}.csv" for b in ("firstrade", "schwab")}
        self.paths["firstrade"].parent.mkdir()

    def merge(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return merge_export(self.incoming, self.paths, **kwargs)

    def firstrade_rows(self, *offsets):
        header, rows = read(DATA / "firstrade_mock.csv")
        start = date(2024, 1, 10)
        return header, [{**rows[0], "TradeDate": (start + timedelta(days=n)).isoformat()} for n in offsets]

    def test_overlap_matches_full_export(self):
        for parser in (firstrade_parser, schwab_parser):
            with self.subTest(parser.BROKER):
                mock = DATA / f"{parser.BROKER}_mock.csv"
                destination = self.paths[parser.BROKER]
                header, rows = read(mock)
                day = lambda row: parser.parse_date(row[parser.DATE_COLUMN])
                days = sorted({day(row) for row in rows})
                overlap = days[len(days) // 2]
                new = [dict(row) for row in rows if day(row) >= overlap]
                if parser is schwab_parser:
                    new[-1]["Date"] += " as of 11/19/2024"
                    new.append({**dict.fromkeys(header, ""), "Date": "Transactions Total"})
                write(destination, header, [row for row in rows if day(row) <= overlap])
                write(self.incoming, header, new)
                original = destination.read_bytes()
                self.merge()

                self.assertEqual(replay(parser.parse(destination).transactions),
                                 replay(parser.parse(mock).transactions))
                self.assertEqual(len(read(destination)[1]), len(rows))
                backup = destination.with_name(f"{parser.BROKER}.{date.today()}.csv")
                self.assertEqual(backup.read_bytes(), original)
                if parser is schwab_parser:
                    self.assertTrue(any(" as of " in row["Date"] for row in read(destination)[1]))

    def test_gap_stops_unless_forced(self):
        destination = self.paths["firstrade"]
        write(destination, *self.firstrade_rows(0))
        write(self.incoming, *self.firstrade_rows(5))
        original = destination.read_bytes()
        with self.assertRaises(MergeError):
            self.merge()
        self.assertEqual(destination.read_bytes(), original)
        self.merge(force=True)
        self.assertEqual(len(read(destination)[1]), 2)

    def test_earlier_start_stops(self):
        destination = self.paths["firstrade"]
        write(destination, *self.firstrade_rows(5))
        write(self.incoming, *self.firstrade_rows(0))
        original = destination.read_bytes()
        with self.assertRaises(MergeError):
            self.merge()
        self.assertEqual(destination.read_bytes(), original)

    def test_first_import_keeps_identical_rows(self):
        header, rows = self.firstrade_rows(0, 0)
        write(self.incoming, header, rows)
        self.assertEqual(read(self.merge())[1], rows)


if __name__ == "__main__":
    unittest.main()
