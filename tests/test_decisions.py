import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app import db
from app.hub import decisions, project_agents, state, tasks


class OfflineDecisionTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        mock = patch.object(project_agents, "PROJECT_DEMO_DIR", Path(work.name))
        mock.start()
        self.addCleanup(mock.stop)

    def run_case(self, backend, case="ok", scenario="normal"):
        result = project_agents.run_project_demo(
            scenario, decision_backend=backend, decision_case=case,
        )
        self.assertEqual(result, json.loads(Path(result["audit"]).read_text()))
        self.assertFalse(result["auto_publish"])
        attempts = [e for e in result["events"] if e["kind"] == "decision_attempt"]
        self.assertTrue(all(e["mode"] == "offline_fixture" for e in attempts))
        return result, [(e["provider"], e["status"]) for e in attempts]

    def test_either_backend_can_be_primary(self):
        for backend in decisions.BACKENDS:
            with self.subTest(backend=backend):
                result, attempts = self.run_case(backend)
                self.assertEqual(attempts, [(backend, "ok")])
                self.assertEqual(result["status"], "awaiting_manual_packaging")

    def test_switch_once_in_both_directions_on_technical_failure(self):
        for main, backup in (("laya", "jev"), ("jev", "laya")):
            for case, status in (("primary-unavailable", "unavailable"),
                                 ("primary-invalid", "invalid_response")):
                with self.subTest(main=main, case=case):
                    result, attempts = self.run_case(main, case)
                    self.assertEqual(attempts, [(main, status), (backup, "ok")])
                    self.assertEqual(result["status"], "awaiting_manual_packaging")

    def test_manual_hold_is_persisted_and_not_claimable(self):
        cases = (
            ("both-unavailable", "backends_failed", [("laya", "unavailable"), ("jev", "unavailable")]),
            ("uncertain", "uncertain", [("laya", "uncertain")]),
            ("human-review", "backend_requested_review", [("laya", "ok")]),
        )
        for case, reason, expected in cases:
            with self.subTest(case=case):
                result, attempts = self.run_case("laya", case)
                self.assertEqual(attempts, expected)
                self.assertEqual(result["status"], "awaiting_human")
                self.assertFalse({"handoff", "handover_up"} & {e["kind"] for e in result["events"]})
                escalations = [e for e in result["events"] if e["kind"] == "escalate"]
                self.assertEqual(len(escalations), 1)
                with db.session(result["database"]) as con:
                    rows = con.execute("SELECT id, state, error FROM tasks WHERE step='decision_review'").fetchall()
                    self.assertEqual([tuple(row) for row in rows],
                                     [(escalations[0]["task_id"], state.AWAITING_REVIEW, reason)])
                self.assertEqual(tasks.claim(db=result["database"]), [])

    def test_high_risk_still_waits_for_human_after_fallback(self):
        result, attempts = self.run_case("jev", "primary-unavailable", "high-risk")
        self.assertEqual(attempts, [("jev", "unavailable"), ("laya", "ok")])
        self.assertEqual(result["status"], "awaiting_human")
        self.assertNotIn("handover_up", {e["kind"] for e in result["events"]})
        with db.session(result["database"]) as con:
            row = con.execute("SELECT state FROM tasks WHERE step='qc'").fetchone()
            self.assertEqual(row["state"], state.AWAITING_REVIEW)

    def test_missing_evidence_never_asks_a_model(self):
        primary, fallback = Mock(), Mock()
        result = decisions.DecisionRouter(primary, fallback).evaluate(decisions.HandoffContext(False))
        self.assertEqual((result.action, result.reason), ("human_review", "insufficient_evidence"))
        primary.evaluate.assert_not_called()
        fallback.evaluate.assert_not_called()

    def test_project_checks_evidence_before_using_backend(self):
        result, _ = self.run_case("jev", scenario="low-confidence")
        seq = next(e["seq"] for e in result["events"] if e["kind"] == "decision_attempt")
        self.assertTrue(any(e["kind"] == "worker_result" and e.get("step") == "verify_evidence"
                            and e["seq"] < seq for e in result["events"]))
        self.assertEqual(result["status"], "awaiting_manual_packaging")

    def test_explicit_case_requires_backend(self):
        with self.assertRaises(ValueError):
            project_agents.run_project_demo(decision_case="uncertain")
