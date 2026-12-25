"""中枢 AI 工具抽象契约：GrokBot / Muse / DeepSeek / Mock 均覆盖全流程能力。"""
from __future__ import annotations

import json
import math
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
    usage_reported: bool = False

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


def remote_cost_bound(
    system: str, user: str, max_tokens: int, input_rate: float, output_rate: float, cache_rate: float = 0,
) -> float | None:
    """按输入 UTF-8 字节及协议余量、输出上限和较高输入费率预留人民币。"""
    if not 1 <= max_tokens <= 8192 or not all(math.isfinite(p) for p in (input_rate, output_rate, cache_rate)):
        return None
    if input_rate <= 0 or output_rate <= 0 or cache_rate < 0:
        return None
    # 字节数不使用模型专属 tokenizer；额外预留消息边界与 JSON 模式协议开销。
    input_ceiling = len(system.encode("utf-8")) + len(user.encode("utf-8")) + 512
    quote = (input_ceiling * max(input_rate, cache_rate) + max_tokens * output_rate) / 1000
    micros = quote * 1_000_000
    return math.ceil(micros) / 1_000_000 if math.isfinite(micros) else None


def _token_count(raw) -> int | None:
    return raw if type(raw) is int and raw >= 0 else None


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
    # 先读取用量：供应商既可能返回空 choices，也可能返回可计费但不可用的结果。
    usage = body.get("usage") if isinstance(body, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    tokens_in = _token_count(usage.get("prompt_tokens"))
    tokens_out = _token_count(usage.get("completion_tokens"))
    usage_reported = tokens_in is not None and tokens_out is not None
    tokens_in, tokens_out = tokens_in or 0, tokens_out or 0
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    cache_hit = _token_count(usage.get("prompt_cache_hit_tokens"))
    if cache_hit is None:
        cache_hit = _token_count(details.get("cached_tokens"))
    cache_hit = min(tokens_in, cache_hit or 0)
    hit_rate = price_cache_hit_per_1k if price_cache_hit_per_1k > 0 else price_in_per_1k
    cost_cny = round(
        ((tokens_in - cache_hit) / 1000.0) * price_in_per_1k
        + (cache_hit / 1000.0) * hit_rate
        + (tokens_out / 1000.0) * price_out_per_1k,
        6,
    )
    try:
        choice = body["choices"][0]
        message = choice["message"]
        raw = message.get("content")
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("missing content")
        if require_complete_json:
            # DeepSeek JSON mode can still truncate or stop for unexpected tool calls.
            if choice.get("finish_reason") != "stop" or message.get("tool_calls"):
                raise ValueError("unexpected finish reason")
            data = json.loads(raw)
            if not isinstance(data, dict) or not data:
                raise ValueError("expected nonempty JSON object")
            reasoning_content = ""
        else:
            data = extract_json(raw)
            reasoning_content = message.get("reasoning_content") or ""
    except (AttributeError, IndexError, KeyError, ValueError, TypeError):
        # 只允许计费字段与固定提示流向错误追踪，不携带消息、推理或正文片段。
        raise BilledResponseError(tokens_in, tokens_out, cache_hit, cost_cny, usage_reported) from None
    return ToolResult(
        data=data,
        raw=raw,
        tool=tool_name,
        model=model,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cache_hit_tokens=cache_hit,
        cost_cny=cost_cny,
        reasoning_content=reasoning_content,
        usage_reported=usage_reported,
    )


class BilledResponseError(ValueError):
    """An unusable metered result; only safe accounting fields survive."""
    def __init__(self, tokens_in, tokens_out, cache_hit, cost_cny, usage_reported=True):
        super().__init__("模型未返回完整 JSON，结果已丢弃")
        self.tokens_in, self.tokens_out = tokens_in, tokens_out
        self.cache_hit, self.cost_cny = cache_hit, cost_cny
        self.usage_reported = usage_reported


class BaseHubTool:
    name: str = "base"
    supported_steps: tuple[str, ...] = SUPPORTED_STEPS

    def available(self) -> bool:
        return True

    def quote_remote_cost(self, system: str, user: str) -> float | None:
        return None  # 未实现价格和上限的适配器禁止走远程路由。

    def execute(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> ToolResult:
        raise NotImplementedError

