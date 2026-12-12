"""经验沉淀与进化 Agent：支持由中枢任意 AI 工具（GrokBot / Muse / Mock）驱动，产出待人工批准的提案。"""
from __future__ import annotations

import json
from pathlib import Path

from app.config import EXPORT_DIR
from app.db import now, session
from app.tools import hub_router

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "learner_v1.md"


def learn(tool: str | None = None, task_id: str = "", db=None, export_path: Path | None = None) -> dict:
    with session(db) as con:
        contents_count = int(con.execute("SELECT COUNT(*) AS n FROM contents").fetchone()["n"] or 0)
        qc_rows = con.execute(
            "SELECT id, gate_decision, qc_report_json FROM contents WHERE qc_report_json IS NOT NULL"
        ).fetchall()
        m_row = con.execute(
            "SELECT COALESCE(SUM(impressions),0) AS impressions, COALESCE(AVG(ctr),0) AS avg_ctr FROM metrics"
        ).fetchone()

    summary = {
        "contents_count": contents_count,
        "impressions": int(m_row["impressions"] or 0),
        "avg_ctr": round(float(m_row["avg_ctr"] or 0.0), 4),
        "qc_samples": len(qc_rows),
    }

    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = json.dumps({"summary": summary}, ensure_ascii=False)
    res = hub_router.run_step(
        "learn",
        system,
        user,
        context={"summary": summary},
        preferred=tool,
        task_id=task_id,
        db=db,
    )

    proposals = res.data.get("proposals", [])
    created_ids = []
    ts = now()
    with session(db) as con:
        for item in proposals:
            scope = str(item.get("scope", "general"))
            text = str(item.get("proposal", ""))
            evidence = str(item.get("evidence", ""))
            full_text = f"{text}（依据：{evidence}）" if evidence else text
            cur = con.execute(
                "INSERT INTO learnings(created_at, scope, proposal, status) VALUES(?,?,?,?)",
                (ts, scope, full_text, "pending"),
            )
            created_ids.append(cur.lastrowid)

        pending_rows = con.execute(
            "SELECT id, created_at, scope, proposal, status FROM learnings ORDER BY id DESC LIMIT 30"
        ).fetchall()

    target = Path(export_path) if export_path else (EXPORT_DIR / "proposals.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    note = ("提案编号只在本次数据库内有效。请勿用演示库的编号审批工作库中的提案。"
            if db is not None else
            "先核对当前工作库和提案编号，再由人工执行 `python3 -m app.cli approve --id <ID>`。")
    lines = ["# 规则与提示词迭代提案\n", f"> {note}批准只登记决定，规则和提示词仍需手动更新。\n"]
    for r in pending_rows:
        mark = "x" if r["status"] == "approved" else " "
        lines.append(f"- [{mark}] `#{r['id']}` [{r['scope']}] ({r['status']}) {r['proposal']}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "created_ids": created_ids,
        "proposals": proposals,
        "export_path": str(target),
        "engine": res.engine,
        "tokens": res.total_tokens,
        "cost_cny": res.cost_cny,
    }


def approve(learning_id: int, by: str = "owner", db=None) -> dict:
    with session(db) as con:
        row = con.execute("SELECT * FROM learnings WHERE id = ?", (learning_id,)).fetchone()
        if not row:
            raise ValueError(f"提案不存在：{learning_id}")
        ts = now()
        con.execute(
            "UPDATE learnings SET status = 'approved', approved_by = ?, applied_at = ? WHERE id = ?",
            (by, ts, learning_id),
        )
        updated = dict(con.execute("SELECT * FROM learnings WHERE id = ?", (learning_id,)).fetchone())
    return updated
