from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

from pipeline.src.financials import (
    attach_financials_to_stocks,
    load_financials_store,
    sync_financials,
)
from pipeline.src.providers import BaostockProvider
from pipeline.src.risk_notices import attach_risk_notices_to_stocks
from pipeline.src.screener import screen_date_range, screen_single_day
from pipeline.src.snapshot_provider import fetch_today_oversold_snapshot
from pipeline.src.storage import (
    LOOKBACK_CALENDAR_DAYS,
    extract_streaks_for_date,
    filter_consecutive_drops_with_events,
    filter_day_for_threshold,
    load_existing_data,
    screened_to_dicts,
    write_published_dataset,
)

from .config import ServerConfig
from .focus_counts import has_delisting_risk, save_focus_count
from .notifier import send_wechat_notifications

logger = logging.getLogger(__name__)
CST = timezone(timedelta(hours=8))
STREAK_WARMUP_CALENDAR_DAYS = 35

_job_lock = threading.Lock()


def _resolve_latest_closed_trading_dates(trading_dates: List[str], now_cst: datetime) -> List[str]:
    """Exclude today before 15:15 CST so unfinished intraday prices are never stored."""
    today_iso = now_cst.date().isoformat()
    before_close = (now_cst.hour, now_cst.minute) < (15, 15)
    if before_close:
        return [d for d in trading_dates if d < today_iso]
    return [d for d in trading_dates if d <= today_iso]


def _push_state_path(data_dir: Path) -> Path:
    return data_dir / ".push_state.json"


