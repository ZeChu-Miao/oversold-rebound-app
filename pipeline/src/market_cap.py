from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import requests

from .financials import load_financials_store
from .screener import SH_MAIN_BOARD_PREFIXES, SZ_MAIN_BOARD_PREFIXES, is_main_board
from .storage import load_existing_data

logger = logging.getLogger(__name__)

FLOAT_SHARES_FILENAME = "float_shares.json"
TENCENT_BATCH_URL = "https://qt.gtimg.cn/q="


def float_shares_path(data_dir: Path) -> Path:
    return data_dir / FLOAT_SHARES_FILENAME


def infer_main_board_exchange(code: str) -> Optional[str]:
    if len(code) != 6 or not code.isdigit():
        return None
    if code.startswith(SH_MAIN_BOARD_PREFIXES):
        return "SH"
    if code.startswith(SZ_MAIN_BOARD_PREFIXES):
        return "SZ"
    return None


def _to_float(val: object) -> Optional[float]:
    if val is None or val == "" or val == "-":
        return None
    try:
        num = float(val)
        return num if num > 0 else None
    except (TypeError, ValueError):
        return None


def parse_tencent_float_shares(body: str) -> Dict[str, float]:
    """
    Parse Tencent batch quote response into {code: float_shares_in_100M_shares}.
    Tencent quote fields:
      - parts[2]: 6-digit stock code
      - parts[3]: latest price (RMB); fallback parts[4] pre-close when suspended/pre-open
      - parts[44]: float market cap (流通市值, unit: 亿元)
    float_shares (亿股) = float_market_cap (亿元) / price (元)
    """
    shares: Dict[str, float] = {}
    for match in re.finditer(r'v_(?:sh|sz)\d{6}="([^"]+)"', body):
        parts = match.group(1).split("~")
        if len(parts) <= 44:
            continue
        code = parts[2].strip()
        if len(code) != 6 or not code.isdigit():
            continue
        price = _to_float(parts[3]) or _to_float(parts[4])
        float_mv = _to_float(parts[44])
        if price is None or float_mv is None:
            continue
        shares[code] = round(float_mv / price, 6)
    return shares


def _fetch_tencent_batch(
    symbols: Sequence[str],
    timeout: float = 10.0,
    retries: int = 3,
) -> Dict[str, float]:
    url = TENCENT_BATCH_URL + ",".join(symbols)
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, headers={"Connection": "close"}, timeout=timeout)
            resp.raise_for_status()
            return parse_tencent_float_shares(resp.text)
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.5 * attempt)
    assert last_exc is not None
    raise last_exc


def collect_known_main_board_symbols(data_dir: Path) -> List[str]:
    """Gather all Main Board lowercase Tencent symbols (e.g. 'sz002786') from local stores."""
    symbols: Set[str] = set()

    for items in load_existing_data(data_dir).values():
        for item in items:
            code = str(item.get("code", "")).strip()
            ex = str(item.get("exchange", "")).strip().upper()
            if is_main_board(code, ex):
                symbols.add(f"{ex.lower()}{code}")

    fin_quarters = load_financials_store(data_dir).get("quarters") or {}
    for code in fin_quarters.keys():
        ex = infer_main_board_exchange(str(code).strip())
        if ex:
            symbols.add(f"{ex.lower()}{code}")

    existing_shares = load_float_shares_store(data_dir).get("shares") or {}
    for code in existing_shares.keys():
        ex = infer_main_board_exchange(str(code).strip())
        if ex:
            symbols.add(f"{ex.lower()}{code}")

    return sorted(symbols)


def load_float_shares_store(data_dir: Path) -> Dict[str, object]:
    path = float_shares_path(data_dir)
    if not path.exists():
        return {"updatedAt": "", "stockCount": 0, "shares": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to read %s: %s", path, exc)
        return {"updatedAt": "", "stockCount": 0, "shares": {}}


def save_float_shares_store(data_dir: Path, shares_map: Mapping[str, float]) -> Dict[str, object]:
    data_dir.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, object] = {
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stockCount": len(shares_map),
        "shares": dict(sorted(shares_map.items())),
    }
    path = float_shares_path(data_dir)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    tmp_path.replace(path)
    return payload


def sync_float_shares(
    data_dir: Path,
    symbols: Optional[Iterable[str]] = None,
    batch_size: int = 80,
    timeout: float = 10.0,
) -> Dict[str, object]:
    """
    Batch-fetch latest Main Board float shares (亿股) via Tencent quotes (~2-3s for ~3,200 stocks)
    so historical 1-year review days can compute day-level float market cap = close * float_shares.
    """
    symbol_list = sorted(set(symbols)) if symbols is not None else collect_known_main_board_symbols(data_dir)
    if not symbol_list:
        return {"status": "empty", "stockCount": 0}

    existing = load_float_shares_store(data_dir).get("shares") or {}
    merged: Dict[str, float] = {
        str(k): float(v) for k, v in existing.items() if _to_float(v) is not None
    }

    fetched = 0
    for idx in range(0, len(symbol_list), batch_size):
        chunk = symbol_list[idx : idx + batch_size]
        batch_result = _fetch_tencent_batch(chunk, timeout=timeout)
        merged.update(batch_result)
        fetched += len(batch_result)

    saved = save_float_shares_store(data_dir, merged)
    logger.info(
        "Synced float shares for %d stocks (fetched=%d, batches=%d)",
        saved["stockCount"],
        fetched,
        (len(symbol_list) + batch_size - 1) // batch_size,
    )
    return {
        "status": "ok",
        "requestedSymbols": len(symbol_list),
        "fetchedCount": fetched,
        "stockCount": saved["stockCount"],
        "updatedAt": saved["updatedAt"],
    }


def attach_float_market_cap(
    stocks: Sequence[Mapping[str, object]],
    shares_map: Mapping[str, float],
) -> List[Dict[str, object]]:
    """
    Ensure each stock record includes `floatMarketCap` (亿元) when available:
    - Preserve exact saved `floatMarketCap` from daily snapshot when already present.
    - For historical records without saved `floatMarketCap`, estimate via `close * floatShares`.
    """
    enriched: List[Dict[str, object]] = []
    for item in stocks:
        row = dict(item)
        existing_mc = _to_float(row.get("floatMarketCap"))
        if existing_mc is not None:
            row["floatMarketCap"] = round(existing_mc, 2)
        else:
            code = str(row.get("code", "")).strip()
            close = _to_float(row.get("close"))
            shares = _to_float(shares_map.get(code))
            if close is not None and shares is not None:
                row["floatMarketCap"] = round(close * shares, 2)
            else:
                row["floatMarketCap"] = None
        enriched.append(row)
    return enriched
