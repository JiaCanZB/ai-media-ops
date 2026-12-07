"""中枢 AI 工具 1：GrokBot —— 覆盖选题/创作/质检/复盘/进化全链路能力。"""
from __future__ import annotations

from app.config import SETTINGS
from app.tools.base import BaseHubTool, ToolResult, post_openai_compatible


class GrokBotTool(BaseHubTool):
    name = "grokbot"

    def available(self) -> bool:
        return bool(SETTINGS.grokbot_api_key and SETTINGS.grokbot_model)

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        if not self.available():
            raise RuntimeError("GrokBot 未配置 GROKBOT_API_KEY 或 GROKBOT_MODEL")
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
        )
