from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from pipeline.src.screener import DEFAULT_DROP_THRESHOLD_PCT


def _strategy_config_path(data_dir: Path) -> Path:
    return data_dir / ".strategy_config.json"


def load_effective_drop_threshold(config: "ServerConfig") -> float:
    """
    Resolve active drop threshold dynamically:
    1. Runtime override saved in data/.strategy_config.json (updated via API/web UI without restart)
    2. DROP_THRESHOLD_PCT from environment (.env), defaulting to 7.0
    """
    path = _strategy_config_path(config.data_dir)
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            val = float(payload["dropThresholdPct"])
            if 0.1 <= val <= 20.0:
                return round(val, 2)
        except Exception:
            pass
    return round(abs(float(config.drop_threshold_pct)), 2)


def save_drop_threshold_override(data_dir: Path, threshold_pct: float) -> float:
    val = round(abs(float(threshold_pct)), 2)
    if not (0.1 <= val <= 20.0):
        raise ValueError("dropThresholdPct must be between 0.1 and 20.0")
    data_dir.mkdir(parents=True, exist_ok=True)
    _strategy_config_path(data_dir).write_text(
        json.dumps({"dropThresholdPct": val}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return val


@dataclass(frozen=True)
class ServerConfig:
    data_dir: Path
    public_base_url: str
    access_token: str
    drop_threshold_pct: float
    # WeCom self-built app (visible in personal WeChat via 微信插件 / 微工作台)
    wecom_corp_id: str
    wecom_agent_id: str
    wecom_secret: str
    wecom_to_user: str
    wecom_callback_token: str
    wecom_encoding_aes_key: str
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
            drop_threshold_pct=abs(
                float(os.environ.get("DROP_THRESHOLD_PCT", str(DEFAULT_DROP_THRESHOLD_PCT)))
            ),
            wecom_corp_id=os.environ.get("WECOM_CORP_ID", "").strip(),
            wecom_agent_id=os.environ.get("WECOM_AGENT_ID", "").strip(),
            wecom_secret=os.environ.get("WECOM_SECRET", "").strip(),
            wecom_to_user=os.environ.get("WECOM_TO_USER", "@all").strip() or "@all",
            wecom_callback_token=os.environ.get("WECOM_CALLBACK_TOKEN", "").strip(),
            wecom_encoding_aes_key=os.environ.get("WECOM_ENCODING_AES_KEY", "").strip(),
            daily_push_hour=int(os.environ.get("DAILY_PUSH_HOUR", "15")),
            daily_push_minute=int(os.environ.get("DAILY_PUSH_MINUTE", "15")),
            daily_verify_hour=int(os.environ.get("DAILY_VERIFY_HOUR", "18")),
            daily_verify_minute=int(os.environ.get("DAILY_VERIFY_MINUTE", "30")),
            baostock_workers=int(os.environ.get("BAOSTOCK_WORKERS", "8")),
            enable_scheduler=os.environ.get("ENABLE_SCHEDULER", "true").lower() != "false",
        )
