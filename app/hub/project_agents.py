"""可离线运行的三层项目编排样例。普通异常由最高层回派或隔离。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import mkdtemp

from app import db
from app.config import DATA_DIR, SETTINGS
from app.hub import decisions, runner, state as S, tasks

PROJECT_DEMO_DIR = DATA_DIR / "demos"
SCENARIOS = ("normal", "low-confidence", "high-risk")
GROUP_STEPS = {"content": frozenset({"write", "verify_evidence"}), "quality": frozenset({"qc"})}
HANDOFFS = frozenset({("content", "quality", "draft")})
EVIDENCE = "演示样本：在同一组 10 条稿件中记录了返工原因；不是线上运营数据。"


@dataclass
class ProjectTrace:
    project_id: str
    events: list[dict] = field(default_factory=list)

    def record(self, kind: str, sender: str, receiver: str, **details) -> None:
        self.events.append({
            "project_id": self.project_id, "seq": len(self.events) + 1,
            "kind": kind, "sender": sender, "receiver": receiver, **details,
        })


@dataclass(frozen=True)
class SuperAgent:
    """第一层：发目标和裁决；不直接执行或放行。"""
    trace: ProjectTrace

    def assign(self, group: str) -> None:
        if group not in GROUP_STEPS:
            raise ValueError(f"未授权项目组：{group}")
        self.trace.record("assign_scope", "super", f"{group}.transport",
                          objective="形成有证据的脚本并交质检", allowed_steps=sorted(GROUP_STEPS[group]))

    def handle_incident(self, database: Path, incident_id: str, *, confirmed: bool, ongoing: bool,
                        contained: bool, needs_immediate_action: bool) -> str:
        """只接受受信控制面给出的事件事实。内容和模型建议不提供这些标记。"""
        if not (incident_id.strip() and confirmed is True and ongoing is True and contained is False
                and needs_immediate_action is True):
            self.trace.record("super_decision", "super", "control", issue="incident_check",
                              decision="isolate", incident_id=incident_id)
            return S.SUPER_BLOCKED
        issue = "confirmed_active_incident"
        task_id = tasks.enqueue_review("group_v006.emergency", topic_id="", content_id="",
                                       reason=issue, key_parts=(incident_id,), db=database)
        self.trace.record("super_decision", "super", "human", issue=issue, decision="stop_and_alert",
                          incident_id=incident_id, task_id=task_id, task_state=S.AWAITING_REVIEW)
        return "awaiting_human"

    def decide(self, group: str, issue: str, *, recoverable: bool = False) -> str:
        decision = decisions.super_action(issue, recoverable=recoverable)
        self.trace.record("super_decision", "super", f"{group}.transport", issue=issue, decision=decision)
        return decision


@dataclass(frozen=True)
class TransportAgent:
    """第二层：本组派发及受控交接，越界时上报。"""
    group: str
    trace: ProjectTrace

    @property
    def address(self) -> str:
        return f"{self.group}.transport"

    def dispatch(self, step: str) -> None:
        if step not in GROUP_STEPS[self.group]:
            self.escalate("outside_scope", requested_step=step)
            raise PermissionError(f"{self.group} 无权派发 {step}")
        self.trace.record("dispatch", self.address, f"{self.group}.worker", step=step)

    def assign_to(self, worker: FoundationAgent, step: str, revision: int = 1) -> str:
        if worker.transport is not self:
            self.escalate("outside_scope", requested_step=step)
            raise PermissionError("不可直接派工给其他项目组的基础 Agent")
        self.dispatch(step)
        return worker._execute(step, revision)

    def can_forward(self, evidence: list[str], artifact_id: str) -> bool:
        """演示用的组内判断：缺证据不转发，交最高层裁决。"""
        if self.group != "content":
            self.escalate("outside_scope", requested_step="can_forward", artifact_id=artifact_id)
            raise PermissionError("只有内容组可发起脚本交接")
        decision = "handoff_allowed" if evidence else "escalate"
        self.trace.record("transport_decision", self.address, self.address,
                          artifact_id=artifact_id, decision=decision, provider="mock_rule")
        return bool(evidence)

    def handoff(self, target: TransportAgent, artifact_kind: str, artifact_id: str, revision: int = 1) -> None:
        if (target.trace is not self.trace or
                (self.group, target.group, artifact_kind) not in HANDOFFS or not artifact_id):
            self.escalate("invalid_handoff", target_group=target.group, artifact_kind=artifact_kind)
            raise PermissionError("未授权或缺少交付物的组间交接")
        self.trace.record("handoff", self.address, target.address,
                          artifact_kind=artifact_kind, artifact_id=artifact_id, revision=revision, status="offered")
        target._receive(self, artifact_kind, artifact_id, revision)

    def _receive(self, source: TransportAgent, artifact_kind: str, artifact_id: str, revision: int) -> None:
        self.trace.record("handoff_ack", self.address, source.address,
                          artifact_kind=artifact_kind, artifact_id=artifact_id, revision=revision, status="received")

    def escalate(self, issue: str, **context) -> None:
        self.trace.record("escalate", self.address, "super", issue=issue, **context)


@dataclass(frozen=True)
class FoundationAgent:
    """第三层：只返回本组执行结果。固定证据样本不会联网。"""
    transport: TransportAgent
    database: Path
    topic_id: str
    content_id: str

    def _execute(self, step: str, revision: int) -> str:
        trace = self.transport.trace
        details = {"step": step, "artifact_id": self.content_id, "revision": revision}
        if step == "verify_evidence":
            with db.session(self.database) as con:
                raw = con.execute("SELECT brief_json FROM contents WHERE id = ?", (self.content_id,)).fetchone()
                brief = json.loads(raw["brief_json"])
                brief["support"] = [EVIDENCE]
                con.execute("UPDATE contents SET brief_json = ? WHERE id = ?",
                            (json.dumps(brief, ensure_ascii=False), self.content_id))
            status = S.DONE
            details["provenance"] = "offline_fixture"
        else:
            task_id = tasks.enqueue(step, topic_id=self.topic_id, content_id=self.content_id,
                                    key_parts=(trace.project_id, self.transport.group, revision),
                                    db=self.database)
            runner.drain_queue(limit=1, db=self.database)
            with db.session(self.database) as con:
                status = con.execute("SELECT state FROM tasks WHERE id = ?", (task_id,)).fetchone()["state"]
            details["task_id"] = task_id
        trace.record("worker_result", f"{self.transport.group}.worker", self.transport.address,
                     status=status, **details)
        return status


def _seed(database: Path, scenario: str, topic_id: str, content_id: str) -> None:
    support = [] if scenario == "low-confidence" else [EVIDENCE]
    brief = {"goal": "讲清如何记录返工原因", "audience": "内容团队", "single_point": "先留证据",
             "hook": "先解释样本范围", "support": support, "must_exclude": ["收益承诺"]}
    with db.session(database) as con:
        con.execute("INSERT INTO topics(id, title, claim, source_note, risk_level, status, created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (topic_id, "怎么记录内容返工", "先保留证据", "offline_fixture",
                     "high" if scenario == "high-risk" else "low", "draft", db.now()))
        con.execute("INSERT INTO contents(id, topic_id, platform, format, brief_json, status, created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (content_id, topic_id, "douyin", "video", json.dumps(brief, ensure_ascii=False), "draft", db.now()))


def require_offline() -> None:
    if (SETTINGS.tool != "mock" or SETTINGS.fallback_tool != "mock" or SETTINGS.notify_webhook
            or SETTINGS.grokbot_api_key or SETTINGS.muse_api_key or SETTINGS.deepseek_api_key):
        raise ValueError("请在无密钥、无 Webhook，且主备工具均为 mock 的环境运行项目演示。")


def run_project_demo(scenario: str = "normal", *, decision_backend: str | None = None,
                     decision_case: str | None = None) -> dict:
    if decision_case is not None and decision_backend is None:
        raise ValueError("--decision-case 需要 --decision-backend。")
    decision_router = (decisions.offline_router(decision_backend, decision_case or "ok")
                       if decision_backend is not None else None)
    if scenario not in SCENARIOS:
        raise ValueError(f"未知演示情景：{scenario}")
    require_offline()
    PROJECT_DEMO_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = Path(mkdtemp(prefix="project-", dir=PROJECT_DEMO_DIR))
    database = db.init_db(run_dir / "project.db")
    trace = ProjectTrace(run_dir.name)
    top = SuperAgent(trace)
    content = TransportAgent("content", trace)
    quality = TransportAgent("quality", trace)
    top.assign(content.group)
    top.assign(quality.group)
    topic_id, content_id = "T-project", "C-project"
    _seed(database, scenario, topic_id, content_id)
    maker = FoundationAgent(content, database, topic_id, content_id)
    reviewer = FoundationAgent(quality, database, topic_id, content_id)

    def isolate(group: TransportAgent, issue: str, status: str) -> str:
        group.escalate(issue, artifact_id=content_id, task_state=status)
        top.decide(group.group, issue)
        return S.SUPER_BLOCKED

    def flow() -> str:
        revision = 1
        state = content.assign_to(maker, "write", revision=revision)
        if state != S.DONE:
            return isolate(content, "worker_blocked", state)

        with db.session(database) as con:
            raw = con.execute("SELECT brief_json FROM contents WHERE id = ?", (content_id,)).fetchone()
        if not content.can_forward(json.loads(raw["brief_json"]).get("support", []), content_id):
            content.escalate("low_confidence", artifact_id=content_id, missing="support")
            if top.decide(content.group, "low_confidence", recoverable=True) != "verify_evidence":
                return S.SUPER_BLOCKED
            if content.assign_to(maker, "verify_evidence") != S.DONE:
                return isolate(content, "evidence_unavailable", "blocked")
            revision += 1
            state = content.assign_to(maker, "write", revision=revision)
            if state != S.DONE:
                return isolate(content, "worker_blocked", state)

            with db.session(database) as con:
                raw = con.execute("SELECT brief_json FROM contents WHERE id = ?", (content_id,)).fetchone()
            if not content.can_forward(json.loads(raw["brief_json"]).get("support", []), content_id):
                return isolate(content, "evidence_still_missing", "blocked")

        if decision_router is not None:
            result = decision_router.evaluate(decisions.HandoffContext(has_evidence=True))
            for index, attempt in enumerate(result.attempts, start=1):
                trace.record("decision_attempt", content.address, content.address, artifact_id=content_id,
                             attempt=index, provider=attempt.provider, status=attempt.status,
                             mode="offline_fixture")
            trace.record("decision_result", content.address, content.address, artifact_id=content_id,
                         primary=decision_backend, provider=result.provider, decision=result.action,
                         reason=result.reason, mode="offline_fixture")
            if result.action != "continue_to_qc":
                content.escalate(result.reason, artifact_id=content_id, revision=revision)
                # 本地证据检查已经通过，只能交给独立质检，不能跳过质检。
                if top.decide(content.group, result.reason, recoverable=True) != "route_to_qc":
                    return S.SUPER_BLOCKED

        content.handoff(quality, "draft", content_id, revision=revision)
        state = quality.assign_to(reviewer, "qc", revision=revision)
        if state != S.DONE:
            return isolate(quality, "qc_requires_review", state)
        trace.record("handover_up", quality.address, "super", artifact_id=content_id,
                     revision=revision, status="ready_for_acceptance")
        return "ready_for_acceptance"

    status = flow()
    result = {"project_id": trace.project_id, "scenario": scenario, "status": status,
              "human_intervention": False, "auto_publish": False, "database": str(database), "events": trace.events}
    audit = run_dir / "project_trace.json"
    result["audit"] = str(audit)
    audit.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result
