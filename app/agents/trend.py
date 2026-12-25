"""按内容的固定观察窗口拆解周涨粉变化。仅读取本地 SQLite。"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

from app.agents.analyst import week_bounds
from app.config import SETTINGS
from app.db import today

MIN_CONTENTS = 3

# 同一内容、固定窗口只算一次。取最新时点的所有行，不能靠插入顺序消解冲突。
_QUERY = """
WITH ranked AS (
    SELECT m.content_id, date(m.captured_at) AS day,
           m.impressions, m.clicks, m.followers_gained,
           DENSE_RANK() OVER (
               PARTITION BY m.content_id ORDER BY julianday(m.captured_at) DESC
           ) AS recency
    FROM metrics AS m JOIN contents AS c ON m.content_id = c.id
    WHERE c.platform = ? AND m.window = ? AND m.source = ?
      AND trim(m.content_id) <> ''
      AND date(m.captured_at) >= ? AND date(m.captured_at) < ?
)
SELECT DISTINCT content_id, day, impressions, clicks, followers_gained
FROM ranked WHERE recency = 1
"""


def _count(value):
    return isinstance(value, int) and value >= 0


def _summarize(week, contents):
    impressions = followers = clicks = conflicts = invalid = missing_clicks = 0
    for readings in contents.values():
        if len(readings) != 1:
            conflicts += 1
            continue
        views, clicked, gained = readings[0]
        if not (_count(views) and views > 0 and _count(gained)):
            invalid += 1
            continue
        impressions += views
        followers += gained
        if _count(clicked) and clicked <= views:
            clicks += clicked
        else:
            missing_clicks += 1

    valid = len(contents) - conflicts - invalid
    # 不显示剔除冲突或缺报后的部分合计，以免被误作整周数据。
    complete = valid > 0 and not invalid and not conflicts
    return {
        "week": week,
        "valid_contents": valid,
        "conflicting_contents": conflicts,
        "invalid_contents": invalid,
        "missing_or_invalid_clicks": missing_clicks,
        "impressions": impressions if complete else None,
        "followers_gained": followers if complete else None,
        "follows_per_1000_impressions": round(1000 * followers / impressions, 4) if complete else None,
        "clicks": clicks if complete and not missing_clicks else None,
        "ctr_percent": round(100 * clicks / impressions, 4) if complete and not missing_clicks else None,
    }


def weekly_trend(*, platform: str, window: str, source: str, week: str | None = None,
                 db: Path | None = None, as_of: date | None = None) -> dict:
    """Compare adjacent completed UTC weeks, assigning reimports to their latest capture."""
    if not all(value.strip() for value in (platform, window, source)):
        raise ValueError("平台、窗口和来源都不能为空")
    now = as_of or date.fromisoformat(today())
    label, start, end = week_bounds(week, as_of=now - timedelta(days=7))
    if end > now or start < date.min + timedelta(days=7):
        raise ValueError("请选择已结束且有上一周可供比较的 UTC 周")
    before = start - timedelta(days=7)
    prev_label, _, _ = week_bounds(as_of=before)

    previous, current = {}, {}
    uri = Path(db or SETTINGS.db_path).resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as con:
            params = (platform, window, source, before.isoformat(), end.isoformat())
            for content, day, views, clicks, gained in con.execute(_QUERY, params):
                group = previous if day < start.isoformat() else current
                group.setdefault(content, []).append((views, clicks, gained))
    except sqlite3.Error as exc:
        raise ValueError("无法读取运营数据库，请检查 OPS_DB、表结构和权限") from exc

    old = _summarize(prev_label, previous)
    new = _summarize(label, current)
    report = {"previous": old, "current": new, "minimum_per_week": MIN_CONTENTS,
              "status": "insufficient_data", "change": None}
    if any(w["conflicting_contents"] or w["invalid_contents"] for w in (old, new)):
        report["next_step"] = "核对同一时点的冲突记录，补齐有效曝光和新增关注后再比较。"
    elif min(old["valid_contents"], new["valid_contents"]) < MIN_CONTENTS:
        report["next_step"] = f"核对平台、窗口和来源，每周至少需要 {MIN_CONTENTS} 条不同内容。"
    else:
        # 用前周的精确效率作为基准。先改变曝光，再将剩余变化归入效率项。
        v0, v1 = old["impressions"], new["impressions"]
        f0, f1 = old["followers_gained"], new["followers_gained"]
        exposure = Fraction((v1 - v0) * f0, v0)
        efficiency = f1 - f0 - exposure
        ctr = None
        if old["clicks"] is not None and new["clicks"] is not None:
            difference = Fraction(new["clicks"], v1) - Fraction(old["clicks"], v0)
            ctr = round(float(100 * difference), 4)
        report["status"] = "ready"
        report["change"] = {
            "followers_gained": f1 - f0,
            "from_impressions": round(float(exposure), 4),
            "from_efficiency": round(float(efficiency), 4),
            "ctr_percentage_points": ctr,
        }
        if efficiency < 0:
            report["next_step"] = "每千曝光涨粉下降，按内容复核受众匹配和关注引导。"
        elif v1 < v0:
            report["next_step"] = "曝光下降，先核对两周发稿量，再比较单条内容触达。"
        else:
            report["next_step"] = "曝光和涨粉效率均未下降，保持相同窗口继续观察。"
    return report
