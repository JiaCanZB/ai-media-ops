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


def _float(name: str, default: str, legacy_name: str | None = None) -> float:
    raw = os.getenv(name)
    if raw is None and legacy_name:
        raw = os.getenv(legacy_name)
    if raw is None:
        raw = default
    try:
        return float(raw)
    except ValueError:
        return float(default)


def _int(name: str, default: str) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


def _str(name: str, default: str, legacy_name: str | None = None) -> str:
    val = os.getenv(name)
    if (val is None or val == "") and legacy_name:
        val = os.getenv(legacy_name)
    return val if val is not None else default


@dataclass
class Settings:
    # 存储
    db_path: Path = Path(os.getenv("OPS_DB", str(DATA_DIR / "ops.db")))

    # 中枢三套 AI 工具（GrokBot / Muse / DeepSeek 为平级全栈工具；兼容旧变量 OPS_ENGINE）
    tool: str = _str("OPS_TOOL", "mock", legacy_name="OPS_ENGINE")
    fallback_tool: str = _str("OPS_FALLBACK_TOOL", "mock", legacy_name="OPS_FALLBACK_ENGINE")

    # 工具 1：GrokBot（兼容旧变量 GROK_*）
    grokbot_base_url: str = _str("GROKBOT_BASE_URL", "https://api.x.ai/v1", legacy_name="GROK_BASE_URL")
    grokbot_api_key: str = _str("GROKBOT_API_KEY", "", legacy_name="GROK_API_KEY")
    grokbot_model: str = _str("GROKBOT_MODEL", "", legacy_name="GROK_MODEL")
    grokbot_max_tokens: int = _int("GROKBOT_MAX_TOKENS", "2048")
    grokbot_price_in_per_1k: float = _float("GROKBOT_PRICE_IN_PER_1K", "0", legacy_name="GROK_PRICE_IN_PER_1K")
    grokbot_price_out_per_1k: float = _float("GROKBOT_PRICE_OUT_PER_1K", "0", legacy_name="GROK_PRICE_OUT_PER_1K")

    # 工具 2：Muse
    muse_base_url: str = os.getenv("MUSE_BASE_URL", "")
    muse_api_key: str = os.getenv("MUSE_API_KEY", "")
    muse_model: str = os.getenv("MUSE_MODEL", "")
    muse_max_tokens: int = _int("MUSE_MAX_TOKENS", "2048")
    muse_price_in_per_1k: float = _float("MUSE_PRICE_IN_PER_1K", "0")
    muse_price_out_per_1k: float = _float("MUSE_PRICE_OUT_PER_1K", "0")

    # 工具 3：DeepSeek
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
    deepseek_allow_remote: bool = os.getenv("DEEPSEEK_ALLOW_REMOTE", "0").strip() == "1"
    deepseek_max_tokens: int = _int("DEEPSEEK_MAX_TOKENS", "2048")
    deepseek_reasoning_effort: str = os.getenv("DEEPSEEK_REASONING_EFFORT", "low").strip()
    deepseek_price_in_per_1k: float = _float("DEEPSEEK_PRICE_IN_PER_1K", "0")
    deepseek_price_cache_hit_per_1k: float = _float("DEEPSEEK_PRICE_CACHE_HIT_PER_1K", "0")
    deepseek_price_out_per_1k: float = _float("DEEPSEEK_PRICE_OUT_PER_1K", "0")
    deepseek_thinking: bool = os.getenv("DEEPSEEK_THINKING", "0").strip().lower() in {"1", "true", "yes"}

    # 告警
    notify_webhook: str = os.getenv("NOTIFY_WEBHOOK", "")

    # 中枢与 Super-Agent Watchdog 护栏
    daily_budget_cny: float = _float("DAILY_BUDGET_CNY", "20")
    failure_rate_threshold: float = _float("FAILURE_RATE_THRESHOLD", "0.3")
    backlog_threshold: int = _int("BACKLOG_THRESHOLD", "50")
    circuit_fail_threshold: int = _int("CIRCUIT_FAIL_THRESHOLD", "3")
    circuit_cooldown_sec: int = _int("CIRCUIT_COOLDOWN_SEC", "300")
    retry_base_sec: int = _int("RETRY_BASE_SEC", "30")
    task_timeout_sec: int = _int("TASK_TIMEOUT_SEC", "300")
    scheduler_interval_sec: int = _int("SCHEDULER_INTERVAL_SEC", "60")

    # 向后兼容属性别名
    @property
    def engine(self) -> str:
        return self.tool

    @property
    def fallback_engine(self) -> str:
        return self.fallback_tool

    @property
    def grok_base_url(self) -> str:
        return self.grokbot_base_url

    @property
    def grok_api_key(self) -> str:
        return self.grokbot_api_key

    @property
    def grok_model(self) -> str:
        return self.grokbot_model


SETTINGS = Settings()
