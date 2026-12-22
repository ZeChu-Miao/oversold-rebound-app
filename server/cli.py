from __future__ import annotations

import argparse
import json
import logging

from .config import ServerConfig
from .focus_counts import backfill_focus_counts
from .jobs import (
    run_authoritative_daily_verify,
    run_fast_daily_snapshot_and_push,
    run_full_backfill,
    run_sync_financials,
    run_test_push,
)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Oversold Rebound Server CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("backfill", help="Backfill rolling 1-year Main Board history (~2-3 min in China)")

    p_push = sub.add_parser("push-today", help="Fetch today's snapshot and push to personal WeChat")
    p_push.add_argument("--no-push", action="store_true", help="Only update local data without sending push")
    p_push.add_argument("--force", action="store_true", help="Force resend push even if already sent today")
    p_push.add_argument(
        "--slot",
        choices=["intraday", "close"],
        default="close",
        help="Push slot label & dedupe bucket (intraday=14:30 尾盘实时, close=15:05 收盘)",
    )
    p_push.add_argument(
        "--ignore-date-mismatch",
        action="store_true",
        help="Allow running on weekends/holidays using latest closed trading day",
    )

    sub.add_parser("verify-today", help="Run authoritative Baostock verification for latest closed day")
    p_fin = sub.add_parser("sync-financials", help="Sync Main Board single-quarter net profit records")
    p_fin.add_argument("--periods", type=int, default=14, help="Number of recent quarter-end periods to fetch")
    p_focus = sub.add_parser("backfill-focus", help="Backfill exact delisting-excluded focus counts for all dates")
    p_focus.add_argument("--force", action="store_true", help="Recompute all dates even if already cached")
    sub.add_parser("test-push", help="Send a test message to your personal WeChat via WeCom app")

    args = parser.parse_args()
    cfg = ServerConfig.from_env()

    if args.command == "backfill":
        result = run_full_backfill(cfg)
    elif args.command == "push-today":
        result = run_fast_daily_snapshot_and_push(
            cfg,
            send_push=not args.no_push,
            force_push=args.force,
            ignore_date_mismatch=args.ignore_date_mismatch,
            push_slot=args.slot,
        )
    elif args.command == "verify-today":
        result = run_authoritative_daily_verify(cfg)
    elif args.command == "sync-financials":
        result = run_sync_financials(cfg, periods=args.periods)
    elif args.command == "backfill-focus":
        result = backfill_focus_counts(cfg.data_dir, force=args.force)
    elif args.command == "test-push":
        result = run_test_push(cfg)
    else:
        raise SystemExit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
