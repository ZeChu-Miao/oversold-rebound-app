from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import requests

from .screener import SH_MAIN_BOARD_PREFIXES, SZ_MAIN_BOARD_PREFIXES

logger = logging.getLogger(__name__)

EASTMONEY_DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
DATACENTER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://data.eastmoney.com/",
    "Connection": "close",
}

QUARTER_ENDS = ("03-31", "06-30", "09-30", "12-31")
STATUS_EMOJI = {
    "growth": "🟢",
    "profit_down": "🟡",
    "loss": "🔴",
}


def is_main_board_code_only(code: str) -> bool:
    return (
        len(code) == 6
        and code.isdigit()
        and (code.startswith(SH_MAIN_BOARD_PREFIXES) or code.startswith(SZ_MAIN_BOARD_PREFIXES))
    )


def recent_report_dates(anchor: date, count: int = 14) -> List[str]:
    """Return the latest `count` quarter-end dates <= anchor, sorted newest first."""
    candidates: List[str] = []
    anchor_iso = anchor.isoformat()
    year = anchor.year
    while len(candidates) < count:
        for mm_dd in reversed(QUARTER_ENDS):
            rd = f"{year}-{mm_dd}"
            if rd <= anchor_iso:
                candidates.append(rd)
                if len(candidates) >= count:
                    break
        year -= 1
    return candidates


def format_quarter_label(report_date: str) -> str:
    yy = report_date[2:4]
    mm_dd = report_date[5:10]
    q_map = {"03-31": "Q1", "06-30": "Q2", "09-30": "Q3", "12-31": "Q4"}
    return f"{yy}{q_map.get(mm_dd, mm_dd)}"


def format_cumulative_label(report_date: str) -> str:
    year = report_date[:4]
    mm_dd = report_date[5:10]
    c_map = {"03-31": "一季报", "06-30": "半年报", "09-30": "三季报", "12-31": "年报"}
    return f"{year}{c_map.get(mm_dd, mm_dd)}"


def default_notice_date(report_date: str) -> str:
    year = int(report_date[:4])
    mm_dd = report_date[5:10]
    if mm_dd == "03-31":
        return f"{year}-04-30"
    if mm_dd == "06-30":
        return f"{year}-08-31"
    if mm_dd == "09-30":
        return f"{year}-10-31"
    return f"{year + 1}-04-30"


def classify_quarter_status(net_profit: float, yoy_pct: Optional[float]) -> str:
    """
    Pure objective 3-tier classification based strictly on single-quarter net profit & YoY:
      - loss (🔴): net_profit <= 0 (always red even if loss narrowed YoY)
      - growth (🟢): net_profit > 0 and yoy_pct > 0
      - profit_down (🟡): net_profit > 0 and (yoy_pct is None or yoy_pct <= 0)
    """
    if net_profit <= 0:
        return "loss"
    if yoy_pct is not None and yoy_pct > 0:
        return "growth"
    return "profit_down"


def format_cny_amount(amount: float) -> str:
    """Format RMB profit in concise Chinese units matching Tonghuashun (亿 / 万)."""
    abs_val = abs(amount)
    sign = "-" if amount < 0 else ""
    if abs_val >= 1e8:
        return f"{sign}{abs_val / 1e8:.2f}亿"
    if abs_val >= 1e4:
        wan = abs_val / 1e4
        if wan >= 100:
            return f"{sign}{wan:.0f}万"
        return f"{sign}{wan:.1f}万"
    return f"{sign}{abs_val:.0f}元"


def compute_single_quarter_records(
    cumulative_by_report_date: Mapping[str, Tuple[str, float]],
) -> List[Dict[str, object]]:
    """
    Derive exact single-quarter net profit and single-quarter YoY% from cumulative report records.
    Input: {report_date: (notice_date, cumulative_parent_net_profit)}
    Output: list of quarter dicts sorted by reportDate ascending.
    """
    single_profit: Dict[str, Tuple[str, float]] = {}

    for report_date, (notice_date, cum_profit) in sorted(cumulative_by_report_date.items()):
        year = report_date[:4]
        mm_dd = report_date[5:10]
        if mm_dd == "03-31":
            single_profit[report_date] = (notice_date, cum_profit)
        elif mm_dd == "06-30":
            prev_key = f"{year}-03-31"
            if prev_key in cumulative_by_report_date:
                single_profit[report_date] = (
                    notice_date,
                    cum_profit - cumulative_by_report_date[prev_key][1],
                )
        elif mm_dd == "09-30":
            prev_key = f"{year}-06-30"
            if prev_key in cumulative_by_report_date:
                single_profit[report_date] = (
                    notice_date,
                    cum_profit - cumulative_by_report_date[prev_key][1],
                )
        elif mm_dd == "12-31":
            prev_key = f"{year}-09-30"
            if prev_key in cumulative_by_report_date:
                single_profit[report_date] = (
                    notice_date,
                    cum_profit - cumulative_by_report_date[prev_key][1],
                )

    records: List[Dict[str, object]] = []
    for report_date in sorted(single_profit.keys()):
        notice_date, q_profit = single_profit[report_date]
        prev_year_key = f"{int(report_date[:4]) - 1}-{report_date[5:10]}"
        yoy_pct: Optional[float] = None
        if prev_year_key in single_profit:
            prev_q = single_profit[prev_year_key][1]
            if abs(prev_q) > 1e-6:
                yoy_pct = round((q_profit - prev_q) / abs(prev_q) * 100.0, 2)

        status = classify_quarter_status(q_profit, yoy_pct)
        records.append(
            {
                "reportDate": report_date,
                "period": format_quarter_label(report_date),
                "noticeDate": notice_date,
                "netProfit": round(q_profit, 2),
                "netProfitText": format_cny_amount(q_profit),
                "yoyPct": yoy_pct,
                "status": status,
                "dot": STATUS_EMOJI[status],
            }
        )
    return records


