"""自愈：熔断器、预算护栏、自动降级、异常自动暂停。"""
from __future__ import annotations

import json
import math
import time
import uuid

from app.config import SETTINGS
from app.db import REMOTE_COST_SCHEMA, get_state, now, session, set_state, today
from app.notify import notify


# ---------- 预算护栏 ----------

def _insert_cost(con, day: str, step: str, engine: str, tokens: int, cost_cny: float) -> None:
    con.execute(
        "INSERT INTO costs(day, step, engine, tokens, cost_cny, created_at) VALUES(?,?,?,?,?,?)",
        (day, step, engine, tokens, cost_cny, now()),
    )


def record_cost(step: str, engine: str, tokens: int, cost_cny: float, db=None) -> None:
    with session(db) as con:
        _insert_cost(con, today(), step, engine, tokens, cost_cny)


def _sum_spend(con, day: str) -> float:
    row = con.execute("SELECT COALESCE(SUM(cost_cny), 0) AS s FROM costs WHERE day = ?",
                      (day,)).fetchone()
    return float(row["s"] or 0)


def today_spend(db=None) -> float:
    with session(db) as con:
        return _sum_spend(con, today())


def budget_ok(extra: float = 0.0, db=None) -> bool:
    # Watchdog 判断已确认支出；付费调用必须另走下方的原子预留。
    return (today_spend(db) + extra) <= SETTINGS.daily_budget_cny


def reserve_remote_cost(cost_cny: float | None, db=None) -> str | None:
    """在与其他 worker 共用的 SQLite 库预占本 UTC 日额度，失败不发请求。"""
    limit = SETTINGS.daily_budget_cny
    if cost_cny is None or not math.isfinite(cost_cny) or cost_cny <= 0 or not math.isfinite(limit) or limit <= 0:
        return None
    hold = uuid.uuid4().hex
    with session(db) as con:
        con.execute("BEGIN IMMEDIATE")
        # 旧工作库升级时按需建立表，不需要删除或重置已有数据。
        con.execute(REMOTE_COST_SCHEMA)
        day = today()
        pending = con.execute(
            "SELECT COALESCE(SUM(cost_cny), 0) AS s FROM remote_cost_reservations WHERE day = ?",
            (day,),
        ).fetchone()["s"]
        if round(_sum_spend(con, day) + float(pending) + cost_cny, 6) > limit:
            return None
        con.execute("INSERT INTO remote_cost_reservations(id, day, cost_cny) VALUES(?,?,?)",
                    (hold, day, cost_cny))
    return hold


def settle_remote_cost(hold: str, step: str, engine: str, tokens: int, cost_cny: float, db=None) -> None:
    """确认用量后原子替换预留；用量未知则保留当日占额，不伪造实付。"""
    with session(db) as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT day FROM remote_cost_reservations WHERE id = ?", (hold,)).fetchone()
        if row is None:
            raise RuntimeError("付费请求的预算预留不存在")
        _insert_cost(con, row["day"], step, engine, tokens, cost_cny)
        con.execute("DELETE FROM remote_cost_reservations WHERE id = ?", (hold,))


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
