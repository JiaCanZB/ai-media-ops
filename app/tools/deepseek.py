"""中枢 AI 工具 3：DeepSeek —— 与 GrokBot、Muse 平级的全栈 AI 工具。"""
from __future__ import annotations

import math
from urllib.parse import urlsplit

from app.config import SETTINGS
from app.tools.base import BaseHubTool, ToolResult, post_openai_compatible, remote_cost_bound


class DeepSeekTool(BaseHubTool):
    name = "deepseek"

    def quote_remote_cost(self, system: str, user: str) -> float | None:
        return remote_cost_bound(
            system, user, SETTINGS.deepseek_max_tokens,
            SETTINGS.deepseek_price_in_per_1k, SETTINGS.deepseek_price_out_per_1k,
            SETTINGS.deepseek_price_cache_hit_per_1k,
        )

    def available(self) -> bool:
        prices = (SETTINGS.deepseek_price_in_per_1k, SETTINGS.deepseek_price_out_per_1k)
        cache = SETTINGS.deepseek_price_cache_hit_per_1k
        try:
            url = urlsplit(SETTINGS.deepseek_base_url)
            secure_url = url.scheme == "https" and url.hostname and not (
                url.username or url.password or url.query or url.fragment)
        except ValueError:
            return False
        return bool(SETTINGS.deepseek_allow_remote and SETTINGS.deepseek_api_key.strip()
                    and secure_url and SETTINGS.deepseek_model.strip()
                    and 128 <= SETTINGS.deepseek_max_tokens <= 8192
                    and (not SETTINGS.deepseek_thinking or SETTINGS.deepseek_reasoning_effort in {"low", "high", "max"})
                    and all(math.isfinite(p) and p > 0 for p in prices)
                    and math.isfinite(cache) and cache >= 0)

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        if not self.available():
            raise RuntimeError("DeepSeek 未启用远程调用，或模型、费用、输出上限配置无效")
        extra = {"thinking": {"type": "enabled" if SETTINGS.deepseek_thinking else "disabled"},
                 "max_tokens": SETTINGS.deepseek_max_tokens}
        if SETTINGS.deepseek_thinking:
            extra["reasoning_effort"] = SETTINGS.deepseek_reasoning_effort
        return post_openai_compatible(
            base_url=SETTINGS.deepseek_base_url,
            api_key=SETTINGS.deepseek_api_key,
            model=SETTINGS.deepseek_model,
            system=system,
            user=user,
            step=step,
            tool_name=self.name,
            price_in_per_1k=SETTINGS.deepseek_price_in_per_1k,
            price_cache_hit_per_1k=SETTINGS.deepseek_price_cache_hit_per_1k,
            price_out_per_1k=SETTINGS.deepseek_price_out_per_1k,
            extra_payload=extra,
            require_complete_json=True,
        )
