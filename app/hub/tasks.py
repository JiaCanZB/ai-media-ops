"""任务队列：幂等入队、领取、流转、重试退避、死信。"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from app.config import SETTINGS
from app.db import get_state, now, session
from app.hub import state as S
from app.notify import notify


def make_key(*parts: str) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def enqueue(step: str, topic_id: str = "", content_id: str = "", key_parts: tuple = (),
            max_attempt: int = 3, db=None) -> str:
    """幂等入队：同一个幂等键只会产生一个任务。"""
    return _enqueue(step, topic_id, content_id, key_parts, max_attempt, S.QUEUED, None, db)


def enqueue_review(step: str, *, topic_id: str, content_id: str, reason: str,
                   key_parts: tuple = (), db=None) -> str:
    """原子创建人工待审记录，不经过可被执行器领取的 queued 状态。"""
    return _enqueue(step, topic_id, content_id, key_parts, 1, S.AWAITING_REVIEW, reason, db)


def isolate(step: str, *, content_id: str, reason: str, key_parts: tuple, db=None) -> str:
    """归档无法安全修复的项目，不进入人工队列，也不再被执行器领取。"""
    return _enqueue(step, "", content_id, key_parts, 1, S.SUPER_BLOCKED, reason, db)


def _enqueue(step, topic_id, content_id, key_parts, max_attempt, state, reason, db) -> str:
    key = make_key(step, topic_id, content_id, *key_parts)
    with session(db) as con:
        row = con.execute("SELECT id FROM tasks WHERE idempotency_key = ?", (key,)).fetchone()
        if row:
            return row["id"]
        task_id = f"TK-{uuid.uuid4().hex[:10]}"
        ts = now()
        con.execute(
            "INSERT INTO tasks(id, idempotency_key, step, topic_id, content_id, state, "
            "max_attempt, error, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (task_id, key, step, topic_id, content_id, state, max_attempt, reason, ts, ts),
        )
        return task_id


def is_paused(db=None) -> bool:
    with session(db) as con:
        return get_state(con, "paused", "0") == "1"


def claim(limit: int = 5, db=None) -> list[dict]:
    """领取到期任务；全局暂停时返回空列表。"""
    with session(db) as con:
        if get_state(con, "paused", "0") == "1":
            return []
        ts = now()
        rows = con.execute(
            "SELECT * FROM tasks WHERE state = ? AND (next_run_at IS NULL OR next_run_at <= ?) "
            "ORDER BY created_at LIMIT ?",
            (S.QUEUED, ts, limit),
        ).fetchall()
        claimed = []
        for row in rows:
            S.assert_transition(row["state"], S.RUNNING)
            con.execute(
                "UPDATE tasks SET state = ?, updated_at = ? WHERE id = ?",
                (S.RUNNING, ts, row["id"]),
            )
            claimed.append(dict(row))
        return claimed


def transition(task_id: str, dst: str, error: str = "", engine: str = "", tokens: int = 0,
               cost_cny: float = 0.0, db=None) -> None:
    with session(db) as con:
        row = con.execute("SELECT state FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise ValueError(f"任务不存在：{task_id}")
        S.assert_transition(row["state"], dst)
        con.execute(
            "UPDATE tasks SET state = ?, error = ?, engine = COALESCE(NULLIF(?, ''), engine), "
            "tokens = tokens + ?, cost_cny = cost_cny + ?, updated_at = ? WHERE id = ?",
            (dst, error, engine, tokens, cost_cny, now(), task_id),
        )


def retry_or_dead(task_id: str, error: str, db=None) -> str:
    """失败处理：未超限则退避重试，超限进死信。"""
    with session(db) as con:
        row = con.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            raise ValueError(f"任务不存在：{task_id}")
        attempt = row["attempt"] + 1
        if attempt >= row["max_attempt"]:
            con.execute(
                "UPDATE tasks SET state = ?, attempt = ?, error = ?, updated_at = ? WHERE id = ?",
                (S.DEAD_LETTER, attempt, error, now(), task_id),
            )
            return S.DEAD_LETTER
        delay = SETTINGS.retry_base_sec * (2 ** (attempt - 1))
        next_run = (datetime.now(timezone.utc) + timedelta(seconds=delay)).strftime("%Y-%m-%d %H:%M:%S")
        con.execute(
            "UPDATE tasks SET state = ?, attempt = ?, error = ?, next_run_at = ?, updated_at = ? "
            "WHERE id = ?",
            (S.QUEUED, attempt, error, next_run, now(), task_id),
        )
        return S.QUEUED


def stats(db=None) -> dict:
    with session(db) as con:
        rows = con.execute("SELECT state, COUNT(*) AS n FROM tasks GROUP BY state").fetchall()
        return {r["state"]: r["n"] for r in rows}


def dead_letters(db=None) -> list[dict]:
    with session(db) as con:
        rows = con.execute(
            "SELECT * FROM tasks WHERE state = ? ORDER BY updated_at DESC LIMIT 50", (S.DEAD_LETTER,)
        ).fetchall()
        return [dict(r) for r in rows]


def append_thread_note(
    note: str,
    task_id: str = "",
    content_id: str = "",
    author: str = "owner",
    db=None,
) -> int:
    """Super-Agent 线程直通：中途补充的人工指令直接挂接到任务/内容上下文。"""
    with session(db) as con:
        cur = con.execute(
            "INSERT INTO thread_notes(task_id, content_id, author, note, created_at) VALUES(?,?,?,?,?)",
            (task_id, content_id, author, note, now()),
        )
        return int(cur.lastrowid)


def list_thread_notes(task_id: str = "", content_id: str = "", db=None) -> list[dict]:
    clauses = []
    params: list[str] = []
    if task_id:
        clauses.append("task_id = ?")
        params.append(task_id)
    if content_id:
        clauses.append("content_id = ?")
        params.append(content_id)
    if not clauses:
        return []
    where = " OR ".join(clauses)
    with session(db) as con:
        rows = con.execute(
            f"SELECT * FROM thread_notes WHERE {where} ORDER BY id ASC",
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]


def recover_stalled(timeout_sec: int | None = None, db=None) -> list[str]:
    """Super-Agent Watchdog：巡检超时卡死的 running 任务并自动转入退避重试或死信。"""
    limit_sec = SETTINGS.task_timeout_sec if timeout_sec is None else timeout_sec
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=limit_sec)).strftime("%Y-%m-%d %H:%M:%S")
    with session(db) as con:
        rows = con.execute(
            "SELECT id FROM tasks WHERE state = ? AND updated_at <= ?",
            (S.RUNNING, cutoff),
        ).fetchall()
    recovered: list[str] = []
    for row in rows:
        tid = row["id"]
        next_state = retry_or_dead(tid, f"watchdog: running 超过 {limit_sec}s 自动恢复", db=db)
        recovered.append(tid)
        notify(f"Watchdog 恢复僵死任务 {tid} -> {next_state}", level="warn")
    return recovered
