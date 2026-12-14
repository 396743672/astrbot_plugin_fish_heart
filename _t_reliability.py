"""鱼心 F01–F06 的自包含离线回归测试：python -B -X utf8 _t_reliability.py"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


def _package(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__path__ = []
    sys.modules[name] = mod
    return mod


def _decorator(*args, **kwargs):
    return lambda obj: obj


def _install_astrbot_stub() -> None:
    astrbot = _package("astrbot")
    api = _package("astrbot.api")
    event = _package("astrbot.api.event")
    components = _package("astrbot.api.message_components")
    star = _package("astrbot.api.star")
    core = _package("astrbot.core")
    message = _package("astrbot.core.message")
    result = _package("astrbot.core.message.message_event_result")
    star_core = _package("astrbot.core.star")
    star_tools = _package("astrbot.core.star.star_tools")

    logger = types.SimpleNamespace(
        debug=lambda *a, **k: None,
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        error=lambda *a, **k: None,
    )
    api.logger = logger
    event.AstrMessageEvent = object
    event.filter = types.SimpleNamespace(
        command=_decorator,
        on_llm_request=_decorator,
        on_llm_response=_decorator,
    )
    components.Plain = str
    star.Context = object
    star.Star = object
    star.register = _decorator
    result.MessageChain = list
    star_tools.StarTools = object
    astrbot.api = api
    astrbot.core = core
    api.event = event
    api.message_components = components
    api.star = star
    core.message = message
    core.star = star_core
    message.message_event_result = result
    star_core.star_tools = star_tools


def _load_fish():
    _install_astrbot_stub()
    path = Path(__file__).resolve().with_name("main.py")
    spec = importlib.util.spec_from_file_location("fish_reliability_under_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fish = _load_fish()


class ReliabilityTests(unittest.TestCase):
    @staticmethod
    def _bare_core():
        h = fish.EmotionCore.__new__(fish.EmotionCore)
        h._peek_state_ctx = fish.ContextVar("test_peek", default=None)
        h._legacy_state = {}
        h._multi_persona_enabled = lambda: False
        return h

    def test_f01_empty_profile_table_creates_independent_user_rows(self):
        h = self._bare_core()
        h.state = {}
        h._tick_interval = lambda: 45
        h._cfg = lambda path, default=None: default
        h._sync_person_profile("u1", {"intimacy": 2.1}, "praise", is_private=True)
        h._sync_person_profile("u2", {"intimacy": 5.0}, "praise", is_private=True)
        profiles = h.state["person_profiles"]
        self.assertEqual(set(profiles), {"u1", "u2"})
        self.assertAlmostEqual(profiles["u1"]["drives"]["intimacy"], 42.1)
        self.assertAlmostEqual(profiles["u2"]["drives"]["intimacy"], 45.0)
        self.assertNotEqual(profiles["u1"]["drives"]["intimacy"],
                            profiles["u2"]["drives"]["intimacy"])

    def test_f02_global_fallback_zero_and_locked_value(self):
        h = self._bare_core()
        h.cfg = {"relationships": {"entries": [
            dict(id="a", name="A", platform="", user_id="u1", type="朋友",
                 intimacy=10, intimacy_locked=False, enabled=True),
            dict(id="b", name="B", platform="", user_id="u2", type="朋友",
                 intimacy=90, intimacy_locked=True, enabled=True),
        ]}}
        h.state = {"person_profiles": {}}
        h._tick_interval = lambda: 45
        h._mood_snapshot = lambda: {"drives": {"intimacy": 78}}
        rows = h.fish_heart_relationships()["entries"]
        self.assertEqual([r["intimacy"] for r in rows], [78.0, 90])
        h._mood_snapshot = lambda: {"drives": {"intimacy": 0}}
        rows = h.fish_heart_relationships()["entries"]
        self.assertEqual([r["intimacy"] for r in rows], [0.0, 90])
        h.state["person_profiles"]["u1"] = fish.person_profiles_mod.new_profile(
            1, {"intimacy": 67})
        with patch.object(fish.time, "time", return_value=1):
            rows = h.fish_heart_relationships()["entries"]
        self.assertEqual([r["intimacy"] for r in rows], [67.0, 90])

    def test_f03_partial_delivery_receipt_is_scoped_to_one_session(self):
        h = self._bare_core()
        h.context = types.SimpleNamespace(send_message=AsyncMock(side_effect=[True, False]))
        h._iter_proactive_send_proxies = lambda: []
        h._valid_umo = lambda umo: True
        h._cfg = lambda path, default=None: default
        h._dbg = lambda *args, **kwargs: None

        async def send():
            with patch.object(fish.asyncio, "sleep", new=AsyncMock()):
                return await h._send_text_with_receipt(
                    "test:FriendMessage:u1", "第一段。第二段。")

        receipt = asyncio.run(send())
        self.assertTrue(receipt)
        self.assertEqual(receipt.text, "第一段。")
        calls = h.context.send_message.await_args_list
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(c.args[0] == "test:FriendMessage:u1" for c in calls))
        self.assertEqual("".join(c.args[1][0] for c in calls[:1]), receipt.text)

    def test_f03_all_failed_has_no_successful_text(self):
        h = self._bare_core()
        h.context = types.SimpleNamespace(send_message=AsyncMock(return_value=False))
        h._iter_proactive_send_proxies = lambda: []
        h._valid_umo = lambda umo: True
        h._cfg = lambda path, default=None: default
        h._dbg = lambda *args, **kwargs: None
        receipt = asyncio.run(h._send_text_with_receipt(
            "test:FriendMessage:u1", "没有送达。"))
        self.assertFalse(receipt)
        self.assertEqual(receipt.text, "")

    def test_f04_save_adapters_preserve_explicit_failure_and_accept_none(self):
        for result in (False, None, True):
            with self.subTest(result=result):
                h = self._bare_core()
                h.cfg = types.SimpleNamespace(save_config=lambda: result)
                self.assertEqual(h._cfg_save(), result is not False)
                h.cfg = {}
                h.context = types.SimpleNamespace(update_config=lambda cfg: result)
                self.assertEqual(h._cfg_save(), result is not False)

    def test_f04_life_profile_rolls_back_on_false_and_exception(self):
        initial = {"life_profile": {"enabled": False, "birth_date": "", "events": []}}
        for save in (lambda: False, lambda: (_ for _ in ()).throw(OSError("disk"))):
            h = fish.EmotionCore.__new__(fish.EmotionCore)
            h.cfg = {"life_profile": dict(initial["life_profile"])}
            h._collect_web_params = AsyncMock(side_effect=lambda params: params)
            h._extract_web_field = lambda params, key, default=None: params.get(key, default)
            h._cfg_save = fish_save = unittest.mock.Mock(side_effect=save)
            h._now = lambda: fish.datetime(2026, 12, 14)
            result = asyncio.run(h._web_life_profile(
                action="set", enabled=True, birth_date="1996-10-01", events=[]))
            fish_save.assert_called_once_with()
            self.assertFalse(result["ok"])
            self.assertEqual(h.cfg["life_profile"], initial["life_profile"])

    def test_f04_missing_or_partial_profile_is_restored_exactly(self):
        for initial in ({}, {'life_profile': None}, {'life_profile': {'custom': 'kept'}}):
            with self.subTest(initial=initial):
                h = self._bare_core()
                h.cfg = fish.copy.deepcopy(initial)
                h.context = types.SimpleNamespace(update_config=lambda cfg: False)
                h._collect_web_params = AsyncMock(side_effect=lambda params: params)
                h._extract_web_field = lambda params, key, default=None: params.get(key, default)
                result = asyncio.run(h._web_life_profile(
                    action='set', enabled=True, birth_date='1996-10-01', events=[]))
                self.assertFalse(result['ok'])
                self.assertEqual(h.cfg, initial)

    def test_f06_protected_profiles_survive_count_cap_and_expiry(self):
        now = 2_000_000.0
        profiles = {str(i): {"last_any_at": now - i} for i in range(81)}
        pruned = fish.person_profiles_mod.prune(
            profiles, cap=60, ttl_days=30, now=now, protected=["80"])
        self.assertEqual(len(pruned), 60)
        self.assertIn("80", pruned)
        many_protected = fish.person_profiles_mod.prune(
            profiles, cap=60, ttl_days=30, now=now,
            protected=[str(i) for i in range(61)])
        self.assertEqual(len(many_protected), 61)
        self.assertTrue(all(str(i) in many_protected for i in range(61)))

    def test_f03_all_proactive_flows_use_receipt_contract(self):
        import ast

        tree = ast.parse(Path(fish.__file__).read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and node.func.attr == "_send_text"]
        # Production proactive paths must not call the bool-only compatibility wrapper.
        self.assertEqual(len(calls), 0)
        receipt_calls = [node for node in ast.walk(tree)
                         if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                         and node.func.attr == "_send_text_with_receipt"]
        self.assertGreaterEqual(len(receipt_calls), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
