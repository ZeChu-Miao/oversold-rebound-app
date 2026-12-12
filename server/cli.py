from __future__ import annotations

import argparse
import json
import logging

from .config import ServerConfig
from .jobs import (
    run_authoritative_daily_verify,
    run_fast_daily_snapshot_and_push,
    run_full_backfill,
    run_test_push,
)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Oversold Rebound Server CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backfill = sub.add_parser("backfill", help="Backfill rolling 1-year Main Board history (~3-4 min in China)")
    p_backfill.add_argument("--provider", choices=["auto", "baostock", "tushare"], default="auto")

    p_push = sub.add_parser("push-today", help="Fetch today's closing snapshot and push to personal WeChat")
    p_push.add_argument("--no-push", action="store_true", help="Only update local data without sending WeChat push")
    p_push.add_argument("--force", action="store_true", help="Force resend WeChat push even if already sent today")
    p_push.add_argument(
        "--ignore-date-mismatch",
        action="store_true",
        help="Allow running on weekends/holidays using latest closed trading day",
    )

    sub.add_parser("verify-today", help="Run authoritative Baostock verification for latest closed day")
    sub.add_parser("test-push", help="Send a test message to your configured personal WeChat channel")

    args = parser.parse_args()
    cfg = ServerConfig.from_env()

    if args.command == "backfill":
        result = run_full_backfill(cfg, provider_name=args.provider)
    elif args.command == "push-today":
        result = run_fast_daily_snapshot_and_push(
            cfg,
            send_push=not args.no_push,
            force_push=args.force,
            ignore_date_mismatch=args.ignore_date_mismatch,
        )
    elif args.command == "verify-today":
        result = run_authoritative_daily_verify(cfg)
    elif args.command == "test-push":
        result = run_test_push(cfg)
    else:
        raise SystemExit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
