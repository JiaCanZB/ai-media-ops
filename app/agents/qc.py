"""质检合规 Agent：规则硬校验 + 模型语义检查 + 风险闸门裁决。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.db import now, session
from app.hub import gates, tasks
from app.rules import load_rule
from app.tools import hub_router

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "qc_v1.md"


def _extract_title(script_md: str) -> str:
    m = re.search(r"【标题A?】\s*(.+)", script_md)
    if m:
        return m.group(1).strip()
    m = re.search(r"^#\s+(.+)", script_md, re.M)
    if m:
        return m.group(1).strip()
    return ""


def _deterministic_rule_check(script_md: str, brief: dict, platform_spec: dict, bans_cfg: dict) -> list[str]:
    hits = []
    lower = script_md.lower()
    for word in bans_cfg.get("hard_block", []):
        w = str(word).strip()
        if w and w.lower() in lower:
            hits.append(f"命中硬拦截词：{word}")
    for excluded in brief.get("must_exclude", []):
        ex = str(excluded).strip()
        if ex and ex.lower() in lower:
            hits.append(f"命中 Brief 禁含项：{excluded}")
    max_chars = platform_spec.get("max_script_chars")
    if max_chars and len(script_md) > int(max_chars):
        hits.append(f"正文字数 {len(script_md)} 超过平台上限 {max_chars}")
    max_title = platform_spec.get("max_title_chars")
    if max_title and int(max_title) > 0:
        title = _extract_title(script_md)
        if title and len(title) > int(max_title):
            hits.append(f"标题字数 {len(title)} 超过平台上限 {max_title}")
    if not script_md.strip():
        hits.append("脚本正文为空")
    return hits


def check(content_id: str, tool: str | None = None, task_id: str = "", db=None) -> dict:
    with session(db) as con:
        crow = con.execute("SELECT * FROM contents WHERE id = ?", (content_id,)).fetchone()
        if not crow:
            raise ValueError(f"内容不存在：{content_id}")
        content = dict(crow)
        trow = con.execute("SELECT * FROM topics WHERE id = ?", (content["topic_id"],)).fetchone()
        topic = dict(trow) if trow else {}

    brief = json.loads(content["brief_json"]) if content.get("brief_json") else {}
    script_md = content.get("script_md") or ""
    platform = content.get("platform") or "douyin"

    bans_cfg = load_rule("bans", db=db)
    platforms_cfg = load_rule("platforms", db=db)
    platform_spec = platforms_cfg.get(platform, {})

    rule_hits = _deterministic_rule_check(script_md, brief, platform_spec, bans_cfg)
    risk_level = str(topic.get("risk_level") or "low").lower()
    combined_lower = f"{script_md} {topic.get('title', '')} {topic.get('claim', '')}".lower()
    for term in bans_cfg.get("require_human_review", []):
        for token in str(term).split("/"):
            t = token.strip().lower()
            if t and t in combined_lower:
                risk_level = "high"

    thread_notes = [n["note"] for n in tasks.list_thread_notes(task_id=task_id, content_id=content_id, db=db)]
    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = json.dumps(
        {
            "content_id": content_id,
            "platform": platform,
            "risk_level": risk_level,
            "rule_hits": rule_hits,
            "brief": brief,
            "script_md": script_md,
            "thread_notes": thread_notes,
        },
        ensure_ascii=False,
    )
    res = hub_router.run_step(
        "qc",
        system,
        user,
        context={"script_md": script_md, "rule_hits": rule_hits, "brief": brief, "thread_notes": thread_notes},
        preferred=tool,
        task_id=task_id,
        db=db,
    )

    ai_passed = bool(res.data.get("passed", False))
    passed = ai_passed and (len(rule_hits) == 0)
    issues = list(dict.fromkeys([*rule_hits, *res.data.get("issues", [])]))

    gate = gates.evaluate(risk_level=risk_level, qc_passed=passed, seed_key=content_id)
    qc_report = {
        "passed": passed,
        "risk_level": risk_level,
        "ai_taste_score": res.data.get("ai_taste_score", 0),
        "issues": issues,
        "suggestions": res.data.get("suggestions", []),
        "gate": gate,
    }
    content_status = "approved" if not gate["require_human"] else "in_review"

    with session(db) as con:
        con.execute(
            "UPDATE contents SET qc_report_json=?, qc_by=?, qc_at=?, gate_decision=?, status=? WHERE id=?",
            (
                json.dumps(qc_report, ensure_ascii=False),
                res.engine,
                now(),
                gate["decision"],
                content_status,
                content_id,
            ),
        )

    return {
        "content_id": content_id,
        "passed": passed,
        "risk_level": risk_level,
        "issues": issues,
        "gate": gate,
        "status": content_status,
        "engine": res.engine,
        "tokens": res.total_tokens,
        "cost_cny": res.cost_cny,
    }
