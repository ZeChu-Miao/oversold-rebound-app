from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ServerConfig:
    data_dir: Path
    public_base_url: str
    access_token: str
    # Personal WeChat push channels (configure any one or more)
    wecom_corp_id: str
    wecom_agent_id: str
    wecom_secret: str
    wecom_to_user: str
    wecom_callback_token: str
    wecom_encoding_aes_key: str
    pushplus_token: str
    wxpusher_app_token: str
    wxpusher_uid: str
    serverchan_sendkey: str
    # Schedule settings (Asia/Shanghai)
    daily_push_hour: int
    daily_push_minute: int
    daily_verify_hour: int
    daily_verify_minute: int
    baostock_workers: int
    enable_scheduler: bool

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
        return cls(
            data_dir=Path(os.environ.get("DATA_DIR", "data")),
            public_base_url=os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
            access_token=os.environ.get("ACCESS_TOKEN", "").strip(),
            wecom_corp_id=os.environ.get("WECOM_CORP_ID", "").strip(),
            wecom_agent_id=os.environ.get("WECOM_AGENT_ID", "").strip(),
            wecom_secret=os.environ.get("WECOM_SECRET", "").strip(),
            wecom_to_user=os.environ.get("WECOM_TO_USER", "@all").strip() or "@all",
            wecom_callback_token=os.environ.get("WECOM_CALLBACK_TOKEN", "").strip(),
            wecom_encoding_aes_key=os.environ.get("WECOM_ENCODING_AES_KEY", "").strip(),
            pushplus_token=os.environ.get("PUSHPLUS_TOKEN", "").strip(),
            wxpusher_app_token=os.environ.get("WXPUSHER_APP_TOKEN", "").strip(),
            wxpusher_uid=os.environ.get("WXPUSHER_UID", "").strip(),
            serverchan_sendkey=os.environ.get("SERVERCHAN_SENDKEY", "").strip(),
            daily_push_hour=int(os.environ.get("DAILY_PUSH_HOUR", "15")),
            daily_push_minute=int(os.environ.get("DAILY_PUSH_MINUTE", "15")),
            daily_verify_hour=int(os.environ.get("DAILY_VERIFY_HOUR", "18")),
            daily_verify_minute=int(os.environ.get("DAILY_VERIFY_MINUTE", "30")),
            baostock_workers=int(os.environ.get("BAOSTOCK_WORKERS", "8")),
            enable_scheduler=os.environ.get("ENABLE_SCHEDULER", "true").lower() != "false",
        )
