"""五组内容工作流：隔离 SQLite、确定性样本、版本绑定和有限返工。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from typing import Callable

from app import db
from app.config import DATA_DIR
from app.hub import decisions, gates, project_agents, state as S, tasks

DEMO_DIR = DATA_DIR / "demos"
SCENARIOS = ("normal", "rework", "rework-exhausted", "high-risk", "stale-audit",
             "missing-audit", "invalid-audit", "missing-evidence", "emergency")
ROLES = {
    "data": ("find_sources", "analyze_evidence"),
    "creative": ("plan_brief", "verify_brief"),
    "production": ("write_script", "assemble_draft"),
    "audit": ("inspect_draft", "write_report"),
    "acceptance": ("bind_review", "record_outcome"),
}
EDGES = {
    ("data", "creative", "evidence"), ("creative", "production", "brief"),
    ("production", "audit", "draft"), ("audit", "acceptance", "audit"),
    ("acceptance", "creative", "rework"), ("acceptance", "super", "acceptance"),
}
STONE = "DEMO-017"
ASSETS = ("IMG-017-FRONT", "CLIP-017-TILT", "IMG-017-SIDE")
SCOPE = "仅裸石，不含镶嵌"


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Ref:
    project_id: str
    artifact_id: str
    revision: int
    digest: str

    def as_dict(self) -> dict:
        return vars(self).copy()


@dataclass(frozen=True)
class Artifact:
    ref: Ref
    envelope: str

    @property
    def body(self) -> dict:
        return json.loads(self.envelope)["body"]

    def export(self) -> dict:
        return {**json.loads(self.envelope), "digest": self.ref.digest}

    def valid(self) -> bool:
        value = json.loads(self.envelope)
        return (
            (value["project_id"], value["artifact_id"], value["revision"])
            == (self.ref.project_id, self.ref.artifact_id, self.ref.revision)
            and hashlib.sha256(self.envelope.encode()).hexdigest() == self.ref.digest
        )


def make_artifact(project_id: str, kind: str, revision: int, body: dict, *,
                  parents: tuple[Ref, ...] = (), evidence: tuple[str, ...] = ()) -> Artifact:
    if any(parent.project_id != project_id for parent in parents):
        raise ValueError("不允许引用其他项目的产物。")
    envelope = _canonical({
        "project_id": project_id, "artifact_id": kind, "revision": revision,
        "parent_refs": [p.as_dict() for p in parents],
        "evidence_refs": list(evidence), "body": body,
    })
    return Artifact(Ref(project_id, kind, revision, hashlib.sha256(envelope.encode()).hexdigest()), envelope)


class Hold(Exception):
    """预期的业务阻塞，由传输层登记并升级。"""
    def __init__(self, group: str, reason: str, revision: int, details: dict | None = None):
        super().__init__(reason)
        self.group, self.reason, self.revision = group, reason, revision
        self.details = details or {}


def bound_review(draft: Artifact, report: Artifact | None) -> bool:
    return bool(
        report and draft.ref.artifact_id == "draft" and report.ref.artifact_id == "audit"
        and draft.valid() and report.valid() and report.ref.project_id == draft.ref.project_id
        and report.ref.revision == draft.ref.revision
        and report.export()["parent_refs"] == [draft.ref.as_dict()]
        and report.export()["evidence_refs"] == draft.export()["evidence_refs"]
    )


def route_acceptance(draft: Artifact, report: Artifact | None, reworks: int,
                     max_reworks: int, *, matched: bool) -> str:
    # 独立的风险信号比 blocked / awaiting_review 优先，不能靠技术返回覆盖。
    risk = draft.body.get("risk")
    if not isinstance(risk, str) or risk not in gates.VALID_RISKS or risk in gates.NEVER_AUTO_PUBLISH_RISKS:
        return "risk_blocked"
    if not report or not matched or not bound_review(draft, report):
        return "missing_or_stale_audit"
    audit = report.body
    if not isinstance(audit, dict):
        return "audit_gate_mismatch"
    gate, findings = audit.get("gate"), audit.get("findings")
    if (not isinstance(gate, dict) or not isinstance(findings, list)
            or audit.get("risk") != risk or gate.get("risk_level") != risk
            or gate.get("auto_publish") is not False or not isinstance(audit.get("hard_manual"), bool)):
        return "audit_gate_mismatch"
    if audit["hard_manual"] or gate.get("decision") == "manual_review":
        return "risk_blocked"
    # 版本一致仍需重算闸门。兼容只返回风险、决定与发布标记的简版报告。
    passed = not findings
    expected = gates.evaluate(risk, passed, seed_key=draft.ref.digest)
    if (audit.get("verdict") != ("pass" if passed else "reject")
            or gate.get("decision") != expected["decision"]
            or gate.get("qc_passed", passed) is not passed
            or gate.get("require_human", False) is not False
            or gate.get("can_deliver", expected["can_deliver"]) is not expected["can_deliver"]
            or gate.get("super_decision", expected["super_decision"]) != expected["super_decision"]):
        return "audit_gate_mismatch"
    if passed and expected["can_deliver"]:
        return "accepted"
    refs = draft.export()["evidence_refs"]
    if findings and refs and all(
        isinstance(f, dict) and f.get("recoverable") is True and f.get("evidence_refs") == refs
        and isinstance(f.get("code"), str) and f["code"].strip()
        and isinstance(f.get("action"), str) and f["action"].strip() for f in findings
    ):
        return "rework" if reworks < max_reworks else "rework_limit"
    return "audit_blocked"


class Workflow:
    def __init__(self, database: Path, project_id: str, scenario: str,
                 worker_counts: dict[str, int], max_reworks: int,
                 decision_backend: str | None, decision_case: str | None):
        self.database = database
        self.trace = project_agents.ProjectTrace(project_id)
        self.top = project_agents.SuperAgent(self.trace)
        self.scenario = scenario
        self.counts = worker_counts
        self.max_reworks = max_reworks
        self.decision_backend = decision_backend
        self.router = decisions.offline_router(decision_backend, decision_case or "ok") if decision_backend else None
        self.artifacts: dict[tuple[str, int], Artifact] = {}
        self.reworks = 0

    @staticmethod
    def address(group: str) -> str:
        return "super" if group == "super" else f"{group}.transport"

    def issue_artifact(self, kind: str, revision: int, body: dict, *parents: Artifact,
                       evidence: tuple[str, ...] = ()) -> Artifact:
        key = (kind, revision)
        if key in self.artifacts or any(
            not p.valid() or self.artifacts.get((p.ref.artifact_id, p.ref.revision)) != p for p in parents
        ):
            raise ValueError("产物版本重复，或父产物无效。")
        value = make_artifact(self.trace.project_id, kind, revision, body,
                              parents=tuple(p.ref for p in parents), evidence=evidence)
        self.artifacts[key] = value
        return value

    def transfer(self, sender: str, receiver: str, artifact: Artifact) -> None:
        ref = artifact.ref
        if ((sender, receiver, ref.artifact_id) not in EDGES or ref.project_id != self.trace.project_id
                or self.artifacts.get((ref.artifact_id, ref.revision)) != artifact or not artifact.valid()):
            raise PermissionError("跨组交接未授权或产物不匹配。")
        self.trace.record("handoff", self.address(sender), self.address(receiver), artifact=ref.as_dict())
        self.trace.record("handoff_ack", self.address(receiver), self.address(sender), artifact=ref.as_dict())

    def work(self, group: str, role: str, revision: int, fn: Callable):
        slot = ROLES[group].index(role) % self.counts[group] + 1
        endpoint = f"{group}.worker.{slot}"
        step = f"group_v006.{group}.{role}"
        task_id = tasks.enqueue(step, content_id="draft", key_parts=(self.trace.project_id, revision),
                                max_attempt=1, db=self.database)
        self.trace.record("dispatch", self.address(group), endpoint,
                          step=step, task_id=task_id, revision=revision)
        claimed = tasks.claim(limit=1, db=self.database)
        if [row["id"] for row in claimed] != [task_id]:
            raise Hold(group, "worker_unavailable", revision, {"task_id": task_id})
        try:
            value = fn()
        except Hold as exc:
            tasks.transition(task_id, S.FAILED, error=exc.reason, db=self.database)
            self.trace.record("worker_result", endpoint, self.address(group),
                              step=step, task_id=task_id, revision=revision, status=S.FAILED)
            raise
        tasks.transition(task_id, S.DONE, engine="offline_fixture", db=self.database)
        self.trace.record("worker_result", endpoint, self.address(group),
                          step=step, task_id=task_id, revision=revision, status=S.DONE)
        return value

    def resolve(self, hold: Hold, *, recoverable: bool = False) -> str:
        self.trace.record("escalate", self.address(hold.group), "super", issue=hold.reason,
                          revision=hold.revision, details=hold.details)
        return self.top.decide(hold.group, hold.reason, recoverable=recoverable)

    def escalate(self, hold: Hold) -> str:
        self.resolve(hold)
        task_id = tasks.isolate("group_v006.isolate", content_id="draft", reason=hold.reason,
                                key_parts=(self.trace.project_id, hold.revision), db=self.database)
        self.trace.record("isolated", "super", self.address(hold.group), issue=hold.reason,
                          revision=hold.revision, task_id=task_id, task_state=S.SUPER_BLOCKED)
        return S.SUPER_BLOCKED

    def data(self, attempt: int = 1) -> Artifact:
        def find() -> dict:
            return {
                "stock": {"id": "INV-017", "sku": STONE, "quantity": 1, "scope": SCOPE},
                "media": {} if self.scenario == "missing-evidence" else dict.fromkeys(ASSETS, STONE),
            }

        def analyze(raw: dict) -> Artifact:
            if set(raw["media"]) != set(ASSETS) or any(sku != STONE for sku in raw["media"].values()):
                raise Hold("data", "missing_evidence", attempt, {"expected_assets": list(ASSETS)})
            refs = (raw["stock"]["id"], *raw["media"])
            return self.issue_artifact("evidence", 1, {
                **raw, "source": "synthetic_fixture",
                "claims": [{"text": "展示一颗裸石，不含镶嵌", "source_ids": list(refs)}],
                "limits": ["不判断产地、处理方式或价格", "不是实际商品或运营数据"],
            }, evidence=refs)

        raw = self.work("data", "find_sources", attempt, find)
        return self.work("data", "analyze_evidence", attempt, lambda: analyze(raw))

    def creative(self, evidence: Artifact, revision: int, rework: Artifact | None) -> Artifact:
        refs = tuple(evidence.export()["evidence_refs"])

        def plan() -> dict:
            raw = evidence.body
            return {
                "sku": raw["stock"]["sku"], "scope": raw["stock"]["scope"],
                "angle": "同一颗裸石从正面转到侧面，留意亮面的位置。",
                "assets": list(ASSETS), "claims": raw["claims"], "limits": raw["limits"],
                "corrections": rework.body["findings"] if rework else [],
            }

        def verify(brief: dict) -> Artifact:
            source = evidence.body
            if (brief["sku"] != source["stock"]["sku"] or brief["scope"] != source["stock"]["scope"]
                    or set(brief["assets"]) != set(source["media"])
                    or any(not set(c["source_ids"]) <= set(refs) or not c["source_ids"]
                           for c in brief["claims"])):
                raise Hold("creative", "brief_evidence_mismatch", revision)
            parents = (evidence, rework) if rework is not None else (evidence,)
            return self.issue_artifact("brief", revision, brief, *parents, evidence=refs)

        planned = self.work("creative", "plan_brief", revision, plan)
        return self.work("creative", "verify_brief", revision, lambda: verify(planned))

    def production(self, brief: Artifact, revision: int) -> Artifact:
        def script() -> list[dict]:
            info = brief.body
            front, tilt, side = info["assets"]
            return [
                {"start": 0, "end": 4, "asset": front, "text": "先看正面"},
                {"start": 4, "end": 12, "asset": tilt, "text": info["angle"]},
                {"start": 12, "end": 16, "asset": side, "text": "这是同一颗裸石的侧面"},
                {"start": 16, "end": 20, "asset": front, "text": info["scope"]},
            ]

        def assemble(shots: list[dict]) -> Artifact:
            info = brief.body
            repairs = {f["code"] for f in info["corrections"]}
            applied = []
            if self.scenario in {"rework", "rework-exhausted", "high-risk", "stale-audit"}:
                # 模拟组装器误取旧素材和字幕。新版 Brief 中的处置单要求锁定当前值；
                # 超限用例注入持续故障，故意不响应修正，留给审核发现。
                if "ASSET_MISMATCH" not in repairs or self.scenario == "rework-exhausted":
                    shots[0]["asset"] = "IMG-018-FRONT"
                else:
                    applied.append("ASSET_MISMATCH")
                if "SCOPE_MISMATCH" not in repairs or self.scenario == "rework-exhausted":
                    shots[-1]["text"] = "包含镶嵌"
                else:
                    applied.append("SCOPE_MISMATCH")
            return self.issue_artifact("draft", revision, {
                "sku": info["sku"], "scope": shots[-1]["text"], "shots": shots,
                "applied_repairs": applied,
                "risk": "high" if self.scenario == "high-risk" else "low",
            }, brief, evidence=tuple(brief.export()["evidence_refs"]))

        shots = self.work("production", "write_script", revision, script)
        return self.work("production", "assemble_draft", revision, lambda: assemble(shots))

    def optional_decision(self, draft: Artifact) -> None:
        if self.router is None:
            return
        r = self.router.evaluate(decisions.HandoffContext(has_evidence=bool(draft.export()["evidence_refs"])))
        for attempt in r.attempts:
            self.trace.record("decision_attempt", self.address("production"), self.address("production"),
                              provider=attempt.provider, status=attempt.status, artifact=draft.ref.as_dict(),
                              mode="offline_fixture")
        self.trace.record("decision_result", self.address("production"), self.address("production"),
                          primary=self.decision_backend, provider=r.provider, decision=r.action,
                          reason=r.reason, artifact=draft.ref.as_dict(), mode="offline_fixture")
        if r.action != "continue_to_qc":
            hold = Hold("production", r.reason, draft.ref.revision, {"draft": draft.ref.as_dict()})
            if self.resolve(hold, recoverable=bool(draft.export()["evidence_refs"])) != "route_to_qc":
                raise hold

    def audit(self, draft: Artifact, brief: Artifact, evidence: Artifact) -> Artifact:
        revision = draft.ref.revision
        refs = tuple(draft.export()["evidence_refs"])

        def inspect() -> list[dict]:
            body, target, source = draft.body, brief.body, evidence.body
            findings = []

            def add(code, location, actual, expected, action, recoverable=True):
                findings.append({"code": code, "location": location, "actual": actual,
                                 "expected": expected, "action": action, "recoverable": recoverable,
                                 "evidence_refs": list(refs)})

            if (not draft.valid() or draft.export()["parent_refs"] != [brief.ref.as_dict()]
                    or evidence.ref.as_dict() not in brief.export()["parent_refs"]
                    or refs != tuple(evidence.export()["evidence_refs"])):
                add("DRAFT_MISMATCH", "稿件引用", "未绑定", "当前 Brief 与证据", "重新校验交接", False)
                return findings
            for i, shot in enumerate(body["shots"], start=1):
                if shot["asset"] not in target["assets"] or source["media"].get(shot["asset"]) != body["sku"]:
                    add("ASSET_MISMATCH", f"镜头 {i}", shot["asset"], list(target["assets"]),
                        f"改用货号 {target['sku']} 对应素材并复核")
            if body["scope"] != target["scope"]:
                add("SCOPE_MISMATCH", "片尾字幕", body["scope"], target["scope"], f"改为「{target['scope']}」")
            spans = [(shot["start"], shot["end"]) for shot in body["shots"]]
            if (not spans or spans[0][0] != 0 or spans[-1][1] != 20
                    or any(start >= end for start, end in spans)
                    or any(a[1] != b[0] for a, b in zip(spans, spans[1:]))):
                add("TIMECODE_GAP", "镜头时码", spans, "无空档 0–20 秒", "重新编排时间轴")
            return findings

        def report(findings: list[dict]) -> Artifact:
            risk = draft.body["risk"]
            gate = gates.evaluate(risk, not findings, seed_key=draft.ref.digest)
            if self.scenario == "invalid-audit" and revision == 1:
                # 版本和摘要均正确，但“待打包”与强制人审标记相互矛盾。
                gate["require_human"] = True
            report = self.issue_artifact("audit", revision, {
                "verdict": "reject" if findings else "pass", "risk": risk, "gate": gate,
                "hard_manual": risk in gates.NEVER_AUTO_PUBLISH_RISKS,
                "findings": findings,
            }, draft, evidence=refs)
            self.trace.record("audit_verdict", self.address("audit"), self.address("audit"),
                              artifact=report.ref.as_dict(), draft=draft.ref.as_dict(),
                              verdict=report.body["verdict"], risk=risk, gate=gate["decision"])
            return report

        findings = self.work("audit", "inspect_draft", revision, inspect)
        return self.work("audit", "write_report", revision, lambda: report(findings))

    def accept(self, draft: Artifact, report: Artifact | None) -> tuple[str, Artifact]:
        revision = draft.ref.revision
        matched = self.work("acceptance", "bind_review", revision, lambda: bound_review(draft, report))

        def decide() -> tuple[str, Artifact]:
            outcome = route_acceptance(draft, report, self.reworks, self.max_reworks, matched=matched)
            audit_state = "missing" if report is None else ("matched" if matched else "stale")
            audit_body = report.body if report is not None and matched else {}
            findings = audit_body.get("findings") if isinstance(audit_body, dict) else None
            summary = {"outcome": outcome, "draft": draft.ref.as_dict(),
                       "audit": report.ref.as_dict() if report else None,
                       "findings": findings if isinstance(findings, list) else [],
                       "matched": matched, "audit_state": audit_state,
                       "reworks": self.reworks, "auto_publish": False}
            if outcome == "audit_gate_mismatch":
                # 不把矛盾报告里的问题或修改要求带入新稿。
                summary["findings"] = []
                hold = Hold("acceptance", outcome, revision, {"draft": draft.ref.as_dict()})
                if self.reworks < self.max_reworks and self.resolve(hold, recoverable=True) == "repeat_review":
                    summary["outcome"] = outcome = "rework"
                    summary["reason"] = hold.reason
            elif outcome == "rework":
                hold = Hold("acceptance", "recoverable_findings", revision, summary.copy())
                if self.resolve(hold, recoverable=True) != "rework":
                    raise hold
            kind = "rework" if outcome == "rework" else "acceptance"
            parents = (draft, report) if report is not None else (draft,)
            record = self.issue_artifact(kind, revision, summary, *parents,
                                         evidence=tuple(draft.export()["evidence_refs"]))
            return outcome, record

        return self.work("acceptance", "record_outcome", revision, decide)

    def run(self) -> str:
        for group, roles in ROLES.items():
            self.trace.record("assign_scope", "super", self.address(group), allowed_roles=list(roles),
                              workers=self.counts[group], goal="合成裸石镜头单离线交付")
        try:
            if self.scenario == "emergency":
                # 明确的本地事故演练，不能由普通模型输出或稿件风险级别触发。
                return self.top.handle_incident(self.database, "fixture-incident", confirmed=True,
                                                ongoing=True, contained=False, needs_immediate_action=True)
            try:
                evidence = self.data()
            except Hold as hold:
                if hold.reason != "missing_evidence" or self.resolve(hold, recoverable=True) != "retry_sources":
                    raise
                evidence = self.data(attempt=2)
            self.transfer("data", "creative", evidence)
            rework = None
            for revision in range(1, self.max_reworks + 2):
                brief = self.creative(evidence, revision, rework)
                self.transfer("creative", "production", brief)
                draft = self.production(brief, revision)
                self.optional_decision(draft)
                self.transfer("production", "audit", draft)
                current_report = (None if self.scenario == "missing-audit"
                                  else self.audit(draft, brief, evidence))
                presented = self.artifacts[("audit", 1)] if (
                    self.scenario == "stale-audit" and revision == 2
                ) else current_report
                if presented is None:
                    self.trace.record("audit_missing", self.address("audit"), self.address("acceptance"),
                                      draft=draft.ref.as_dict())
                if not bound_review(draft, presented):
                    context = {"draft": draft.ref.as_dict(),
                               "received": presented.ref.as_dict() if presented else None}
                    hold = Hold("acceptance", "missing_or_stale_audit", revision, context)
                    if self.resolve(hold, recoverable=True) != "recover_audit":
                        raise hold
                    # 只取已登记的本版报告。未出单时最多补审一次。
                    presented = self.artifacts.get(("audit", revision))
                    if presented is None:
                        presented = self.audit(draft, brief, evidence)
                if presented is not None:
                    self.transfer("audit", "acceptance", presented)
                outcome, record = self.accept(draft, presented)
                if outcome == "accepted":
                    self.transfer("acceptance", "super", record)
                    return "ready_for_acceptance"
                if outcome != "rework":
                    raise Hold("acceptance", outcome, revision, record.body)
                self.reworks += 1
                self.transfer("acceptance", "creative", record)
                rework = record
        except Hold as hold:
            return self.escalate(hold)
        raise RuntimeError("返工循环未终止。")


def run_workflow(scenario: str = "normal", *, max_reworks: int | None = None,
                 worker_counts: dict[str, int] | None = None, decision_backend: str | None = None,
                 decision_case: str | None = None) -> dict:
    project_agents.require_offline()
    if scenario not in SCENARIOS:
        raise ValueError("未知五组演示场景。")
    if decision_case is not None and decision_backend is None:
        raise ValueError("--decision-case 需要 --decision-backend。")
    limit = (2 if scenario == "rework-exhausted" else 1) if max_reworks is None else max_reworks
    if type(limit) is not int or not 0 <= limit <= 10:
        raise ValueError("返工上限应为 0–10 次。")
    counts = {group: len(roles) for group, roles in ROLES.items()}
    for group, count in (worker_counts or {}).items():
        if group not in ROLES or type(count) is not int or not 1 <= count <= len(ROLES[group]):
            raise ValueError("每组必须设置 1 或 2 个执行 Agent。")
        counts[group] = count
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix="workflow-", dir=DEMO_DIR))
    database = db.init_db(directory / "workflow.db")
    workflow = Workflow(database, directory.name, scenario, counts, limit, decision_backend, decision_case)
    status = workflow.run()
    audit = directory / "workflow_trace.json"
    value = {
        "project_id": directory.name, "scenario": scenario, "status": status,
        "max_reworks": limit, "reworks": workflow.reworks, "auto_publish": False,
        "human_intervention": status == "awaiting_human",
        "database": str(database), "audit": str(audit), "events": workflow.trace.events,
        "artifacts": [a.export() for a in workflow.artifacts.values()],
    }
    audit.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return value
