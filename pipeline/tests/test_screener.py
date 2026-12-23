from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pipeline.src.screener import (
    DailyBar,
    calc_main_board_limit_down_price,
    is_main_board,
    is_one_line_limit_down,
    screen_date_range,
)
from pipeline.src.snapshot_provider import (
    parse_sina_realtime_date,
    parse_tencent_batch_quotes,
    parse_tencent_realtime_date,
)
from pipeline.src.storage import (
    count_consecutive_drops_by_date,
    extract_streaks_for_date,
    filter_consecutive_drops_with_events,
    load_existing_data,
    screened_to_dicts,
    write_published_dataset,
)


class ScreenerStrategyTests(unittest.TestCase):
    def test_main_board_filter_includes_sh_and_sz_main_board_only(self) -> None:
        # Included: SH 600/601/603/605 & SZ 000/001/002/003
        for code, ex in [
            ("600519", "SH"),
            ("601318", "SH"),
            ("603259", "SH"),
            ("605117", "SH"),
            ("000001", "SZ"),
            ("001979", "SZ"),
            ("002594", "SZ"),
            ("003816", "SZ"),
        ]:
            self.assertTrue(is_main_board(code, ex), f"{ex}.{code} should be Main Board")

        # Excluded: ChiNext, STAR, BSE, B-shares, and SH index sh.000001
        for code, ex in [
            ("300750", "SZ"),
            ("301001", "SZ"),
            ("688981", "SH"),
            ("689009", "SH"),
            ("830799", "BJ"),
            ("920001", "BJ"),
            ("000001", "SH"),  # Shanghai Composite Index!
            ("200002", "SZ"),
            ("900901", "SH"),
        ]:
            self.assertFalse(is_main_board(code, ex), f"{ex}.{code} should NOT be Main Board")

    def test_strict_drop_gt_7_percent_and_no_high_price_filter(self) -> None:
        bars = [
            # Exactly -7.00% -> excluded
            DailyBar("2026-12-10", "600036", "SH", "招商银行", 10.0, 10.0, 9.30, 9.30, 10.0),
            # -7.01% high-priced stock -> included (no high price filter)
            DailyBar("2026-12-10", "600519", "SH", "贵州茅台", 1500.0, 1510.0, 1390.0, 1394.85, 1500.0),
            # ST / *ST Main Board stocks -> excluded
            DailyBar("2026-12-10", "600180", "SH", "*ST瑞茂", 5.0, 5.0, 4.5, 4.5, 5.0),
            DailyBar("2026-12-10", "603778", "SH", "ST国晟", 5.0, 5.0, 4.5, 4.5, 5.0),
            # ChiNext -12% -> excluded
            DailyBar("2026-12-10", "300750", "SZ", "宁德时代", 200.0, 200.0, 176.0, 176.0, 200.0),
        ]
        result, _ = screen_date_range(["2026-12-10"], {"2026-12-10": bars})
        day_list = result["2026-12-10"]
        self.assertEqual([item.code for item in day_list], ["600519"])
        self.assertEqual(day_list[0].consecutive_drop_days, 1)
        self.assertFalse(day_list[0].is_one_line_limit_down)

        # Custom threshold: > 6.5% includes the -7.00% stock too; > 8.0% excludes -7.01%
        looser, _ = screen_date_range(["2026-12-10"], {"2026-12-10": bars}, drop_threshold_pct=6.5)
        self.assertEqual([item.code for item in looser["2026-12-10"]], ["600519", "600036"])
        stricter, _ = screen_date_range(["2026-12-10"], {"2026-12-10": bars}, drop_threshold_pct=8.0)
        self.assertEqual(stricter["2026-12-10"], [])

    def test_consecutive_drop_days_strict_and_non_spaced(self) -> None:
        # 2026-12-04 (Fri), 2026-12-07 (Mon), 2026-12-08 (Tue), 2026-12-09 (Wed)
        dates = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09"]
        bars_by_date = {
            "2026-12-04": [
                # Both A and B drop > 7% on Friday
                DailyBar("2026-12-04", "600001", "SH", "股票A", 10.0, 10.0, 9.2, 9.2, 10.0),
                DailyBar("2026-12-04", "000002", "SZ", "股票B", 10.0, 10.0, 9.1, 9.1, 10.0),
            ],
            "2026-12-07": [
                # Monday (next trading day): A drops > 7% (streak=2), B only drops 3% (resets!)
                DailyBar("2026-12-07", "600001", "SH", "股票A", 9.1, 9.1, 8.4, 8.4, 9.2),
                DailyBar("2026-12-07", "000002", "SZ", "股票B", 9.1, 9.1, 8.83, 8.83, 9.1),
            ],
            "2026-12-08": [
                # Tuesday: A drops > 7% (streak=3), B drops > 7% again (streak=1, NOT 2!)
                DailyBar("2026-12-08", "600001", "SH", "股票A", 8.3, 8.3, 7.6, 7.6, 8.4),
                DailyBar("2026-12-08", "000002", "SZ", "股票B", 8.8, 8.8, 8.1, 8.1, 8.83),
            ],
            "2026-12-09": [
                # Wednesday: A suspended (is_trading=False), B drops > 7% (streak=2)
                DailyBar("2026-12-09", "600001", "SH", "股票A", 7.6, 7.6, 7.6, 7.6, 7.6, is_trading=False),
                DailyBar("2026-12-09", "000002", "SZ", "股票B", 8.0, 8.0, 7.3, 7.3, 8.1),
            ],
        }
        result, _ = screen_date_range(dates, bars_by_date)
        self.assertEqual(
            {s.code: s.consecutive_drop_days for s in result["2026-12-04"]},
            {"600001": 1, "000002": 1},
        )
        self.assertEqual(
            {s.code: s.consecutive_drop_days for s in result["2026-12-07"]},
            {"600001": 2},
        )
        self.assertEqual(
            {s.code: s.consecutive_drop_days for s in result["2026-12-08"]},
            {"600001": 3, "000002": 1},
        )
        self.assertEqual(
            {s.code: s.consecutive_drop_days for s in result["2026-12-09"]},
            {"000002": 2},
        )

    def test_one_line_limit_down_detection(self) -> None:
        # pre_close = 10.05 -> 10.05 * 0.90 = 9.045 -> ROUND_HALF_UP = 9.05
        self.assertEqual(str(calc_main_board_limit_down_price(10.05)), "9.05")

        one_line = DailyBar("2026-12-10", "600100", "SH", "一字股", 9.05, 9.05, 9.05, 9.05, 10.05)
        self.assertTrue(is_one_line_limit_down(one_line))

        # Opened above limit down then closed at limit down (T-shaped or normal limit down) -> NOT 一字跌停
        normal_limit_down = DailyBar("2026-12-10", "600101", "SH", "普通跌停", 9.50, 9.60, 9.05, 9.05, 10.05)
        self.assertFalse(is_one_line_limit_down(normal_limit_down))

        # Flat bar at -8% (not at 10% limit down) -> NOT 一字跌停
        flat_non_limit = DailyBar("2026-12-10", "600102", "SH", "非跌停平盘", 9.25, 9.25, 9.25, 9.25, 10.05)
        self.assertFalse(is_one_line_limit_down(flat_non_limit))

    def test_monthly_storage_prunes_older_than_1_year_and_roundtrips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            bars = {
                "2025-11-01": [DailyBar("2025-11-01", "600001", "SH", "老数据", 10.0, 10.0, 9.1, 9.1, 10.0)],
                "2026-12-09": [DailyBar("2026-12-09", "600001", "SH", "测试A", 10.0, 10.1, 9.9, 10.0, 10.0)],
                "2026-12-10": [DailyBar("2026-12-10", "600001", "SH", "测试A", 10.0, 10.0, 9.0, 9.0, 10.0)],
                "2026-12-11": [DailyBar("2026-12-11", "600001", "SH", "测试A", 8.1, 8.1, 8.1, 8.1, 9.0)],
            }
            screened, _ = screen_date_range(list(bars.keys()), bars)
            manifest = write_published_dataset(data_dir, screened_to_dicts(screened))

            # 2025-11-01 is > 366 days before 2026-12-11 and must be pruned
            self.assertEqual(manifest["tradingDates"], ["2026-12-11", "2026-12-10", "2026-12-09"])
            self.assertNotIn("2025-11", manifest["months"])
            self.assertIn("2026-12", manifest["months"])

            reloaded = load_existing_data(data_dir)
            streaks = extract_streaks_for_date(reloaded["2026-12-11"])
            self.assertEqual(streaks, {"SH.600001": 2})

            manifest_disk = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest_disk["latestDate"], "2026-12-11")

    def test_realtime_trading_date_parsers(self) -> None:
        qq = 'v_sh000001="1~上证指数~000001~3632.59~3629.10~3630.06~517912118~0~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~~20261214153500~3.49~0.10";'
        sina = 'var hq_str_sh000001="上证指数,3630,3629,3632,3648,3622,0,0,517,714,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2026-12-14,15:35:57,00,";'
        self.assertEqual(parse_tencent_realtime_date(qq), "2026-12-14")
        self.assertEqual(parse_sina_realtime_date(sina), "2026-12-14")

        batch = (
            'v_sh600519="1~贵州茅台~600519~1522.50~1450.00~1460.00' + "~0" * 24 + '~20261223103900~72.50~5.00";\n'
            'v_sz000002="51~万科A~000002~0.00~6.84~0.00' + "~0" * 24 + '~20261223092000~0.00~0.00";\n'
        )
        parsed = parse_tencent_batch_quotes(batch)
        self.assertEqual(parsed["600519"]["price"], 1522.5)
        self.assertEqual(parsed["600519"]["pctChg"], 5.0)
        self.assertEqual(parsed["600519"]["quoteTime"], "12-23 10:39")
        # Suspended / pre-open 0.00 falls back to preClose with 0.0%
        self.assertEqual(parsed["000002"]["price"], 6.84)
        self.assertEqual(parsed["000002"]["pctChg"], 0.0)

    def test_consecutive_drop_events_and_linear_date_counts(self) -> None:
        days = {
            "2026-12-16": [
                {"code": "600001", "name": "A", "exchange": "SH", "close": 9.3, "pctChg": -6.5, "isOneLineLimitDown": False},
                {"code": "000001", "name": "B", "exchange": "SZ", "close": 9.4, "pctChg": -6.2, "isOneLineLimitDown": False},
            ],
            "2026-12-17": [
                {"code": "600001", "name": "A", "exchange": "SH", "close": 8.6, "pctChg": -7.5, "isOneLineLimitDown": False},
                # B dropped only -5.5% (breaks >6% streak!)
                {"code": "000001", "name": "B", "exchange": "SZ", "close": 8.9, "pctChg": -5.5, "isOneLineLimitDown": False},
            ],
            "2026-12-18": [
                {"code": "600001", "name": "A", "exchange": "SH", "close": 7.8, "pctChg": -9.3, "isOneLineLimitDown": True},
                # B dropped >6% again today, but not consecutive (only 1 day streak)
                {"code": "000001", "name": "B", "exchange": "SZ", "close": 8.2, "pctChg": -7.8, "isOneLineLimitDown": False},
            ],
        }
        counts = count_consecutive_drops_by_date(days, threshold_pct=6.0, min_consecutive_days=2)
        self.assertEqual(counts, {"2026-12-16": 0, "2026-12-17": 1, "2026-12-18": 1})

        hits = filter_consecutive_drops_with_events(days, "2026-12-18", threshold_pct=6.0, min_consecutive_days=2)
        self.assertEqual([h["code"] for h in hits], ["600001"])
        self.assertEqual(hits[0]["consecutiveDropDays"], 3)
        self.assertEqual(
            [ev["date"] for ev in hits[0]["dropEvents"]],
            ["2026-12-18", "2026-12-17", "2026-12-16"],
        )


if __name__ == "__main__":
    unittest.main()
