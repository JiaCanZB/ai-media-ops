"""传输层判断建议与最高层的本地裁决规则。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

BACKENDS = ("laya", "jev")
CASES = ("ok", "primary-unavailable", "primary-invalid", "both-unavailable", "uncertain", "human-review")


@dataclass(frozen=True)
class HandoffContext:
    """只给路由用的最小布尔信号，不传脚本文本或来源内容。"""
    has_evidence: bool


def super_action(issue: str, *, recoverable: bool = False) -> str:
    """普通异常只能回派或隔离。模型意见和风险标签没有紧急升级权限。"""
    if recoverable:
        return {
            "low_confidence": "verify_evidence",
            "missing_evidence": "retry_sources",
            "missing_or_stale_audit": "recover_audit",
            "audit_gate_mismatch": "repeat_review",
            "uncertain": "route_to_qc",
            "backends_failed": "route_to_qc",
            "backend_requested_review": "route_to_qc",
            "sample_review": "accept_checked_result",
            "recoverable_findings": "rework",
        }.get(issue, "isolate")
    return "isolate"


class DecisionBackend(Protocol):
    name: str

    def evaluate(self, context: HandoffContext) -> object: ...


@dataclass(frozen=True)
class Attempt:
    provider: str
    status: str


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    provider: str | None
    attempts: tuple[Attempt, ...]


@dataclass(frozen=True)
class DecisionRouter:
    primary: DecisionBackend
    fallback: DecisionBackend

    def evaluate(self, context: HandoffContext) -> Decision:
        if not context.has_evidence:
            return Decision("super_review", "insufficient_evidence", None, ())
        attempts = []
        for backend in (self.primary, self.fallback):
            try:
                response = backend.evaluate(context)
            except (TimeoutError, ConnectionError):
                attempts.append(Attempt(backend.name, "unavailable"))
                continue
            if not isinstance(response, str):
                attempts.append(Attempt(backend.name, "invalid_response"))
                continue
            # 明确的低置信或人工意见不是技术故障，不换模型争取放行。
            if response == "uncertain":
                attempts.append(Attempt(backend.name, "uncertain"))
                return Decision("super_review", "uncertain", backend.name, tuple(attempts))
            if response in ("continue_to_qc", "human_review"):
                attempts.append(Attempt(backend.name, "ok"))
                reason = "backend_requested_review" if response == "human_review" else "backend_ok"
                return Decision("super_review" if response == "human_review" else response,
                                reason, backend.name, tuple(attempts))
            attempts.append(Attempt(backend.name, "invalid_response"))
        return Decision("super_review", "backends_failed", None, tuple(attempts))


@dataclass(frozen=True)
class FixtureBackend:
    name: str
    mode: str = "ok"

    def evaluate(self, context: HandoffContext) -> object:
        if self.mode in ("primary-unavailable", "both-unavailable"):
            raise TimeoutError("offline fixture")
        if self.mode == "primary-invalid":
            return {"unexpected": "offline fixture"}
        if self.mode == "uncertain":
            return "uncertain"
        if self.mode == "human-review" or not context.has_evidence:
            return "human_review"
        return "continue_to_qc"


def offline_router(primary: str, case: str = "ok") -> DecisionRouter:
    if primary not in BACKENDS or case not in CASES:
        raise ValueError("未知的离线判断后端或演示场景。")
    other = next(name for name in BACKENDS if name != primary)
    return DecisionRouter(FixtureBackend(primary, case),
                          FixtureBackend(other, case if case == "both-unavailable" else "ok"))
