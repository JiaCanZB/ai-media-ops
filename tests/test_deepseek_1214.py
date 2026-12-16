import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import SETTINGS
from app.tools import hub_router
from app.tools.base import BilledResponseError
from app.tools.deepseek import DeepSeekTool


class DeepSeek1214Tests(unittest.TestCase):
    def setUp(self):
        self.tool = DeepSeekTool()
        patcher = patch.multiple(
            SETTINGS, deepseek_allow_remote=True, deepseek_api_key="synthetic-not-a-key",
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

    def test_router_charges_truncated_response_then_falls_back(self):
        self.answer("must not appear in trace", "length")
        with patch.object(SETTINGS, "fallback_tool", "mock"), \
                patch.object(hub_router.heal, "budget_ok", return_value=True), \
                patch.object(hub_router.heal, "circuit_open", return_value=False), \
                patch.object(hub_router.heal, "record_success"), \
                patch.object(hub_router.heal, "record_failure"), \
                patch.object(hub_router.heal, "record_cost") as cost, \
                patch.object(hub_router, "_record_trace") as trace, \
                patch.object(hub_router, "notify"):
            result = hub_router.run_step("write", "json contract", "fixture", preferred="deepseek")
        self.assertEqual(result.tool, "mock")
        cost.assert_any_call("write", "deepseek", 150, .182, db=None)
        self.assertEqual(trace.call_args_list[0].kwargs["status"], "error")
        self.assertNotIn("must not appear", str(trace.call_args_list))
