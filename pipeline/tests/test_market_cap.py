from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pipeline.src.market_cap import (
    attach_float_market_cap,
    load_float_shares_store,
    parse_tencent_float_shares,
    save_float_shares_store,
)


class FloatMarketCapTests(unittest.TestCase):
    def test_parse_tencent_float_shares(self) -> None:
        parts = ["0"] * 50
        parts[2] = "002786"
        parts[3] = "7.10"
        parts[4] = "7.89"
        parts[44] = "34.92"
        body = f'v_sz002786="{"~".join(parts)}";\n'
        shares = parse_tencent_float_shares(body)
        self.assertIn("002786", shares)
        self.assertAlmostEqual(shares["002786"] * 7.10, 34.92, places=2)

    def test_attach_prefers_saved_snapshot_and_estimates_historical(self) -> None:
        shares_map = {"002786": round(34.92 / 7.10, 6)}
        stocks = [
            {"code": "002786", "close": 7.10, "floatMarketCap": 34.92},
            {"code": "002786", "close": 10.00},
            {"code": "600519", "close": 1500.00},
        ]
        enriched = attach_float_market_cap(stocks, shares_map)
        self.assertEqual(enriched[0]["floatMarketCap"], 34.92)
        self.assertAlmostEqual(float(enriched[1]["floatMarketCap"]), 49.18, places=1)
        self.assertIsNone(enriched[2]["floatMarketCap"])

    def test_save_and_load_float_shares_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            save_float_shares_store(data_dir, {"002786": 4.91831})
            loaded = load_float_shares_store(data_dir)
            self.assertEqual(loaded["stockCount"], 1)
            self.assertAlmostEqual(loaded["shares"]["002786"], 4.91831, places=5)


if __name__ == "__main__":
    unittest.main()
