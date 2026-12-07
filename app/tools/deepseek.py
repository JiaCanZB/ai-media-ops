"""中枢 AI 工具 3：DeepSeek —— 与 GrokBot、Muse 平级的全栈 AI 工具。"""
from __future__ import annotations

from app.config import SETTINGS
from app.tools.base import BaseHubTool, ToolResult, post_openai_compatible


class DeepSeekTool(BaseHubTool):
    name = "deepseek"

    def available(self) -> bool:
        return bool(SETTINGS.deepseek_api_key and SETTINGS.deepseek_model)

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        if not self.available():
            raise RuntimeError("DeepSeek 未配置 DEEPSEEK_API_KEY 或 DEEPSEEK_MODEL")
        extra = {"thinking": {"type": "enabled"}} if SETTINGS.deepseek_thinking else None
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
        )
