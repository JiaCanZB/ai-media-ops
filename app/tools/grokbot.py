"""中枢 AI 工具 1：GrokBot —— 覆盖选题/创作/质检/复盘/进化全链路能力。"""
from __future__ import annotations

from app.config import SETTINGS
from app.tools.base import BaseHubTool, ToolResult, post_openai_compatible, remote_cost_bound


class GrokBotTool(BaseHubTool):
    name = "grokbot"

    def quote_remote_cost(self, system: str, user: str) -> float | None:
        return remote_cost_bound(
            system, user, SETTINGS.grokbot_max_tokens,
            SETTINGS.grokbot_price_in_per_1k, SETTINGS.grokbot_price_out_per_1k,
        )

    def available(self) -> bool:
        return bool(SETTINGS.grokbot_api_key and SETTINGS.grokbot_model and self.quote_remote_cost("", ""))

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        if not self.available():
            raise RuntimeError("GrokBot 的密钥、模型、费率或输出上限未配置或无效")
        return post_openai_compatible(
            base_url=SETTINGS.grokbot_base_url,
            api_key=SETTINGS.grokbot_api_key,
            model=SETTINGS.grokbot_model,
            system=system,
            user=user,
            step=step,
            tool_name=self.name,
            price_in_per_1k=SETTINGS.grokbot_price_in_per_1k,
            price_out_per_1k=SETTINGS.grokbot_price_out_per_1k,
            extra_payload={"max_tokens": SETTINGS.grokbot_max_tokens},
        )
