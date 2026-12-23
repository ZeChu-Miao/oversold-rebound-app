from __future__ import annotations

import logging
import re
import time
from typing import Dict, List, Optional, Sequence, Tuple

import requests

from .screener import DEFAULT_DROP_THRESHOLD_PCT, DailyBar, is_main_board

logger = logging.getLogger(__name__)

EASTMONEY_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Connection": "close",
}

SINA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
    "Connection": "close",
}


def _get_text_with_retry(
    url: str,
    params: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 10.0,
    retries: int = 3,
) -> str:
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.5 * attempt)
    assert last_exc is not None
    raise last_exc


def parse_tencent_realtime_date(body: str) -> str:
    """Parse YYYY-MM-DD from Tencent quote `v_sh000001="1~...~20261214153500~..."`."""
    match = re.search(r'"([^"]+)"', body)
    if not match:
        raise ValueError(f"Unexpected Tencent quote format: {body[:120]}")
    parts = match.group(1).split("~")
    if len(parts) <= 30 or len(parts[30]) < 8 or not parts[30][:8].isdigit():
        raise ValueError(f"Missing timestamp field in Tencent quote: {body[:120]}")
    raw = parts[30][:8]
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"


def parse_sina_realtime_date(body: str) -> str:
    """Parse YYYY-MM-DD from Sina quote `var hq_str_sh000001="...,2026-12-14,15:35:57,..."`."""
    match = re.search(r'"([^"]+)"', body)
    if not match:
        raise ValueError(f"Unexpected Sina quote format: {body[:120]}")
    parts = match.group(1).split(",")
    if len(parts) <= 30 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[30].strip()):
        raise ValueError(f"Missing date field in Sina quote: {body[:120]}")
    return parts[30].strip()


def parse_tencent_batch_quotes(body: str) -> Dict[str, Dict[str, object]]:
    """
    Parse batch Tencent realtime quotes `v_sh600519="1~贵州茅台~600519~1455.00~1450.00~...";`.
    Returns {code: {price, preClose, pctChg, quoteTime}}.
    """
    quotes: Dict[str, Dict[str, object]] = {}
    for match in re.finditer(r'v_(?:sh|sz)(\d{6})="([^"]*)"', body):
        code = match.group(1)
        raw = match.group(2)
        if not raw:
            continue
        parts = raw.split("~")
        if len(parts) <= 32:
            continue
        try:
            price = float(parts[3])
            pre_close = float(parts[4])
            pct_chg = float(parts[32])
        except ValueError:
            continue
        if price <= 0 and pre_close > 0:
            price = pre_close
            pct_chg = 0.0
        if price <= 0:
            continue
        raw_ts = parts[30].strip() if len(parts) > 30 else ""
        quote_time = ""
        if len(raw_ts) >= 14 and raw_ts[:14].isdigit():
            quote_time = f"{raw_ts[4:6]}-{raw_ts[6:8]} {raw_ts[8:10]}:{raw_ts[10:12]}"
        quotes[code] = {
            "price": round(price, 2),
            "preClose": round(pre_close, 2),
            "pctChg": round(pct_chg, 2),
            "quoteTime": quote_time,
        }
    return quotes


def fetch_realtime_quotes(
    symbols: Sequence[Tuple[str, str]],
    timeout: float = 6.0,
) -> Dict[str, Dict[str, object]]:
    """
    Batch-fetch realtime quotes for [(exchange, code), ...] via Tencent qt.gtimg.cn.
    Returns {code: {price, preClose, pctChg, quoteTime}}. Fails gracefully to {}.
    """
    clean_keys: List[str] = []
    seen: set[str] = set()
    for exchange, code in symbols:
        c = str(code or "").strip()
        if len(c) != 6 or not c.isdigit() or c in seen:
            continue
        seen.add(c)
        prefix = "sh" if str(exchange or "").strip().upper() == "SH" else "sz"
        clean_keys.append(f"{prefix}{c}")

    if not clean_keys:
        return {}

    quotes: Dict[str, Dict[str, object]] = {}
    chunk_size = 60
    for i in range(0, len(clean_keys), chunk_size):
        chunk = clean_keys[i : i + chunk_size]
        url = f"https://qt.gtimg.cn/q={','.join(chunk)}"
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": SINA_HEADERS["User-Agent"], "Connection": "close"},
                timeout=timeout,
            )
            resp.raise_for_status()
            resp.encoding = "gbk"
            quotes.update(parse_tencent_batch_quotes(resp.text))
        except Exception as exc:
            logger.warning("Tencent batch realtime quote fetch failed: %s", exc)
    return quotes


