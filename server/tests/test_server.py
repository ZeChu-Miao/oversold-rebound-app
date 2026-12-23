from __future__ import annotations

import base64
import json
import re
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi.testclient import TestClient

from pipeline.src.financials import financials_path
from pipeline.src.screener import DailyBar
from pipeline.src.storage import write_published_dataset
from server.app import create_app
from server.config import ServerConfig
from server.jobs import run_fast_daily_snapshot_and_push
from server.notifier import render_wecom_text_chunks, tonghuashun_stock_url
from server.wecom_crypto import compute_wecom_signature


def make_test_config(data_dir: Path, **overrides: object) -> ServerConfig:
    params = dict(
        data_dir=data_dir,
        public_base_url="http://123.206.213.35:8080",
        access_token="secret123",
        drop_threshold_pct=7.0,
        storage_min_drop_pct=5.0,
        wecom_corp_id="ww1234567890abcdef",
        wecom_agent_id="1000002",
        wecom_secret="dummy-secret",
        wecom_to_user="@all",
        wecom_callback_token="",
        wecom_encoding_aes_key="",
        intraday_push_hour=-1,
        intraday_push_minute=30,
        daily_push_hour=15,
        daily_push_minute=5,
        daily_verify_hour=18,
        daily_verify_minute=30,
        baostock_workers=2,
        enable_scheduler=False,
    )
    params.update(overrides)
    return ServerConfig(**params)  # type: ignore[arg-type]


class WeComNotifierTests(unittest.TestCase):
    def test_wecom_text_chunks_format_and_stay_under_byte_limit(self) -> None:
        stocks = [
            {
                "code": f"{600000 + i:06d}",
                "name": f"主板样本{i}",
                "exchange": "SH",
                "close": 10.0,
                "preClose": 11.0,
                "pctChg": -9.09,
                "consecutiveDropDays": 2 if i % 5 == 0 else 1,
                "isOneLineLimitDown": i % 7 == 0,
                "quarterDots": "🔴🟢🟢🔴" if i == 0 else "🟢🟢🟢🟢",
            }
            for i in range(35)
        ]
        chunks = render_wecom_text_chunks(
            "2026-12-11",
            stocks,
            review_page_url="http://123.206.213.35:8080/?token=abc",
        )
        self.assertGreaterEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.encode("utf-8")), 2048)
        self.assertIn("近4季单季净利(新→旧)", chunks[0])
        self.assertIn("🔴🟢🟢🔴", chunks[0])
        self.assertIn(f'<a href="{tonghuashun_stock_url("600000")}">主板样本0</a>', chunks[0])
        self.assertIn("[连续2天]", chunks[0])
        self.assertIn("[一字跌停]", chunks[0])
        self.assertNotIn("[连续1天]", chunks[0])
        self.assertIn("查看近1年历史复盘", chunks[-1])


