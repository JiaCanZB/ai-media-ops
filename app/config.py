"""全局配置：全部来自环境变量或 .env，代码里不写死密钥、模型名与价格。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
EXPORT_DIR = DATA_DIR / "exports"


def _load_dotenv(path: Path) -> None:
    """极简 .env 解析，避免引入 python-dotenv 依赖。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(ROOT / ".env")


def _float(name: str, default: str) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return float(default)


def _int(name: str, default: str) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


@dataclass
class Settings:
    # 存储
    db_path: Path = Path(os.getenv("OPS_DB", str(DATA_DIR / "ops.db")))

    # 引擎
    engine: str = os.getenv("OPS_ENGINE", "mock")
    fallback_engine: str = os.getenv("OPS_FALLBACK_ENGINE", "mock")

    # Grok（xAI，OpenAI 兼容接口；模型名与价格以官方文档为准）
    grok_base_url: str = os.getenv("GROK_BASE_URL", "https://api.x.ai/v1")
    grok_api_key: str = os.getenv("GROK_API_KEY", "")
    grok_model: str = os.getenv("GROK_MODEL", "")
    grok_price_in_per_1k: float = _float("GROK_PRICE_IN_PER_1K", "0")
    grok_price_out_per_1k: float = _float("GROK_PRICE_OUT_PER_1K", "0")

    # Muse（留空 = 本地模式）
    muse_base_url: str = os.getenv("MUSE_BASE_URL", "")
    muse_api_key: str = os.getenv("MUSE_API_KEY", "")
    muse_model: str = os.getenv("MUSE_MODEL", "")

    # 告警
    notify_webhook: str = os.getenv("NOTIFY_WEBHOOK", "")

    # 中枢护栏
    daily_budget_cny: float = _float("DAILY_BUDGET_CNY", "20")
    failure_rate_threshold: float = _float("FAILURE_RATE_THRESHOLD", "0.3")
    backlog_threshold: int = _int("BACKLOG_THRESHOLD", "50")
    circuit_fail_threshold: int = _int("CIRCUIT_FAIL_THRESHOLD", "3")
    circuit_cooldown_sec: int = _int("CIRCUIT_COOLDOWN_SEC", "300")
    retry_base_sec: int = _int("RETRY_BASE_SEC", "30")
    scheduler_interval_sec: int = _int("SCHEDULER_INTERVAL_SEC", "60")


SETTINGS = Settings()
