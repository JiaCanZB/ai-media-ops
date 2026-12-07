"""自愈：熔断器、预算护栏、自动降级、异常自动暂停。"""
from __future__ import annotations

import json
import time

from app.config import SETTINGS
from app.db import get_state, now, session, set_state, today
from app.notify import notify


# ---------- 预算护栏 ----------

def record_cost(step: str, engine: str, tokens: int, cost_cny: float, db=None) -> None:
    with session(db) as con:
        con.execute(
            "INSERT INTO costs(day, step, engine, tokens, cost_cny, created_at) VALUES(?,?,?,?,?,?)",
            (today(), step, engine, tokens, cost_cny, now()),
        )


def today_spend(db=None) -> float:
    with session(db) as con:
        row = con.execute("SELECT COALESCE(SUM(cost_cny), 0) AS s FROM costs WHERE day = ?",
                          (today(),)).fetchone()
        return float(row["s"] or 0)


def budget_ok(extra: float = 0.0, db=None) -> bool:
    return (today_spend(db) + extra) <= SETTINGS.daily_budget_cny


# ---------- 熔断器 ----------

def _circuit_key(name: str) -> str:
    return f"circuit:{name}"


def circuit_open(name: str, db=None) -> bool:
    """熔断打开（冷却期内）时返回 True。"""
    with session(db) as con:
        raw = get_state(con, _circuit_key(name), "")
    if not raw:
        return False
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if data.get("fails", 0) < SETTINGS.circuit_fail_threshold:
        return False
    return (time.time() - data.get("opened_at", 0)) < SETTINGS.circuit_cooldown_sec


def record_failure(name: str, db=None) -> bool:
    """记录一次失败，达到阈值则打开熔断。返回是否刚打开。"""
    with session(db) as con:
        raw = get_state(con, _circuit_key(name), "")
        data = json.loads(raw) if raw else {"fails": 0, "opened_at": 0}
        data["fails"] = data.get("fails", 0) + 1
        opened = False
        if data["fails"] >= SETTINGS.circuit_fail_threshold and not data.get("opened_at"):
            data["opened_at"] = time.time()
            opened = True
        set_state(con, _circuit_key(name), json.dumps(data))
    if opened:
        notify(f"熔断已打开：{name}（冷却 {SETTINGS.circuit_cooldown_sec}s）", level="warn")
    return opened


def record_success(name: str, db=None) -> None:
    with session(db) as con:
        set_state(con, _circuit_key(name), json.dumps({"fails": 0, "opened_at": 0}))


def circuit_states(db=None) -> dict:
    with session(db) as con:
        rows = con.execute("SELECT key, value FROM system_state WHERE key LIKE 'circuit:%'").fetchall()
    out = {}
    for row in rows:
        try:
            data = json.loads(row["value"])
        except json.JSONDecodeError:
            continue
        name = row["key"].split(":", 1)[1]
        out[name] = {
            "fails": data.get("fails", 0),
            "open": circuit_open(name, db=db),
        }
    return out


# ---------- 暂停 / 恢复 ----------

def pause(reason: str = "manual", db=None) -> None:
    with session(db) as con:
        set_state(con, "paused", "1")
        set_state(con, "pause_reason", reason)
    notify(f"系统已暂停：{reason}", level="warn")


def resume(db=None) -> None:
    with session(db) as con:
        set_state(con, "paused", "0")
        set_state(con, "pause_reason", "")
    notify("系统已恢复运行")


def paused(db=None) -> bool:
    with session(db) as con:
        return get_state(con, "paused", "0") == "1"


def pause_reason(db=None) -> str:
    with session(db) as con:
        return get_state(con, "pause_reason", "")
