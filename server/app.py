from __future__ import annotations

import hmac
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from pipeline.src.financials import (
    attach_financials_to_stocks,
    financials_path,
    load_financials_store,
)
from pipeline.src.market_cap import (
    attach_float_market_cap,
    float_shares_path,
    load_float_shares_store,
)
from pipeline.src.storage import (
    count_days_for_threshold,
    filter_day_for_threshold,
    load_existing_data,
)

from .config import ServerConfig
from .jobs import (
    run_evening_recheck,
    run_fast_daily_snapshot_and_push,
)
from .wecom_crypto import verify_and_decrypt_wecom_echostr

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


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
                    "send_push": True,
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
            logger.info(
                "Scheduler started (Asia/Shanghai): intraday %s, close %02d:%02d (>%g%%), verify %02d:%02d",
                intraday_desc,
                cfg.daily_push_hour,
                cfg.daily_push_minute,
                cfg.drop_threshold_pct,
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

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(verify_access)])
    def review_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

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

    fin_cache: Dict[str, object] = {"mtime": -1.0, "quarters": {}}
    shares_cache: Dict[str, object] = {"mtime": -1.0, "shares": {}}

    def get_quarters_map() -> Dict[str, List[Dict[str, object]]]:
        path = financials_path(cfg.data_dir)
        if not path.exists():
            return {}
        mtime = path.stat().st_mtime
        if mtime != fin_cache["mtime"]:
            fin_cache["quarters"] = load_financials_store(cfg.data_dir).get("quarters") or {}
            fin_cache["mtime"] = mtime
        return fin_cache["quarters"]  # type: ignore[return-value]

    def get_shares_map() -> Dict[str, float]:
        path = float_shares_path(cfg.data_dir)
        if not path.exists():
            return {}
        mtime = path.stat().st_mtime
        if mtime != shares_cache["mtime"]:
            shares_cache["shares"] = load_float_shares_store(cfg.data_dir).get("shares") or {}
            shares_cache["mtime"] = mtime
        return shares_cache["shares"]  # type: ignore[return-value]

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
        stocks = attach_financials_to_stocks(stocks, get_quarters_map(), trade_date)
        stocks = attach_float_market_cap(stocks, get_shares_map())
        return {
            "date": trade_date,
            "thresholdPct": active_threshold,
            "total": len(stocks),
            "consecutiveCount": sum(1 for s in stocks if int(s.get("consecutiveDropDays", 1)) >= 2),
            "oneLineCount": sum(1 for s in stocks if bool(s.get("isOneLineLimitDown", False))),
            "stocks": stocks,
        }

    @app.post("/api/trigger-today", dependencies=[Depends(verify_access)])
    def api_trigger_today(
        push: bool = Query(default=False),
        force_push: bool = Query(default=False),
        ignore_date_mismatch: bool = Query(default=False),
    ) -> Dict[str, object]:
        return run_fast_daily_snapshot_and_push(
            config=cfg,
            send_push=push,
            force_push=force_push,
            ignore_date_mismatch=ignore_date_mismatch,
        )

    if cfg.data_dir.exists():
        app.mount("/data", StaticFiles(directory=str(cfg.data_dir)), name="data")

    return app


app = create_app()
