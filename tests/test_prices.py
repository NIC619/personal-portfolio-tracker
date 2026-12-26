"""Price cache and historical price rules. Yahoo is always mocked."""

import json
import tempfile
import unittest
import warnings
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import pandas as pd

from src import price_fetcher


class Cache(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "cache.json"
        patcher = mock.patch.object(price_fetcher, "_current_price", return_value=2.0)
        self.yahoo = patcher.start()
        self.addCleanup(patcher.stop)

    def fetch(self, fetched_at, **kwargs):
        self.path.write_text(json.dumps({"prices": {"X": {"price": 1.0, "fetched_at": fetched_at}}}))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            prices = price_fetcher.fetch(["X"], cache_path=self.path, **kwargs)
        return prices, [str(w.message) for w in caught]

    def test_fresh_price_is_reused_unless_refreshing(self):
        now = datetime.now(timezone.utc).isoformat()
        self.assertEqual(self.fetch(now)[0], {"X": 1.0})
        self.yahoo.assert_not_called()
        self.assertEqual(self.fetch(now, refresh=True)[0], {"X": 2.0})

    def test_offline_never_fetches_and_says_price_is_old(self):
        prices, messages = self.fetch("2020-01-01T00:00:00", offline=True)
        self.yahoo.assert_not_called()
        self.assertEqual(prices, {"X": 1.0})
        self.assertIn("2020-01-01", messages[0])

    def test_failed_fetch_falls_back_to_old_price_with_warning(self):
        self.yahoo.return_value = None
        prices, messages = self.fetch("2020-01-01T00:00:00")
        self.assertEqual(prices, {"X": 1.0})
        self.assertIn("cached price", messages[0])


class Historical(unittest.TestCase):
    def test_uses_last_close_and_undoes_later_splits(self):
        history = pd.DataFrame(
            {"Close": [10.0, 11.0, 12.0], "Stock Splits": [0.0, 0.0, 10.0]},
            index=pd.to_datetime(["2024-01-04", "2024-01-05", "2024-01-08"]),
        )
        with mock.patch.object(price_fetcher.yf, "Ticker") as ticker:
            ticker.return_value.history.return_value = history
            price = price_fetcher._historical_close("BRK.B", date(2024, 1, 7))  # a Sunday
        ticker.assert_called_with("BRK-B")
        self.assertEqual(price, 110.0)


if __name__ == "__main__":
    unittest.main()
