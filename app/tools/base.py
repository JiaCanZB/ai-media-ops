"""中枢 AI 工具抽象契约：GrokBot / Muse / DeepSeek / Mock 均覆盖全流程能力。"""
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
    cache_hit_tokens: int = 0
    cost_cny: float = 0.0
    reasoning_content: str = ""

    @property
    def total_tokens(self) -> int:
        return self.tokens_in + self.tokens_out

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


def append_reasoning_turn(messages: list[dict], assistant_message: dict) -> list[dict]:
    """DeepSeek 推理模式多轮工具调用规范：必须原样保留并回传历史 reasoning_content。"""
    msg = {
        "role": assistant_message.get("role", "assistant"),
        "content": assistant_message.get("content", ""),
    }
    if "tool_calls" in assistant_message:
        msg["tool_calls"] = assistant_message["tool_calls"]
    if "reasoning_content" in assistant_message and assistant_message["reasoning_content"] is not None:
        msg["reasoning_content"] = assistant_message["reasoning_content"]
    return [*messages, msg]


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
    price_cache_hit_per_1k: float = 0.0,
    price_out_per_1k: float = 0.0,
    extra_payload: dict | None = None,
    require_complete_json: bool = False,
) -> ToolResult:
    """统一 OpenAI 兼容协议封装：静态 system 前缀置前以命中前缀缓存，并记录缓存与推理信息。"""
    import httpx  # 延迟导入：无依赖模式下不影响离线运行与测试

    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.3 if step in {"score", "qc", "report", "analyze", "learn"} else 0.7,
        "response_format": {"type": "json_object"},
    }
    if extra_payload:
        payload.update(extra_payload)

    resp = httpx.post(url, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    choice = body["choices"][0]
    message = choice["message"]
    raw = message.get("content") or ""
    reasoning_content = message.get("reasoning_content") or ""

    usage = body.get("usage", {})
    tokens_in = int(usage.get("prompt_tokens", 0))
    tokens_out = int(usage.get("completion_tokens", 0))
    details = usage.get("prompt_tokens_details") or {}
    cache_hit = int(usage.get("prompt_cache_hit_tokens", details.get("cached_tokens", 0)) or 0)
    uncached_in = max(0, tokens_in - cache_hit)

    hit_rate = price_cache_hit_per_1k if price_cache_hit_per_1k > 0 else price_in_per_1k
    cost_cny = (
        (uncached_in / 1000.0) * price_in_per_1k
        + (cache_hit / 1000.0) * hit_rate
        + (tokens_out / 1000.0) * price_out_per_1k
    )
    if require_complete_json:
        # DeepSeek JSON mode can still return an empty or length-truncated response.
        # Do not put provider response bodies, thinking or snippets into traces.
        try:
            if choice.get("finish_reason") != "stop" or message.get("tool_calls"):
                raise ValueError("unexpected finish reason")
            data = json.loads(raw)
            if not isinstance(data, dict) or not data:
                raise ValueError("expected nonempty JSON object")
        except (ValueError, TypeError):
            raise BilledResponseError(tokens_in, tokens_out, cache_hit, round(cost_cny, 6)) from None
        reasoning_content = ""
    else:
        data = extract_json(raw)
    return ToolResult(
        data=data,
        raw=raw,
        tool=tool_name,
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cache_hit_tokens=cache_hit,
        cost_cny=round(cost_cny, 6),
        reasoning_content=reasoning_content,
    )


class BilledResponseError(ValueError):
    """An unusable metered result; only safe accounting fields survive."""
    def __init__(self, tokens_in, tokens_out, cache_hit, cost_cny):
        super().__init__("模型未返回完整 JSON，结果已丢弃")
        self.tokens_in, self.tokens_out = tokens_in, tokens_out
        self.cache_hit, self.cost_cny = cache_hit, cost_cny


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