def _get_json_with_retry(
    url: str,
    params: Dict[str, str],
    headers: Dict[str, str],
    timeout: float = 12.0,
    retries: int = 3,
) -> object:
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.6 * attempt)
    assert last_exc is not None
    raise last_exc


def _to_float(val: object) -> float:
    if val is None or val == "-" or val == "":
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def fetch_latest_ashare_trading_date(timeout: float = 10.0) -> str:
    """
    Query Shanghai Composite Index (sh000001) real-time quote date (YYYY-MM-DD).
    Uses real-time quote endpoints (Tencent -> Sina -> Eastmoney) so today's date
    is available immediately at 15:00/15:15 without waiting for daily kline settlement.
    """
    try:
        body = _get_text_with_retry(
            url="https://qt.gtimg.cn/q=sh000001",
            headers={"Connection": "close"},
            timeout=timeout,
        )
        return parse_tencent_realtime_date(body)
    except Exception as exc:
        logger.warning("Tencent real-time trading date query failed (%s), falling back to Sina.", exc)

    try:
        body = _get_text_with_retry(
            url="https://hq.sinajs.cn/list=sh000001",
            headers=SINA_HEADERS,
            timeout=timeout,
        )
        return parse_sina_realtime_date(body)
    except Exception as exc:
        logger.warning("Sina real-time trading date query failed (%s), falling back to Eastmoney.", exc)

    payload = _get_json_with_retry(
        url="https://push2his.eastmoney.com/api/qt/stock/kline/get",
        params={
            "secid": "1.000001",
            "fields1": "f1",
            "fields2": "f51",
            "klt": "101",
            "fqt": "0",
            "lmt": "1",
            "end": "20500101",
        },
        headers=EASTMONEY_HEADERS,
        timeout=timeout,
    )
    klines = ((payload if isinstance(payload, dict) else {}).get("data") or {}).get("klines") or []
    if klines:
        return str(klines[-1]).split(",")[0].strip()
    raise RuntimeError(f"Unable to determine latest A-share trading date: {payload}")


def fetch_eastmoney_oversold_snapshot(
    trade_date: str,
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
    page_size: int = 100,
    max_pages: int = 40,
    timeout: float = 12.0,
) -> List[DailyBar]:
    """
    Fast closing snapshot fetcher via Eastmoney clist API sorted by pct_chg ascending.
    Stops paginating immediately once pct_chg >= -abs(drop_threshold_pct), completing in ~1-3s.
    """
    threshold_neg = -abs(float(drop_threshold_pct))
    url = "https://push2.eastmoney.com/api/qt/clist/get"
    bars: List[DailyBar] = []

    for page in range(1, max_pages + 1):
        params = {
            "pn": str(page),
            "pz": str(page_size),
            "po": "0",  # ascending by pct_chg (deepest drop first)
            "np": "1",
            "ut": "bd1d9ddb04089700cf9c27f6f7426281",
            "fltt": "2",
            "invt": "2",
            "fid": "f3",
            # SH Main Board (m:1+t:2) & SZ Main Board (m:0+t:6, m:0+t:13)
            "fs": "m:1+t:2,m:0+t:6,m:0+t:13",
            "fields": "f2,f3,f12,f13,f14,f15,f16,f17,f18",
        }
        payload = _get_json_with_retry(url, params=params, headers=EASTMONEY_HEADERS, timeout=timeout)
        data = (payload if isinstance(payload, dict) else {}).get("data") or {}
        diff = data.get("diff") or []
        if not diff:
            break

        reached_threshold = False
        for item in diff:
            pct = _to_float(item.get("f3"))
            close = _to_float(item.get("f2"))
            pre_close = _to_float(item.get("f18"))
            if close <= 0 or pre_close <= 0:
                continue

            if pct >= threshold_neg:
                reached_threshold = True
                break

            code = str(item.get("f12", "")).strip()
            market_num = str(item.get("f13", "")).strip()
            exchange = "SH" if market_num == "1" else "SZ" if market_num == "0" else ""
            if not is_main_board(code, exchange):
                continue

            bars.append(
                DailyBar(
                    trade_date=trade_date,
                    code=code,
                    exchange=exchange,
                    name=str(item.get("f14", code)).strip(),
                    open=_to_float(item.get("f17")),
                    high=_to_float(item.get("f15")),
                    low=_to_float(item.get("f16")),
                    close=close,
                    pre_close=pre_close,
                    pct_chg=pct,
                    is_trading=True,
                )
            )

        if reached_threshold or len(diff) < page_size:
            break

    logger.info("Eastmoney snapshot fetched %d candidate bars for %s", len(bars), trade_date)
    return bars


