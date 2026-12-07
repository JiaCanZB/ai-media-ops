"""中枢 AI 工具抽象契约：所有接入中枢的 AI 工具（GrokBot / Muse / Mock）均需支持全流程能力。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

SUPPORTED_STEPS = ("score", "write", "qc", "report", "analyze", "learn")


@dataclass
class ToolResult:
    data: dict
    raw: str
    tool: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_cny: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    # 兼容旧命名
    @property
    def engine(self) -> str:
        return self.tool


def extract_json(text: str) -> dict:
    """从工具响应中提取 JSON 对象（兼容 ```json ... ``` 代码块）。"""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"AI 工具返回无法解析为 JSON：{exc}; preview={cleaned[:160]!r}") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"AI 工具返回必须是 JSON 对象，实际为 {type(obj).__name__}")
    return obj


def post_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system: str,
    user: str,
    step: str,
    tool_name: str,
    price_in_per_1k: float = 0.0,
    price_out_per_1k: float = 0.0,
) -> ToolResult:
    """统一 OpenAI 兼容协议调用封装，供 GrokBot 与 Muse 工具复用。"""
    import httpx  # 延迟导入：无依赖模式下不影响离线运行与测试

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.3 if step in {"score", "qc", "report", "analyze", "learn"} else 0.7,
        "response_format": {"type": "json_object"},
    }
    resp = httpx.post(url, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    raw = body["choices"][0]["message"]["content"]
    usage = body.get("usage", {})
    tokens_in = int(usage.get("prompt_tokens", 0))
    tokens_out = int(usage.get("completion_tokens", 0))
    cost_cny = (tokens_in / 1000.0) * price_in_per_1k + (tokens_out / 1000.0) * price_out_per_1k
    return ToolResult(
        data=extract_json(raw),
        raw=raw,
        tool=tool_name,
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_cny=round(cost_cny, 6),
    )


class BaseHubTool:
    name: str = "base"
    supported_steps: tuple[str, ...] = SUPPORTED_STEPS

    def available(self) -> bool:
        return True

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        raise NotImplementedError