def compute_cumulative_records(
    cumulative_by_report_date: Mapping[str, Tuple[str, float]],
) -> List[Dict[str, object]]:
    """
    Build cumulative (一季报/半年报/三季报/年报) net profit & YoY% records directly from
    Eastmoney cumulative report rows, sorted by reportDate ascending.
    """
    records: List[Dict[str, object]] = []
    for report_date in sorted(cumulative_by_report_date.keys()):
        notice_date, cum_profit = cumulative_by_report_date[report_date]
        prev_year_key = f"{int(report_date[:4]) - 1}-{report_date[5:10]}"
        yoy_pct: Optional[float] = None
        if prev_year_key in cumulative_by_report_date:
            prev_cum = cumulative_by_report_date[prev_year_key][1]
            if abs(prev_cum) > 1e-6:
                yoy_pct = round((cum_profit - prev_cum) / abs(prev_cum) * 100.0, 2)

        status = classify_quarter_status(cum_profit, yoy_pct)
        records.append(
            {
                "reportDate": report_date,
                "period": format_cumulative_label(report_date),
                "noticeDate": notice_date,
                "netProfit": round(cum_profit, 2),
                "netProfitText": format_cny_amount(cum_profit),
                "yoyPct": yoy_pct,
                "status": status,
                "dot": STATUS_EMOJI[status],
                "isAnnual": report_date.endswith("-12-31"),
            }
        )
    return records


def build_cumulative_map_from_raw(
    raw_map: Mapping[str, Mapping[str, Sequence[object]]],
) -> Dict[str, List[Dict[str, object]]]:
    """Derive cumulative records map from raw store (backward-compatible fallback)."""
    cumulative_map: Dict[str, List[Dict[str, object]]] = {}
    for code, stock_raw in raw_map.items():
        typed_cum = {
            str(rd): (str(vals[0]), float(vals[1]))
            for rd, vals in stock_raw.items()
            if isinstance(vals, (list, tuple)) and len(vals) >= 2
        }
        c_list = compute_cumulative_records(typed_cum)
        if c_list:
            cumulative_map[str(code)] = c_list[-10:]
    return cumulative_map


def fetch_cumulative_report_period(
    report_date: str,
    page_size: int = 500,
    timeout: float = 15.0,
) -> Dict[str, Tuple[str, float]]:
    """
    Batch-fetch one report period's cumulative parent net profit + notice date
    for all A-share Main Board stocks from Eastmoney Datacenter.
    """
    out: Dict[str, Tuple[str, float]] = {}
    page = 1
    total_pages = 1

    while page <= total_pages:
        params = {
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE,REPORTDATE,NOTICE_DATE,PARENT_NETPROFIT",
            "pageNumber": str(page),
            "pageSize": str(page_size),
            "filter": f"(REPORTDATE='{report_date}')",
        }
        payload = None
        last_exc: Optional[Exception] = None
        for attempt in range(1, 4):
            try:
                resp = requests.get(
                    EASTMONEY_DATACENTER_URL,
                    params=params,
                    headers=DATACENTER_HEADERS,
                    timeout=timeout,
                )
                resp.raise_for_status()
                payload = resp.json()
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 3:
                    time.sleep(0.5 * attempt)
        if payload is None:
            raise RuntimeError(f"Failed fetching financials for {report_date} page {page}: {last_exc}")

        result = payload.get("result")
        if not result:
            break
        total_pages = int(result.get("pages") or 1)
        rows = result.get("data") or []
        if not rows:
            break

        for row in rows:
            code = str(row.get("SECURITY_CODE") or "").strip()
            if not is_main_board_code_only(code):
                continue
            profit_raw = row.get("PARENT_NETPROFIT")
            if profit_raw is None or profit_raw == "":
                continue
            try:
                profit_val = float(profit_raw)
            except (TypeError, ValueError):
                continue

            notice_raw = str(row.get("NOTICE_DATE") or "").strip()[:10]
            notice_iso = notice_raw if len(notice_raw) == 10 else default_notice_date(report_date)

            # Keep earliest notice date if duplicate rows exist for the same period.
            if code not in out or notice_iso < out[code][0]:
                out[code] = (notice_iso, profit_val)

        page += 1

    logger.info("Financials fetched %d Main Board rows for reportDate=%s", len(out), report_date)
    return out


def financials_path(data_dir: Path) -> Path:
    return data_dir / "financials.json"


