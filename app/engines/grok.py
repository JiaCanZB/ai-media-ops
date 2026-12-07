"""Grok 引擎（xAI OpenAI 兼容接口）：负责生成与判断侧。"""
from __future__ import annotations

from app.config import SETTINGS
from app.engines.base import BaseEngine, EngineResult, extract_json


class GrokEngine(BaseEngine):
    name = "grok"

    def available(self) -> bool:
        return bool(SETTINGS.grok_api_key and SETTINGS.grok_model)

    def generate_json(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> EngineResult:
        if not self.available():
            raise RuntimeError("Grok 引擎未配置 GROK_API_KEY 或 GROK_MODEL")

        import httpx  # 延迟导入：无依赖模式下不影响测试与 Mock 演示

        url = SETTINGS.grok_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {SETTINGS.grok_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": SETTINGS.grok_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3 if step in {"score", "qc", "report", "learn"} else 0.7,
            "response_format": {"type": "json_object"},
        }
        resp = httpx.post(url, headers=headers, json=payload, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        raw = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        tokens_in = int(usage.get("prompt_tokens", 0))
        tokens_out = int(usage.get("completion_tokens", 0))
        cost_cny = (
            (tokens_in / 1000.0) * SETTINGS.grok_price_in_per_1k
            + (tokens_out / 1000.0) * SETTINGS.grok_price_out_per_1k
        )
        data = extract_json(raw)
        return EngineResult(
            data=data,
            raw=raw,
            engine=self.name,
            model=SETTINGS.grok_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_cny=round(cost_cny, 6),
        )
