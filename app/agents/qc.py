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


def _review_input(con, content_id: str) -> dict:
    row = con.execute(
        "SELECT c.topic_id, c.platform, c.brief_json, c.script_md, c.prompt_version, c.status, "
        "t.title, t.claim, t.risk_level FROM contents c LEFT JOIN topics t ON t.id = c.topic_id "
        "WHERE c.id = ?", (content_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"内容不存在：{content_id}")
    return dict(row)


def check(content_id: str, tool: str | None = None, task_id: str = "", db=None) -> dict:
    with session(db) as con:
        content = _review_input(con, content_id)

    brief = json.loads(content["brief_json"]) if content.get("brief_json") else {}
    script_md = content.get("script_md") or ""
    platform = content.get("platform") or "douyin"

    bans_cfg = load_rule("bans", db=db)
    platforms_cfg = load_rule("platforms", db=db)
    platform_spec = platforms_cfg.get(platform, {})

    rule_hits = _deterministic_rule_check(script_md, brief, platform_spec, bans_cfg)
    risk_level = str(content["risk_level"] or "low").lower()
    combined_lower = f"{script_md} {content['title'] or ''} {content['claim'] or ''}".lower()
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

    ai_passed = res.data.get("passed")
    ai_issues = res.data.get("issues")
    if not isinstance(ai_passed, bool):
        rule_hits.append("质检结果缺少布尔值 passed，请人工复核")
    if not isinstance(ai_issues, list) or not all(isinstance(i, str) for i in ai_issues):
        rule_hits.append("质检结果的 issues 必须是字符串列表，请人工复核")
        ai_issues = []
    issues = list(dict.fromkeys([*rule_hits, *ai_issues]))
    passed = ai_passed is True and not issues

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
        # 模型调用期间不占写锁。回写前在同一个短事务里核对稿件和选题。
        con.execute("BEGIN IMMEDIATE")
        if _review_input(con, content_id) != content:
            raise ValueError("质检期间稿件或选题已变更，未写入旧结论，请重新质检。")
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
