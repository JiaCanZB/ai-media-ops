"""任务执行器：从队列领取任务并分发给对应 Agent，处理状态流转与异常保护。"""
from __future__ import annotations

from app.agents import analyst, learner, qc, scorer, writer
from app.hub import heal, health, tasks
from app.hub import state as S


def dispatch_task(task: dict, db=None) -> dict:
    step = task["step"]
    if step == "score":
        return scorer.score_topic(task["topic_id"], db=db)
    if step == "write":
        return writer.write_script(task["content_id"], db=db)
    if step == "qc":
        return qc.check(task["content_id"], db=db)
    if step in {"report", "analyze"}:
        return analyst.weekly_report(db=db)
    if step == "learn":
        return learner.learn(db=db)
    raise ValueError(f"未知任务环节：{step}")


def drain_queue(limit: int = 10, db=None) -> int:
    """消费当前到期任务，返回本次处理的任务数。"""
    if heal.paused(db=db):
        return 0
    health.guard(db=db)
    if heal.paused(db=db):
        return 0

    claimed = tasks.claim(limit=limit, db=db)
    processed = 0
    for task in claimed:
        task_id = task["id"]
        try:
            result = dispatch_task(task, db=db)
            tokens = int(result.get("tokens", 0)) if isinstance(result, dict) else 0
            cost_cny = float(result.get("cost_cny", 0.0)) if isinstance(result, dict) else 0.0
            engine = str(result.get("engine", "")) if isinstance(result, dict) else ""

            gate = result.get("gate", {}) if isinstance(result, dict) else {}
            if task["step"] == "qc" and gate.get("require_human"):
                dst = S.AWAITING_REVIEW
            else:
                dst = S.DONE

            tasks.transition(
                task_id,
                dst,
                engine=engine,
                tokens=tokens,
                cost_cny=cost_cny,
                db=db,
            )
            processed += 1
        except Exception as exc:
            tasks.retry_or_dead(task_id, str(exc), db=db)
            health.guard(db=db)
    return processed
