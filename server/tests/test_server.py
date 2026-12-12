from __future__ import annotations

import base64
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi.testclient import TestClient

from pipeline.src.screener import DailyBar
from pipeline.src.storage import write_published_dataset
from server.app import create_app
from server.config import ServerConfig
from server.jobs import run_fast_daily_snapshot_and_push
from server.notifier import (
    build_push_title,
    render_wechat_html,
    render_wechat_markdown,
    render_wecom_text_chunks,
    tonghuashun_stock_url,
)
from server.wecom_crypto import compute_wecom_signature


def make_test_config(data_dir: Path) -> ServerConfig:
    return ServerConfig(
        data_dir=data_dir,
        public_base_url="http://1.2.3.4:8080",
        access_token="secret123",
        wecom_corp_id="",
        wecom_agent_id="",
        wecom_secret="",
        wecom_to_user="@all",
        wecom_callback_token="",
        wecom_encoding_aes_key="",
        pushplus_token="dummy-pushplus-token",
        wxpusher_app_token="",
        wxpusher_uid="",
        serverchan_sendkey="",
        daily_push_hour=15,
        daily_push_minute=15,
        daily_verify_hour=18,
        daily_verify_minute=30,
        baostock_workers=2,
        enable_scheduler=False,
    )


class WeChatNotifierTests(unittest.TestCase):
    def test_html_and_markdown_contain_name_drop_two_tags_and_tonghuashun_links(self) -> None:
        stocks = [
            {
                "code": "000002",
                "name": "万科A",
                "exchange": "SZ",
                "close": 6.84,
                "preClose": 7.60,
                "pctChg": -10.0,
                "consecutiveDropDays": 3,
                "isOneLineLimitDown": True,
            },
            {
                "code": "600519",
                "name": "贵州茅台",
                "exchange": "SH",
                "close": 1392.0,
                "preClose": 1520.0,
                "pctChg": -8.42,
                "consecutiveDropDays": 1,
                "isOneLineLimitDown": False,
            },
        ]

        title = build_push_title("2026-12-11", stocks)
        self.assertIn("共 2 只", title)
        self.assertIn("连跌 1", title)
        self.assertIn("一字跌停 1", title)

        html_body = render_wechat_html(
            "2026-12-11",
            stocks,
            review_page_url="http://1.2.3.4:8080/?token=secret123",
        )
        self.assertIn(tonghuashun_stock_url("000002"), html_body)
        self.assertIn(tonghuashun_stock_url("600519"), html_body)
        self.assertIn("连续3天", html_body)
        self.assertIn("一字跌停", html_body)
        self.assertNotIn("连续1天", html_body)
        self.assertIn("-10.00%", html_body)
        self.assertIn("-8.42%", html_body)
        self.assertIn("查看近 1 年历史复盘", html_body)

        md_body = render_wechat_markdown("2026-12-11", stocks)
        self.assertIn("[万科A (000002)](https://m.10jqka.com.cn/stockpage/hs_000002/)", md_body)
        self.assertIn("`连续3天`", md_body)
        self.assertIn("`一字跌停`", md_body)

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
        self.assertIn('<a href="https://m.10jqka.com.cn/stockpage/hs_600000/">主板样本0</a>', chunks[0])
        self.assertIn("[连续2天]", chunks[0])
        self.assertIn("[一字跌停]", chunks[0])
        self.assertIn("查看近1年历史复盘", chunks[-1])


