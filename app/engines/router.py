"""引擎路由器：按环节选择引擎，预算超限、未配置或熔断打开时自动降级。"""
from __future__ import annotations

from app.config import SETTINGS
from app.engines.base import BaseEngine, EngineResult
from app.engines.grok import GrokEngine
from app.engines.mock import MockEngine
from app.engines.muse import MuseEngine
from app.hub import heal
from app.notify import notify


def _build_engine(name: str) -> BaseEngine:
    key = (name or "mock").strip().lower()
    if key == "grok":
        return GrokEngine()
    if key == "muse":
        return MuseEngine()
    return MockEngine()


def choose_engine_name(step: str, preferred: str | None = None) -> str:
    if preferred:
        return preferred
    if step == "learn" and SETTINGS.engine != "mock":
        return "muse"
    return SETTINGS.engine


def run_step(
    step: str,
    system: str,
    user: str,
    context: dict | None = None,
    preferred: str | None = None,
    db=None,
) -> EngineResult:
    primary_name = choose_engine_name(step, preferred=preferred)
    fallback_name = SETTINGS.fallback_engine or "mock"

    primary = _build_engine(primary_name)
    can_use_primary = (
        primary.available()
        and heal.budget_ok(0, db=db)
        and not heal.circuit_open(primary_name, db=db)
    )

    if can_use_primary:
        try:
            res = primary.generate_json(step, system, user, context=context)
            heal.record_success(primary_name, db=db)
            heal.record_cost(step, res.engine, res.total_tokens, res.cost_cny, db=db)
            return res
        except Exception as exc:
            heal.record_failure(primary_name, db=db)
            notify(f"引擎 {primary_name} 在环节 {step} 失败，尝试降级 {fallback_name}：{exc}", level="warn")

    fallback = _build_engine(fallback_name)
    if fallback.name != primary_name and fallback.available():
        res = fallback.generate_json(step, system, user, context=context)
        heal.record_cost(step, res.engine, res.total_tokens, res.cost_cny, db=db)
        return res

    res = MockEngine().generate_json(step, system, user, context=context)
    heal.record_cost(step, res.engine, res.total_tokens, res.cost_cny, db=db)
    return res
