"""风险闸门：高风险内容永不自动发布（写死在代码常量中，不靠人记）。"""
from __future__ import annotations

import hashlib

from app.hub import decisions

# 硬编码安全底线：任何高风险内容绝不允许自动发布
HIGH_RISK_AUTO_PUBLISH = False
NEVER_AUTO_PUBLISH_RISKS = frozenset({"high"})
VALID_RISKS = frozenset({"low", "mid", "high"})


def _sample_hit(seed_key: str, rate: float) -> bool:
    if rate <= 0:
        return False
    if rate >= 1:
        return True
    digest = hashlib.sha1(seed_key.encode("utf-8")).hexdigest()[:8]
    ratio = int(digest, 16) / 0xFFFFFFFF
    return ratio < rate


def evaluate(
    risk_level: str,
    qc_passed: bool,
    sample_rate: float = 0.3,
    seed_key: str = "",
) -> dict:
    """分开记录质检、最高层裁决和交付资格。任何结果都不能授权发布。"""
    level = risk_level.lower() if isinstance(risk_level, str) else "unknown"
    passed = qc_passed is True
    approved = "approved_for_package"
    if not passed:
        decision, reason = "blocked", "质检未通过，Super-Agent 隔离本稿"
    elif level not in VALID_RISKS or level in NEVER_AUTO_PUBLISH_RISKS:
        decision, reason = "risk_blocked", "高风险或未知风险，Super-Agent 隔离本稿"
    elif level == "mid" and _sample_hit(seed_key or "default", sample_rate):
        decision, reason = "sample_review", "Super-Agent 复核抽检结果，仅可交付验收"
    else:
        decision, reason = approved, "质检通过，待接收结果，未授权发布"

    action = ("accept_checked_result" if decision == approved else
              decisions.super_action(decision, recoverable=decision == "sample_review"))
    return {
        "risk_level": level, "qc_passed": passed, "decision": decision,
        "super_decision": action, "can_deliver": action == "accept_checked_result",
        "require_human": False, "auto_publish": False, "reason": reason,
    }
