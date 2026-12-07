"""数据与复盘 Agent：汇总指标、成本与状态，生成周复盘报告并导出 Markdown。"""
from __future__ import annotations

import json
from pathlib import Path

from app.config import EXPORT_DIR
from app.db import session, today
from app.tools import hub_router


def weekly_report(tool: str | None = None, task_id: str = "", db=None, export_path: Path | None = None) -> dict:
    with session(db) as con:
        m_row = con.execute(
            "SELECT COUNT(*) AS records, COALESCE(SUM(impressions),0) AS impressions, "
            "COALESCE(AVG(ctr),0) AS avg_ctr, COALESCE(AVG(finish_rate),0) AS avg_finish_rate, "
            "COALESCE(SUM(likes),0) AS likes, COALESCE(SUM(comments),0) AS comments, "
            "COALESCE(SUM(saves),0) AS saves, COALESCE(SUM(followers_gained),0) AS followers_gained "
            "FROM metrics"
        ).fetchone()
        c_row = con.execute("SELECT COUNT(*) AS n FROM contents").fetchone()
        cost_row = con.execute(
            "SELECT COALESCE(SUM(tokens),0) AS tokens, COALESCE(SUM(cost_cny),0) AS cost_cny FROM costs"
        ).fetchone()

    summary = {
        "date": today(),
        "contents_count": int(c_row["n"] or 0),
        "metric_records": int(m_row["records"] or 0),
        "impressions": int(m_row["impressions"] or 0),
        "avg_ctr": round(float(m_row["avg_ctr"] or 0.0), 4),
        "avg_finish_rate": round(float(m_row["avg_finish_rate"] or 0.0), 4),
        "likes": int(m_row["likes"] or 0),
        "comments": int(m_row["comments"] or 0),
        "saves": int(m_row["saves"] or 0),
        "followers_gained": int(m_row["followers_gained"] or 0),
        "total_tokens": int(cost_row["tokens"] or 0),
        "total_cost_cny": round(float(cost_row["cost_cny"] or 0.0), 4),
    }

    system = "你是复盘分析 Agent，输出 JSON（diagnosis 字符串与 writeback_actions 数组）。"
    user = json.dumps({"summary": summary}, ensure_ascii=False)
    res = hub_router.run_step("report", system, user, context={"summary": summary}, preferred=tool, task_id=task_id, db=db)

    diagnosis = res.data.get("diagnosis", "")
    writeback_actions = res.data.get("writeback_actions", [])

    target = Path(export_path) if export_path else (EXPORT_DIR / "weekly_report.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    md = (
        f"# 周复盘报告（{summary['date']}）\n\n"
        f"- 内容总数：{summary['contents_count']}\n"
        f"- 累计曝光：{summary['impressions']} ｜ 平均点击率：{summary['avg_ctr']:.2%} ｜ 平均完播率：{summary['avg_finish_rate']:.2%}\n"
        f"- 互动汇总：赞 {summary['likes']} / 评 {summary['comments']} / 藏 {summary['saves']} ｜ 涨粉 {summary['followers_gained']}\n"
        f"- 累计模型成本：{summary['total_cost_cny']} 元（{summary['total_tokens']} tokens）\n\n"
        f"## 诊断结论\n{diagnosis}\n\n"
        f"## 回写动作\n" + "\n".join(f"- [ ] {item}" for item in writeback_actions) + "\n"
    )
    target.write_text(md, encoding="utf-8")

    return {
        "summary": summary,
        "diagnosis": diagnosis,
        "writeback_actions": writeback_actions,
        "export_path": str(target),
        "engine": res.engine,
        "tokens": res.total_tokens,
        "cost_cny": res.cost_cny,
    }
