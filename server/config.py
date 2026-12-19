from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from pipeline.src.screener import DEFAULT_DROP_THRESHOLD_PCT

DEFAULT_STORAGE_MIN_DROP_PCT = 5.0


@dataclass(frozen=True)
class ServerConfig:
    data_dir: Path
    public_base_url: str
    access_token: str
    # Default threshold for daily WeChat push (e.g. 7.0 -> drop > 7%)
    drop_threshold_pct: float
    # Lower storage floor so the review webpage can freely slice any threshold >= this floor (e.g. 5% ~ 10%)
    storage_min_drop_pct: float
    # WeCom self-built app (visible in personal WeChat via 微信插件 / 微工作台)
    wecom_corp_id: str
    wecom_agent_id: str
    wecom_secret: str
    wecom_to_user: str
    wecom_callback_token: str
    wecom_encoding_aes_key: str
    # Schedule settings (Asia/Shanghai)
    intraday_push_hour: int
    intraday_push_minute: int
    daily_push_hour: int
    daily_push_minute: int
    daily_verify_hour: int
    daily_verify_minute: int
    baostock_workers: int
    enable_scheduler: bool
    enable_close_push: bool = False

    @property
    def effective_storage_floor(self) -> float:
        return round(min(abs(self.storage_min_drop_pct), abs(self.drop_threshold_pct)), 2)

    @property
    def review_page_url(self) -> str:
        base = self.public_base_url.strip().rstrip("/")
        if not base:
            return ""
        if self.access_token:
            return f"{base}/?token={self.access_token}"
        return f"{base}/"

    @classmethod
    def from_env(cls) -> "ServerConfig":
        drop_pct = abs(float(os.environ.get("DROP_THRESHOLD_PCT", str(DEFAULT_DROP_THRESHOLD_PCT))))
        storage_min = abs(
            float(os.environ.get("STORAGE_MIN_DROP_PCT", str(DEFAULT_STORAGE_MIN_DROP_PCT)))
        )
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "data")),
            public_base_url=os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
            access_token=os.environ.get("ACCESS_TOKEN", "").strip(),
            drop_threshold_pct=round(drop_pct, 2),
            storage_min_drop_pct=round(min(storage_min, drop_pct), 2),
            wecom_corp_id=os.environ.get("WECOM_CORP_ID", "").strip(),
            wecom_agent_id=os.environ.get("WECOM_AGENT_ID", "").strip(),
            wecom_secret=os.environ.get("WECOM_SECRET", "").strip(),
            wecom_to_user=os.environ.get("WECOM_TO_USER", "@all").strip() or "@all",
            wecom_callback_token=os.environ.get("WECOM_CALLBACK_TOKEN", "").strip(),
            wecom_encoding_aes_key=os.environ.get("WECOM_ENCODING_AES_KEY", "").strip(),
            intraday_push_hour=int(os.environ.get("INTRADAY_PUSH_HOUR", "14")),
            intraday_push_minute=int(os.environ.get("INTRADAY_PUSH_MINUTE", "30")),
            daily_push_hour=int(os.environ.get("DAILY_PUSH_HOUR", "15")),
            daily_push_minute=int(os.environ.get("DAILY_PUSH_MINUTE", "5")),
            daily_verify_hour=int(os.environ.get("DAILY_VERIFY_HOUR", "18")),
            daily_verify_minute=int(os.environ.get("DAILY_VERIFY_MINUTE", "30")),
            baostock_workers=int(os.environ.get("BAOSTOCK_WORKERS", "8")),
            enable_scheduler=os.environ.get("ENABLE_SCHEDULER", "true").lower() != "false",
            enable_close_push=os.environ.get("ENABLE_CLOSE_PUSH", "false").lower() == "true",
        )
