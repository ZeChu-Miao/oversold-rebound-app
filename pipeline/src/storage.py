from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Mapping, Sequence

from .screener import DEFAULT_DROP_THRESHOLD_PCT, ScreenedStock

SCHEMA_VERSION = 1
LOOKBACK_CALENDAR_DAYS = 366


def month_key(trade_date: str) -> str:
    return trade_date[:7]


def compute_window_start(latest_date: str, lookback_days: int = LOOKBACK_CALENDAR_DAYS) -> str:
    anchor = date.fromisoformat(latest_date)
    return (anchor - timedelta(days=lookback_days)).isoformat()


def load_existing_data(data_dir: Path) -> Dict[str, List[Dict[str, object]]]:
    """Load previously published monthly JSON chunks into {trade_date: [stock_dict, ...]}."""
    months_dir = data_dir / "months"
    if not months_dir.exists():
        return {}

    days_map: Dict[str, List[Dict[str, object]]] = {}
    for month_file in sorted(months_dir.glob("*.json")):
        payload = json.loads(month_file.read_text(encoding="utf-8"))
        for trade_date, stocks in payload.get("days", {}).items():
            days_map[trade_date] = stocks
    return days_map


def extract_streaks_for_date(day_records: Sequence[Mapping[str, object]]) -> Dict[str, int]:
    """Rebuild {EXCHANGE.CODE: consecutiveDropDays} from a previous trading day's records."""
    streaks: Dict[str, int] = {}
    for item in day_records:
        exchange = str(item["exchange"]).upper()
        code = str(item["code"])
        streaks[f"{exchange}.{code}"] = int(item["consecutiveDropDays"])
    return streaks


