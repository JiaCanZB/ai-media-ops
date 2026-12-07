"""选题打分 Agent：依据 scoring_weights 与 bans 规则计算五维加权分并标注风险等级。"""
from __future__ import annotations

import json
from pathlib import Path

from app.db import now, session
from app.hub import tasks
from app.rules import load_rule
from app.tools import hub_router

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "scorer_v1.md"


def _clamp_score(val) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        num = 0.0
    return round(max(0.0, min(5.0, num)), 2)


def score_topic(topic_id: str, tool: str | None = None, task_id: str = "", db=None) -> dict:
    with session(db) as con:
        row = con.execute("SELECT * FROM topics WHERE id = ?", (topic_id,)).fetchone()
        if not row:
            raise ValueError(f"选题不存在：{topic_id}")
        topic = dict(row)

    weights_cfg = load_rule("scoring_weights", db=db)
    bans_cfg = load_rule("bans", db=db)
    weights = weights_cfg["weights"]
    thresholds = weights_cfg["thresholds"]

    thread_notes = [n["note"] for n in tasks.list_thread_notes(task_id=task_id, db=db)] if task_id else []
    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = json.dumps(
        {
            "topic": {
                "id": topic["id"],
                "title": topic["title"],
                "claim": topic["claim"],
                "pillar": topic["pillar"],
                "source_note": topic["source_note"],
            },
            "thread_notes": thread_notes,
        },
        ensure_ascii=False,
    )
    res = hub_router.run_step(
        "score",
        system,
        user,
        context={
            "topic": topic,
            "thread_notes": thread_notes,
            "require_human_review": bans_cfg.get("require_human_review", []),
        },
        preferred=tool,
        task_id=task_id,
        db=db,
    )
    scores_raw = res.data.get("scores", {})
    rel = _clamp_score(scores_raw.get("relevance", 0))
    heat = _clamp_score(scores_raw.get("heat", 0))
    diff = _clamp_score(scores_raw.get("differentiation", 0))
    exe = _clamp_score(scores_raw.get("executability", 0))
    tlm = _clamp_score(scores_raw.get("timeliness", 0))

    total = round(
        rel * float(weights["relevance"])
        + heat * float(weights["heat"])
        + diff * float(weights["differentiation"])
        + exe * float(weights["executability"])
        + tlm * float(weights["timeliness"]),
        3,
    )

    risk_level = str(res.data.get("risk_level", "low")).lower()
    joined = f"{topic.get('title', '')} {topic.get('claim', '')}"
    for term in bans_cfg.get("require_human_review", []):
        for token in str(term).split("/"):
            t = token.strip()
            if t and t in joined:
                risk_level = "high"

    if total >= float(thresholds["schedule"]):
        status = "approved"
    elif total >= float(thresholds["hold"]):
        status = "scored"
    else:
        status = "dropped"

    with session(db) as con:
        con.execute(
            "UPDATE topics SET score_rel=?, score_heat=?, score_diff=?, score_exec=?, score_time=?, "
            "score_total=?, risk_level=?, status=?, decided_by=?, decided_at=? WHERE id=?",
            (rel, heat, diff, exe, tlm, total, risk_level, status, res.engine, now(), topic_id),
        )

    return {
        "topic_id": topic_id,
        "scores": {
            "relevance": rel,
            "heat": heat,
            "differentiation": diff,
            "executability": exe,
            "timeliness": tlm,
        },
        "score_total": total,
        "risk_level": risk_level,
        "status": status,
        "rationale": res.data.get("rationale", ""),
        "engine": res.engine,
        "tokens": res.total_tokens,
        "cost_cny": res.cost_cny,
    }
