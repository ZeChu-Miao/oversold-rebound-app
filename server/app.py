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
    attach_risk_notices_to_stocks,
    fetch_notice_detail,
    invalidate_risk_cache_for_date,
    notice_detail_url,
)
from pipeline.src.storage import (
    count_days_for_threshold,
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

    @app.get("/api/manifest", dependencies=[Depends(verify_access)])
    def api_manifest(
        threshold: Optional[float] = Query(default=None),
    ) -> Dict[str, object]:
        active_threshold = resolve_query_threshold(threshold)
        manifest = read_manifest()
        days_data = load_existing_data(cfg.data_dir)
        counts = count_days_for_threshold(days_data, active_threshold)
        return {
            **manifest,
            "defaultThresholdPct": cfg.drop_threshold_pct,
            "minThresholdPct": cfg.effective_storage_floor,
            "activeThresholdPct": active_threshold,
            "dayCounts": counts,
        }

    fin_cache: Dict[str, object] = {"mtime": -1.0, "quarters": {}, "cumulative": {}}

    def get_financials_maps() -> tuple[Dict[str, List[Dict[str, object]]], Dict[str, List[Dict[str, object]]]]:
        path = financials_path(cfg.data_dir)
        if not path.exists():
            return {}, {}
        mtime = path.stat().st_mtime
        if mtime != fin_cache["mtime"]:
            store = load_financials_store(cfg.data_dir)
            quarters = store.get("quarters") or {}
            cumulative = store.get("cumulative")
            if not cumulative and store.get("raw"):
                cumulative = build_cumulative_map_from_raw(store.get("raw") or {})  # type: ignore[arg-type]
            fin_cache["quarters"] = quarters
            fin_cache["cumulative"] = cumulative or {}
            fin_cache["mtime"] = mtime
        return (
            fin_cache["quarters"],  # type: ignore[return-value]
            fin_cache["cumulative"],  # type: ignore[return-value]
        )

    @app.get("/api/days/{trade_date}", dependencies=[Depends(verify_access)])
    def api_day(
        trade_date: str,
        threshold: Optional[float] = Query(default=None),
    ) -> Dict[str, object]:
        active_threshold = resolve_query_threshold(threshold)
        days_data = load_existing_data(cfg.data_dir)
        if trade_date not in days_data:
            raise HTTPException(status_code=404, detail=f"No trading record for {trade_date}")

        stocks: List[Dict[str, object]] = filter_day_for_threshold(
            days_data,
            trade_date,
            active_threshold,
        )
        quarters_map, cumulative_map = get_financials_maps()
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
            quarters_map, cumulative_map = get_financials_maps()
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
