from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Mapping, Optional, Sequence

from pipeline.src.risk_notices import attach_risk_notices_to_stocks
from pipeline.src.storage import (
    count_consecutive_drops_by_date,
    filter_consecutive_drops_with_events,
    load_existing_data,
)

logger = logging.getLogger(__name__)

FOCUS_COUNTS_FILENAME = "focus_counts.json"
FOCUS_COUNTS_SCHEMA_VERSION = 1

_focus_counts_lock = threading.Lock()


def focus_counts_path(data_dir: Path) -> Path:
    return data_dir / FOCUS_COUNTS_FILENAME


def series_key(threshold_pct: float = 6.0, min_days: int = 2) -> str:
    thr = round(abs(float(threshold_pct)), 2)
    return f"{thr:g}:{int(min_days)}"


def has_delisting_risk(stock: Mapping[str, object]) -> bool:
    notices = stock.get("riskNotices")
    if not isinstance(notices, Sequence):
        return False
    return any(
        isinstance(n, Mapping) and n.get("category") == "退市风险"
        for n in notices
    )


def _read_store_unlocked(data_dir: Path) -> Dict[str, Dict[str, Dict[str, int]]]:
    path = focus_counts_path(data_dir)
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    raw_series = payload.get("series") if isinstance(payload, dict) else None
    if not isinstance(raw_series, dict):
        return {}
    out: Dict[str, Dict[str, Dict[str, int]]] = {}
    for sk, day_map in raw_series.items():
        if not isinstance(day_map, dict):
            continue
        cleaned_days: Dict[str, Dict[str, int]] = {}
        for d, entry in day_map.items():
            if isinstance(entry, dict) and "count" in entry and "rawCount" in entry:
                cleaned_days[str(d)] = {
                    "count": int(entry["count"]),
                    "rawCount": int(entry["rawCount"]),
                }
        out[str(sk)] = cleaned_days
    return out


def _write_store_unlocked(
    data_dir: Path,
    series: Dict[str, Dict[str, Dict[str, int]]],
) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schemaVersion": FOCUS_COUNTS_SCHEMA_VERSION,
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "series": series,
    }
    target = focus_counts_path(data_dir)
    tmp_path = target.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(tmp_path, target)


def load_focus_counts(
    data_dir: Path,
    *,
    threshold_pct: float = 6.0,
    min_days: int = 2,
) -> Dict[str, Dict[str, int]]:
    sk = series_key(threshold_pct, min_days)
    with _focus_counts_lock:
        series = _read_store_unlocked(data_dir)
        return dict(series.get(sk) or {})


def save_focus_count(
    data_dir: Path,
    trade_date: str,
    *,
    count: int,
    raw_count: int,
    threshold_pct: float = 6.0,
    min_days: int = 2,
) -> None:
    sk = series_key(threshold_pct, min_days)
    with _focus_counts_lock:
        series = _read_store_unlocked(data_dir)
        day_map = series.setdefault(sk, {})
        existing = day_map.get(trade_date)
        new_entry = {"count": int(count), "rawCount": int(raw_count)}
        if existing == new_entry:
            return
        day_map[trade_date] = new_entry
        _write_store_unlocked(data_dir, series)


def resolve_exact_day_counts(
    data_dir: Path,
    raw_counts_by_date: Mapping[str, int],
    *,
    threshold_pct: float = 6.0,
    min_days: int = 2,
) -> Dict[str, Optional[int]]:
    """
    Combine persisted exact focus counts with current raw candidate counts.
    - If raw_count == 0 -> exact count is guaranteed 0.
    - If persisted entry exists AND its rawCount matches current raw_count -> exact count.
    - Otherwise -> None (never show misleading unfiltered counts).
    """
    saved = load_focus_counts(data_dir, threshold_pct=threshold_pct, min_days=min_days)
    resolved: Dict[str, Optional[int]] = {}
    for d, raw_cnt in raw_counts_by_date.items():
        if raw_cnt == 0:
            resolved[d] = 0
            continue
        entry = saved.get(d)
        if entry is not None and entry.get("rawCount") == raw_cnt:
            resolved[d] = int(entry["count"])
        else:
            resolved[d] = None
    return resolved


def backfill_focus_counts(
    data_dir: Path,
    *,
    threshold_pct: float = 6.0,
    min_days: int = 2,
    force: bool = False,
) -> Dict[str, object]:
    """
    Compute and persist exact (delisting-excluded) focus counts for all trading dates
    in `data_dir`, newest to oldest, reusing `risk_notices_cache.json`.
    """
    days_data = load_existing_data(data_dir)
    if not days_data:
        return {"status": "empty", "totalDates": 0, "computed": 0, "skipped": 0}

    sorted_dates = sorted(days_data.keys(), reverse=True)
    latest_date = sorted_dates[0]
    raw_counts = count_consecutive_drops_by_date(
        days_data,
        threshold_pct=threshold_pct,
        min_consecutive_days=min_days,
    )
    saved = load_focus_counts(data_dir, threshold_pct=threshold_pct, min_days=min_days)

    computed = 0
    skipped = 0
    zero_days = 0

    for idx, trade_date in enumerate(sorted_dates, start=1):
        raw_cnt = raw_counts.get(trade_date, 0)
        if raw_cnt == 0:
            save_focus_count(
                data_dir,
                trade_date,
                count=0,
                raw_count=0,
                threshold_pct=threshold_pct,
                min_days=min_days,
            )
            zero_days += 1
            continue

        existing = saved.get(trade_date)
        if (
            not force
            and trade_date != latest_date
            and existing is not None
            and existing.get("rawCount") == raw_cnt
        ):
            skipped += 1
            continue

        candidates = filter_consecutive_drops_with_events(
            days_data,
            trade_date=trade_date,
            threshold_pct=threshold_pct,
            min_consecutive_days=min_days,
        )
        enriched = attach_risk_notices_to_stocks(
            candidates,
            trade_date=trade_date,
            data_dir=data_dir,
            include_post_close=(trade_date == latest_date),
        )
        exact_cnt = sum(1 for s in enriched if not has_delisting_risk(s))
        save_focus_count(
            data_dir,
            trade_date,
            count=exact_cnt,
            raw_count=len(candidates),
            threshold_pct=threshold_pct,
            min_days=min_days,
        )
        computed += 1
        if computed % 15 == 0 or idx == len(sorted_dates):
            logger.info(
                "Focus counts backfill progress: %d/%d dates (computed=%d, skipped=%d, zero=%d)",
                idx,
                len(sorted_dates),
                computed,
                skipped,
                zero_days,
            )

    return {
        "status": "ok",
        "latestDate": latest_date,
        "totalDates": len(sorted_dates),
        "computed": computed,
        "skipped": skipped,
        "zeroDays": zero_days,
    }