class FastDailySnapshotJobTests(unittest.TestCase):
    def test_snapshot_computes_streak_from_previous_day_and_dedupes_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            today_dt = datetime.now(timezone(timedelta(hours=8))).date()
            day_m2 = (today_dt - timedelta(days=2)).isoformat()
            day_m1 = (today_dt - timedelta(days=1)).isoformat()
            day_0 = today_dt.isoformat()
            write_published_dataset(
                data_dir,
                {
                    day_m2: [
                        {
                            "code": "000002",
                            "name": "万科A",
                            "exchange": "SZ",
                            "close": 8.30,
                            "preClose": 9.10,
                            "pctChg": -8.79,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        }
                    ],
                    day_m1: [
                        {
                            "code": "000002",
                            "name": "万科A",
                            "exchange": "SZ",
                            "close": 7.60,
                            "preClose": 8.30,
                            "pctChg": -8.43,
                            "consecutiveDropDays": 2,
                            "isOneLineLimitDown": False,
                        }
                    ],
                },
                drop_threshold_pct=5.0,
            )
            cfg = make_test_config(data_dir)
            today_bars = [
                # Growth + one-line limit down + clean -> MUST be kept in 14:30 curated push!
                DailyBar(day_0, "000002", "SZ", "万科A", 6.84, 6.84, 6.84, 6.84, 7.60, -10.0),
                # Growth + has risk notice -> MUST be excluded from 14:30 curated push, kept in 15:05 close push!
                DailyBar(day_0, "600519", "SH", "贵州茅台", 1500.0, 1510.0, 1380.0, 1390.0, 1520.0, -8.55),
                # Loss latest quarter + clean -> excluded from 14:30 curated push, kept in 15:05 close push!
                DailyBar(day_0, "002786", "SZ", "银宝山新", 7.80, 7.80, 7.10, 7.10, 7.89, -10.01),
                # Between -5% and -7%: stored for webpage switching (>5%), NOT pushed in default >7% WeChat alert
                DailyBar(day_0, "600036", "SH", "招商银行", 40.0, 40.0, 37.5, 37.6, 40.0, -6.0),
                # ST stock must be excluded
                DailyBar(day_0, "600180", "SH", "*ST瑞茂", 4.5, 4.5, 4.5, 4.5, 5.0, -10.0),
            ]
            financials_path(data_dir).write_text(
                json.dumps(
                    {
                        "quarters": {
                            "000002": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": 5e7, "yoyPct": 25.0, "status": "growth"},
                            ],
                            "600519": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": 1e9, "yoyPct": 15.0, "status": "growth"},
                            ],
                            "002786": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": -3e7, "yoyPct": -200.0, "status": "loss"},
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )

            with (
                patch("server.jobs.fetch_today_oversold_snapshot", return_value=(day_0, today_bars)),
                patch(
                    "server.jobs.attach_risk_notices_to_stocks",
                    side_effect=lambda stocks, trade_date, data_dir: [
                        {
                            **s,
                            "riskNotices": [{"category": "概念澄清", "level": "clarify", "date": trade_date, "title": "澄清"}]
                            if s["code"] == "600519"
                            else [],
                        }
                        for s in stocks
                    ],
                ),
                patch("server.notifier.send_wecom_app", return_value=[{"errcode": 0}]) as mock_push,
            ):
                # 14:30 intraday curated slot sends ONLY growth + clean (including one-line limit down!)
                res_intraday = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=True,
                    force_push=False,
                    ignore_date_mismatch=True,
                    push_slot="intraday",
                )
                self.assertEqual(res_intraday["status"], "ok")
                self.assertEqual(res_intraday["sessionLabel"], "尾盘精选")
                self.assertEqual(res_intraday["stockCount"], 3)   # all >7%
                self.assertEqual(res_intraday["pushedCount"], 1)  # only 000002 qualified!
                self.assertEqual(res_intraday["pushedChannels"], ["wecom_app"])
                self.assertEqual(mock_push.call_count, 1)
                intraday_msg = "\n".join(mock_push.call_args.kwargs["messages"])
                self.assertIn("尾盘精选", intraday_msg)
                self.assertIn("最新单季盈增 + 无近14天风险/澄清", intraday_msg)
                self.assertIn("万科A", intraday_msg)
                self.assertIn("[一字跌停]", intraday_msg)
                self.assertNotIn("贵州茅台", intraday_msg)
                self.assertNotIn("银宝山新", intraday_msg)

                # 15:05 close slot ALSO sends on the same day with FULL >7% list (not blocked by 14:30!)
                res1 = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=True,
                    force_push=False,
                    ignore_date_mismatch=True,
                    push_slot="close",
                )
                self.assertEqual(res1["status"], "ok")
                self.assertEqual(res1["stockCount"], 3)    # all >7%
                self.assertEqual(res1["pushedCount"], 3)   # close sends full list
                self.assertEqual(res1["storedCount"], 4)   # stored > 5% count
                self.assertEqual(res1["pushedChannels"], ["wecom_app"])
                self.assertEqual(mock_push.call_count, 2)

                sent_messages = mock_push.call_args.kwargs["messages"]
                joined = "\n".join(sent_messages)
                self.assertIn("收盘", joined)
                self.assertIn("[连续3天]", joined)
                self.assertIn("[一字跌停]", joined)
                self.assertIn("贵州茅台", joined)
                self.assertIn("银宝山新", joined)
                self.assertNotIn("招商银行", joined)
                self.assertNotIn("*ST瑞茂", joined)

                # Second run of same close slot on same day must NOT duplicate push
                res2 = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=True,
                    force_push=False,
                    ignore_date_mismatch=True,
                    push_slot="close",
                )
                self.assertEqual(res2["pushedChannels"], [])
                self.assertEqual(mock_push.call_count, 2)

    def test_skips_non_trading_day_without_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_test_config(Path(tmp))
            with (
                patch("server.jobs.fetch_today_oversold_snapshot", return_value=("2026-12-11", [])),
                patch("server.notifier.send_wecom_app") as mock_push,
            ):
                res = run_fast_daily_snapshot_and_push(cfg, send_push=True, ignore_date_mismatch=False)
                self.assertEqual(res["status"], "skipped_non_trading_day")
                self.assertEqual(mock_push.call_count, 0)

    def test_manual_refresh_never_overwrites_existing_past_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-11": [
                        {
                            "code": "002261",
                            "name": "拓维信息",
                            "exchange": "SZ",
                            "close": 28.81,
                            "preClose": 32.01,
                            "pctChg": -10.0,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        }
                    ]
                },
                drop_threshold_pct=5.0,
            )
            cfg = make_test_config(data_dir)
            fake_new_bars = [
                DailyBar("2026-12-11", "002786", "SZ", "银宝山新", 7.8, 7.8, 7.1, 7.1, 7.89, -10.01),
            ]
            with patch("server.jobs.fetch_today_oversold_snapshot", return_value=("2026-12-11", fake_new_bars)):
                res = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=False,
                    ignore_date_mismatch=True,
                )
            self.assertEqual(res["status"], "kept_existing_historical_date")
            # Original 2026-12-11 data must remain untouched
            from pipeline.src.storage import load_existing_data

            saved = load_existing_data(data_dir)["2026-12-11"]
            self.assertEqual([x["code"] for x in saved], ["002261"])