def load_financials_store(data_dir: Path) -> Dict[str, object]:
    path = financials_path(data_dir)
    if not path.exists():
        return {"raw": {}, "quarters": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed reading %s: %s", path, exc)
        return {"raw": {}, "quarters": {}}


def sync_financials(
    data_dir: Path,
    anchor: Optional[date] = None,
    periods_to_fetch: int = 14,
) -> Dict[str, object]:
    """
    Fetch `periods_to_fetch` latest quarter-end cumulative reports, merge with existing raw cache,
    recompute exact single-quarter records, and save to data/financials.json.
    """
    anchor_dt = anchor or date.today()
    store = load_financials_store(data_dir)
    raw_map: Dict[str, Dict[str, List[object]]] = dict(store.get("raw") or {})

    target_periods = recent_report_dates(anchor_dt, count=periods_to_fetch)
    fetched_counts: Dict[str, int] = {}

    for report_date in target_periods:
        period_rows = fetch_cumulative_report_period(report_date)
        fetched_counts[report_date] = len(period_rows)
        for code, (notice_date, cum_profit) in period_rows.items():
            stock_raw = raw_map.setdefault(code, {})
            stock_raw[report_date] = [notice_date, round(cum_profit, 2)]

    # Prune raw records older than the newest 16 report dates to keep file compact.
    keep_periods = set(recent_report_dates(anchor_dt, count=16))
    quarters_map: Dict[str, List[Dict[str, object]]] = {}
    cumulative_map: Dict[str, List[Dict[str, object]]] = {}

    for code, stock_raw in raw_map.items():
        pruned_raw = {rd: vals for rd, vals in stock_raw.items() if rd in keep_periods}
        raw_map[code] = pruned_raw
        typed_cum = {rd: (str(vals[0]), float(vals[1])) for rd, vals in pruned_raw.items()}
        q_list = compute_single_quarter_records(typed_cum)
        if q_list:
            # Keep newest 10 single-quarter entries (enough for 1-year point-in-time 4Q lookup).
            quarters_map[code] = q_list[-10:]
        c_list = compute_cumulative_records(typed_cum)
        if c_list:
            cumulative_map[code] = c_list[-10:]

    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "updatedAt": anchor_dt.isoformat(),
        "periods": sorted(keep_periods),
        "raw": raw_map,
        "quarters": quarters_map,
        "cumulative": cumulative_map,
    }
    financials_path(data_dir).write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return {
        "status": "ok",
        "stocksWithQuarters": len(quarters_map),
        "fetchedPeriods": fetched_counts,
    }


def get_recent_quarters_as_of(
    quarters_by_code: Mapping[str, Sequence[Mapping[str, object]]],
    code: str,
    as_of_date: str,
    limit: int = 4,
) -> List[Dict[str, object]]:
    """
    Point-in-time lookup (zero look-ahead bias):
    Return up to `limit` most recent single-quarter records whose `noticeDate <= as_of_date`,
    ordered newest -> oldest (leftmost dot is always the most recent quarter).
    """
    items = quarters_by_code.get(code)
    if not items:
        return []
    eligible = [dict(q) for q in items if str(q.get("noticeDate", "")) <= as_of_date]
    eligible.sort(key=lambda q: str(q.get("reportDate", "")), reverse=True)
    return eligible[:limit]


def get_latest_cumulative_as_of(
    cumulative_by_code: Mapping[str, Sequence[Mapping[str, object]]],
    code: str,
    as_of_date: str,
) -> Optional[Dict[str, object]]:
    """
    Point-in-time lookup (zero look-ahead bias):
    Return the single latest announced cumulative report (一季报/半年报/三季报/年报)
    whose `noticeDate <= as_of_date`.
    """
    items = cumulative_by_code.get(code)
    if not items:
        return None
    eligible = [dict(r) for r in items if str(r.get("noticeDate", "")) <= as_of_date]
    if not eligible:
        return None
    eligible.sort(key=lambda r: str(r.get("reportDate", "")), reverse=True)
    return eligible[0]


def attach_financials_to_stocks(
    stocks: Sequence[Mapping[str, object]],
    quarters_by_code: Mapping[str, Sequence[Mapping[str, object]]],
    as_of_date: str,
    limit: int = 4,
    cumulative_by_code: Optional[Mapping[str, Sequence[Mapping[str, object]]]] = None,
) -> List[Dict[str, object]]:
    """Enrich screened stock records with point-in-time recent 4 single quarters and optional latest cumulative report."""
    enriched: List[Dict[str, object]] = []
    for item in stocks:
        rec = dict(item)
        code = str(rec["code"])
        quarters = get_recent_quarters_as_of(quarters_by_code, code, as_of_date, limit=limit)
        rec["quarters"] = quarters
        rec["quarterDots"] = "".join(str(q.get("dot", "")) for q in quarters)
        rec["latestQuarter"] = quarters[0] if quarters else None
        if cumulative_by_code is not None:
            rec["latestCumulative"] = get_latest_cumulative_as_of(
                cumulative_by_code, code, as_of_date
            )
        enriched.append(rec)
    return enriched