def _load_push_state(data_dir: Path) -> Dict[str, str]:
    path = _push_state_path(data_dir)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_push_state(data_dir: Path, state: Dict[str, str]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    _push_state_path(data_dir).write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def filter_intraday_curated_stocks(
    stocks: List[Dict[str, object]],
    trade_date: str,
    data_dir: Path,
) -> List[Dict[str, object]]:
    """
    14:30 curated intraday selection:
    - Latest announced single quarter is profitable with positive YoY growth (status == 'growth', 🟢)
    - No risk/clarification notices in the last 14 days
    - Keeps one-line limit-down stocks (not excluded)
    """
    growth_candidates = [
        s
        for s in stocks
        if isinstance(s.get("latestQuarter"), dict)
        and s["latestQuarter"].get("status") == "growth"  # type: ignore[union-attr]
    ]
    if not growth_candidates:
        return []
    enriched = attach_risk_notices_to_stocks(
        growth_candidates,
        trade_date=trade_date,
        data_dir=data_dir,
    )
    return [s for s in enriched if not (s.get("riskNotices") or [])]


def run_fast_daily_snapshot_and_push(
    config: ServerConfig,
    send_push: bool = True,
    force_push: bool = False,
    ignore_date_mismatch: bool = False,
    push_slot: str = "close",
) -> Dict[str, object]:
    """
    Fast snapshot & push job (~1-3 seconds):
    - push_slot="intraday" (14:30): curated pre-close push ("尾盘精选": latest-quarter growth + no risk/clarification)
    - push_slot="close" (15:05): full post-close snapshot push ("收盘": all Main Board >7%)
    Each slot is deduplicated independently per trading date so 14:30 and 15:05 both send cleanly.
    """
    with _job_lock:
        storage_floor = config.effective_storage_floor
        push_threshold = config.drop_threshold_pct
        now_cst = datetime.now(CST)
        today_iso = now_cst.date().isoformat()
        expected = None if ignore_date_mismatch else today_iso

        actual_date, bars = fetch_today_oversold_snapshot(
            expected_date=expected,
            drop_threshold_pct=storage_floor,
        )
        if not ignore_date_mismatch and actual_date != today_iso:
            logger.info("Today (%s) is not a trading day (latest=%s). Skipping.", today_iso, actual_date)
            return {
                "status": "skipped_non_trading_day",
                "today": today_iso,
                "latestTradingDate": actual_date,
                "pushedChannels": [],
            }

        existing_days = load_existing_data(config.data_dir)
        # Never overwrite an already-saved historical trading date with a live snapshot
        # (protects past dates if a manual refresh is clicked before market open or on holidays).
        if actual_date < today_iso and actual_date in existing_days:
            logger.info(
                "Refusing to overwrite historical date %s with live snapshot on %s; keeping saved records.",
                actual_date,
                today_iso,
            )
            push_records = filter_day_for_threshold(existing_days, actual_date, push_threshold)
            return {
                "status": "kept_existing_historical_date",
                "tradeDate": actual_date,
                "pushSlot": push_slot,
                "sessionLabel": "尾盘精选" if push_slot == "intraday" else "收盘",
                "pushThresholdPct": push_threshold,
                "storageFloorPct": storage_floor,
                "stockCount": len(push_records),
                "storedCount": len(existing_days[actual_date]),
                "totalTradingDays": len(existing_days),
                "pushedChannels": [],
            }

        prev_dates = sorted(d for d in existing_days.keys() if d < actual_date)
        prev_streaks = (
            extract_streaks_for_date(existing_days[prev_dates[-1]]) if prev_dates else {}
        )

        screened_floor, _ = screen_single_day(
            bars,
            prev_streaks,
            drop_threshold_pct=storage_floor,
        )
        merged = dict(existing_days)
        merged[actual_date] = [item.to_dict() for item in screened_floor]
        manifest = write_published_dataset(
            config.data_dir,
            merged,
            drop_threshold_pct=storage_floor,
        )

        # Daily WeChat push always uses the fixed default push_threshold (7%).
        raw_push_records = filter_day_for_threshold(merged, actual_date, push_threshold)
        quarters_map = load_financials_store(config.data_dir).get("quarters") or {}
        raw_push_records = attach_financials_to_stocks(raw_push_records, quarters_map, actual_date)

        summary_note = ""
        if push_slot == "intraday":
            session_label = "尾盘精选"
            push_records = filter_intraday_curated_stocks(raw_push_records, actual_date, config.data_dir)
            thr_text = f"{round(abs(push_threshold), 2):g}"
            summary_note = f"最新单季盈增 + 无近14天风险/澄清（盘中>{thr_text}% 共 {len(raw_push_records)} 只）"
        else:
            session_label = "收盘"
            push_records = raw_push_records

        slot_date_key = f"lastPushedDate_{push_slot}"
        slot_at_key = f"lastPushedAt_{push_slot}"

        pushed_channels: List[str] = []
        if send_push:
            push_state = _load_push_state(config.data_dir)
            if force_push or push_state.get(slot_date_key) != actual_date:
                pushed_channels = send_wechat_notifications(
                    config,
                    actual_date,
                    push_records,
                    session_label=session_label,
                    summary_note=summary_note,
                )
                if pushed_channels:
                    push_state[slot_date_key] = actual_date
                    push_state[slot_at_key] = now_cst.isoformat()
                    _save_push_state(config.data_dir, push_state)
            else:
                logger.info(
                    "Already pushed WeChat notification [%s] for %s; skipping duplicate.",
                    push_slot,
                    actual_date,
                )

        # Pre-warm risk notice cache & persist exact focus count for today (>6% consecutive >=2 days)
        try:
            focus_candidates = filter_consecutive_drops_with_events(
                merged,
                trade_date=actual_date,
                threshold_pct=6.0,
                min_consecutive_days=2,
            )
            if focus_candidates:
                focus_enriched = attach_risk_notices_to_stocks(
                    focus_candidates,
                    trade_date=actual_date,
                    data_dir=config.data_dir,
                    include_post_close=True,
                )
                exact_focus_cnt = sum(1 for s in focus_enriched if not has_delisting_risk(s))
                save_focus_count(
                    config.data_dir,
                    actual_date,
                    count=exact_focus_cnt,
                    raw_count=len(focus_candidates),
                    threshold_pct=6.0,
                    min_days=2,
                )
            else:
                save_focus_count(
                    config.data_dir,
                    actual_date,
                    count=0,
                    raw_count=0,
                    threshold_pct=6.0,
                    min_days=2,
                )
        except Exception as exc:
            logger.debug("Focus risk notice pre-warm skipped for %s: %s", actual_date, exc)

        return {
            "status": "ok",
            "tradeDate": actual_date,
            "pushSlot": push_slot,
            "sessionLabel": session_label,
            "pushThresholdPct": push_threshold,
            "storageFloorPct": storage_floor,
            "stockCount": len(raw_push_records),
            "pushedCount": len(push_records),
            "storedCount": len(merged[actual_date]),
            "totalTradingDays": len(manifest["tradingDates"]),
            "pushedChannels": pushed_channels,
        }


def run_authoritative_daily_verify(config: ServerConfig) -> Dict[str, object]:
    """
    18:30 evening authoritative verification using multi-process Baostock.
    Re-verifies latest closed trading day(s) silently at `effective_storage_floor`.
    """
    with _job_lock:
        storage_floor = config.effective_storage_floor
        now_cst = datetime.now(CST)
        today_iso = now_cst.date().isoformat()
        existing_days = load_existing_data(config.data_dir)
        existing_dates = sorted(existing_days.keys())

        if not existing_dates:
            logger.info("No local history found yet; running full 1-year backfill.")
            return _run_backfill_unlocked(config)

        verify_start = existing_dates[-1]
        with BaostockProvider(workers=config.baostock_workers) as provider:
            trading_dates = provider.get_trading_dates(verify_start, today_iso)
            closed_dates = _resolve_latest_closed_trading_dates(trading_dates, now_cst)
            if not closed_dates:
                return {"status": "no_closed_dates", "verifiedDates": []}

            prior_dates = [d for d in existing_dates if d < closed_dates[0]]
            prev_streaks = (
                extract_streaks_for_date(existing_days[prior_dates[-1]]) if prior_dates else {}
            )

            bars_by_date = provider.fetch_daily_bars(
                start_date=closed_dates[0],
                end_date=closed_dates[-1],
                reference_date=closed_dates[-1],
            )
            screened, _ = screen_date_range(
                closed_dates,
                bars_by_date,
                initial_streaks=prev_streaks,
                drop_threshold_pct=storage_floor,
            )

        merged = dict(existing_days)
        merged.update(screened_to_dicts(screened))
        manifest = write_published_dataset(
            config.data_dir,
            merged,
            drop_threshold_pct=storage_floor,
        )
        logger.info("Authoritative verify finished for dates: %s", closed_dates)
        return {
            "status": "ok",
            "storageFloorPct": storage_floor,
            "verifiedDates": closed_dates,
            "latestDate": manifest["latestDate"],
        }


def _run_backfill_unlocked(config: ServerConfig) -> Dict[str, object]:
    storage_floor = config.effective_storage_floor
    now_cst = datetime.now(CST)
    today_dt = now_cst.date()
    today_iso = today_dt.isoformat()
    fetch_start = (
        today_dt - timedelta(days=LOOKBACK_CALENDAR_DAYS + STREAK_WARMUP_CALENDAR_DAYS)
    ).isoformat()

    with BaostockProvider(workers=config.baostock_workers) as provider:
        all_dates = provider.get_trading_dates(fetch_start, today_iso)
        closed_dates = _resolve_latest_closed_trading_dates(all_dates, now_cst)
        if not closed_dates:
            raise RuntimeError("No closed trading dates found for backfill.")

        bars_by_date = provider.fetch_daily_bars(
            start_date=closed_dates[0],
            end_date=closed_dates[-1],
            reference_date=closed_dates[-1],
        )
        screened, _ = screen_date_range(
            closed_dates,
            bars_by_date,
            drop_threshold_pct=storage_floor,
        )

    manifest = write_published_dataset(
        config.data_dir,
        screened_to_dicts(screened),
        drop_threshold_pct=storage_floor,
    )
    return {
        "status": "ok",
        "storageFloorPct": storage_floor,
        "pushThresholdPct": config.drop_threshold_pct,
        "latestDate": manifest["latestDate"],
        "windowStartDate": manifest["windowStartDate"],
        "totalTradingDays": len(manifest["tradingDates"]),
    }


def run_full_backfill(config: ServerConfig) -> Dict[str, object]:
    with _job_lock:
        return _run_backfill_unlocked(config)


def run_sync_financials(config: ServerConfig, periods: int = 14) -> Dict[str, object]:
    """Fetch & persist Main Board single-quarter financial records."""
    with _job_lock:
        now_cst = datetime.now(CST).date()
        return sync_financials(config.data_dir, anchor=now_cst, periods_to_fetch=periods)


def run_evening_recheck(config: ServerConfig) -> Dict[str, object]:
    """
    18:30 silent evening maintenance:
    1. Recheck today's closing snapshot (without resending WeChat push).
    2. Incrementally refresh the latest 2 financial report periods (~2-3s).
    """
    snap = run_fast_daily_snapshot_and_push(
        config,
        send_push=False,
        force_push=False,
        push_slot="recheck",
    )
    fin_result: Dict[str, object]
    try:
        fin_result = run_sync_financials(config, periods=2)
    except Exception as exc:
        logger.warning("Evening financial incremental sync failed: %s", exc)
        fin_result = {"status": "error", "error": str(exc)}
    return {"snapshot": snap, "financials": fin_result}


def run_test_push(config: ServerConfig) -> Dict[str, object]:
    """Send a test personal-WeChat message using latest saved data at default push threshold (7%)."""
    existing = load_existing_data(config.data_dir)
    if existing:
        latest_date = sorted(existing.keys())[-1]
        stocks = filter_day_for_threshold(existing, latest_date, config.drop_threshold_pct)
        quarters_map = load_financials_store(config.data_dir).get("quarters") or {}
        stocks = attach_financials_to_stocks(stocks, quarters_map, latest_date)
    else:
        latest_date = datetime.now(CST).date().isoformat()
        stocks = [
            {
                "code": "001255",
                "name": "博菲电气（测试）",
                "exchange": "SZ",
                "close": 22.14,
                "preClose": 24.60,
                "pctChg": -10.00,
                "consecutiveDropDays": 2,
                "isOneLineLimitDown": True,
            },
            {
                "code": "600519",
                "name": "贵州茅台（测试）",
                "exchange": "SH",
                "close": 1392.00,
                "preClose": 1520.00,
                "pctChg": -8.42,
                "consecutiveDropDays": 1,
                "isOneLineLimitDown": False,
            },
        ]

    channels = send_wechat_notifications(config, latest_date, stocks)
    return {"status": "ok", "tradeDate": latest_date, "pushedChannels": channels}
