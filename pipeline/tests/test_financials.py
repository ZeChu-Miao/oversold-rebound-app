from __future__ import annotations

import unittest
from datetime import date

from pipeline.src.financials import (
    attach_financials_to_stocks,
    classify_quarter_status,
    compute_single_quarter_records,
    format_cny_amount,
    get_recent_quarters_as_of,
    recent_report_dates,
)


class SingleQuarterFinancialsTests(unittest.TestCase):
    def test_single_quarter_and_yoy_match_tonghuashun_yinbaoshanxin(self) -> None:
        # Cumulative parent net profits modeled after 银宝山新 (002786):
        # 2024: Q3=..., Q4=-14358万; 2025: Q1=-1625万, Q2=-1055万, Q3=+1558万, Q4=-5199万
        # 2026: Q1=+1437万, Q2=+1952万, Q3=-3659万
        cum = {
            "2024-09-30": ("2024-10-30", -128220000.0),
            "2024-12-31": ("2025-04-28", -271800000.0),  # 24Q4 = -14358万
            "2025-03-31": ("2025-04-28", -16250000.0),   # 25Q1 = -1625万
            "2025-06-30": ("2025-08-28", -26800000.0),   # 25Q2 = -1055万
            "2025-09-30": ("2025-10-29", -11220000.0),   # 25Q3 = +1558万
            "2025-12-31": ("2026-04-28", -63210000.0),   # 25Q4 = -5199万 (+63.79% YoY narrowing loss -> STILL 🔴)
            "2026-03-31": ("2026-04-28", 14370000.0),    # 26Q1 = +1437万 (+188.43% YoY -> 🟢)
            "2026-06-30": ("2026-08-27", 33890000.0),    # 26Q2 = +1952万 (+285.02% YoY -> 🟢)
            "2026-09-30": ("2026-10-29", -2700000.0),    # 26Q3 = -3659万 (-334.85% YoY -> 🔴)
        }
        quarters = compute_single_quarter_records(cum)
        by_period = {q["period"]: q for q in quarters}

        self.assertEqual(by_period["25Q4"]["status"], "loss")
        self.assertGreater(float(by_period["25Q4"]["yoyPct"]), 60.0)
        self.assertEqual(by_period["26Q1"]["status"], "growth")
        self.assertEqual(by_period["26Q2"]["status"], "growth")
        self.assertEqual(by_period["26Q3"]["status"], "loss")
        self.assertAlmostEqual(float(by_period["26Q3"]["yoyPct"]), -334.85, places=1)

        # Point-in-time on 2026-12-14 (after 26Q3 notice 2026-10-29) -> newest first: 26Q3, 26Q2, 26Q1, 25Q4 = 🔴🟢🟢🔴
        q_dec = get_recent_quarters_as_of({"002786": quarters}, "002786", "2026-12-14", limit=4)
        self.assertEqual([q["period"] for q in q_dec], ["26Q3", "26Q2", "26Q1", "25Q4"])
        self.assertEqual("".join(q["dot"] for q in q_dec), "🔴🟢🟢🔴")

        # Point-in-time on 2026-10-28 (1 day BEFORE 26Q3 notice!) -> must NOT leak 26Q3!
        q_before_q3 = get_recent_quarters_as_of({"002786": quarters}, "002786", "2026-10-28", limit=4)
        self.assertEqual([q["period"] for q in q_before_q3], ["26Q2", "26Q1", "25Q4", "25Q3"])

    def test_status_classification_and_formatting(self) -> None:
        self.assertEqual(classify_quarter_status(100.0, 12.5), "growth")
        self.assertEqual(classify_quarter_status(100.0, 0.0), "profit_down")
        self.assertEqual(classify_quarter_status(100.0, -5.0), "profit_down")
        self.assertEqual(classify_quarter_status(0.0, 50.0), "loss")
        self.assertEqual(classify_quarter_status(-10.0, 80.0), "loss")

        self.assertEqual(format_cny_amount(124000000.0), "1.24亿")
        self.assertEqual(format_cny_amount(-36590000.0), "-3659万")
        self.assertEqual(format_cny_amount(19520000.0), "1952万")
        self.assertEqual(format_cny_amount(525000.0), "52.5万")

    def test_recent_report_dates_and_attach_helper(self) -> None:
        rds = recent_report_dates(date(2026, 12, 14), count=4)
        self.assertEqual(rds, ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"])

        enriched = attach_financials_to_stocks(
            [{"code": "000001", "name": "测试"}],
            {"000001": [{"reportDate": "2026-09-30", "noticeDate": "2026-10-25", "dot": "🟢", "status": "growth"}]},
            as_of_date="2026-12-14",
        )
        self.assertEqual(enriched[0]["quarterDots"], "🟢")
        self.assertEqual(enriched[0]["latestQuarter"]["status"], "growth")


if __name__ == "__main__":
    unittest.main()
