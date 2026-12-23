from __future__ import annotations

import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from pipeline.src.financials import (
    attach_financials_to_stocks,
    build_cumulative_map_from_raw,
    financials_path,
    load_financials_store,
)
from pipeline.src.risk_notices import (
    EASTMONEY_ART_CODE_RE,
    RISK_CACHE_FILENAME,
    attach_risk_notices_to_stocks,
    fetch_notice_detail,
    invalidate_risk_cache_for_date,
    notice_detail_url,
)
from pipeline.src.snapshot_provider import fetch_realtime_quotes
from pipeline.src.storage import (
    count_consecutive_drops_by_date,
    count_days_for_threshold,
    filter_consecutive_drops_with_events,
    filter_day_for_threshold,
    load_existing_data,
)

from .config import ServerConfig
from .favorites import (
    delete_favorite,
    load_favorites,
    update_favorite_note,
    upsert_favorite,
)
from .focus_counts import (
    has_delisting_risk,
    resolve_exact_day_counts,
    save_focus_count,
)
from .jobs import (
    run_evening_recheck,
    run_fast_daily_snapshot_and_push,
)
from .wecom_crypto import verify_and_decrypt_wecom_echostr

CST = timezone(timedelta(hours=8))


class FavoriteSnapshotPayload(BaseModel):
    close: Optional[float] = None
    pctChg: Optional[float] = None
    consecutiveDropDays: Optional[int] = None
    isOneLineLimitDown: Optional[bool] = None


class FavoriteCreateRequest(BaseModel):
    code: str
    name: str = ""
    exchange: Optional[str] = None
    addedDate: Optional[str] = None
    snapshot: Optional[FavoriteSnapshotPayload] = None
    note: Optional[str] = None


class FavoriteNoteUpdateRequest(BaseModel):
    note: str = ""

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
WEB_DIST_DIR = Path(__file__).resolve().parent.parent / "web" / "dist"


def resolve_frontend_dir() -> Path:
    if (WEB_DIST_DIR / "index.html").exists():
        return WEB_DIST_DIR
    return STATIC_DIR


