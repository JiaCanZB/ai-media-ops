import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import db
from app.config import SETTINGS
from app.hub import heal, health
from app.tools import hub_router
from app.tools.base import BilledResponseError
from app.tools.deepseek import DeepSeekTool


class DeepSeek1214Tests(unittest.TestCase):
    def setUp(self):
        self.tool = DeepSeekTool()
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.database = db.init_db(Path(workspace.name) / "test.db")
        patcher = patch.multiple(
            SETTINGS, deepseek_allow_remote=True, deepseek_api_key="synthetic-not-a-key",
            daily_budget_cny=20.0, fallback_tool="mock",
            deepseek_model="deepseek-flash", deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_max_tokens=640, deepseek_thinking=False, deepseek_reasoning_effort="low",
            deepseek_price_in_per_1k=1., deepseek_price_cache_hit_per_1k=.1,
            deepseek_price_out_per_1k=2.,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.post = Mock()
        fake = patch.dict(sys.modules, httpx=SimpleNamespace(post=self.post))
        fake.start()
        self.addCleanup(fake.stop)
        self.answer()

    def answer(self, content='{"evidence":[]}', finish="stop", **fields):
        self.post.return_value.json.return_value = {
            "choices": [{"finish_reason": finish,
                         "message": {"content": content, "reasoning_content": "not for storage", **fields}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "prompt_cache_hit_tokens": 20},
        }

    def test_requires_opt_in_and_valid_rates(self):
        for setting, value in (("deepseek_allow_remote", False), ("deepseek_price_out_per_1k", 0.),
                               ("deepseek_price_in_per_1k", float("nan")), ("deepseek_max_tokens", 32000)):
            with patch.object(SETTINGS, setting, value):
                self.assertFalse(self.tool.available())
                with self.assertRaises(RuntimeError):
                    self.tool.execute("write", "json contract", "synthetic")
        self.post.assert_not_called()

    def test_explicit_off_mode_cap_and_cache_cost(self):
        r = self.tool.execute("write", "json contract", "synthetic")
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(payload["max_tokens"], 640)
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertNotIn("reasoning_effort", payload)
        self.assertNotIn("tools", payload)
        self.assertEqual(r.reasoning_content, "")
        self.assertEqual(r.cost_cny, .182)
        self.assertEqual(r.cache_hit_tokens, 20)

    def test_thinking_is_an_explicit_limited_option(self):
        with patch.multiple(SETTINGS, deepseek_thinking=True, deepseek_reasoning_effort="high"):
            self.tool.execute("qc", "json contract", "synthetic")
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["thinking"], {"type": "enabled"})
        self.assertEqual(payload["reasoning_effort"], "high")

    def test_invalid_outputs_are_metered_without_content_leak(self):
        for content, finish, fields in (("", "stop", {}), ('{"evidence":[]}', "length", {}),
                                         ("synthetic private payload", "stop", {}),
                                         ('{"evidence":[]}', "stop", {"tool_calls": [{"id": "fake"}]})):
            with self.subTest(finish=finish, fields=fields):
                self.answer(content, finish, **fields)
                with self.assertRaises(BilledResponseError) as ctx:
                    self.tool.execute("write", "json contract", "synthetic")
                self.assertEqual(ctx.exception.cost_cny, .182)
                self.assertNotIn("synthetic private payload", str(ctx.exception))

    def run_remote(self):
        return hub_router.run_step("write", "json contract", "fixture", preferred="deepseek", db=self.database)

    def traces(self):
        return hub_router.recent_traces(db=self.database)

    def test_router_charges_truncated_response_then_falls_back(self):
        self.answer("must not appear in trace", "length")
        self.assertEqual(self.run_remote().tool, "mock")
        self.assertEqual(heal.today_spend(self.database), .182)
        billed = next(t for t in self.traces() if t["tool"] == "deepseek")
        self.assertEqual((billed["status"], billed["tokens_in"], billed["tokens_out"], billed["cost_cny"]),
                         ("error", 100, 50, .182))
        self.assertNotIn("must not appear", str(self.traces()))

    def test_empty_and_malformed_choices_do_not_lose_known_usage(self):
        envelope = self.post.return_value.json.return_value
        for choices in ([], None, [{"message": {"content": {"source": "not for storage"}}}],
                        [{"unexpected": "not for storage"}]):
            envelope["choices"] = choices
            with self.subTest(choices=choices), self.assertRaises(BilledResponseError) as caught:
                self.tool.execute("write", "json contract", "fixture")
            err = caught.exception
            self.assertTrue(err.usage_reported)
            self.assertEqual((err.tokens_in, err.tokens_out, err.cache_hit, err.cost_cny), (100, 50, 20, .182))
            self.assertNotIn("not for storage", str(err))
        envelope["choices"] = []
        self.assertEqual(self.run_remote().tool, "mock")
        self.assertEqual(heal.today_spend(self.database), .182)
        with db.session(self.database) as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM remote_cost_reservations").fetchone()[0], 0)

    def test_no_paid_call_on_zero_insufficient_or_already_spent_budget(self):
        quote = self.tool.quote_remote_cost("json contract", "fixture")
        for budget in (0.0, quote - .000001):
            with self.subTest(budget=budget), patch.object(SETTINGS, "daily_budget_cny", budget):
                self.assertEqual(self.run_remote().tool, "mock")
        self.post.assert_not_called()
        with patch.object(SETTINGS, "daily_budget_cny", quote):
            self.assertEqual(self.run_remote().tool, "deepseek")
            self.assertEqual(self.run_remote().tool, "mock")  # 实际扣费后，剩余预算不足下一次报价
        self.post.assert_called_once()
        self.assertEqual(heal.today_spend(self.database), .182)
        skips = [t for t in self.traces() if t["status"] == "skipped_budget"]
        self.assertEqual(len(skips), 3)

    def test_other_worker_cannot_use_same_unsettled_budget(self):
        quote = self.tool.quote_remote_cost("json contract", "fixture")
        def while_remote_in_flight(*args, **kwargs):
            if self.post.call_count == 1:
                # 模拟第二个 worker 正好在首个请求已预留、尚未记账时尝试。
                self.assertEqual(self.run_remote().tool, "mock")
            return self.post.return_value
        self.post.side_effect = while_remote_in_flight
        with patch.object(SETTINGS, "daily_budget_cny", quote):
            self.assertEqual(self.run_remote().tool, "deepseek")
        self.post.assert_called_once()
        self.assertEqual(heal.today_spend(self.database), .182)

    def test_missing_usage_keeps_reservation_instead_of_treating_call_as_free(self):
        quote = self.tool.quote_remote_cost("json contract", "fixture")
        self.post.return_value.json.return_value.pop("usage")
        with patch.object(SETTINGS, "daily_budget_cny", quote):
            self.assertEqual(self.run_remote().tool, "deepseek")
            self.assertEqual(self.run_remote().tool, "mock")
        self.post.assert_called_once()
        self.assertEqual(heal.today_spend(self.database), 0)
        self.assertIn("ok_usage_unknown", {t["status"] for t in self.traces()})
        with db.session(self.database) as con:
            self.assertEqual(con.execute("SELECT cost_cny FROM remote_cost_reservations").fetchone()[0], quote)

    def test_timeout_fallback_circuit_and_protective_pause_do_not_send_webhook(self):
        self.post.side_effect = TimeoutError("private fixture must not leak")
        with patch.multiple(SETTINGS, notify_webhook="https://example.invalid/synthetic-webhook",
                            circuit_fail_threshold=1, backlog_threshold=-1):
            self.assertEqual(self.run_remote().tool, "mock")
            self.assertTrue(heal.circuit_open("deepseek", db=self.database))
            self.assertIn("backlog", health.guard(db=self.database))
            heal.resume(db=self.database)
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[0], "https://api.deepseek.com/v1/chat/completions")
        self.assertIn("error_usage_unknown", {t["status"] for t in self.traces()})
        self.assertNotIn("private fixture", str(self.traces()))

    def test_grokbot_and_muse_use_the_same_budget_guard_and_output_cap(self):
        config = {
            "grokbot_base_url": "https://example.invalid/grok", "grokbot_api_key": "fixture",
            "grokbot_model": "fake-grok", "grokbot_max_tokens": 192,
            "grokbot_price_in_per_1k": 1., "grokbot_price_out_per_1k": 2.,
            "muse_base_url": "https://example.invalid/muse", "muse_api_key": "fixture",
            "muse_model": "fake-muse", "muse_max_tokens": 256,
            "muse_price_in_per_1k": 1., "muse_price_out_per_1k": 2.,
        }
        with patch.multiple(SETTINGS, **config):
            for peer, max_tokens in (("grokbot", 192), ("muse", 256)):
                def run_peer():
                    return hub_router.run_step("write", "json contract", "fixture", preferred=peer, db=self.database)
                with self.subTest(peer=peer):
                    self.post.reset_mock()
                    with patch.object(SETTINGS, "daily_budget_cny", 0):
                        self.assertEqual(run_peer().tool, "mock")
                    with patch.object(SETTINGS, f"{peer}_price_out_per_1k", 0):
                        self.assertEqual(run_peer().tool, "mock")
                    self.post.assert_not_called()
                    self.assertEqual(run_peer().tool, peer)
                    self.post.assert_called_once()
                    self.assertEqual(self.post.call_args.kwargs["json"]["max_tokens"], max_tokens)

    def test_existing_db_can_reserve_without_manual_migration(self):
        with db.session(self.database) as con:
            con.execute("DROP TABLE remote_cost_reservations")
        self.assertEqual(self.run_remote().tool, "deepseek")
        self.post.assert_called_once()
        self.assertEqual(heal.today_spend(self.database), .182)
