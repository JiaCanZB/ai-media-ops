"""核心中枢、引擎路由、风险闸门与端到端闭环单元测试（零外部依赖）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app import cli, db
from app.agents import analyst, learner, qc, scorer, writer
from app.config import SETTINGS
from app.engines import router
from app.hub import gates, heal, health, runner, scheduler, tasks
from app.hub import state as S
from app.tools import base as tool_base
from app.tools import hub_router
from app.tools.deepseek import DeepSeekTool
from app.tools.grokbot import GrokBotTool
from app.tools.muse import MuseTool
from app.rules import load_rule


class HubAndPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "test_ops.db"
        db.init_db(self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _seed_pair(self, topic_id: str = "T-1", content_id: str = "C-1", title: str = "普通测试选题") -> None:
        brief = {
            "goal": "拉新",
            "audience": "内容新手",
            "single_point": "先把一条流水线跑通",
            "hook": "别再靠感觉发内容了",
            "support": ["留痕复盘", "模板固化"],
            "cta": "评论区交流你的卡点",
            "must_exclude": ["绝对化违禁词"],
        }
        with db.session(self.db_path) as con:
            con.execute(
                "INSERT INTO topics(id, title, claim, pillar, source_note, status, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (topic_id, title, "先跑通再扩张", "方法论", "评论区高频提问", "draft", db.now()),
            )
            con.execute(
                "INSERT INTO contents(id, topic_id, platform, format, brief_json, status, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (content_id, topic_id, "douyin", "video", json.dumps(brief, ensure_ascii=False), "draft", db.now()),
            )

    def test_state_transitions(self) -> None:
        self.assertTrue(S.can_transition(S.QUEUED, S.RUNNING))
        self.assertTrue(S.can_transition(S.AWAITING_REVIEW, S.APPROVED))
        with self.assertRaises(S.IllegalTransition):
            S.assert_transition(S.QUEUED, S.DONE)
        with self.assertRaises(S.IllegalTransition):
            S.assert_transition(S.DONE, S.QUEUED)

    def test_idempotent_enqueue_pause_and_dead_letter(self) -> None:
        t1 = tasks.enqueue("score", topic_id="T-1", key_parts=("k",), max_attempt=2, db=self.db_path)
        t2 = tasks.enqueue("score", topic_id="T-1", key_parts=("k",), max_attempt=2, db=self.db_path)
        self.assertEqual(t1, t2)

        heal.pause("maintenance", db=self.db_path)
        self.assertEqual(tasks.claim(db=self.db_path), [])
        heal.resume(db=self.db_path)

        claimed = tasks.claim(db=self.db_path)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(tasks.retry_or_dead(t1, "err1", db=self.db_path), S.QUEUED)
        self.assertEqual(tasks.retry_or_dead(t1, "err2", db=self.db_path), S.DEAD_LETTER)
        self.assertEqual(len(tasks.dead_letters(db=self.db_path)), 1)

    def test_gates_never_auto_publish_high_risk(self) -> None:
        self.assertFalse(gates.HIGH_RISK_AUTO_PUBLISH)
        high = gates.evaluate("high", qc_passed=True, seed_key="C-high")
        self.assertTrue(high["require_human"])
        self.assertFalse(high["auto_publish"])
        self.assertEqual(high["decision"], "manual_review")

        blocked = gates.evaluate("low", qc_passed=False, seed_key="C-bad")
        self.assertEqual(blocked["decision"], "blocked")
        self.assertTrue(blocked["require_human"])

        low = gates.evaluate("low", qc_passed=True, seed_key="C-low")
        self.assertEqual(low["decision"], "approved_for_package")
        self.assertFalse(low["require_human"])
        self.assertFalse(low["auto_publish"])

    def test_circuit_breaker_and_router_fallback(self) -> None:
        for _ in range(SETTINGS.circuit_fail_threshold):
            heal.record_failure("grok", db=self.db_path)
        self.assertTrue(heal.circuit_open("grok", db=self.db_path))

        res = router.run_step("score", "sys", "usr", context={"topic": {"title": "测试"}}, preferred="grok", db=self.db_path)
        self.assertEqual(res.engine, "mock")

    def test_health_guard_auto_pauses_on_budget_exceeded(self) -> None:
        heal.record_cost("write", "grok", 1000, SETTINGS.daily_budget_cny + 5.0, db=self.db_path)
        reasons = health.guard(db=self.db_path)
        self.assertIn("budget", reasons)
        self.assertTrue(heal.paused(db=self.db_path))
        rep = health.report(db=self.db_path)
        self.assertFalse(rep["healthy"])

    def test_end_to_end_agents_runner_and_scheduler(self) -> None:
        self._seed_pair("T-10", "C-10", title="高效内容流水线拆解")
        for step in ("score", "write", "qc"):
            tasks.enqueue(step, topic_id="T-10", content_id="C-10", key_parts=("e2e", step), db=self.db_path)

        sched = scheduler.HubScheduler(interval_sec=0)
        sched.register("drain", 0, lambda db=None: runner.drain_queue(limit=10, db=db))
        out = sched.run_once(db=self.db_path)
        self.assertEqual(out["ran"], ["drain"])
        self.assertEqual(tasks.stats(db=self.db_path).get(S.DONE), 3)

        report_out = analyst.weekly_report(db=self.db_path, export_path=self.root / "weekly.md")
        self.assertTrue((self.root / "weekly.md").exists())
        self.assertIn("diagnosis", report_out)

        learn_out = learner.learn(db=self.db_path, export_path=self.root / "proposals.md")
        self.assertTrue(learn_out["created_ids"])
        self.assertTrue((self.root / "proposals.md").exists())
        approved = learner.approve(learn_out["created_ids"][0], by="tester", db=self.db_path)
        self.assertEqual(approved["status"], "approved")

    def test_qc_blocks_banned_word_and_holds_high_risk(self) -> None:
        self._seed_pair("T-risk", "C-risk", title="金融理财配置逻辑")
        scored = scorer.score_topic("T-risk", db=self.db_path)
        self.assertEqual(scored["risk_level"], "high")

        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET script_md = ? WHERE id = ?", ("全网第一的稳赚方案，评论区见", "C-risk"))
        qc_res = qc.check("C-risk", db=self.db_path)
        self.assertFalse(qc_res["passed"])
        self.assertEqual(qc_res["gate"]["decision"], "blocked")

    def test_cli_demo_smoke(self) -> None:
        orig_demo_db = cli.DEMO_DB
        cli.DEMO_DB = self.root / "demo.db"
        try:
            cli.main(["demo"])
        finally:
            cli.DEMO_DB = orig_demo_db

    def test_peer_hub_tools_grokbot_muse_and_deepseek_cover_all_steps(self) -> None:
        self.assertEqual(GrokBotTool.supported_steps, tool_base.SUPPORTED_STEPS)
        self.assertEqual(MuseTool.supported_steps, tool_base.SUPPORTED_STEPS)
        self.assertEqual(DeepSeekTool.supported_steps, tool_base.SUPPORTED_STEPS)
        self.assertEqual(hub_router.normalize_tool_name("gorkbot"), "grokbot")
        self.assertEqual(hub_router.normalize_tool_name("grok"), "grokbot")
        self.assertEqual(hub_router.normalize_tool_name("muse"), "muse")
        self.assertEqual(hub_router.normalize_tool_name("ds"), "deepseek")
        self.assertEqual(hub_router.normalize_tool_name("deepseek"), "deepseek")

        catalog = {item["name"]: item for item in hub_router.tool_catalog(db=self.db_path)}
        self.assertEqual(set(catalog), {"grokbot", "muse", "deepseek", "mock"})
        for name in ("grokbot", "muse", "deepseek"):
            self.assertEqual(set(catalog[name]["supported_steps"]), set(tool_base.SUPPORTED_STEPS))

    def test_three_way_tool_compare_traces_and_reasoning_turn(self) -> None:
        self._seed_pair("T-cmp", "C-cmp", title="三工具对照赛马选题")
        cmp = hub_router.compare_tools(
            "score",
            "sys",
            "usr",
            context={"topic": {"title": "三工具对照赛马选题", "pillar": "方法论"}},
            db=self.db_path,
        )
        self.assertEqual(set(cmp["results"]), {"grokbot", "muse", "deepseek"})
        self.assertGreaterEqual(len(hub_router.recent_traces(limit=10, db=self.db_path)), 3)

        # 验证任意工具均可驱动全环节（含 learn）
        for tool_name in ("grokbot", "muse", "deepseek"):
            res = learner.learn(tool=tool_name, db=self.db_path, export_path=self.root / f"p_{tool_name}.md")
            self.assertTrue(res["proposals"])

        # 验证 DeepSeek 多轮工具调用保留 reasoning_content 规范
        msgs = tool_base.append_reasoning_turn(
            [{"role": "user", "content": "hi"}],
            {"role": "assistant", "content": "", "reasoning_content": "step-1", "tool_calls": [{"id": "1"}]},
        )
        self.assertEqual(msgs[-1]["reasoning_content"], "step-1")

    def test_super_agent_thread_pass_through_and_watchdog_recovery(self) -> None:
        self._seed_pair("T-wd", "C-wd", title="Watchdog 与线程直通测试")
        tid = tasks.enqueue("write", topic_id="T-wd", content_id="C-wd", key_parts=("wd",), db=self.db_path)
        tasks.append_thread_note("务必加上 3 秒悬念钩子", task_id=tid, content_id="C-wd", db=self.db_path)
        notes = tasks.list_thread_notes(task_id=tid, db=self.db_path)
        self.assertEqual(len(notes), 1)
        self.assertIn("悬念钩子", notes[0]["note"])

        # 模拟 running 任务超时僵死，验证 Watchdog 自动恢复回 queued
        claimed = tasks.claim(limit=1, db=self.db_path)
        self.assertEqual(len(claimed), 1)
        with db.session(self.db_path) as con:
            con.execute("UPDATE tasks SET updated_at = '2020-01-01 00:00:00' WHERE id = ?", (tid,))
        recovered = tasks.recover_stalled(timeout_sec=60, db=self.db_path)
        self.assertEqual(recovered, [tid])
        with db.session(self.db_path) as con:
            row = con.execute("SELECT state, attempt FROM tasks WHERE id = ?", (tid,)).fetchone()
        self.assertEqual(row["state"], S.QUEUED)
        self.assertEqual(row["attempt"], 1)

    def test_multi_platform_formats_x_280_and_bilingual_qc(self) -> None:
        platforms = load_rule("platforms", db=self.db_path)
        for p in ("douyin", "kuaishou", "xhs", "channels", "x", "tiktok", "facebook"):
            self.assertIn(p, platforms)

        # 1) X 短帖：生成 <=280 字符且包含英文 CTA 可直接通过
        self._seed_pair("T-x", "C-x", title="Stop guessing content ops")
        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET platform = 'x', format = 'post' WHERE id = 'C-x'")
        w_x = writer.write_script("C-x", db=self.db_path)
        self.assertLessEqual(w_x["script_chars"], 280)
        q_x = qc.check("C-x", db=self.db_path)
        self.assertTrue(q_x["passed"])

        # 2) X 超 280 字符拦截 + 英文禁止词拦截
        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET script_md = ? WHERE id = 'C-x'", ("Follow us! " + "a" * 280,))
        q_x_over = qc.check("C-x", db=self.db_path)
        self.assertFalse(q_x_over["passed"])

        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET script_md = ? WHERE id = 'C-x'", ("100% Guaranteed profit, follow now!",))
        q_x_ban = qc.check("C-x", db=self.db_path)
        self.assertFalse(q_x_ban["passed"])

        # 3) 小红书图文结构与英文高风险识别
        self._seed_pair("T-xhs", "C-xhs", title="小红书图文测试")
        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET platform = 'xhs', format = 'image_text' WHERE id = 'C-xhs'")
        writer.write_script("C-xhs", db=self.db_path)
        with db.session(self.db_path) as con:
            xhs_md = con.execute("SELECT script_md FROM contents WHERE id = 'C-xhs'").fetchone()["script_md"]
        self.assertIn("图集结构", xhs_md)

        self._seed_pair("T-fb", "C-fb", title="Best financial advice for beginners")
        with db.session(self.db_path) as con:
            con.execute("UPDATE contents SET platform = 'facebook', format = 'post' WHERE id = 'C-fb'")
        writer.write_script("C-fb", db=self.db_path)
        q_fb = qc.check("C-fb", db=self.db_path)
        self.assertEqual(q_fb["risk_level"], "high")
        self.assertEqual(q_fb["gate"]["decision"], "manual_review")

