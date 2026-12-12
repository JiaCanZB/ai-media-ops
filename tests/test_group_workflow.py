import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import db
from app.hub import group_workflow as gw, project_agents, state, tasks


class GroupWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for module, name in ((gw, "DEMO_DIR"), (project_agents, "PROJECT_DEMO_DIR")):
            override = patch.object(module, name, root)
            override.start()
            self.addCleanup(override.stop)

    def run_case(self, scenario, **kwargs):
        result = gw.run_workflow(scenario, **kwargs)
        self.assertEqual(result, json.loads(Path(result["audit"]).read_text()))
        self.assertFalse(result["auto_publish"])
        return result

    def artifacts(self, result, kind):
        return [a for a in result["artifacts"] if a["artifact_id"] == kind]

    def events(self, result, kind):
        return [e for e in result["events"] if e["kind"] == kind]

    def handoffs(self, result):
        return [(e["sender"].split(".")[0], e["receiver"].split(".")[0], e["artifact"]["artifact_id"])
                for e in self.events(result, "handoff")]

    def assert_manual(self, result, reason):
        self.assertEqual(result["status"], "awaiting_human")
        self.assertNotIn(("acceptance", "super", "acceptance"), self.handoffs(result))
        [escalation] = self.events(result, "escalate")
        self.assertEqual(escalation["issue"], reason)
        with db.session(result["database"]) as con:
            task = con.execute("SELECT state,error FROM tasks WHERE id=?", (escalation["task_id"],)).fetchone()
            self.assertEqual(tuple(task), (state.AWAITING_REVIEW, reason))
        self.assertEqual(tasks.claim(db=result["database"]), [])

    def test_normal_chain_and_queue(self):
        result = self.run_case("normal", worker_counts={"creative": 1})
        self.assertEqual(result["status"], "awaiting_manual_packaging")
        self.assertEqual(self.handoffs(result), [
            ("data", "creative", "evidence"), ("creative", "production", "brief"),
            ("production", "audit", "draft"), ("audit", "acceptance", "audit"),
            ("acceptance", "super", "acceptance"),
        ])
        self.assertEqual(self.events(result, "assign_scope")[1]["workers"], 1)
        creative_workers = {e["receiver"] for e in self.events(result, "dispatch")
                            if e["sender"] == "creative.transport"}
        self.assertEqual(creative_workers, {"creative.worker.1"})
        for dispatch in self.events(result, "dispatch"):
            if dispatch["sender"] != "data.transport":
                self.assertTrue(any(e["sender"] == dispatch["sender"] and e["seq"] < dispatch["seq"]
                                    for e in self.events(result, "handoff_ack")))
        draft, audit, acceptance = (self.artifacts(result, kind)[0] for kind in ("draft", "audit", "acceptance"))
        self.assertEqual(audit["parent_refs"][0]["digest"], draft["digest"])
        self.assertEqual(acceptance["body"]["draft"]["digest"], draft["digest"])
        self.assertEqual(tasks.stats(db=result["database"]), {state.DONE: 10})

    def test_rework_returns_to_creative_and_repeats_production_and_audit(self):
        result = self.run_case("rework")
        self.assertEqual(result["status"], "awaiting_manual_packaging")
        self.assertEqual(result["reworks"], 1)
        self.assertEqual(self.handoffs(result)[4:], [
            ("acceptance", "creative", "rework"), ("creative", "production", "brief"),
            ("production", "audit", "draft"), ("audit", "acceptance", "audit"),
            ("acceptance", "super", "acceptance"),
        ])
        first, current = self.artifacts(result, "draft")
        rejected, passed = self.artifacts(result, "audit")
        self.assertNotEqual(first["digest"], current["digest"])
        self.assertEqual(["reject", "pass"], [rejected["body"]["verdict"], passed["body"]["verdict"]])
        self.assertEqual(rejected["parent_refs"][0]["digest"], first["digest"])
        self.assertEqual(passed["parent_refs"][0]["digest"], current["digest"])
        self.assertEqual(current["body"]["shots"][0]["asset"], "IMG-017-FRONT")
        self.assertEqual(current["body"]["scope"], gw.SCOPE)
        self.assertEqual(current["body"]["applied_repairs"], ["ASSET_MISMATCH", "SCOPE_MISMATCH"])
        [rework] = self.artifacts(result, "rework")
        findings = rework["body"]["findings"]
        self.assertEqual([i["code"] for i in findings], ["ASSET_MISMATCH", "SCOPE_MISMATCH"])
        self.assertTrue(all(i["evidence_refs"] and i["action"] for i in findings))
        self.assertEqual(self.artifacts(result, "brief")[1]["body"]["corrections"], findings)

    def test_rework_limit_enforced_including_zero(self):
        for limit in (0, 2):
            with self.subTest(limit=limit):
                result = self.run_case("rework-exhausted", max_reworks=limit)
                self.assert_manual(result, "rework_limit")
                self.assertEqual(result["reworks"], limit)
                self.assertEqual(len(self.artifacts(result, "draft")), limit + 1)

    def test_high_risk_blocked_report_does_not_rework(self):
        result = self.run_case("high-risk", decision_backend="jev", decision_case="primary-unavailable")
        self.assert_manual(result, "risk_requires_human")
        [audit] = self.artifacts(result, "audit")
        self.assertEqual(audit["body"]["gate"]["decision"], "blocked")
        self.assertEqual(audit["body"]["risk"], "high")
        self.assertEqual(result["reworks"], 0)
        self.assertEqual([e["provider"] for e in self.events(result, "decision_attempt")], ["jev", "laya"])

    def test_stale_audit_stops_handoff_before_delivery(self):
        result = self.run_case("stale-audit")
        self.assert_manual(result, "missing_or_stale_audit")
        [record] = self.artifacts(result, "acceptance")
        self.assertEqual(record["body"]["draft"]["revision"], 2)
        self.assertEqual(record["body"]["audit"]["revision"], 1)
        self.assertFalse(record["body"]["matched"])
        self.assertEqual(record["body"]["audit_state"], "stale")
        self.assertEqual(record["body"]["findings"], [])

    def test_missing_audit_registers_a_manual_hold_without_a_fake_handoff(self):
        result = self.run_case("missing-audit")
        self.assert_manual(result, "missing_or_stale_audit")
        self.assertNotIn(("audit", "acceptance", "audit"), self.handoffs(result))
        [missing] = self.events(result, "audit_missing")
        [record] = self.artifacts(result, "acceptance")
        self.assertEqual(record["body"]["audit_state"], "missing")
        self.assertIsNone(record["body"]["audit"])
        self.assertEqual(record["body"]["findings"], [])
        self.assertEqual(record["parent_refs"], [missing["draft"]])

    def test_audit_stage_returning_no_report_also_holds(self):
        with patch.object(gw.Workflow, "audit", return_value=None):
            result = self.run_case("normal")
        self.assert_manual(result, "missing_or_stale_audit")
        self.assertEqual(self.artifacts(result, "acceptance")[0]["body"]["audit_state"], "missing")

    def test_matched_audit_cannot_override_a_contradictory_gate(self):
        result = self.run_case("invalid-audit")
        self.assert_manual(result, "audit_gate_mismatch")
        [record] = self.artifacts(result, "acceptance")
        self.assertTrue(record["body"]["matched"])
        self.assertEqual(record["body"]["audit_state"], "matched")
        self.assertEqual(result["reworks"], 0)

    def test_incomplete_report_reaches_manual_queue_without_key_error(self):
        def incomplete(workflow, draft, brief, evidence):
            return workflow.issue_artifact("audit", 1, {}, draft,
                                           evidence=tuple(draft.export()["evidence_refs"]))

        with patch.object(gw.Workflow, "audit", incomplete):
            result = self.run_case("normal")
        self.assert_manual(result, "audit_gate_mismatch")
        self.assertEqual(self.artifacts(result, "acceptance")[0]["body"]["findings"], [])

    def test_review_checks_evidence_and_strict_boolean_flags(self):
        draft = gw.make_artifact("p", "draft", 1, {"risk": "low"}, evidence=("A",))

        def route(body, evidence=("A",)):
            report = gw.make_artifact("p", "audit", 1, body, parents=(draft.ref,), evidence=evidence)
            return gw.route_acceptance(draft, report, 0, 1, matched=True)

        gate = gw.gates.evaluate("low", True)
        body = {"verdict": "pass", "risk": "low", "hard_manual": False, "gate": gate, "findings": []}
        self.assertEqual(route(body, ("B",)), "missing_or_stale_audit")
        for change in ({"findings": None}, {"gate": None}, {"hard_manual": 0},
                       {"gate": {**gate, "qc_passed": False}}, {"gate": {**gate, "auto_publish": True}}):
            with self.subTest(change=change):
                self.assertEqual(route({**body, **change}), "audit_gate_mismatch")
        reject = {**body, "gate": gw.gates.evaluate("low", False), "verdict": "reject"}
        finding = {"code": "ASSET_MISMATCH", "action": "换图", "recoverable": True, "evidence_refs": ["A"]}
        self.assertEqual(route({**reject, "findings": [finding]}), "rework")
        for change in ({"recoverable": "false"}, {"evidence_refs": []}, {"action": ""}, {"code": None}):
            with self.subTest(change=change):
                self.assertEqual(route({**reject, "findings": [{**finding, **change}]}), "audit_requires_human")

    def test_old_pass_missing_cross_project_and_wrong_digest_are_not_approval(self):
        v1 = gw.make_artifact("p", "draft", 1, {"risk": "low", "text": "旧版"})
        v2 = gw.make_artifact("p", "draft", 2, {"risk": "low", "text": "新版"})
        old_pass = gw.make_artifact("p", "audit", 1, {
            "verdict": "pass", "risk": "low", "hard_manual": False,
            "gate": {"risk_level": "low", "decision": "approved_for_package", "auto_publish": False},
            "findings": [],
        }, parents=(v1.ref,))
        forged_v2 = gw.make_artifact("p", "draft", 2, {"risk": "low", "text": "不同摘要"})
        wrong_digest = gw.make_artifact("p", "audit", 2, old_pass.body, parents=(forged_v2.ref,))
        external = gw.make_artifact("other-project", "audit", 2, old_pass.body)
        self.assertEqual(gw.route_acceptance(v1, old_pass, 0, 1, matched=True), "accepted")
        for report in (None, old_pass, wrong_digest, external):
            with self.subTest(report=report):
                self.assertFalse(gw.bound_review(v2, report))
                self.assertEqual(gw.route_acceptance(v2, report, 0, 1, matched=True),
                                 "missing_or_stale_audit")

    def test_missing_evidence_stops_before_creative(self):
        result = self.run_case("missing-evidence", decision_backend="laya")
        self.assert_manual(result, "missing_evidence")
        self.assertFalse(self.handoffs(result))
        self.assertFalse(self.events(result, "decision_attempt"))

    def test_v005_decision_hold_before_audit(self):
        result = self.run_case("normal", decision_backend="laya", decision_case="uncertain")
        self.assert_manual(result, "uncertain")
        self.assertEqual([e["provider"] for e in self.events(result, "decision_attempt")], ["laya"])
        self.assertFalse(self.artifacts(result, "audit"))

    def test_isolated_workflows(self):
        a, b = self.run_case("normal"), self.run_case("normal")
        self.assertNotEqual(a["database"], b["database"])
        self.assertNotEqual(self.artifacts(a, "draft")[0]["digest"], self.artifacts(b, "draft")[0]["digest"])

    def test_refuses_external_config_and_invalid_input(self):
        with patch.object(project_agents.SETTINGS, "notify_webhook", "https://example.invalid"):
            with self.assertRaises(ValueError):
                self.run_case("normal")
        for options in ({"max_reworks": 11}, {"worker_counts": {"creative": 0}},
                        {"worker_counts": {"other": 1}}, {"decision_case": "ok"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.run_case("normal", **options)

    def test_legacy_missing_evidence_trace_uses_current_revision(self):
        result = project_agents.run_project_demo("low-confidence")
        events = result["events"]
        qc = next(e for e in events if e["kind"] == "worker_result" and e["step"] == "qc")
        self.assertEqual(qc["revision"], 2)
        for kind in ("handoff", "handoff_ack", "handover_up"):
            self.assertEqual(self.events(result, kind)[0]["revision"], 2)
