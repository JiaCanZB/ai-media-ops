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
        emergency = scenario == "emergency"
        self.assertEqual(result["human_intervention"], emergency)
        self.assertEqual(tasks.stats(db=result["database"]).get(state.AWAITING_REVIEW, 0), int(emergency))
        return result

    def artifacts(self, result, kind):
        return [a for a in result["artifacts"] if a["artifact_id"] == kind]

    def events(self, result, kind):
        return [e for e in result["events"] if e["kind"] == kind]

    def handoffs(self, result):
        return [(e["sender"].split(".")[0], e["receiver"].split(".")[0], e["artifact"]["artifact_id"])
                for e in self.events(result, "handoff")]

    def assert_isolated(self, result, reason):
        self.assertEqual(result["status"], state.SUPER_BLOCKED)
        self.assertNotIn(("acceptance", "super", "acceptance"), self.handoffs(result))
        [event] = self.events(result, "isolated")
        self.assertEqual(event["issue"], reason)
        self.assertEqual(self.events(result, "super_decision")[-1]["decision"], "isolate")
        with db.session(result["database"]) as con:
            task = con.execute("SELECT state,error FROM tasks WHERE id=?", (event["task_id"],)).fetchone()
            self.assertEqual(tuple(task), (state.SUPER_BLOCKED, reason))
        self.assertEqual(tasks.claim(db=result["database"]), [])

    def test_emergency_stops_before_work_and_records_one_human_task(self):
        result = self.run_case("emergency", decision_backend="jev", decision_case="uncertain")
        self.assertEqual(result["status"], "awaiting_human")
        self.assertFalse(result["artifacts"])
        self.assertFalse(self.events(result, "decision_attempt"))
        [decision] = self.events(result, "super_decision")
        self.assertEqual((decision["receiver"], decision["decision"]), ("human", "stop_and_alert"))
        self.assertEqual(tasks.claim(db=result["database"]), [])

    def test_only_confirmed_uncontained_incident_needing_immediate_help_can_interrupt(self):
        top = project_agents.SuperAgent(project_agents.ProjectTrace("p"))
        database = db.init_db(gw.DEMO_DIR / "incident.db")
        facts = dict(confirmed=True, ongoing=True, contained=False, needs_immediate_action=True)
        for change in ({"confirmed": False}, {"confirmed": "true"}, {"ongoing": False},
                       {"contained": True}, {"needs_immediate_action": False}):
            with self.subTest(change=change):
                self.assertEqual(top.handle_incident(database, "incident-1", **{**facts, **change}),
                                 state.SUPER_BLOCKED)
        self.assertEqual(tasks.stats(db=database), {})
        for _ in range(2):
            self.assertEqual(top.handle_incident(database, "incident-1", **facts), "awaiting_human")
        self.assertEqual(tasks.stats(db=database), {state.AWAITING_REVIEW: 1})

    def test_normal_chain_and_queue(self):
        result = self.run_case("normal", worker_counts={"creative": 1})
        self.assertEqual(result["status"], "ready_for_acceptance")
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
        self.assertEqual(result["status"], "ready_for_acceptance")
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
                self.assert_isolated(result, "rework_limit")
                self.assertEqual(result["reworks"], limit)
                self.assertEqual(len(self.artifacts(result, "draft")), limit + 1)

    def test_high_risk_blocked_report_does_not_rework(self):
        result = self.run_case("high-risk", decision_backend="jev", decision_case="primary-unavailable")
        self.assert_isolated(result, "risk_blocked")
        [audit] = self.artifacts(result, "audit")
        self.assertEqual(audit["body"]["gate"]["decision"], "blocked")
        self.assertEqual(audit["body"]["risk"], "high")
        self.assertEqual(result["reworks"], 0)
        self.assertEqual([e["provider"] for e in self.events(result, "decision_attempt")], ["jev", "laya"])

    def test_stale_audit_is_replaced_only_by_the_matching_registered_report(self):
        result = self.run_case("stale-audit")
        self.assertEqual(result["status"], "ready_for_acceptance")
        self.assertEqual(self.events(result, "escalate")[-1]["details"]["received"]["revision"], 1)
        [record] = self.artifacts(result, "acceptance")
        self.assertEqual(record["body"]["audit"]["revision"], 2)
        self.assertEqual(record["body"]["audit"]["digest"], self.artifacts(result, "audit")[1]["digest"])
        self.assertTrue(record["body"]["matched"])
        self.assertEqual(self.events(result, "super_decision")[-1]["decision"], "recover_audit")

    def test_missing_audit_reissued_once_before_delivery(self):
        result = self.run_case("missing-audit")
        self.assertEqual(result["status"], "ready_for_acceptance")
        [missing] = self.events(result, "audit_missing")
        [report] = self.artifacts(result, "audit")
        self.assertEqual(report["parent_refs"], [missing["draft"]])
        [record] = self.artifacts(result, "acceptance")
        self.assertEqual(record["body"]["audit"]["digest"], report["digest"])
        self.assertEqual(self.events(result, "super_decision")[0]["decision"], "recover_audit")

    def test_audit_stage_returning_no_report_also_holds(self):
        with patch.object(gw.Workflow, "audit", return_value=None):
            result = self.run_case("normal")
        self.assert_isolated(result, "missing_or_stale_audit")
        self.assertEqual(self.artifacts(result, "acceptance")[0]["body"]["audit_state"], "missing")

    def test_contradictory_gate_requires_new_revision_and_new_audit(self):
        result = self.run_case("invalid-audit")
        self.assertEqual(result["status"], "ready_for_acceptance")
        self.assertEqual(result["reworks"], 1)
        [rework] = self.artifacts(result, "rework")
        self.assertEqual(rework["body"]["reason"], "audit_gate_mismatch")
        self.assertEqual(rework["body"]["findings"], [])
        [first, second] = self.artifacts(result, "audit")
        self.assertTrue(first["body"]["gate"]["require_human"])
        self.assertFalse(second["body"]["gate"]["require_human"])
        self.assertEqual(self.artifacts(result, "acceptance")[0]["body"]["audit"]["digest"], second["digest"])
        self.assert_isolated(self.run_case("invalid-audit", max_reworks=0), "audit_gate_mismatch")

    def test_incomplete_report_isolated_after_budget_without_key_error(self):
        def incomplete(workflow, draft, brief, evidence):
            return workflow.issue_artifact("audit", draft.ref.revision, {}, draft,
                                           evidence=tuple(draft.export()["evidence_refs"]))

        with patch.object(gw.Workflow, "audit", incomplete):
            result = self.run_case("normal")
        self.assert_isolated(result, "audit_gate_mismatch")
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
                self.assertEqual(route({**reject, "findings": [{**finding, **change}]}), "audit_blocked")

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
        self.assert_isolated(result, "missing_evidence")
        self.assertEqual([e["decision"] for e in self.events(result, "super_decision")],
                         ["retry_sources", "isolate"])
        self.assertFalse(self.handoffs(result))
        self.assertFalse(self.events(result, "decision_attempt"))

    def test_decision_uncertainty_cannot_skip_audit_or_override_risk(self):
        for case in ("uncertain", "both-unavailable", "human-review"):
            with self.subTest(case=case):
                result = self.run_case("normal", decision_backend="laya", decision_case=case)
                self.assertEqual(result["status"], "ready_for_acceptance")
                self.assertEqual(self.events(result, "super_decision")[0]["decision"], "route_to_qc")
                self.assertEqual(len(self.artifacts(result, "audit")), 1)
                risky = self.run_case("high-risk", decision_backend="laya", decision_case=case)
                self.assert_isolated(risky, "risk_blocked")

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
