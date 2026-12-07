"""引擎抽象基类与结构化返回契约。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass
class EngineResult:
    data: dict
    raw: str
    engine: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_cny: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.tokens_in + self.tokens_out


def extract_json(text: str) -> dict:
    """从模型响应中提取 JSON 对象（兼容 ```json ... ``` 代码块）。"""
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
        raise ValueError(f"引擎返回无法解析为 JSON：{exc}; preview={cleaned[:160]!r}") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"引擎返回必须是 JSON 对象，实际为 {type(obj).__name__}")
    return obj


class BaseEngine:
    name: str = "base"

    def available(self) -> bool:
        return True

    def generate_json(
        self,
        step: str,
        system: str,
        user: str,
        context: dict | None = None,
    ) -> EngineResult:
        raise NotImplementedError
