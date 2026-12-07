"""健康检查：中枢的"体检报告"，也是自动暂停的判断依据。"""
from __future__ import annotations

from app.config import SETTINGS
from app.db import get_state, session
from app.hub import heal, tasks
from app.hub import state as S


def failure_rate(db=None) -> float:
    """最近 50 个已结束任务的失败率。"""
    with session(db) as con:
        rows = con.execute(
            "SELECT state FROM tasks WHERE state IN (?,?,?,?) ORDER BY updated_at DESC LIMIT 50",
            (S.DONE, S.FAILED, S.DEAD_LETTER, S.APPROVED),
        ).fetchall()
    if not rows:
        return 0.0
    bad = sum(1 for r in rows if r["state"] in {S.FAILED, S.DEAD_LETTER})
    return bad / len(rows)


def backlog(db=None) -> int:
    with session(db) as con:
        row = con.execute("SELECT COUNT(*) AS n FROM tasks WHERE state = ?", (S.QUEUED,)).fetchone()
        return int(row["n"])


def report(db=None) -> dict:
    spend = heal.today_spend(db)
    rate = failure_rate(db)
    queued = backlog(db)
    data = {
        "paused": heal.paused(db),
        "pause_reason": heal.pause_reason(db),
        "tasks": tasks.stats(db),
        "backlog": queued,
        "failure_rate": round(rate, 3),
        "budget": {
            "today_spend_cny": round(spend, 4),
            "daily_limit_cny": SETTINGS.daily_budget_cny,
            "ok": heal.budget_ok(0, db),
        },
        "circuits": heal.circuit_states(db),
        "dead_letters": len(tasks.dead_letters(db)),
    }
    issues = []
    if data["paused"]:
        issues.append(f"系统处于暂停状态（{data['pause_reason']}）")
    if rate > SETTINGS.failure_rate_threshold:
        issues.append(f"失败率 {rate:.0%} 超过阈值 {SETTINGS.failure_rate_threshold:.0%}")
    if queued > SETTINGS.backlog_threshold:
        issues.append(f"队列积压 {queued} 超过阈值 {SETTINGS.backlog_threshold}")
    if not data["budget"]["ok"]:
        issues.append("日预算已超限")
    if data["dead_letters"]:
        issues.append(f"存在 {data['dead_letters']} 个死信任务待人工处理")
    data["issues"] = issues
    data["healthy"] = not issues
    return data


def guard(db=None) -> list[str]:
    """自动保护与 Watchdog 巡检：先恢复僵死任务，指标异常时暂停系统，等待人工确认。"""
    tasks.recover_stalled(db=db)
    reasons = []
    if failure_rate(db) > SETTINGS.failure_rate_threshold:
        reasons.append("failure_rate")
    if backlog(db) > SETTINGS.backlog_threshold:
        reasons.append("backlog")
    if not heal.budget_ok(0, db):
        reasons.append("budget")
    if reasons and not heal.paused(db):
        heal.pause("auto:" + ",".join(reasons), db=db)
    return reasons
