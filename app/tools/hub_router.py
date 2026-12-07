"""中枢双工具路由器：GrokBot 与 Muse 平级挂载于中枢，支持单选切换、互备降级与双工具对照赛马。"""
from __future__ import annotations

from app.config import SETTINGS
from app.hub import heal
from app.notify import notify
from app.tools.base import BaseHubTool, ToolResult
from app.tools.grokbot import GrokBotTool
from app.tools.mock import MockTool
from app.tools.muse import MuseTool

TOOL_ALIASES = {
    "grok": "grokbot",
    "gorkbot": "grokbot",
    "grokbot": "grokbot",
    "muse": "muse",
    "mock": "mock",
}


def normalize_tool_name(name: str | None) -> str:
    raw = (name or SETTINGS.tool or "mock").strip().lower()
    return TOOL_ALIASES.get(raw, "mock")


def build_tool(name: str | None) -> BaseHubTool:
    key = normalize_tool_name(name)
    if key == "grokbot":
        return GrokBotTool()
    if key == "muse":
        return MuseTool()
    return MockTool()


def tool_catalog(db=None) -> list[dict]:
    """返回中枢可用 AI 工具清单及其配置/熔断状态。"""
    circuits = heal.circuit_states(db=db)
    out = []
    for name in ("grokbot", "muse", "mock"):
        instance = build_tool(name)
        c = circuits.get(name, {"fails": 0, "open": False})
        out.append(
            {
                "name": name,
                "configured": instance.available(),
                "is_primary": normalize_tool_name(SETTINGS.tool) == name,
                "is_fallback": normalize_tool_name(SETTINGS.fallback_tool) == name,
                "supported_steps": list(instance.supported_steps),
                "circuit_fails": c["fails"],
                "circuit_open": c["open"],
            }
        )
    return out


def _candidate_chain(preferred: str | None = None) -> list[str]:
    primary = normalize_tool_name(preferred or SETTINGS.tool)
    fallback = normalize_tool_name(SETTINGS.fallback_tool)
    chain: list[str] = []
    for name in (primary, fallback, "mock"):
        if name not in chain:
            chain.append(name)
    return chain


def run_step(
    step: str,
    system: str,
    user: str,
    context: dict | None = None,
    preferred: str | None = None,
    db=None,
) -> ToolResult:
    """按中枢路由链执行任意环节：主工具 → 备用工具 → 离线 Mock 兜底。"""
    chain = _candidate_chain(preferred)
    budget_ok = heal.budget_ok(0, db=db)

    for idx, name in enumerate(chain):
        tool = build_tool(name)
        is_mock = name == "mock"
        if not is_mock:
            if not tool.available():
                continue
            if not budget_ok or heal.circuit_open(name, db=db):
                continue

        try:
            res = tool.execute(step, system, user, context=context)
            heal.record_success(name, db=db)
            heal.record_cost(step, res.tool, res.total_tokens, res.cost_cny, db=db)
            return res
        except Exception as exc:
            heal.record_failure(name, db=db)
            next_name = chain[idx + 1] if idx + 1 < len(chain) else "mock"
            notify(f"中枢工具 {name} 在环节 {step} 失败，切换至 {next_name}：{exc}", level="warn")

    res = MockTool().execute(step, system, user, context=context)
    heal.record_cost(step, res.tool, res.total_tokens, res.cost_cny, db=db)
    return res


def compare_tools(
    step: str,
    system: str,
    user: str,
    context: dict | None = None,
    tools: tuple[str, ...] = ("grokbot", "muse"),
    db=None,
) -> dict:
    """双工具对照赛马：同时用 GrokBot 与 Muse 执行同一任务（未配置的外部工具自动回退 mock 演示并标明）。"""
    results = {}
    for name in tools:
        canonical = normalize_tool_name(name)
        res = run_step(step, system, user, context=context, preferred=canonical, db=db)
        results[canonical] = {
            "requested_tool": canonical,
            "actual_tool": res.tool,
            "model": res.model,
            "tokens": res.total_tokens,
            "cost_cny": res.cost_cny,
            "data": res.data,
        }
    return {"step": step, "results": results}
