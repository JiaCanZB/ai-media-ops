"""中枢 AI 工具 2：Muse —— 与 GrokBot 平级的全栈 AI 工具，覆盖全流程各环节。"""
from __future__ import annotations

from app.config import SETTINGS
from app.tools.base import BaseHubTool, ToolResult, post_openai_compatible, remote_cost_bound


class MuseTool(BaseHubTool):
    name = "muse"

    def quote_remote_cost(self, system: str, user: str) -> float | None:
        return remote_cost_bound(
            system, user, SETTINGS.muse_max_tokens,
            SETTINGS.muse_price_in_per_1k, SETTINGS.muse_price_out_per_1k,
        )

    def available(self) -> bool:
        return bool(SETTINGS.muse_base_url and SETTINGS.muse_api_key and self.quote_remote_cost("", ""))

    def call_external(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        """外部 Muse 服务适配位（OpenMuse / MUSE 等）：接口路径与字段可按实际部署对齐。"""
        return post_openai_compatible(
            base_url=SETTINGS.muse_base_url,
            api_key=SETTINGS.muse_api_key,
            model=SETTINGS.muse_model or "muse-default",
            system=system,
            user=user,
            step=step,
            tool_name=self.name,
            price_in_per_1k=SETTINGS.muse_price_in_per_1k,
            price_out_per_1k=SETTINGS.muse_price_out_per_1k,
            extra_payload={"max_tokens": SETTINGS.muse_max_tokens},
        )

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        if not self.available():
            raise RuntimeError("Muse 的接口、密钥、费率或输出上限未配置或无效")
        return self.call_external(step, system, user, context=context)