class FastApiEndpointTests(unittest.TestCase):
    def test_review_page_and_api_with_access_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-10": [
                        {
                            "code": "000002",
                            "name": "万科A",
                            "exchange": "SZ",
                            "close": 7.60,
                            "preClose": 8.10,
                            "pctChg": -6.17,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        }
                    ],
                    "2026-12-11": [
                        {
                            "code": "000002",
                            "name": "万科A",
                            "exchange": "SZ",
                            "close": 6.84,
                            "preClose": 7.60,
                            "pctChg": -10.0,
                            "consecutiveDropDays": 2,
                            "isOneLineLimitDown": True,
                        },
                        {
                            "code": "600036",
                            "name": "招商银行",
                            "exchange": "SH",
                            "close": 37.6,
                            "preClose": 40.0,
                            "pctChg": -6.0,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        },
                    ],
                },
                drop_threshold_pct=5.0,
            )
            client = TestClient(create_app(make_test_config(data_dir)))

            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["latestDate"], "2026-12-11")
            self.assertEqual(health.json()["pushThresholdPct"], 7.0)

            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/api/manifest").status_code, 401)
            self.assertEqual(client.get("/api/days/2026-12-11?token=wrong").status_code, 401)

            page = client.get("/?token=secret123")
            self.assertEqual(page.status_code, 200)
            self.assertIn("超跌主板", page.text)
            self.assertIn('name="referrer" content="no-referrer"', page.text)
            self.assertIn('<div id="root"></div>', page.text)

            # Verify built frontend JS assets are served under /static and use Tonghuashun links
            js_paths = re.findall(r'src="(/static/js/[^"]+\.js)"', page.text)
            self.assertGreaterEqual(len(js_paths), 1)
            combined_js = "\n".join(client.get(p).text for p in js_paths)
            self.assertIn("https://m.10jqka.com.cn/stockpage/hs_", combined_js)
            self.assertNotIn("wap.eastmoney.com", combined_js)
            self.assertNotIn("gu.qq.com", combined_js)

            # Default manifest slices at >7%: 12-10 has 0 stocks, 12-11 has 1 stock
            manifest7 = client.get("/api/manifest?token=secret123").json()
            self.assertEqual(manifest7["defaultThresholdPct"], 7.0)
            self.assertEqual(manifest7["dayCounts"]["2026-12-11"], 1)
            self.assertEqual(manifest7["dayCounts"]["2026-12-10"], 0)

            # On-the-fly webpage switch to >5%: 12-11 now has 2 stocks AND 000002 streak becomes 2!
            manifest5 = client.get("/api/manifest?threshold=5&token=secret123").json()
            self.assertEqual(manifest5["dayCounts"]["2026-12-11"], 2)
            self.assertEqual(manifest5["dayCounts"]["2026-12-10"], 1)

            with patch(
                "server.app.attach_risk_notices_to_stocks",
                side_effect=lambda stocks, trade_date, data_dir, **kwargs: [
                    {
                        **s,
                        "riskNotices": [
                            {
                                "category": "退市风险",
                                "level": "high",
                                "date": trade_date,
                                "title": "风险提示",
                                "excerpt": "",
                                "url": "",
                                "artCode": "AN_TEST",
                            }
                        ]
                        if s["code"] == "000002"
                        else [],
                    }
                    for s in stocks
                ],
            ):
                day7 = client.get("/api/days/2026-12-11?token=secret123").json()
                self.assertEqual(day7["total"], 1)
                self.assertEqual(day7["riskCount"], 1)
                self.assertEqual(day7["stocks"][0]["code"], "000002")
                self.assertEqual(day7["stocks"][0]["consecutiveDropDays"], 1)
                self.assertEqual(day7["stocks"][0]["riskNotices"][0]["category"], "退市风险")

                day5 = client.get("/api/days/2026-12-11?threshold=5&token=secret123").json()
                self.assertEqual(day5["total"], 2)
                self.assertEqual(day5["riskCount"], 1)
                self.assertEqual(day5["stocks"][0]["code"], "000002")
                self.assertEqual(day5["stocks"][0]["consecutiveDropDays"], 2)
                self.assertEqual(day5["consecutiveCount"], 1)

            # Server push threshold stays untouched at 7.0%
            self.assertEqual(client.get("/health").json()["pushThresholdPct"], 7.0)

    def test_wecom_callback_url_verification_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corp_id = "ww1234567890abcdef"
            cb_token = "myCallbackToken123"
            raw_aes_key = b"0123456789abcdef0123456789abcdef"
            encoding_aes_key = base64.b64encode(raw_aes_key).decode("ascii").rstrip("=")
            expected_echo = "9876543210123456789"

            msg_bytes = expected_echo.encode("utf-8")
            plain = b"R" * 16 + struct.pack("!I", len(msg_bytes)) + msg_bytes + corp_id.encode("utf-8")
            pad_len = 32 - (len(plain) % 32)
            plain_padded = plain + bytes([pad_len] * pad_len)
            cipher = Cipher(algorithms.AES(raw_aes_key), modes.CBC(raw_aes_key[:16]))
            encryptor = cipher.encryptor()
            echostr = base64.b64encode(encryptor.update(plain_padded) + encryptor.finalize()).decode("ascii")

            timestamp = "1700000000"
            nonce = "randomnonce"
            sig = compute_wecom_signature(cb_token, timestamp, nonce, echostr)

            cfg = make_test_config(
                Path(tmp),
                wecom_corp_id=corp_id,
                wecom_callback_token=cb_token,
                wecom_encoding_aes_key=encoding_aes_key,
            )
            client = TestClient(create_app(cfg))
            resp = client.get(
                "/wecom/callback",
                params={
                    "msg_signature": sig,
                    "timestamp": timestamp,
                    "nonce": nonce,
                    "echostr": echostr,
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.text, expected_echo)

            bad = client.get(
                "/wecom/callback",
                params={
                    "msg_signature": "bad",
                    "timestamp": timestamp,
                    "nonce": nonce,
                    "echostr": echostr,
                },
            )
            self.assertEqual(bad.status_code, 403)

    def test_default_scheduler_enables_curated_intraday_and_silent_close_snapshot(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            cfg = ServerConfig.from_env()
            self.assertEqual(cfg.intraday_push_hour, 14)
            self.assertEqual(cfg.intraday_push_minute, 30)
            self.assertEqual(cfg.daily_push_hour, 15)
            self.assertEqual(cfg.daily_push_minute, 5)
            self.assertFalse(cfg.enable_close_push)

        with tempfile.TemporaryDirectory() as tmp:
            registered_jobs = {}

            def fake_add_job(self_sched, *args, **kwargs):
                registered_jobs[kwargs.get("id")] = kwargs.get("kwargs") or {}

            cfg = make_test_config(Path(tmp), enable_scheduler=True, intraday_push_hour=14)
            with (
                patch("server.app.BackgroundScheduler.add_job", autospec=True, side_effect=fake_add_job),
                patch("server.app.BackgroundScheduler.start", autospec=True),
                patch("server.app.BackgroundScheduler.shutdown", autospec=True),
            ):
                with TestClient(create_app(cfg)):
                    pass

            self.assertEqual(
                list(registered_jobs.keys()),
                ["daily_intraday_push", "daily_close_push", "daily_evening_recheck"],
            )
            self.assertTrue(registered_jobs["daily_intraday_push"]["send_push"])
            self.assertFalse(registered_jobs["daily_close_push"]["send_push"])

        # Empty curated push still renders a concise 0-stock notice
        empty_chunks = render_wecom_text_chunks(
            "2026-12-15",
            [],
            review_page_url="http://123.206.213.35:8080/?token=abc",
            session_label="尾盘精选",
            summary_note="最新单季盈增 + 无近14天风险/澄清（盘中>7% 共 15 只）",
        )
        self.assertEqual(len(empty_chunks), 1)
        self.assertIn("尾盘精选", empty_chunks[0])
        self.assertIn("精选 0 只", empty_chunks[0])
        self.assertIn("无符合尾盘精选条件", empty_chunks[0])

    def test_api_day_enables_post_close_notices_only_for_latest_trading_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-14": [
                        {
                            "code": "002015",
                            "name": "协鑫能科",
                            "exchange": "SZ",
                            "close": 12.47,
                            "preClose": 13.60,
                            "pctChg": -8.31,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        }
                    ],
                    "2026-12-15": [
                        {
                            "code": "002015",
                            "name": "协鑫能科",
                            "exchange": "SZ",
                            "close": 11.23,
                            "preClose": 12.47,
                            "pctChg": -9.94,
                            "consecutiveDropDays": 2,
                            "isOneLineLimitDown": False,
                        }
                    ],
                },
                drop_threshold_pct=5.0,
            )
            cfg = make_test_config(data_dir)
            client = TestClient(create_app(cfg))
            seen_calls = []

            def fake_attach(stocks, trade_date, data_dir, lookback_days=14, include_post_close=False):
                seen_calls.append((trade_date, include_post_close))
                return [dict(s, riskNotices=[]) for s in stocks]

            with patch("server.app.attach_risk_notices_to_stocks", side_effect=fake_attach):
                r_latest = client.get("/api/days/2026-12-15", params={"token": "secret123"})
                self.assertEqual(r_latest.status_code, 200)
                r_hist = client.get("/api/days/2026-12-14", params={"token": "secret123"})
                self.assertEqual(r_hist.status_code, 200)

            self.assertEqual(seen_calls, [("2026-12-15", True), ("2026-12-14", False)])

    def test_api_day_attaches_latest_cumulative_from_raw_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-15": [
                        {
                            "code": "605577",
                            "name": "龙版传媒",
                            "exchange": "SH",
                            "close": 17.67,
                            "preClose": 19.63,
                            "pctChg": -9.98,
                            "consecutiveDropDays": 1,
                            "isOneLineLimitDown": False,
                        }
                    ],
                },
                drop_threshold_pct=5.0,
            )
            # Simulate an existing financials.json that has `raw` and `quarters` but no `cumulative` yet
            financials_path(data_dir).write_text(
                json.dumps(
                    {
                        "raw": {
                            "605577": {
                                "2025-09-30": ["2025-10-30", 294266825.86],
                                "2026-09-30": ["2026-10-28", 265410131.46],
                            }
                        },
                        "quarters": {
                            "605577": [
                                {
                                    "reportDate": "2026-09-30",
                                    "period": "26Q3",
                                    "noticeDate": "2026-10-28",
                                    "netProfit": 186732132.09,
                                    "netProfitText": "1.87亿",
                                    "yoyPct": 7.18,
                                    "status": "growth",
                                    "dot": "🟢",
                                }
                            ]
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            client = TestClient(create_app(make_test_config(data_dir)))
            with patch(
                "server.app.attach_risk_notices_to_stocks",
                side_effect=lambda stocks, trade_date, data_dir, **kwargs: [
                    dict(s, riskNotices=[]) for s in stocks
                ],
            ):
                resp = client.get("/api/days/2026-12-15", params={"token": "secret123"})
                self.assertEqual(resp.status_code, 200)
                stock = resp.json()["stocks"][0]
                self.assertEqual(stock["latestCumulative"]["period"], "2026三季报")
                self.assertEqual(stock["latestCumulative"]["netProfitText"], "2.65亿")
                self.assertAlmostEqual(stock["latestCumulative"]["yoyPct"], -9.81, places=2)

    def test_api_notice_detail_auth_validation_and_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            client = TestClient(create_app(make_test_config(Path(tmp))))
            # Requires token
            self.assertEqual(client.get("/api/notices/AN202612171832838001").status_code, 401)
            # Rejects invalid art_code
            self.assertEqual(
                client.get("/api/notices/BAD_ID", params={"token": "secret123"}).status_code,
                400,
            )
            fake_detail = {
                "artCode": "AN202612171832838001",
                "title": "金科股份:风险提示",
                "noticeDate": "2026-12-18",
                "stockName": "金科股份",
                "paragraphs": ["第一段", "第二段"],
                "pdfUrl": "https://pdf.dfcfw.com/pdf/H2_AN202612171832838001_1.pdf",
                "pageCount": 1,
                "truncated": False,
            }
            with patch("server.app.fetch_notice_detail", return_value=fake_detail) as m_detail:
                resp = client.get(
                    "/api/notices/AN202612171832838001",
                    params={"code": "000656", "token": "secret123"},
                )
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["paragraphs"], ["第一段", "第二段"])
                m_detail.assert_called_once_with("AN202612171832838001", code="000656")

    def test_favorites_crud_and_enrichment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-18": [
                        {
                            "code": "600519",
                            "name": "贵州茅台",
                            "exchange": "SH",
                            "close": 1450.0,
                            "preClose": 1580.0,
                            "pctChg": -8.23,
                            "consecutiveDropDays": 2,
                            "isOneLineLimitDown": False,
                        }
                    ]
                },
                drop_threshold_pct=5.0,
            )
            financials_path(data_dir).write_text(
                json.dumps(
                    {
                        "raw": {
                            "600519": {
                                "2025-09-30": ["2025-10-28", 6.0e10],
                                "2026-09-30": ["2026-10-28", 6.6e10],
                            }
                        },
                        "quarters": {
                            "600519": [
                                {
                                    "reportDate": "2026-09-30",
                                    "period": "26Q3",
                                    "noticeDate": "2026-10-28",
                                    "netProfit": 2.1e10,
                                    "netProfitText": "210.00亿",
                                    "yoyPct": 12.5,
                                    "status": "growth",
                                    "dot": "🟢",
                                }
                            ]
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            client = TestClient(create_app(make_test_config(data_dir)))

            # Auth required for all favorites endpoints
            self.assertEqual(client.get("/api/favorites").status_code, 401)
            self.assertEqual(client.post("/api/favorites", json={"code": "600519"}).status_code, 401)
            self.assertEqual(client.patch("/api/favorites/600519", json={"note": "x"}).status_code, 401)
            self.assertEqual(client.delete("/api/favorites/600519").status_code, 401)

            # Validation errors
            self.assertEqual(
                client.post("/api/favorites?token=secret123", json={"code": "bad"}).status_code,
                400,
            )
            self.assertEqual(
                client.post(
                    "/api/favorites?token=secret123",
                    json={"code": "600519", "addedDate": "20261218"},
                ).status_code,
                400,
            )

            # Create favorite with snapshot
            created = client.post(
                "/api/favorites?token=secret123",
                json={
                    "code": "600519",
                    "name": "贵州茅台",
                    "addedDate": "2026-12-18",
                    "snapshot": {
                        "close": 1450.0,
                        "pctChg": -8.23,
                        "consecutiveDropDays": 2,
                        "isOneLineLimitDown": False,
                    },
                },
            )
            self.assertEqual(created.status_code, 200)
            self.assertEqual(created.json()["total"], 1)
            self.assertEqual(created.json()["item"]["exchange"], "SH")

            # Update note
            patched = client.patch(
                "/api/favorites/600519?token=secret123",
                json={"note": "观察缩量企稳"},
            )
            self.assertEqual(patched.status_code, 200)
            self.assertEqual(patched.json()["item"]["note"], "观察缩量企稳")
            self.assertEqual(
                client.patch("/api/favorites/000001?token=secret123", json={"note": "missing"}).status_code,
                404,
            )

            # Re-upserting without note preserves existing note
            reup = client.post(
                "/api/favorites?token=secret123",
                json={"code": "600519", "name": "贵州茅台", "addedDate": "2026-12-18"},
            )
            self.assertEqual(reup.status_code, 200)
            self.assertEqual(reup.json()["item"]["note"], "观察缩量企稳")

            # Lightweight listing skips risk notice fetching
            with patch("server.app.attach_risk_notices_to_stocks") as mock_risk:
                light = client.get("/api/favorites?include_details=false&token=secret123")
                self.assertEqual(light.status_code, 200)
                self.assertEqual(light.json()["total"], 1)
                self.assertEqual(mock_risk.call_count, 0)

            # Detailed listing enriches financials, risk notices, and realtime quotes
            with (
                patch(
                    "server.app.attach_risk_notices_to_stocks",
                    side_effect=lambda stocks, trade_date, data_dir, **kwargs: [
                        {
                            **s,
                            "riskNotices": [
                                {
                                    "category": "概念澄清",
                                    "level": "clarify",
                                    "date": trade_date,
                                    "title": "澄清公告",
                                    "excerpt": "暂未产生相关收入",
                                    "url": "",
                                    "artCode": "AN20261218000001",
                                }
                            ],
                        }
                        for s in stocks
                    ],
                ) as mock_risk,
                patch(
                    "server.app.fetch_realtime_quotes",
                    return_value={
                        "600519": {
                            "price": 1522.5,
                            "preClose": 1450.0,
                            "pctChg": 5.0,
                            "quoteTime": "12-23 10:39",
                        }
                    },
                ) as mock_quotes,
            ):
                detailed = client.get("/api/favorites?include_details=true&token=secret123")
                self.assertEqual(detailed.status_code, 200)
                payload = detailed.json()
                self.assertEqual(payload["asOfDate"], "2026-12-18")
                self.assertEqual(payload["total"], 1)
                fav = payload["items"][0]
                self.assertEqual(fav["note"], "观察缩量企稳")
                self.assertEqual(fav["latestQuarter"]["period"], "26Q3")
                self.assertEqual(fav["latestCumulative"]["period"], "2026三季报")
                self.assertEqual(fav["riskNotices"][0]["category"], "概念澄清")
                self.assertEqual(fav["liveQuote"]["price"], 1522.5)
                self.assertEqual(fav["liveQuote"]["pctChg"], 5.0)
                self.assertEqual(fav["liveQuote"]["sinceAddedPct"], 5.0)
                self.assertEqual(mock_risk.call_count, 1)
                self.assertEqual(mock_quotes.call_count, 1)

            # Delete favorite (and idempotent second delete)
            deleted = client.delete("/api/favorites/600519?token=secret123")
            self.assertEqual(deleted.status_code, 200)
            self.assertTrue(deleted.json()["deleted"])
            self.assertEqual(deleted.json()["total"], 0)

            deleted_again = client.delete("/api/favorites/600519?token=secret123")
            self.assertEqual(deleted_again.status_code, 200)
            self.assertFalse(deleted_again.json()["deleted"])

    def test_api_focus_filters_delisting_sorts_by_performance_and_supports_dates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-17": [
                        {"code": "600001", "name": "高增股", "exchange": "SH", "close": 10.0, "preClose": 10.7, "pctChg": -6.54, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                        {"code": "600002", "name": "低增股", "exchange": "SH", "close": 10.0, "preClose": 10.7, "pctChg": -6.54, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                        {"code": "600003", "name": "亏损股", "exchange": "SH", "close": 10.0, "preClose": 10.8, "pctChg": -7.41, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                        {"code": "600004", "name": "退市雷", "exchange": "SH", "close": 10.0, "preClose": 10.9, "pctChg": -8.26, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                        {"code": "600005", "name": "单日跌", "exchange": "SH", "close": 10.0, "preClose": 10.5, "pctChg": -5.20, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                    ],
                    "2026-12-18": [
                        {"code": "600001", "name": "高增股", "exchange": "SH", "close": 9.3, "preClose": 10.0, "pctChg": -7.00, "consecutiveDropDays": 2, "isOneLineLimitDown": False},
                        {"code": "600002", "name": "低增股", "exchange": "SH", "close": 9.2, "preClose": 10.0, "pctChg": -8.00, "consecutiveDropDays": 2, "isOneLineLimitDown": False},
                        {"code": "600003", "name": "亏损股", "exchange": "SH", "close": 9.0, "preClose": 10.0, "pctChg": -10.00, "consecutiveDropDays": 2, "isOneLineLimitDown": True},
                        {"code": "600004", "name": "退市雷", "exchange": "SH", "close": 9.0, "preClose": 10.0, "pctChg": -10.00, "consecutiveDropDays": 2, "isOneLineLimitDown": True},
                        {"code": "600005", "name": "单日跌", "exchange": "SH", "close": 9.2, "preClose": 10.0, "pctChg": -8.00, "consecutiveDropDays": 1, "isOneLineLimitDown": False},
                    ],
                },
                drop_threshold_pct=5.0,
            )
            financials_path(data_dir).write_text(
                json.dumps(
                    {
                        "quarters": {
                            "600001": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": 5e8, "netProfitText": "5.00亿", "yoyPct": 60.0, "status": "growth", "dot": "🟢"},
                                {"reportDate": "2026-06-30", "period": "26Q2", "noticeDate": "2026-08-20", "netProfit": 4e8, "netProfitText": "4.00亿", "yoyPct": 30.0, "status": "growth", "dot": "🟢"},
                            ],
                            "600002": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": 3e8, "netProfitText": "3.00亿", "yoyPct": 10.0, "status": "growth", "dot": "🟢"},
                                {"reportDate": "2026-06-30", "period": "26Q2", "noticeDate": "2026-08-20", "netProfit": -1e7, "netProfitText": "-1000万", "yoyPct": -120.0, "status": "loss", "dot": "🔴"},
                            ],
                            "600003": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": -2e7, "netProfitText": "-2000万", "yoyPct": -150.0, "status": "loss", "dot": "🔴"},
                            ],
                            "600004": [
                                {"reportDate": "2026-09-30", "period": "26Q3", "noticeDate": "2026-10-28", "netProfit": 9e8, "netProfitText": "9.00亿", "yoyPct": 99.0, "status": "growth", "dot": "🟢"},
                            ],
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            client = TestClient(create_app(make_test_config(data_dir)))

            # Auth required
            self.assertEqual(client.get("/api/focus").status_code, 401)
            self.assertEqual(client.get("/api/focus?date=2099-01-01&token=secret123").status_code, 404)

            def fake_risk(stocks, trade_date, data_dir, **kwargs):
                out = []
                for s in stocks:
                    if s["code"] == "600004":
                        notices = [{"category": "退市风险", "level": "high", "date": trade_date, "title": "可能被实施退市风险警示"}]
                    elif s["code"] == "600002":
                        notices = [{"category": "概念澄清", "level": "clarify", "date": trade_date, "title": "澄清公告"}]
                    else:
                        notices = []
                    out.append({**s, "riskNotices": notices})
                return out

            with patch("server.app.attach_risk_notices_to_stocks", side_effect=fake_risk):
                resp = client.get("/api/focus?include_dates=true&token=secret123")
                self.assertEqual(resp.status_code, 200)
                payload = resp.json()
                self.assertEqual(payload["date"], "2026-12-18")
                self.assertEqual(payload["latestDate"], "2026-12-18")
                self.assertEqual(payload["tradingDates"], ["2026-12-18", "2026-12-17"])
                # Exact count after excluding delisting risk (3, not raw 4!)
                self.assertEqual(payload["dayCounts"], {"2026-12-17": 0, "2026-12-18": 3})

                # 600004 (delisting risk) silently excluded, 600005 (1-day drop) excluded
                # Remaining sorted by performance: 600001 (2x growth) -> 600002 (1x growth, 1x loss, clarify kept) -> 600003 (loss)
                self.assertEqual([s["code"] for s in payload["stocks"]], ["600001", "600002", "600003"])
                self.assertEqual(len(payload["stocks"][0]["dropEvents"]), 2)
                self.assertEqual(payload["stocks"][1]["riskNotices"][0]["category"], "概念澄清")

                # Historical date query returns 0 stocks for 2026-12-17
                hist = client.get("/api/focus?date=2026-12-17&token=secret123")
                self.assertEqual(hist.status_code, 200)
                self.assertEqual(hist.json()["total"], 0)

            # Verify backfill_focus_counts persists exact counts and invalidates on rawCount change
            from server.focus_counts import backfill_focus_counts, resolve_exact_day_counts

            with patch("server.focus_counts.attach_risk_notices_to_stocks", side_effect=fake_risk):
                bf = backfill_focus_counts(data_dir, force=True)
                self.assertEqual(bf["status"], "ok")
                self.assertEqual(bf["computed"], 1)
                self.assertEqual(bf["zeroDays"], 1)

            self.assertEqual(
                resolve_exact_day_counts(data_dir, {"2026-12-17": 0, "2026-12-18": 4}),
                {"2026-12-17": 0, "2026-12-18": 3},
            )
            # If rawCount changes (e.g. evening verify updated the day), cached count is invalidated (None)
            self.assertEqual(
                resolve_exact_day_counts(data_dir, {"2026-12-17": 0, "2026-12-18": 5}),
                {"2026-12-17": 0, "2026-12-18": None},
            )


if __name__ == "__main__":
    unittest.main()
