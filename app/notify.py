"""告警：Webhook 推送（飞书/企业微信），未配置时退回控制台。"""
from __future__ import annotations

import json
import sys

from app.config import SETTINGS


def notify(message: str, level: str = "info") -> None:
    line = f"[{level.upper()}] {message}"
    print(line, file=sys.stderr if level in {"warn", "error"} else sys.stdout)
    if not SETTINGS.notify_webhook:
        return
    try:
        import httpx  # 延迟导入：无依赖也能跑

        payload = {"msg_type": "text", "content": {"text": line}}
        httpx.post(SETTINGS.notify_webhook, json=payload, timeout=10)
    except Exception as exc:  # 告警失败不能影响主流程
        print(f"[WARN] 告警推送失败：{exc}", file=sys.stderr)


def notify_json(payload: dict, level: str = "info") -> None:
    notify(json.dumps(payload, ensure_ascii=False), level=level)