def create_app(config: Optional[ServerConfig] = None) -> FastAPI:
    cfg = config or ServerConfig.from_env()
    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        if cfg.enable_scheduler:
            if cfg.intraday_push_hour >= 0:
                scheduler.add_job(
                    func=run_fast_daily_snapshot_and_push,
                    trigger=CronTrigger(
                        day_of_week="mon-fri",
                        hour=cfg.intraday_push_hour,
                        minute=cfg.intraday_push_minute,
                        timezone="Asia/Shanghai",
                    ),
                    kwargs={
                        "config": cfg,
                        "send_push": True,
                        "force_push": False,
                        "push_slot": "intraday",
                    },
                    id="daily_intraday_push",
                    replace_existing=True,
                    misfire_grace_time=1800,
                )
            scheduler.add_job(
                func=run_fast_daily_snapshot_and_push,
                trigger=CronTrigger(
                    day_of_week="mon-fri",
                    hour=cfg.daily_push_hour,
                    minute=cfg.daily_push_minute,
                    timezone="Asia/Shanghai",
                ),
                kwargs={
                    "config": cfg,
                    "send_push": cfg.enable_close_push,
                    "force_push": False,
                    "push_slot": "close",
                },
                id="daily_close_push",
                replace_existing=True,
                misfire_grace_time=1800,
            )
            scheduler.add_job(
                func=run_evening_recheck,
                trigger=CronTrigger(
                    day_of_week="mon-fri",
                    hour=cfg.daily_verify_hour,
                    minute=cfg.daily_verify_minute,
                    timezone="Asia/Shanghai",
                ),
                kwargs={"config": cfg},
                id="daily_evening_recheck",
                replace_existing=True,
                misfire_grace_time=3600,
            )
            scheduler.start()
            intraday_desc = (
                f"{cfg.intraday_push_hour:02d}:{cfg.intraday_push_minute:02d}"
                if cfg.intraday_push_hour >= 0
                else "disabled"
            )
            close_mode = (
                f"push >{cfg.drop_threshold_pct:g}%"
                if cfg.enable_close_push
                else "silent"
            )
            logger.info(
                "Scheduler started (Asia/Shanghai): intraday %s (>%g%%), close %02d:%02d (%s), verify %02d:%02d",
                intraday_desc,
                cfg.drop_threshold_pct,
                cfg.daily_push_hour,
                cfg.daily_push_minute,
                close_mode,
                cfg.daily_verify_hour,
                cfg.daily_verify_minute,
            )
        yield
        if scheduler.running:
            scheduler.shutdown(wait=False)

    app = FastAPI(title="超跌主板 · 微信推送与复盘服务", lifespan=lifespan)

    def verify_access(
        token: Optional[str] = Query(default=None),
        x_access_token: Optional[str] = Header(default=None),
    ) -> None:
        if not cfg.access_token:
            return
        candidate = token or x_access_token or ""
        if not hmac.compare_digest(candidate, cfg.access_token):
            raise HTTPException(status_code=401, detail="Invalid or missing access token")

    def read_manifest() -> Dict[str, object]:
        manifest_file = cfg.data_dir / "manifest.json"
        if not manifest_file.exists():
            return {
                "schemaVersion": 1,
                "dropThresholdPct": cfg.effective_storage_floor,
                "latestDate": "",
                "windowStartDate": "",
                "tradingDates": [],
                "months": {},
            }
        return json.loads(manifest_file.read_text(encoding="utf-8"))

    def resolve_query_threshold(threshold: Optional[float]) -> float:
        if threshold is None:
            return cfg.drop_threshold_pct
        floor = cfg.effective_storage_floor
        val = round(abs(float(threshold)), 2)
        if val < floor or val > 20.0:
            raise HTTPException(
                status_code=400,
                detail=f"threshold must be between {floor:g} and 20",
            )
        return val

    @app.get("/health")
    def health() -> Dict[str, object]:
        manifest = read_manifest()
        return {
            "status": "ok",
            "pushThresholdPct": cfg.drop_threshold_pct,
            "storageFloorPct": cfg.effective_storage_floor,
            "latestDate": manifest.get("latestDate", ""),
            "tradingDays": len(manifest.get("tradingDates", [])),
        }

    @app.get("/wecom/callback", response_class=PlainTextResponse)
    def wecom_callback_verify(
        msg_signature: str = Query(...),
        timestamp: str = Query(...),
        nonce: str = Query(...),
        echostr: str = Query(...),
    ) -> PlainTextResponse:
        if not cfg.wecom_callback_token or not cfg.wecom_encoding_aes_key:
            raise HTTPException(
                status_code=503,
                detail="WECOM_CALLBACK_TOKEN and WECOM_ENCODING_AES_KEY are not configured",
            )
        try:
            plain = verify_and_decrypt_wecom_echostr(
                token=cfg.wecom_callback_token,
                encoding_aes_key=cfg.wecom_encoding_aes_key,
                corp_id=cfg.wecom_corp_id,
                msg_signature=msg_signature,
                timestamp=timestamp,
                nonce=nonce,
                echostr=echostr,
            )
        except Exception as exc:
            logger.warning("WeCom callback verification failed: %s", exc)
            raise HTTPException(status_code=403, detail="Invalid WeCom callback signature") from exc
        return PlainTextResponse(content=plain)

    @app.post("/wecom/callback", response_class=PlainTextResponse)
    def wecom_callback_event() -> PlainTextResponse:
        return PlainTextResponse(content="success")

    frontend_dir = resolve_frontend_dir()

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(verify_access)])
    def review_page() -> FileResponse:
        index_file = frontend_dir / "index.html"
        if not index_file.exists():
            raise HTTPException(
                status_code=503,
                detail="Frontend bundle not built. Run 'cd web && npm run build'.",
            )
        return FileResponse(index_file)

    days_cache: Dict[str, object] = {"sig": None, "days": {}, "focusCounts": {}}
    focus_hist_cache: Dict[tuple, List[Dict[str, object]]] = {}

    def _compute_data_signature() -> tuple:
        manifest_file = cfg.data_dir / "manifest.json"
        if manifest_file.exists():
            mstat = manifest_file.stat()
            manifest_sig = (mstat.st_mtime_ns, mstat.st_size)
        else:
            manifest_sig = (0, 0)
        months_dir = cfg.data_dir / "months"
        if months_dir.exists():
            month_stats = tuple(
                (p.name, p.stat().st_mtime_ns, p.stat().st_size)
                for p in sorted(months_dir.glob("*.json"))
            )
        else:
            month_stats = ()
        return (manifest_sig, month_stats)

    def get_days_data_cached() -> tuple[Dict[str, List[Dict[str, object]]], tuple]:
        sig = _compute_data_signature()
        if sig != days_cache["sig"]:
            days_cache["days"] = load_existing_data(cfg.data_dir)
            days_cache["sig"] = sig
            days_cache["focusCounts"] = {}
            focus_hist_cache.clear()
        return days_cache["days"], sig  # type: ignore[return-value]

    def get_focus_day_counts_cached(
        days_data: Dict[str, List[Dict[str, object]]],
        threshold_pct: float,
        min_days: int,
    ) -> Dict[str, int]:
        key = (threshold_pct, min_days)
        cache_map: Dict[tuple, Dict[str, int]] = days_cache["focusCounts"]  # type: ignore[assignment]
        if key not in cache_map:
            cache_map[key] = count_consecutive_drops_by_date(
                days_data,
                threshold_pct=threshold_pct,
                min_consecutive_days=min_days,
            )
        return cache_map[key]

    @app.get("/api/manifest", dependencies=[Depends(verify_access)])
    def api_manifest(
        threshold: Optional[float] = Query(default=None),
    ) -> Dict[str, object]:
        active_threshold = resolve_query_threshold(threshold)
        manifest = read_manifest()
        days_data, _ = get_days_data_cached()
        counts = count_days_for_threshold(days_data, active_threshold)
        return {
            **manifest,
            "defaultThresholdPct": cfg.drop_threshold_pct,
            "minThresholdPct": cfg.effective_storage_floor,
            "activeThresholdPct": active_threshold,
            "dayCounts": counts,
        }

    fin_cache: Dict[str, object] = {"sig": None, "quarters": {}, "cumulative": {}}

    def get_financials_maps() -> tuple[Dict[str, List[Dict[str, object]]], Dict[str, List[Dict[str, object]]], tuple]:
        path = financials_path(cfg.data_dir)
        if not path.exists():
            return {}, {}, (0, 0)
        st = path.stat()
        sig = (st.st_mtime_ns, st.st_size)
        if sig != fin_cache["sig"]:
            store = load_financials_store(cfg.data_dir)
            quarters = store.get("quarters") or {}
            cumulative = store.get("cumulative")
            if not cumulative and store.get("raw"):
                cumulative = build_cumulative_map_from_raw(store.get("raw") or {})  # type: ignore[arg-type]
            fin_cache["quarters"] = quarters
            fin_cache["cumulative"] = cumulative or {}
            fin_cache["sig"] = sig
        return (
            fin_cache["quarters"],  # type: ignore[return-value]
            fin_cache["cumulative"],  # type: ignore[return-value]
            sig,
        )

    def _risk_cache_signature() -> tuple:
        rc_path = cfg.data_dir / RISK_CACHE_FILENAME
        if not rc_path.exists():
            return (0, 0)
        st = rc_path.stat()
        return (st.st_mtime_ns, st.st_size)

    def _performance_sort_key(stock: Dict[str, object]) -> tuple:
        latest = stock.get("latestQuarter")
        status_rank_map = {"growth": 3, "profit_down": 2, "loss": 0}
        if isinstance(latest, dict):
            latest_rank = status_rank_map.get(str(latest.get("status", "")), 1)
            raw_yoy = latest.get("yoyPct")
            latest_yoy = float(raw_yoy) if raw_yoy is not None else -1e9
        else:
            latest_rank = 1
            latest_yoy = -1e9

        quarters = stock.get("quarters") or []
        growth_count = sum(
            1 for q in quarters if isinstance(q, dict) and q.get("status") == "growth"
        )
        loss_count = sum(
            1 for q in quarters if isinstance(q, dict) and q.get("status") == "loss"
        )
        return (
            -latest_rank,
            -growth_count,
            loss_count,
            -latest_yoy,
            -int(stock.get("consecutiveDropDays", 1)),
            float(stock.get("pctChg", 0.0)),
            str(stock.get("code", "")),
        )

    @app.get("/api/days/{trade_date}", dependencies=[Depends(verify_access)])
    def api_day(
        trade_date: str,
        threshold: Optional[float] = Query(default=None),
    ) -> Dict[str, object]:
        active_threshold = resolve_query_threshold(threshold)
        days_data, _ = get_days_data_cached()
        if trade_date not in days_data:
            raise HTTPException(status_code=404, detail=f"No trading record for {trade_date}")

        stocks: List[Dict[str, object]] = filter_day_for_threshold(
            days_data,
            trade_date,
            active_threshold,
        )
        quarters_map, cumulative_map, _ = get_financials_maps()
        stocks = attach_financials_to_stocks(
            stocks,
            quarters_map,
            trade_date,
            cumulative_by_code=cumulative_map,
        )
        latest_date = max(days_data.keys())
        stocks = attach_risk_notices_to_stocks(
            stocks,
            trade_date=trade_date,
            data_dir=cfg.data_dir,
            include_post_close=(trade_date == latest_date),
        )
        return {
            "date": trade_date,
            "thresholdPct": active_threshold,
            "total": len(stocks),
            "consecutiveCount": sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2),
            "oneLineCount": sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False))),
            "riskCount": sum(1 for s in stocks if s.get("riskNotices")),
            "stocks": stocks,
        }

    @app.get("/api/focus", dependencies=[Depends(verify_access)])
    def api_focus(
        date: Optional[str] = Query(default=None),
        threshold: float = Query(default=6.0),
        min_days: int = Query(default=2, ge=2, le=10),
        include_dates: bool = Query(default=False),
    ) -> Dict[str, object]:
        active_threshold = resolve_query_threshold(threshold)
        days_data, data_sig = get_days_data_cached()
        if not days_data:
            empty_resp: Dict[str, object] = {
                "date": "",
                "latestDate": "",
                "thresholdPct": active_threshold,
                "minConsecutiveDays": min_days,
                "total": 0,
                "stocks": [],
            }
            if include_dates:
                empty_resp["tradingDates"] = []
                empty_resp["dayCounts"] = {}
            return empty_resp

        sorted_dates = sorted(days_data.keys())
        latest_date = sorted_dates[-1]
        target_date = (date or "").strip() or latest_date
        if target_date not in days_data:
            raise HTTPException(status_code=404, detail=f"No trading record for {target_date}")

        quarters_map, cumulative_map, fin_sig = get_financials_maps()
        is_historical = target_date < latest_date
        hist_key = (
            data_sig,
            fin_sig,
            _risk_cache_signature(),
            target_date,
            active_threshold,
            min_days,
        )

        if is_historical and hist_key in focus_hist_cache:
            stocks = focus_hist_cache[hist_key]
        else:
            candidates = filter_consecutive_drops_with_events(
                days_data,
                trade_date=target_date,
                threshold_pct=active_threshold,
                min_consecutive_days=min_days,
            )
            raw_count = len(candidates)
            if candidates:
                stocks = attach_financials_to_stocks(
                    candidates,
                    quarters_map,
                    target_date,
                    cumulative_by_code=cumulative_map,
                )
                stocks = attach_risk_notices_to_stocks(
                    stocks,
                    trade_date=target_date,
                    data_dir=cfg.data_dir,
                    include_post_close=(target_date == latest_date),
                )
                stocks = [s for s in stocks if not has_delisting_risk(s)]
                stocks.sort(key=_performance_sort_key)
            else:
                stocks = []

            save_focus_count(
                cfg.data_dir,
                target_date,
                count=len(stocks),
                raw_count=raw_count,
                threshold_pct=active_threshold,
                min_days=min_days,
            )

            if is_historical:
                if len(focus_hist_cache) >= 64:
                    focus_hist_cache.clear()
                # Re-read risk cache signature after fetch so future hits remain strictly consistent
                final_hist_key = (
                    data_sig,
                    fin_sig,
                    _risk_cache_signature(),
                    target_date,
                    active_threshold,
                    min_days,
                )
                focus_hist_cache[final_hist_key] = stocks

        resp: Dict[str, object] = {
            "date": target_date,
            "latestDate": latest_date,
            "thresholdPct": active_threshold,
            "minConsecutiveDays": min_days,
            "total": len(stocks),
            "stocks": stocks,
        }
        if include_dates:
            resp["tradingDates"] = list(reversed(sorted_dates))
            raw_day_counts = get_focus_day_counts_cached(days_data, active_threshold, min_days)
            exact_day_counts = resolve_exact_day_counts(
                cfg.data_dir,
                raw_day_counts,
                threshold_pct=active_threshold,
                min_days=min_days,
            )
            exact_day_counts[target_date] = len(stocks)
            resp["dayCounts"] = exact_day_counts
        return resp

    @app.get("/api/notices/{art_code}", dependencies=[Depends(verify_access)])
    def api_notice_detail(
        art_code: str,
        code: str = Query(default=""),
    ) -> Dict[str, object]:
        clean_art = art_code.strip()
        if not EASTMONEY_ART_CODE_RE.match(clean_art):
            raise HTTPException(status_code=400, detail="Invalid notice art_code")
        try:
            return fetch_notice_detail(clean_art, code=code.strip())
        except Exception as exc:
            logger.warning("Failed loading notice detail %s: %s", clean_art, exc)
            return {
                "artCode": clean_art,
                "title": "",
                "noticeDate": "",
                "stockName": "",
                "paragraphs": [],
                "pdfUrl": notice_detail_url(code.strip() or "000000", clean_art),
                "pageCount": 0,
                "truncated": False,
                "error": "正文加载失败，可稍后重试或用浏览器打开 PDF",
            }

    @app.get("/api/favorites", dependencies=[Depends(verify_access)])
    def api_list_favorites(
        include_details: bool = Query(default=True),
    ) -> Dict[str, object]:
        items = load_favorites(cfg.data_dir)
        manifest = read_manifest()
        as_of_date = str(manifest.get("latestDate") or "").strip() or datetime.now(CST).date().isoformat()

        if include_details and items:
            quarters_map, cumulative_map, _ = get_financials_maps()
            items = attach_financials_to_stocks(
                items,
                quarters_map,
                as_of_date,
                cumulative_by_code=cumulative_map,
            )
            items = attach_risk_notices_to_stocks(
                items,
                trade_date=as_of_date,
                data_dir=cfg.data_dir,
                include_post_close=True,
            )
            live_quotes = fetch_realtime_quotes(
                [(str(it.get("exchange", "")), str(it.get("code", ""))) for it in items]
            )
            for it in items:
                code = str(it.get("code", ""))
                q = live_quotes.get(code)
                if not q:
                    continue
                quote_entry = dict(q)
                snap = it.get("snapshot")
                snap_close = (
                    float(snap["close"])
                    if isinstance(snap, dict) and snap.get("close") is not None
                    else 0.0
                )
                live_price = float(quote_entry["price"])
                if snap_close > 0 and live_price > 0:
                    quote_entry["sinceAddedPct"] = round(
                        (live_price - snap_close) / snap_close * 100.0, 2
                    )
                it["liveQuote"] = quote_entry

        return {
            "asOfDate": as_of_date,
            "total": len(items),
            "items": items,
        }

    @app.post("/api/favorites", dependencies=[Depends(verify_access)])
    def api_upsert_favorite(body: FavoriteCreateRequest) -> Dict[str, object]:
        manifest = read_manifest()
        default_date = str(manifest.get("latestDate") or "").strip() or datetime.now(CST).date().isoformat()
        snapshot_dict = body.snapshot.model_dump(exclude_none=True) if body.snapshot else None
        try:
            item, total = upsert_favorite(
                cfg.data_dir,
                code=body.code,
                name=body.name,
                exchange=body.exchange,
                added_date=body.addedDate or default_date,
                snapshot=snapshot_dict,
                note=body.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "status": "ok",
            "item": item,
            "total": total,
        }

    @app.patch("/api/favorites/{code}", dependencies=[Depends(verify_access)])
    def api_update_favorite_note(
        code: str,
        body: FavoriteNoteUpdateRequest,
    ) -> Dict[str, object]:
        try:
            item = update_favorite_note(cfg.data_dir, code=code, note=body.note)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail=f"Favorite {code} not found")
        return {
            "status": "ok",
            "item": item,
        }

    @app.delete("/api/favorites/{code}", dependencies=[Depends(verify_access)])
    def api_delete_favorite(code: str) -> Dict[str, object]:
        try:
            deleted, total = delete_favorite(cfg.data_dir, code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "status": "ok",
            "code": code.strip(),
            "deleted": deleted,
            "total": total,
        }

    @app.post("/api/trigger-today", dependencies=[Depends(verify_access)])
    def api_trigger_today(
        push: bool = Query(default=False),
        force_push: bool = Query(default=False),
        ignore_date_mismatch: bool = Query(default=False),
    ) -> Dict[str, object]:
        result = run_fast_daily_snapshot_and_push(
            config=cfg,
            send_push=push,
            force_push=force_push,
            ignore_date_mismatch=ignore_date_mismatch,
        )
        trade_date = str(result.get("tradeDate") or "")
        if trade_date:
            invalidate_risk_cache_for_date(cfg.data_dir, trade_date)
        return result

    static_assets_dir = frontend_dir / "static"
    if static_assets_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_assets_dir)), name="static")

    if cfg.data_dir.exists():
        app.mount("/data", StaticFiles(directory=str(cfg.data_dir)), name="data")

    return app


app = create_app()