def write_published_dataset(
    data_dir: Path,
    days_records: Mapping[str, Sequence[Mapping[str, object]]],
    lookback_days: int = LOOKBACK_CALENDAR_DAYS,
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
) -> Dict[str, object]:
    """
    Prune records to the rolling 1-year window and write:
      - data/months/YYYY-MM.json
      - data/manifest.json
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    months_dir = data_dir / "months"
    months_dir.mkdir(parents=True, exist_ok=True)

    if not days_records:
        raise ValueError("Cannot write dataset with zero trading dates.")

    sorted_dates = sorted(days_records.keys())
    latest_date = sorted_dates[-1]
    window_start = compute_window_start(latest_date, lookback_days=lookback_days)

    kept_dates = [d for d in sorted_dates if d >= window_start]
    grouped_months: Dict[str, Dict[str, List[Mapping[str, object]]]] = {}

    for trade_date in kept_dates:
        mk = month_key(trade_date)
        grouped_months.setdefault(mk, {})[trade_date] = list(days_records[trade_date])

    # Remove expired month files outside the rolling 1-year window.
    valid_filenames = {f"{mk}.json" for mk in grouped_months}
    for existing in months_dir.glob("*.json"):
        if existing.name not in valid_filenames:
            existing.unlink()

    months_manifest: Dict[str, Dict[str, object]] = {}
    for mk in sorted(grouped_months.keys(), reverse=True):
        month_payload = {
            "month": mk,
            "days": {d: grouped_months[mk][d] for d in sorted(grouped_months[mk].keys())},
        }
        serialized = json.dumps(month_payload, ensure_ascii=False, separators=(",", ":"))
        out_path = months_dir / f"{mk}.json"
        out_path.write_text(serialized, encoding="utf-8")

        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        record_count = sum(len(items) for items in grouped_months[mk].values())
        months_manifest[mk] = {
            "file": f"months/{mk}.json",
            "sha256": digest,
            "days": len(grouped_months[mk]),
            "records": record_count,
        }

    manifest: Dict[str, object] = {
        "schemaVersion": SCHEMA_VERSION,
        "dropThresholdPct": round(abs(float(drop_threshold_pct)), 2),
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latestDate": latest_date,
        "windowStartDate": kept_dates[0],
        "tradingDates": list(reversed(kept_dates)),
        "months": months_manifest,
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (data_dir / "manifest.json").write_text(manifest_text, encoding="utf-8")
    return manifest


def screened_to_dicts(
    screened_by_date: Mapping[str, Sequence[ScreenedStock]]
) -> Dict[str, List[Dict[str, object]]]:
    return {
        trade_date: [item.to_dict() for item in stocks]
        for trade_date, stocks in screened_by_date.items()
    }


def _symbol_key(item: Mapping[str, object]) -> str:
    return f"{str(item['exchange']).upper()}.{str(item['code'])}"


def filter_day_for_threshold(
    days_records: Mapping[str, Sequence[Mapping[str, object]]],
    trade_date: str,
    threshold_pct: float,
) -> List[Dict[str, object]]:
    """
    Dynamically slice a trading day for any threshold >= stored floor,
    recalculating exact consecutiveDropDays strictly at that threshold.
    """
    if trade_date not in days_records:
        return []
    threshold_neg = -abs(float(threshold_pct))
    today_items = [
        dict(item)
        for item in days_records[trade_date]
        if float(item["pctChg"]) < threshold_neg
    ]
    if not today_items:
        return []

    sorted_dates = sorted(days_records.keys())
    try:
        idx = sorted_dates.index(trade_date)
    except ValueError:
        idx = -1

    active_symbols = {_symbol_key(item) for item in today_items}
    streaks: Dict[str, int] = {sym: 1 for sym in active_symbols}

    cursor = idx - 1
    while cursor >= 0 and active_symbols:
        prev_day = days_records[sorted_dates[cursor]]
        prev_qualifying = {
            _symbol_key(item)
            for item in prev_day
            if float(item["pctChg"]) < threshold_neg
        }
        continuing = active_symbols & prev_qualifying
        for sym in continuing:
            streaks[sym] += 1
        active_symbols = continuing
        cursor -= 1

    for item in today_items:
        item["consecutiveDropDays"] = streaks[_symbol_key(item)]

    today_items.sort(key=lambda s: (float(s["pctChg"]), str(s["code"])))
    return today_items


def count_days_for_threshold(
    days_records: Mapping[str, Sequence[Mapping[str, object]]],
    threshold_pct: float,
) -> Dict[str, int]:
    threshold_neg = -abs(float(threshold_pct))
    return {
        d: sum(1 for item in items if float(item["pctChg"]) < threshold_neg)
        for d, items in days_records.items()
    }


def count_consecutive_drops_by_date(
    days_records: Mapping[str, Sequence[Mapping[str, object]]],
    threshold_pct: float = 6.0,
    min_consecutive_days: int = 2,
) -> Dict[str, int]:
    """
    O(N) single-pass count of stocks per trading date whose consecutive drop streak
    at `pctChg < -threshold_pct` is at least `min_consecutive_days`.
    """
    threshold_neg = -abs(float(threshold_pct))
    sorted_dates = sorted(days_records.keys())
    prev_streaks: Dict[str, int] = {}
    counts: Dict[str, int] = {}

    for d in sorted_dates:
        cur_streaks: Dict[str, int] = {}
        hit_count = 0
        for item in days_records[d]:
            if float(item["pctChg"]) < threshold_neg:
                sym = _symbol_key(item)
                streak = prev_streaks.get(sym, 0) + 1
                cur_streaks[sym] = streak
                if streak >= min_consecutive_days:
                    hit_count += 1
        counts[d] = hit_count
        prev_streaks = cur_streaks

    return counts


def filter_consecutive_drops_with_events(
    days_records: Mapping[str, Sequence[Mapping[str, object]]],
    trade_date: str,
    threshold_pct: float = 6.0,
    min_consecutive_days: int = 2,
) -> List[Dict[str, object]]:
    """
    Return stocks on `trade_date` that have dropped strictly more than `threshold_pct`
    for at least `min_consecutive_days` consecutive trading days, enriched with `dropEvents`
    (newest -> oldest) covering each day in the current streak.
    """
    if trade_date not in days_records:
        return []

    threshold_neg = -abs(float(threshold_pct))
    sorted_dates = sorted(days_records.keys())
    try:
        idx = sorted_dates.index(trade_date)
    except ValueError:
        return []

    day_index: Dict[str, Dict[str, Mapping[str, object]]] = {}
    for d in sorted_dates[: idx + 1]:
        day_index[d] = {
            _symbol_key(item): item
            for item in days_records[d]
            if float(item["pctChg"]) < threshold_neg
        }

    today_map = day_index[trade_date]
    results: List[Dict[str, object]] = []
    for sym, today_item in today_map.items():
        events: List[Dict[str, object]] = []
        cursor = idx
        while cursor >= 0:
            d = sorted_dates[cursor]
            hit = day_index[d].get(sym)
            if hit is None:
                break
            events.append(
                {
                    "date": d,
                    "pctChg": round(float(hit["pctChg"]), 2),
                    "close": round(float(hit["close"]), 2),
                    "isOneLineLimitDown": bool(hit.get("isOneLineLimitDown", False)),
                }
            )
            cursor -= 1

        if len(events) >= min_consecutive_days:
            rec = dict(today_item)
            rec["consecutiveDropDays"] = len(events)
            rec["dropEvents"] = events
            results.append(rec)

    results.sort(key=lambda s: (-int(s["consecutiveDropDays"]), float(s["pctChg"]), str(s["code"])))
    return results