def fetch_sina_oversold_snapshot(
    trade_date: str,
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
    page_size: int = 80,
    max_pages: int = 40,
    timeout: float = 12.0,
) -> List[DailyBar]:
    """Fallback closing snapshot fetcher via Sina Finance sorted by changepercent ascending."""
    threshold_neg = -abs(float(drop_threshold_pct))
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    bars: List[DailyBar] = []

    for page in range(1, max_pages + 1):
        params = {
            "page": str(page),
            "num": str(page_size),
            "sort": "changepercent",
            "asc": "1",
            "node": "hs_a",
            "symbol": "",
            "_s_r_a": "sort",
        }
        rows = _get_json_with_retry(
            url,
            params=params,
            headers={"Referer": "https://finance.sina.com.cn/", "Connection": "close"},
            timeout=timeout,
        ) or []
        if not rows:
            break

        reached_threshold = False
        for item in rows:
            pct = _to_float(item.get("changepercent"))
            close = _to_float(item.get("trade"))
            pre_close = _to_float(item.get("settlement"))
            if close <= 0 or pre_close <= 0:
                continue

            if pct >= threshold_neg:
                reached_threshold = True
                break

            symbol = str(item.get("symbol", "")).strip().upper()
            if len(symbol) != 8 or not symbol.startswith(("SH", "SZ")):
                continue
            exchange, code = symbol[:2], symbol[2:]
            if not is_main_board(code, exchange):
                continue

            bars.append(
                DailyBar(
                    trade_date=trade_date,
                    code=code,
                    exchange=exchange,
                    name=str(item.get("name", code)).strip(),
                    open=_to_float(item.get("open")),
                    high=_to_float(item.get("high")),
                    low=_to_float(item.get("low")),
                    close=close,
                    pre_close=pre_close,
                    pct_chg=pct,
                    is_trading=True,
                )
            )

        if reached_threshold or len(rows) < page_size:
            break

    logger.info("Sina snapshot fetched %d candidate bars for %s", len(bars), trade_date)
    return bars


def fetch_today_oversold_snapshot(
    expected_date: Optional[str] = None,
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
) -> Tuple[str, List[DailyBar]]:
    """
    Fetch today's A-share Main Board oversold (>drop_threshold_pct% drop) closing snapshot.
    Returns (actual_trade_date, candidate_bars).
    Uses Eastmoney as primary and Sina as automatic fallback.
    """
    actual_date = fetch_latest_ashare_trading_date()
    if expected_date and actual_date != expected_date:
        logger.info(
            "Latest A-share trading date is %s (expected %s) — likely non-trading day.",
            actual_date,
            expected_date,
        )
        return actual_date, []

    try:
        return actual_date, fetch_sina_oversold_snapshot(
            actual_date,
            drop_threshold_pct=drop_threshold_pct,
        )
    except Exception as exc:
        logger.warning("Sina snapshot failed (%s), falling back to Eastmoney.", exc)
        return actual_date, fetch_eastmoney_oversold_snapshot(
            actual_date,
            drop_threshold_pct=drop_threshold_pct,
        )
