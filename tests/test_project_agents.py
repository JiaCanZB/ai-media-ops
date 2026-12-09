import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import db
from app.config import SETTINGS
from app.hub import project_agents as agents


class ProjectAgentsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        guard = patch.object(agents, "PROJECT_DEMO_DIR", self.root)
        guard.start()
        self.addCleanup(guard.stop)

    def test_normal_handoff_and_queue(self):
        result = agents.run_project_demo()
        self.assertEqual(result["status"], "awaiting_manual_packaging")
        self.assertFalse(result["auto_publish"])
        self.assertEqual(json.loads(Path(result["audit"]).read_text()), result)
        self.assertEqual(len([e for e in result["events"] if e["kind"] == "assign_scope"]), 2)
        [handoff] = [e for e in result["events"] if e["kind"] == "handoff"]
        self.assertEqual((handoff["sender"], handoff["receiver"], handoff["artifact_id"]),
                         ("content.transport", "quality.transport", "C-project"))
        [ack] = [e for e in result["events"] if e["kind"] == "handoff_ack"]
        [qc] = [e for e in result["events"] if e["kind"] == "dispatch" and e["step"] == "qc"]
        self.assertEqual((ack["sender"], ack["receiver"]), ("quality.transport", "content.transport"))
        self.assertLess(handoff["seq"], ack["seq"])
        self.assertLess(ack["seq"], qc["seq"])
        with db.session(Path(result["database"])) as con:
            rows = [(row["step"], row["state"], row["engine"])
                    for row in con.execute("SELECT step,state,engine FROM tasks ORDER BY rowid")]
            self.assertEqual(rows, [("write", "done", "mock"), ("qc", "done", "mock")])
            self.assertIsNone(con.execute("SELECT published_at FROM contents").fetchone()[0])

    def test_low_confidence_escalates_and_returns_to_same_group(self):
        result = agents.run_project_demo("low-confidence")
        self.assertEqual(result["status"], "awaiting_manual_packaging")
        events = result["events"]
        [up] = [e for e in events if e["kind"] == "escalate"]
        [decision] = [e for e in events if e["kind"] == "super_decision"]
        [evidence] = [e for e in events if e["kind"] == "worker_result" and e["step"] == "verify_evidence"]
        [handoff] = [e for e in events if e["kind"] == "handoff"]
        self.assertEqual((up["sender"], up["receiver"], up["issue"]),
                         ("content.transport", "super", "low_confidence"))
        self.assertEqual((decision["sender"], decision["receiver"], decision["decision"]),
                         ("super", "content.transport", "verify_evidence"))
        self.assertLess(up["seq"], decision["seq"])
        self.assertLess(decision["seq"], evidence["seq"])
        self.assertLess(evidence["seq"], handoff["seq"])
        self.assertEqual(evidence["provenance"], "offline_fixture")
        self.assertEqual([e["revision"] for e in events
                          if e["kind"] == "worker_result" and e["step"] == "write"], [1, 2])

    def test_high_risk_stays_at_human_gate(self):
        result = agents.run_project_demo("high-risk")
        self.assertEqual(result["status"], "awaiting_human")
        self.assertFalse(result["auto_publish"])
        self.assertFalse(any(e["kind"] == "handover_up" for e in result["events"]))
        [review] = [e for e in result["events"] if e["kind"] == "worker_result" and e["step"] == "qc"]
        self.assertEqual(review["status"], "awaiting_review")

    def test_worker_blockage_stops_handoff(self):
        with patch.object(agents.runner, "drain_queue", return_value=0):
            result = agents.run_project_demo()
        self.assertEqual(result["status"], "awaiting_human")
        self.assertTrue(any(e.get("issue") == "worker_blocked" for e in result["events"]))
        self.assertFalse(any(e["kind"] == "handoff" for e in result["events"]))

    def test_transport_refuses_out_of_scope_and_wrong_direction(self):
        trace = agents.ProjectTrace("project-permissions")
        transport = agents.TransportAgent("quality", trace)
        with self.assertRaises(PermissionError):
            transport.dispatch("write")
        with self.assertRaises(PermissionError):
            transport.handoff(agents.TransportAgent("content", trace), "draft", "C-project")
        self.assertEqual([e["issue"] for e in trace.events], ["outside_scope", "invalid_handoff"])

    def test_refuses_configured_remote_channel(self):
        for attr, value in (("deepseek_api_key", "not-a-real-key"), ("notify_webhook", "https://example.invalid")):
            with self.subTest(attr=attr), patch.object(SETTINGS, attr, value):
                with self.assertRaisesRegex(ValueError, "无密钥"):
                    agents.run_project_demo()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_project_runs_keep_separate_audits(self):
        first, second = agents.run_project_demo(), agents.run_project_demo()
        self.assertNotEqual(first["project_id"], second["project_id"])
        self.assertNotEqual(first["database"], second["database"])
        self.assertTrue(Path(first["audit"]).is_file())
        self.assertTrue(Path(second["audit"]).is_file())
