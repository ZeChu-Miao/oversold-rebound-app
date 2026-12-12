from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

from .providers import create_provider
from .screener import screen_date_range
from .storage import (
    LOOKBACK_CALENDAR_DAYS,
    extract_streaks_for_date,
    load_existing_data,
    screened_to_dicts,
    write_published_dataset,
)

CST = timezone(timedelta(hours=8))
STREAK_WARMUP_CALENDAR_DAYS = 35


def resolve_latest_closed_trading_date(trading_dates: List[str], now_cst: datetime) -> List[str]:
    """Exclude today before 15:15 CST so intraday unfinished prices are never published."""
    today_iso = now_cst.date().isoformat()
    before_close = (now_cst.hour, now_cst.minute) < (15, 15)
    if before_close:
        return [d for d in trading_dates if d < today_iso]
    return [d for d in trading_dates if d <= today_iso]


def run_update(
    data_dir: Path,
    provider_name: str = "auto",
    full_backfill: bool = False,
    end_date_override: str | None = None,
) -> None:
    now_cst = datetime.now(CST)
    target_end = end_date_override or now_cst.date().isoformat()
    end_dt = date.fromisoformat(target_end)

    existing_days = {} if full_backfill else load_existing_data(data_dir)
    existing_dates = sorted(existing_days.keys())

    with create_provider(provider_name) as provider:
        if not existing_dates or full_backfill:
            # Fetch extra ~35 calendar days before the 1-year window so Day 1 streaks are accurate.
            fetch_start = (
                end_dt - timedelta(days=LOOKBACK_CALENDAR_DAYS + STREAK_WARMUP_CALENDAR_DAYS)
            ).isoformat()
            all_trading_dates = provider.get_trading_dates(fetch_start, target_end)
            closed_dates = (
                all_trading_dates
                if end_date_override
                else resolve_latest_closed_trading_date(all_trading_dates, now_cst)
            )
            if not closed_dates:
                raise RuntimeError("No closed trading dates found in target window.")

            latest_closed = closed_dates[-1]
            bars_by_date = provider.fetch_daily_bars(
                start_date=closed_dates[0],
                end_date=latest_closed,
                reference_date=latest_closed,
            )
            screened, _ = screen_date_range(closed_dates, bars_by_date)
            merged_days = screened_to_dicts(screened)
        else:
            last_saved_date = existing_dates[-1]
            query_start = (date.fromisoformat(last_saved_date) + timedelta(days=1)).isoformat()
            if query_start > target_end:
                logging.info("Data is already up to date (latest: %s).", last_saved_date)
                return

            new_trading_dates = provider.get_trading_dates(query_start, target_end)
            new_closed_dates = (
                new_trading_dates
                if end_date_override
                else resolve_latest_closed_trading_date(new_trading_dates, now_cst)
            )
            if not new_closed_dates:
                logging.info(
                    "No new closed trading dates after %s (checked up to %s).",
                    last_saved_date,
                    target_end,
                )
                return

            prev_streaks = extract_streaks_for_date(existing_days[last_saved_date])
            latest_closed = new_closed_dates[-1]
            bars_by_date = provider.fetch_daily_bars(
                start_date=new_closed_dates[0],
                end_date=latest_closed,
                reference_date=latest_closed,
            )
            screened_new, _ = screen_date_range(
                new_closed_dates,
                bars_by_date,
                initial_streaks=prev_streaks,
            )
            merged_days: Dict[str, List[Dict[str, object]]] = dict(existing_days)
            merged_days.update(screened_to_dicts(screened_new))

    manifest = write_published_dataset(data_dir, merged_days)
    logging.info(
        "Published dataset successfully: latestDate=%s, totalTradingDates=%d",
        manifest["latestDate"],
        len(manifest["tradingDates"]),
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Update A-share Main Board oversold (>7% drop) static dataset."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Output directory for manifest.json and months/*.json",
    )
    parser.add_argument(
        "--provider",
        choices=["auto", "baostock", "tushare"],
        default="auto",
        help="Market data provider",
    )
    parser.add_argument(
        "--full-backfill",
        action="store_true",
        help="Rebuild the entire rolling 1-year dataset from scratch",
    )
    parser.add_argument(
        "--end-date",
        default=None,
        help="Optional explicit end date (YYYY-MM-DD) for historical runs",
    )
    args = parser.parse_args()
    run_update(
        data_dir=args.data_dir,
        provider_name=args.provider,
        full_backfill=args.full_backfill,
        end_date_override=args.end_date,
    )


if __name__ == "__main__":
    main()
