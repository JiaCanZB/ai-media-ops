"""风险闸门：高风险内容永不自动发布（写死在代码常量中，不靠人记）。"""
from __future__ import annotations

import hashlib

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
    """根据质检结论与风险等级给出放行决策。

    注意：即使低风险通过，也只进入「待人工确认发布包」，不自动点发布。
    """
    level = (risk_level or "mid").lower()
    if level not in VALID_RISKS:
        level = "mid"

    if not qc_passed:
        return {
            "risk_level": level,
            "qc_passed": False,
            "decision": "blocked",
            "require_human": True,
            "auto_publish": False,
            "reason": "质检未通过，已拦截进入修改队列",
        }

    if level in NEVER_AUTO_PUBLISH_RISKS:
        assert HIGH_RISK_AUTO_PUBLISH is False
        return {
            "risk_level": level,
            "qc_passed": True,
            "decision": "manual_review",
            "require_human": True,
            "auto_publish": False,
            "reason": "高风险内容强制人工终审签字，永不自动发布",
        }

    if level == "mid":
        sampled = _sample_hit(seed_key or "default", sample_rate)
        return {
            "risk_level": level,
            "qc_passed": True,
            "decision": "sample_review" if sampled else "approved_for_package",
            "require_human": sampled,
            "auto_publish": False,
            "reason": "中风险命中抽检，需人工复核" if sampled else "中风险未命中抽检，可生成发布包待发布",
        }

    return {
        "risk_level": level,
        "qc_passed": True,
        "decision": "approved_for_package",
        "require_human": False,
        "auto_publish": False,
        "reason": "低风险且质检通过，可自动打包待人工发布",
    }
