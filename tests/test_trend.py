import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import cli, db
from app.agents.trend import weekly_trend
from app.config import SETTINGS

OLD = "2026-12-28 00:00:00"
NEW = "2027-01-04 00:00:00"


class TrendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = db.init_db(Path(tmp.name) / "ops #1.db")

    def add(self, key, captured, views=1000, gained=10, clicks=100, *,
            platform="douyin", window="24h", source="batch"):
        with db.session(self.path) as con:
            con.execute("INSERT OR IGNORE INTO contents(id, platform) VALUES (?, ?)", (key, platform))
            con.execute(
                "INSERT INTO metrics(content_id, captured_at, impressions, followers_gained, "
                "clicks, window, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (key, captured, views, gained, clicks, window, source),
            )

    def seed(self, baseline=10):
        for i in range(3):
            self.add(f"old-{i}", OLD, gained=baseline)
            self.add(f"new-{i}", NEW, 2000, 15)

    def compare(self, **kwargs):
        return weekly_trend(platform="douyin", window="24h", source="batch",
                            as_of=date(2027, 1, 11), db=self.path, **kwargs)

    def test_volume_masks_lower_efficiency(self):
        self.seed()
        self.add("alt-platform", OLD, platform="x")
        self.add("alt-window", NEW, window="72h")
        self.add("alt-source", NEW, source="another")
        self.add("too-early", "2026-12-27 23:59:59")
        self.add("too-late", "2027-01-11 00:00:00")
        report = self.compare()
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["previous"]["week"], "2026-W53")
        self.assertEqual(report["current"]["week"], "2027-W01")
        self.assertEqual(report["change"], {
            "followers_gained": 15, "from_impressions": 30,
            "from_efficiency": -15, "ctr_percentage_points": -5,
        })
        self.assertIn("每千曝光涨粉下降", report["next_step"])

    def test_latest_only_and_utc(self):
        self.seed()
        self.add("new-1", NEW, 2000, 15)
        self.add("old-1", "2027-01-04T01:00:00+02:00", 2000, 0, 0)
        self.add("new-2", OLD, 2000, 100)
        r = self.compare()
        self.assertEqual(r["previous"]["impressions"], 4000)
        self.assertEqual(r["previous"]["ctr_percent"], 5)
        self.assertEqual(r["current"]["valid_contents"], 3)
        self.assertEqual(r["change"]["from_efficiency"], 15)

    def test_tied_capture_conflict_stops_comparison(self):
        self.seed()
        self.add("new-1", "2027-01-04T08:00:00+08:00", 2000, 16)
        r = self.compare()
        self.assertIsNone(r["change"])
        self.assertEqual(r["current"]["conflicting_contents"], 1)
        self.assertIsNone(r["current"]["followers_gained"])

    def test_zero_is_not_missing_and_ctr_is_optional(self):
        self.seed(baseline=0)
        self.add("new-1", "2027-01-05", clicks=None)
        r = self.compare()
        self.assertEqual(r["previous"]["follows_per_1000_impressions"], 0)
        self.assertIsNone(r["change"]["ctr_percentage_points"])
        self.assertEqual(r["change"]["from_efficiency"], 40)

    def test_invalid_latest_never_falls_back(self):
        self.seed()
        self.add("new-1", "2027-01-05", gained=None)
        self.add("new-2", "2027-01-06", views=0)
        self.add("old-1", "2026-12-30", gained=-2)
        r = self.compare()
        self.assertEqual(r["current"]["invalid_contents"], 2)
        self.assertEqual(r["previous"]["invalid_contents"], 1)
        self.assertIsNone(r["change"])

    def test_insufficient_or_unfinished_weeks(self):
        self.assertIsNone(self.compare()["current"]["impressions"])
        self.add("single", NEW)
        self.assertEqual(self.compare()["status"], "insufficient_data")
        for week in ("2027-W02", "2027-W03", "2027-W53", "0001-W01"):
            with self.assertRaises(ValueError):
                self.compare(week=week)

    def test_cli_offline_and_private(self):
        self.seed()
        out = io.StringIO()
        with (patch.object(SETTINGS, "db_path", self.path),
              patch("app.agents.trend.today", return_value="2027-01-11"),
              patch("app.tools.hub_router.run_step", side_effect=AssertionError),
              redirect_stdout(out)):
            cli.main(["trend", "--platform", "douyin", "--window", "24h",
                      "--source", "batch", "--week", "2027-W01"])
        self.assertEqual(json.loads(out.getvalue()), self.compare())
        for value in ("old-0", "new-2", "batch", "ops #1"):
            self.assertNotIn(value, out.getvalue())

    def test_missing_database_not_created(self):
        missing = self.path.with_name("unknown.db")
        with self.assertRaises(ValueError):
            weekly_trend(platform="x", window="24h", source="s", db=missing)
        self.assertFalse(missing.exists())
