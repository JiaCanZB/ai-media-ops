"""规则加载器：优先读取数据库 rules 表最新版本，未配置时回退默认 JSON。"""
from __future__ import annotations

import json
from pathlib import Path

from app.db import session

RULES_DIR = Path(__file__).resolve().parent


def load_rule(name: str, db=None) -> dict:
    key = f"rules.{name}"
    try:
        with session(db) as con:
            row = con.execute(
                "SELECT value_json FROM rules WHERE key = ? ORDER BY version DESC LIMIT 1",
                (key,),
            ).fetchone()
            if row and row["value_json"]:
                return json.loads(row["value_json"])
    except Exception:
        # 初始化前或无表场景下回退本地 JSON
        pass

    path = RULES_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"规则文件不存在：{path}")
    return json.loads(path.read_text(encoding="utf-8"))
