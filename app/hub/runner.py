"""Router-Worker 任务执行器：支持快慢路径分流、线程直通与 Trace 透传。"""
from __future__ import annotations

from app.agents import analyst, learner, qc, scorer, writer
from app.hub import heal, health, tasks
from app.hub import state as S

FAST_PATH_STEPS = frozenset({"health_check", "gate_check"})


def classify_path(step: str) -> str:
    return "fast" if step in FAST_PATH_STEPS else "slow"


def dispatch_task(task: dict, db=None) -> dict:
    step = task["step"]
    task_id = task["id"]
    if step == "score":
        return scorer.score_topic(task["topic_id"], task_id=task_id, db=db)
    if step == "write":
        return writer.write_script(task["content_id"], task_id=task_id, db=db)
    if step == "qc":
        return qc.check(task["content_id"], task_id=task_id, db=db)
    if step in {"report", "analyze"}:
        return analyst.weekly_report(task_id=task_id, db=db)
    if step == "learn":
        return learner.learn(task_id=task_id, db=db)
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
            # 缺少交付许可时保留拦截结果。无人介入不等于质检通过。
            blocked = task["step"] == "qc" and gate.get("can_deliver") is not True
            dst = S.SUPER_BLOCKED if blocked else S.DONE

            tasks.transition(
                task_id,
                dst,
                error=gate.get("decision", "invalid_gate") if blocked else "",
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
