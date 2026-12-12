"""脚本创作 Agent：读取 Brief 与平台规格，生成结构化脚本初稿。"""
from __future__ import annotations

import json
from pathlib import Path

from app.db import session
from app.hub import tasks
from app.rules import load_rule
from app.tools import hub_router

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "writer_v1.md"
PROMPT_VERSION = "writer_v1"


def write_script(content_id: str, tool: str | None = None, task_id: str = "", db=None) -> dict:
    with session(db) as con:
        crow = con.execute("SELECT * FROM contents WHERE id = ?", (content_id,)).fetchone()
        if not crow:
            raise ValueError(f"内容不存在：{content_id}")
        content = dict(crow)
        trow = con.execute("SELECT * FROM topics WHERE id = ?", (content["topic_id"],)).fetchone()
        topic = dict(trow) if trow else {}

    brief = json.loads(content["brief_json"]) if content.get("brief_json") else {}
    platform = content.get("platform") or "douyin"
    platforms_cfg = load_rule("platforms", db=db)
    platform_spec = platforms_cfg.get(platform, {})
    fmt = content.get("format") or platform_spec.get("format") or "video"

    thread_notes = [n["note"] for n in tasks.list_thread_notes(task_id=task_id, content_id=content_id, db=db)]
    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = json.dumps(
        {
            "content_id": content_id,
            "platform": platform,
            "format": fmt,
            "platform_spec": platform_spec,
            "topic": {"title": topic.get("title", ""), "claim": topic.get("claim", "")},
            "brief": brief,
            "thread_notes": thread_notes,
        },
        ensure_ascii=False,
    )
    res = hub_router.run_step(
        "write",
        system,
        user,
        context={
            "content_id": content_id,
            "platform": platform,
            "format": fmt,
            "platform_spec": platform_spec,
            "topic": topic,
            "brief": brief,
            "thread_notes": thread_notes,
        },
        preferred=tool,
        task_id=task_id,
        db=db,
    )
    script_md = res.data.get("script_md")
    if not isinstance(script_md, str) or not script_md.strip():
        raise ValueError("写稿结果缺少有效正文，保留原稿和质检记录。")
    script_md = script_md.strip()

    with session(db) as con:
        con.execute(
            "UPDATE contents SET script_md = ?, prompt_version = ?, status = 'in_review', "
            "qc_report_json = NULL, qc_by = NULL, qc_at = NULL, gate_decision = NULL WHERE id = ?",
            (script_md, PROMPT_VERSION, content_id),
        )

    return {
        "content_id": content_id,
        "platform": platform,
        "prompt_version": PROMPT_VERSION,
        "title_a": res.data.get("title_a", ""),
        "title_b": res.data.get("title_b", ""),
        "cover_text": res.data.get("cover_text", ""),
        "script_chars": len(script_md),
        "engine": res.engine,
        "tokens": res.total_tokens,
        "cost_cny": res.cost_cny,
    }
