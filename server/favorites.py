from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from pipeline.src.screener import SH_MAIN_BOARD_PREFIXES

FAVORITES_FILENAME = "favorites.json"
FAVORITES_SCHEMA_VERSION = 1
CODE_RE = re.compile(r"^\d{6}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_NAME_LEN = 40
MAX_NOTE_LEN = 200

_favorites_lock = threading.Lock()


def favorites_path(data_dir: Path) -> Path:
    return data_dir / FAVORITES_FILENAME


def normalize_code(code: str) -> str:
    clean = str(code or "").strip()
    if not CODE_RE.match(clean):
        raise ValueError("Stock code must be a 6-digit number")
    return clean


def normalize_exchange(exchange: Optional[str], code: str) -> str:
    raw = str(exchange or "").strip().upper()
    if raw in ("SH", "SZ"):
        return raw
    return "SH" if code.startswith(SH_MAIN_BOARD_PREFIXES) else "SZ"


def normalize_note(note: Optional[str]) -> str:
    return str(note or "").strip()[:MAX_NOTE_LEN]


def _normalize_snapshot(snapshot: Optional[Mapping[str, object]]) -> Optional[Dict[str, object]]:
    if not isinstance(snapshot, Mapping):
        return None
    out: Dict[str, object] = {}
    if snapshot.get("close") is not None:
        out["close"] = round(float(snapshot["close"]), 2)
    if snapshot.get("pctChg") is not None:
        out["pctChg"] = round(float(snapshot["pctChg"]), 2)
    if snapshot.get("consecutiveDropDays") is not None:
        out["consecutiveDropDays"] = max(1, int(snapshot["consecutiveDropDays"]))
    if snapshot.get("isOneLineLimitDown") is not None:
        out["isOneLineLimitDown"] = bool(snapshot["isOneLineLimitDown"])
    return out or None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_store_unlocked(data_dir: Path) -> List[Dict[str, object]]:
    path = favorites_path(data_dir)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    raw_items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        return []
    items: List[Dict[str, object]] = []
    for raw in raw_items:
        if isinstance(raw, dict) and CODE_RE.match(str(raw.get("code", ""))):
            items.append(dict(raw))
    items.sort(key=lambda x: str(x.get("addedAt", "")), reverse=True)
    return items


def _write_store_unlocked(data_dir: Path, items: List[Dict[str, object]]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    sorted_items = sorted(items, key=lambda x: str(x.get("addedAt", "")), reverse=True)
    payload = {
        "schemaVersion": FAVORITES_SCHEMA_VERSION,
        "updatedAt": _utc_now_iso(),
        "items": sorted_items,
    }
    target = favorites_path(data_dir)
    tmp_path = target.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, target)


def load_favorites(data_dir: Path) -> List[Dict[str, object]]:
    with _favorites_lock:
        return _read_store_unlocked(data_dir)


def upsert_favorite(
    data_dir: Path,
    *,
    code: str,
    name: str,
    exchange: Optional[str] = None,
    added_date: Optional[str] = None,
    snapshot: Optional[Mapping[str, object]] = None,
    note: Optional[str] = None,
) -> tuple[Dict[str, object], int]:
    clean_code = normalize_code(code)
    clean_name = str(name or "").strip()[:MAX_NAME_LEN] or clean_code
    clean_exchange = normalize_exchange(exchange, clean_code)
    clean_date = str(added_date or "").strip()
    if clean_date and not DATE_RE.match(clean_date):
        raise ValueError("addedDate must be YYYY-MM-DD")
    clean_snapshot = _normalize_snapshot(snapshot)
    now_iso = _utc_now_iso()

    with _favorites_lock:
        items = _read_store_unlocked(data_dir)
        existing_idx = next((i for i, it in enumerate(items) if it.get("code") == clean_code), None)
        if existing_idx is not None:
            record = dict(items[existing_idx])
            record["name"] = clean_name
            record["exchange"] = clean_exchange
            if clean_date:
                record["addedDate"] = clean_date
            if clean_snapshot is not None:
                record["snapshot"] = clean_snapshot
            if note is not None:
                record["note"] = normalize_note(note)
            record["updatedAt"] = now_iso
            items[existing_idx] = record
        else:
            record = {
                "code": clean_code,
                "exchange": clean_exchange,
                "name": clean_name,
                "addedDate": clean_date,
                "addedAt": now_iso,
                "updatedAt": now_iso,
                "snapshot": clean_snapshot,
                "note": normalize_note(note),
            }
            items.append(record)
        _write_store_unlocked(data_dir, items)
        return dict(record), len(items)


def update_favorite_note(
    data_dir: Path,
    *,
    code: str,
    note: str,
) -> Optional[Dict[str, object]]:
    clean_code = normalize_code(code)
    clean_note = normalize_note(note)
    now_iso = _utc_now_iso()

    with _favorites_lock:
        items = _read_store_unlocked(data_dir)
        existing_idx = next((i for i, it in enumerate(items) if it.get("code") == clean_code), None)
        if existing_idx is None:
            return None
        record = dict(items[existing_idx])
        record["note"] = clean_note
        record["updatedAt"] = now_iso
        items[existing_idx] = record
        _write_store_unlocked(data_dir, items)
        return dict(record)


def delete_favorite(data_dir: Path, code: str) -> tuple[bool, int]:
    clean_code = normalize_code(code)
    with _favorites_lock:
        items = _read_store_unlocked(data_dir)
        remaining = [it for it in items if it.get("code") != clean_code]
        deleted = len(remaining) != len(items)
        if deleted:
            _write_store_unlocked(data_dir, remaining)
        return deleted, len(remaining)
