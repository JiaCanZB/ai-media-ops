"""中枢运行日志：只写本地控制台，不把恢复、隔离或演练推送给人。"""
from __future__ import annotations

import json
import sys


def notify(message: str, level: str = "info") -> None:
    line = f"[{level.upper()}] {message}"
    print(line, file=sys.stderr if level in {"warn", "error"} else sys.stdout)


def notify_json(payload: dict, level: str = "info") -> None:
    notify(json.dumps(payload, ensure_ascii=False), level=level)
