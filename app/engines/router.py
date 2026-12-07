"""向后兼容层：转发至 app.tools.hub_router。"""
from __future__ import annotations

from app.tools.hub_router import (
    compare_tools,
    normalize_tool_name,
    run_step,
    tool_catalog,
)


def choose_engine_name(step: str, preferred: str | None = None) -> str:
    return normalize_tool_name(preferred)


__all__ = [
    "choose_engine_name",
    "compare_tools",
    "normalize_tool_name",
    "run_step",
    "tool_catalog",
]
