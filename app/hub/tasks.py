"""任务队列：幂等入队、领取、流转、重试退避、死信。"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from app.config import SETTINGS
from app.db import get_state, now, session
from app.hub import state as S


def make_key(*parts: str) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def enqueue(step: str, topic_id: str = "", content_id: str = "", key_parts: tuple = (),
            max_attempt: int = 3, db=None) -> str:
    """幂等入队：同一个幂等键只会产生一个任务。"""
    key = make_key(step, topic_id, content_id, *key_parts)
    with session(db) as con:
        row = con.execute("SELECT id FROM tasks WHERE idempotency_key = ?", (key,)).fetchone()
        if row:
            return row["id"]
        task_id = f"TK-{uuid.uuid4().hex[:10]}"
        ts = now()
        con.execute(
            "INSERT INTO tasks(id, idempotency_key, step, topic_id, content_id, state, "
            "max_attempt, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (task_id, key, step, topic_id, content_id, S.QUEUED, max_attempt, ts, ts),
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
