from __future__ import annotations

import hmac
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from pipeline.src.storage import load_existing_data

from .config import (
    ServerConfig,
    load_effective_drop_threshold,
    save_drop_threshold_override,
)
from .jobs import (
    run_authoritative_daily_verify,
    run_fast_daily_snapshot_and_push,
    run_full_backfill,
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
            scheduler.add_job(
                func=run_fast_daily_snapshot_and_push,
                trigger=CronTrigger(
                    day_of_week="mon-fri",
                    hour=cfg.daily_push_hour,
                    minute=cfg.daily_push_minute,
                    timezone="Asia/Shanghai",
                ),
                kwargs={"config": cfg, "send_push": True, "force_push": False},
                id="daily_fast_push",
                replace_existing=True,
                misfire_grace_time=1800,
            )
            scheduler.add_job(
                func=run_authoritative_daily_verify,
                trigger=CronTrigger(
                    day_of_week="mon-fri",
                    hour=cfg.daily_verify_hour,
                    minute=cfg.daily_verify_minute,
                    timezone="Asia/Shanghai",
                ),
                kwargs={"config": cfg},
                id="daily_authoritative_verify",
                replace_existing=True,
                misfire_grace_time=3600,
            )
            scheduler.start()
            logger.info(
                "Scheduler started (Asia/Shanghai): daily push %02d:%02d, verify %02d:%02d",
                cfg.daily_push_hour,
                cfg.daily_push_minute,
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
                "latestDate": "",
                "windowStartDate": "",
                "tradingDates": [],
                "months": {},
            }
        return json.loads(manifest_file.read_text(encoding="utf-8"))

    @app.get("/health")
    def health() -> Dict[str, object]:
        manifest = read_manifest()
        return {
            "status": "ok",
            "dropThresholdPct": load_effective_drop_threshold(cfg),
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
    def api_manifest() -> Dict[str, object]:
        manifest = read_manifest()
        days_data = load_existing_data(cfg.data_dir)
        counts = {d: len(items) for d, items in days_data.items()}
        return {
            **manifest,
            "dropThresholdPct": load_effective_drop_threshold(cfg),
            "dayCounts": counts,
        }

    @app.post("/api/config/threshold", dependencies=[Depends(verify_access)])
    def api_update_threshold(
        value: float = Query(..., ge=0.1, le=20.0),
        rebuild_history: bool = Query(default=False),
    ) -> Dict[str, object]:
        saved = save_drop_threshold_override(cfg.data_dir, value)
        if rebuild_history:
            threading.Thread(
                target=run_full_backfill,
                args=(cfg,),
                daemon=True,
                name="threshold-backfill",
            ).start()
        return {
            "status": "ok",
            "dropThresholdPct": saved,
            "rebuildingHistory": rebuild_history,
        }

    @app.get("/api/days/{trade_date}", dependencies=[Depends(verify_access)])
    def api_day(trade_date: str) -> Dict[str, object]:
        month_file = cfg.data_dir / "months" / f"{trade_date[:7]}.json"
        if not month_file.exists():
            raise HTTPException(status_code=404, detail=f"No data for {trade_date}")
        payload = json.loads(month_file.read_text(encoding="utf-8"))
        days = payload.get("days", {})
        if trade_date not in days:
            raise HTTPException(status_code=404, detail=f"No trading record for {trade_date}")

        stocks: List[Dict[str, object]] = days[trade_date]
        return {
            "date": trade_date,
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
