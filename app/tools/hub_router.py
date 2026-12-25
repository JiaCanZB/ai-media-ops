"""中枢三工具路由器：GrokBot、Muse、DeepSeek 平级挂载于中枢，含执行 Trace 追踪与互备降级。"""
from __future__ import annotations

import time
import uuid

from app.config import SETTINGS
from app.db import now, session
from app.hub import heal
from app.notify import notify
from app.tools.base import BilledResponseError, BaseHubTool, ToolResult
from app.tools.deepseek import DeepSeekTool
from app.tools.grokbot import GrokBotTool
from app.tools.mock import MockTool
from app.tools.muse import MuseTool

PEER_TOOLS = ("grokbot", "muse", "deepseek")

TOOL_ALIASES = {
    "grok": "grokbot",
    "gorkbot": "grokbot",
    "grokbot": "grokbot",
    "muse": "muse",
    "deepseek": "deepseek",
    "ds": "deepseek",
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
    if key == "deepseek":
        return DeepSeekTool()
    return MockTool()


def tool_catalog(db=None) -> list[dict]:
    """返回中枢可用 AI 工具清单及其配置/熔断状态。"""
    circuits = heal.circuit_states(db=db)
    out = []
    for name in (*PEER_TOOLS, "mock"):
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


def _record_trace(
    *,
    trace_id: str,
    task_id: str,
    step: str,
    tool: str,
    model: str,
    path_type: str,
    status: str,
    latency_ms: int,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cache_hit_tokens: int = 0,
    cost_cny: float = 0.0,
    error: str = "",
    db=None,
) -> None:
    try:
        with session(db) as con:
            con.execute(
                "INSERT INTO traces(trace_id, task_id, step, tool, model, path_type, status, "
                "latency_ms, tokens_in, tokens_out, cache_hit_tokens, cost_cny, error, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    trace_id,
                    task_id,
                    step,
                    tool,
                    model,
                    path_type,
                    status,
                    latency_ms,
                    tokens_in,
                    tokens_out,
                    cache_hit_tokens,
                    cost_cny,
                    error,
                    now(),
                ),
            )
    except Exception:
        # 追踪日志写入失败不阻断主流程
        pass


def recent_traces(limit: int = 20, db=None) -> list[dict]:
    with session(db) as con:
        rows = con.execute("SELECT * FROM traces ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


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
    task_id: str = "",
    path_type: str = "slow",
    db=None,
) -> ToolResult:
    """按中枢路由链执行任意环节：主工具 → 备用工具 → 离线 Mock 兜底，并记录 Trace。"""
    chain = _candidate_chain(preferred)
    trace_id = f"TR-{uuid.uuid4().hex[:10]}"

    for name in chain:
        tool = build_tool(name)
        hold = None
        if name != "mock":
            if not tool.available() or heal.circuit_open(name, db=db):
                continue
            hold = heal.reserve_remote_cost(tool.quote_remote_cost(system, user), db=db)
            if hold is None:
                _record_trace(
                    trace_id=trace_id, task_id=task_id, step=step, tool=name, model="",
                    path_type=path_type, status="skipped_budget", latency_ms=0, db=db,
                )
                continue

        t0 = time.monotonic()
        try:
            res = tool.execute(step, system, user, context=context)
        except Exception as exc:
            latency_ms = int((time.monotonic() - t0) * 1000)
            metered = isinstance(exc, BilledResponseError)
            if hold and metered and exc.usage_reported:
                heal.settle_remote_cost(hold, step, name, exc.tokens_in + exc.tokens_out, exc.cost_cny, db=db)
            # 用量未知（如超时）不假设免费：保留当日预留，下一后端仍要重新预检预算。
            heal.record_failure(name, db=db)
            error = str(exc) if metered else type(exc).__name__
            _record_trace(
                trace_id=trace_id,
                task_id=task_id,
                step=step,
                tool=name,
                model="",
                path_type=path_type,
                status="error" if not hold or (metered and exc.usage_reported) else "error_usage_unknown",
                latency_ms=latency_ms,
                error=error,
                tokens_in=exc.tokens_in if metered else 0,
                tokens_out=exc.tokens_out if metered else 0,
                cache_hit_tokens=exc.cache_hit if metered else 0,
                cost_cny=exc.cost_cny if metered else 0,
                db=db,
            )
            notify(f"中枢工具 {name} 在环节 {step} 失败，继续检查备用路由：{error}", level="warn")
            continue

        latency_ms = int((time.monotonic() - t0) * 1000)
        if hold and res.usage_reported:
            heal.settle_remote_cost(hold, step, name, res.total_tokens, res.cost_cny, db=db)
        elif not hold:
            heal.record_cost(step, res.tool, res.total_tokens, res.cost_cny, db=db)
        heal.record_success(name, db=db)
        _record_trace(
            trace_id=trace_id,
            task_id=task_id,
            step=step,
            tool=res.tool,
            model=res.model,
            path_type=path_type,
            status="ok_usage_unknown" if hold and not res.usage_reported else "ok",
            latency_ms=latency_ms,
            tokens_in=res.tokens_in,
            tokens_out=res.tokens_out,
            cache_hit_tokens=res.cache_hit_tokens,
            cost_cny=res.cost_cny,
            db=db,
        )
        return res

    t0 = time.monotonic()
    res = MockTool().execute(step, system, user, context=context)
    latency_ms = int((time.monotonic() - t0) * 1000)
    heal.record_cost(step, res.tool, res.total_tokens, res.cost_cny, db=db)
    _record_trace(
        trace_id=trace_id,
        task_id=task_id,
        step=step,
        tool=res.tool,
        model=res.model,
        path_type=path_type,
        status="fallback_ok",
        latency_ms=latency_ms,
        db=db,
    )
    return res


def compare_tools(
    step: str,
    system: str,
    user: str,
    context: dict | None = None,
    tools: tuple[str, ...] = PEER_TOOLS,
    task_id: str = "",
    db=None,
) -> dict:
    """多工具对照赛马：并行/依次用 GrokBot、Muse、DeepSeek 执行同一任务。"""
    results = {}
    for name in tools:
        canonical = normalize_tool_name(name)
        res = run_step(step, system, user, context=context, preferred=canonical, task_id=task_id, db=db)
        results[canonical] = {
            "requested_tool": canonical,
            "actual_tool": res.tool,
            "model": res.model,
            "tokens": res.total_tokens,
            "cache_hit_tokens": res.cache_hit_tokens,
            "cost_cny": res.cost_cny,
            "data": res.data,
        }
    return {"step": step, "results": results}
