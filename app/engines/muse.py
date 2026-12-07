"""Muse 引擎：负责记忆沉淀与自进化提案（产出永远是待人工批准的提案）。"""
from __future__ import annotations

from app.config import SETTINGS
from app.engines.base import BaseEngine, EngineResult, extract_json
from app.engines.grok import GrokEngine
from app.engines.mock import MockEngine


class MuseEngine(BaseEngine):
    name = "muse"

    def external_configured(self) -> bool:
        return bool(SETTINGS.muse_base_url and SETTINGS.muse_api_key)

    def call_external(self, step: str, system: str, user: str, context: dict | None = None) -> EngineResult:
        """外部 Muse 服务适配位：接口路径与字段需按你实际部署的服务文档对齐后再启用。"""
        import httpx  # 延迟导入

        url = SETTINGS.muse_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {SETTINGS.muse_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": SETTINGS.muse_model or "muse-default",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3,
        }
        resp = httpx.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        raw = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        return EngineResult(
            data=extract_json(raw),
            raw=raw,
            engine=self.name,
            model=SETTINGS.muse_model or "muse-external",
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
        )

    def generate_json(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> EngineResult:
        if self.external_configured():
            return self.call_external(step, system, user, context=context)

        # 本地模式：有 Grok 密钥则复用 Grok，否则回退确定性 Mock
        grok = GrokEngine()
        if grok.available():
            res = grok.generate_json(step, system, user, context=context)
            res.engine = "muse(local-grok)"
            return res

        res = MockEngine().generate_json(step, system, user, context=context)
        res.engine = "muse(local-mock)"
        return res
