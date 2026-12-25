"""数据库：SQLite 起步，schema 一次建全，后续用 ALTER 迁移。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import SETTINGS

REMOTE_COST_SCHEMA = """
CREATE TABLE IF NOT EXISTS remote_cost_reservations (
  id TEXT PRIMARY KEY,
  day TEXT NOT NULL,
  cost_cny REAL NOT NULL
);
"""

SCHEMA = REMOTE_COST_SCHEMA + """
CREATE TABLE IF NOT EXISTS topics (
  id TEXT PRIMARY KEY,
  title TEXT,
  claim TEXT,
  pillar TEXT,
  source_url TEXT,
  source_note TEXT,
  score_rel REAL, score_heat REAL, score_diff REAL, score_exec REAL, score_time REAL,
  score_total REAL,
  risk_level TEXT DEFAULT 'low',
  status TEXT DEFAULT 'draft',
  decided_by TEXT, decided_at TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS contents (
  id TEXT PRIMARY KEY,
  topic_id TEXT,
  platform TEXT,
  format TEXT,
  brief_json TEXT,
  script_md TEXT,
  prompt_version TEXT,
  asset_paths TEXT,
  qc_report_json TEXT,
  qc_by TEXT, qc_at TEXT,
  gate_decision TEXT,
  publish_url TEXT, published_at TEXT,
  status TEXT DEFAULT 'draft',
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  step TEXT,
  topic_id TEXT,
  content_id TEXT,
  state TEXT DEFAULT 'queued',
  attempt INTEGER DEFAULT 0,
  max_attempt INTEGER DEFAULT 3,
  error TEXT,
  engine TEXT,
  tokens INTEGER DEFAULT 0,
  cost_cny REAL DEFAULT 0,
  next_run_at TEXT,
  created_at TEXT, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  content_id TEXT,
  window TEXT,
  impressions INTEGER, clicks INTEGER, ctr REAL,
  watch_3s REAL, finish_rate REAL,
  likes INTEGER, comments INTEGER, saves INTEGER, shares INTEGER,
  followers_gained INTEGER, leads INTEGER, gmv REAL,
  source TEXT, captured_at TEXT
);

CREATE TABLE IF NOT EXISTS rules (
  key TEXT, version INTEGER,
  value_json TEXT,
  updated_by TEXT, updated_at TEXT, reason TEXT,
  PRIMARY KEY (key, version)
);

CREATE TABLE IF NOT EXISTS learnings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT,
  scope TEXT,
  proposal TEXT,
  status TEXT DEFAULT 'pending',
  approved_by TEXT, applied_at TEXT
);

CREATE TABLE IF NOT EXISTS costs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT, step TEXT, engine TEXT,
  tokens INTEGER, cost_cny REAL,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS system_state (
  key TEXT PRIMARY KEY,
  value TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS traces (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trace_id TEXT,
  task_id TEXT,
  step TEXT,
  tool TEXT,
  model TEXT,
  path_type TEXT DEFAULT 'slow',
  status TEXT,
  latency_ms INTEGER DEFAULT 0,
  tokens_in INTEGER DEFAULT 0,
  tokens_out INTEGER DEFAULT 0,
  cache_hit_tokens INTEGER DEFAULT 0,
  cost_cny REAL DEFAULT 0,
  error TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS thread_notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT,
  content_id TEXT,
  author TEXT,
  note TEXT,
  created_at TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path or SETTINGS.db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(target)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    con = connect(path)
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db(path: Path | None = None) -> Path:
    target = Path(path or SETTINGS.db_path)
    with session(target) as con:
        con.executescript(SCHEMA)
    return target


def get_state(con: sqlite3.Connection, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM system_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO system_state(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, now()),
    )