class FastDailySnapshotJobTests(unittest.TestCase):
    def test_snapshot_computes_streak_from_previous_day_and_dedupes_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            # Seed yesterday (2026-12-10) with 000002 already on streak=2
            write_published_dataset(
                data_dir,
                {
                    "2026-12-10": [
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
                    ]
                },
            )
            cfg = make_test_config(data_dir)
            today_bars = [
                # Continues streak to 3 + one-line limit down!
                DailyBar("2026-12-11", "000002", "SZ", "万科A", 6.84, 6.84, 6.84, 6.84, 7.60, -10.0),
                # Fresh >7% drop -> streak=1
                DailyBar("2026-12-11", "600519", "SH", "贵州茅台", 1500.0, 1510.0, 1380.0, 1390.0, 1520.0, -8.55),
            ]

            with (
                patch("server.jobs.fetch_today_oversold_snapshot", return_value=("2026-12-11", today_bars)),
                patch("server.notifier.send_pushplus", return_value={"code": 200}) as mock_push,
            ):
                res1 = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=True,
                    force_push=False,
                    ignore_date_mismatch=True,
                )
                self.assertEqual(res1["status"], "ok")
                self.assertEqual(res1["stockCount"], 2)
                self.assertEqual(res1["pushedChannels"], ["pushplus"])
                self.assertEqual(mock_push.call_count, 1)

                # Verify streak=3 was passed into PushPlus HTML body
                sent_html = mock_push.call_args.args[2]
                self.assertIn("连续3天", sent_html)
                self.assertIn("一字跌停", sent_html)

                # Second run on same day without force_push must NOT duplicate WeChat push
                res2 = run_fast_daily_snapshot_and_push(
                    cfg,
                    send_push=True,
                    force_push=False,
                    ignore_date_mismatch=True,
                )
                self.assertEqual(res2["pushedChannels"], [])
                self.assertEqual(mock_push.call_count, 1)

    def test_skips_non_trading_day_without_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_test_config(Path(tmp))
            with (
                patch("server.jobs.fetch_today_oversold_snapshot", return_value=("2026-12-11", [])),
                patch("server.notifier.send_pushplus") as mock_push,
            ):
                # Today is 2026-12-12 (Saturday), latest trading date is 2026-12-11 -> skip!
                res = run_fast_daily_snapshot_and_push(cfg, send_push=True, ignore_date_mismatch=False)
                self.assertEqual(res["status"], "skipped_non_trading_day")
                self.assertEqual(mock_push.call_count, 0)


class FastApiEndpointTests(unittest.TestCase):
    def test_review_page_and_api_with_access_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            write_published_dataset(
                data_dir,
                {
                    "2026-12-11": [
                        {
                            "code": "000002",
                            "name": "万科A",
                            "exchange": "SZ",
                            "close": 6.84,
                            "preClose": 7.60,
                            "pctChg": -10.0,
                            "consecutiveDropDays": 3,
                            "isOneLineLimitDown": True,
                        }
                    ]
                },
            )
            app = create_app(make_test_config(data_dir))
            client = TestClient(app)

            # Health is open
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["latestDate"], "2026-12-11")

            # Protected endpoints reject missing/wrong token
            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/api/manifest").status_code, 401)
            self.assertEqual(client.get("/api/days/2026-12-11?token=wrong").status_code, 401)

            # Valid token succeeds
            page = client.get("/?token=secret123")
            self.assertEqual(page.status_code, 200)
            self.assertIn("超跌主板", page.text)

            manifest = client.get("/api/manifest?token=secret123")
            self.assertEqual(manifest.status_code, 200)
            self.assertEqual(manifest.json()["tradingDates"], ["2026-12-11"])

            day = client.get("/api/days/2026-12-11?token=secret123")
            self.assertEqual(day.status_code, 200)
            payload = day.json()
            self.assertEqual(payload["total"], 1)
            self.assertEqual(payload["consecutiveCount"], 1)
            self.assertEqual(payload["oneLineCount"], 1)
            self.assertEqual(payload["stocks"][0]["code"], "000002")

    def test_wecom_callback_url_verification_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corp_id = "ww1234567890abcdef"
            cb_token = "myCallbackToken123"
            raw_aes_key = b"0123456789abcdef0123456789abcdef"  # 32 bytes
            encoding_aes_key = base64.b64encode(raw_aes_key).decode("ascii").rstrip("=")
            expected_echo = "9876543210123456789"

            # Build official WeCom AES-256-CBC encrypted echostr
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

            cfg = ServerConfig(
                data_dir=Path(tmp),
                public_base_url="http://123.206.213.35:8080",
                access_token="secret123",
                wecom_corp_id=corp_id,
                wecom_agent_id="1000002",
                wecom_secret="sec",
                wecom_to_user="@all",
                wecom_callback_token=cb_token,
                wecom_encoding_aes_key=encoding_aes_key,
                pushplus_token="",
                wxpusher_app_token="",
                wxpusher_uid="",
                serverchan_sendkey="",
                daily_push_hour=15,
                daily_push_minute=15,
                daily_verify_hour=18,
                daily_verify_minute=30,
                baostock_workers=2,
                enable_scheduler=False,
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

            # Wrong signature must be rejected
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


if __name__ == "__main__":
    unittest.main()
