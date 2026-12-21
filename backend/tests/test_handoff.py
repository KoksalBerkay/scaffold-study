"""Changing the assistant in a chat: who gets what context, limits, and the command-line tools' output (fake tools, no model)."""
import asyncio
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offline import chat, config, new_chat

from app import agents, codexlink, handoff, llm, main  # noqa: F401


def msg(role, text, ts, via=None, **more):
    return {"role": role, "content": text, "ts": ts, **({"via": via} if via else {}), **more}


def tool(folder: Path, name: str, body: str):
    p = folder / name
    p.write_text("#!/bin/bash\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)


class Missed(unittest.TestCase):
    talk = [msg("user", "a", 1, "codex"), msg("assistant", "b", 2, "codex"), msg("user", "c", 3, "claude_code"),
            msg("assistant", "d", 4, "claude_code"), msg("event", "x", 4.5), msg("user", "e", 5, "codex"), msg("assistant", "f", 6, "codex")]

    def texts(self, *a):
        return "".join(m["content"] for m in handoff.missed(*a))

    def test_only_what_the_assistant_did_not_see(self):
        self.assertEqual(self.texts(self.talk, "antigravity", None), "abcdef")
        self.assertEqual(self.texts(self.talk, "claude_code", {"id": "1", "seen": 4}), "ef")
        self.assertEqual(self.texts(self.talk[:4], "codex", {"thread": "1"}), "cd")
        self.assertEqual(self.texts(self.talk, "codex", {"thread": "1"}), "")

    def test_messages_from_before_this_feature_are_codex_messages(self):
        old = [msg("user", "a", 1), msg("assistant", "b", 2), msg("user", "c", 3, source="codex")]
        self.assertEqual(self.texts(old, "codex", {"thread": "1"}), "")
        self.assertEqual(self.texts(old, "claude_code", None), "abc")

    def test_a_stopped_message_is_not_repeated(self):
        self.assertEqual(self.texts(self.talk[:3], "claude_code", {"id": "1", "seen": 3}), "")

    def test_a_long_chat_keeps_the_latest_messages_and_a_file_with_the_rest(self):
        cid = new_chat()
        talk = [msg("user", f"m{i} " + "x" * 9000, i) for i in range(10)]
        text, folders = handoff.block(cid, talk, True)
        self.assertLess(len(text), handoff.RECENT + 2000)
        self.assertIn("m9 ", text)
        self.assertNotIn("m0 ", text)
        self.assertIn("m0 ", (Path(folders[0]) / "earlier-messages.md").read_text())
        self.assertEqual(handoff.block(cid, [], True), ("", []))


class Choose(unittest.TestCase):
    def test_project_chat(self):
        meta = {"codex": {"thread": "t", "cwd": "/", "model": "a", "effort": "low"}}
        claude = {"provider": "claude_code", "model": "sonnet", "effort": "low"}
        handoff.choose(meta, claude)
        self.assertEqual((handoff.provider_of(meta), meta["codex"]["model"]), ("claude_code", "a"))
        handoff.choose(meta, {"provider": "codex", "model": "b", "effort": "high"})
        self.assertEqual((handoff.provider_of(meta), meta["codex"]["model"]), ("codex", "b"))
        with self.assertRaises(ValueError):
            handoff.choose(meta, {"provider": "openai", "model": "x", "effort": ""})

    def test_plain_chat_uses_its_own_model_or_the_default(self):
        cid = new_chat()
        cfg = {"provider": "antigravity", "model": "gemini-helium", "effort": "low"}
        self.assertEqual(handoff.tutor_model(main.app and chat.choose_model(cid, cfg)), cfg)
        self.assertEqual(handoff.tutor_model(chat.choose_model(cid, {})), config.load_settings()["roles"]["tutor"])

    def test_rewind_drops_only_conversations_that_saw_the_removed_part(self):
        meta = {"agents": {"claude_code": {"id": "1", "seen": 4}, "antigravity": {"id": "2", "seen": 9}}}
        handoff.forget_after(meta, [msg("user", "x", 8, "codex")], 8)
        self.assertEqual(list(meta["agents"]), ["claude_code"])


class Tools(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        (self.dir / "lab").mkdir()
        (self.dir / "lab" / "A.java").write_text("class A {}")
        p = mock.patch.dict(os.environ, {"PATH": f"{self.dir}:/usr/bin:/bin"})
        p.start()
        self.addCleanup(p.stop)

    async def turn(self, provider, **info):
        out = [x async for x in agents.run_turn(provider, {"id": None, "cwd": str(self.dir / "lab"), **info}, "hi", [], "gemini-x", "low")]
        return [x for x in out if x[0] != "tick"]

    async def test_antigravity_turn(self):
        lines = [{"event": "init", "conversation_id": "c1"},
                 {"event": "step_update", "step_update": {"step_index": 1, "step_type": "agent_response", "text_delta": "Let me look."}},
                 {"event": "step_update", "step_update": {"step_index": 2, "step_type": "tool", "state": "DONE", "tool_name": "read_file",
                                                          "tool_info": {"parameters": {"Path": "A.java"}}}},
                 {"event": "step_update", "step_update": {"step_index": 3, "step_type": "tool", "state": "ERROR", "tool_name": "write_file",
                                                          "tool_info": {"parameters": {"Path": "B.java"}, "error": {"message": "denied"}}}},
                 {"event": "step_update", "step_update": {"step_index": 4, "step_type": "agent_response", "text_delta": "It is "}},
                 {"event": "step_update", "step_update": {"step_index": 4, "step_type": "agent_response", "text_delta": "empty."}},
                 {"event": "result", "result": {"status": "SUCCESS", "response": "Let me look.It is empty.", "usage": {"input_tokens": 5, "cache_read_tokens": 95}}}]
        tool(self.dir, "agy", f"echo \"$@\" > {self.dir}/args; cat > {self.dir}/in\ncat <<'X'\n" + "\n".join(map(json.dumps, lines)) + "\nX\n")
        out = await self.turn("antigravity")
        self.assertEqual(out[0], ("thread", "c1"))
        self.assertEqual(out[-1], ("final", "It is empty."))
        events = [e for k, e in out if k == "event"]
        self.assertEqual([e["kind"] for e in events], ["commentary", "tool", "output", "edit"])
        self.assertEqual((events[2]["output"], events[3]["applied"]), ("class A {}", False))
        self.assertIn("--model gemini-x-low", (self.dir / "args").read_text())
        self.assertEqual(json.loads((self.dir / "in").read_text())["message"]["content"], "hi")
        await self.turn("antigravity", id="c1")
        self.assertIn("--conversation c1", (self.dir / "args").read_text())

    async def test_reached_limit_says_when_it_ends(self):
        line = {"event": "result", "result": {"status": "ERROR", "error": "Individual quota reached. Please upgrade. Resets in 26h8m57s."}}
        tool(self.dir, "agy", f"cat >/dev/null; echo '{json.dumps(line)}'; exit 3\n")
        with self.assertRaises(llm.LimitError) as e:
            await self.turn("antigravity")
        self.assertIn("your Antigravity plan (resets in 26h8m57s)", str(e.exception))

    async def test_claude_turn(self):
        lines = [{"type": "system", "subtype": "init", "session_id": "s1"},
                 {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "ls"}}]}},
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "A.java"}]}},
                 {"type": "result", "result": "One file.", "usage": {"input_tokens": 2}}]
        tool(self.dir, "claude", "cat >/dev/null\ncat <<'X'\n" + "\n".join(map(json.dumps, lines)) + "\nX\n")
        out = await self.turn("claude_code")
        self.assertEqual((out[0], out[2][1]["output"], out[-1]), (("thread", "s1"), "A.java", ("final", "One file.")))

    async def test_closing_a_turn_stops_the_tool_and_what_it_started(self):
        tool(self.dir, "agy", f"(sleep 2; touch {self.dir}/late) & echo '{{\"event\": \"init\", \"conversation_id\": \"c\"}}'; wait\n")
        turn = agents.run_turn("antigravity", {"id": None, "cwd": str(self.dir)}, "hi", [], "m", "low")
        self.assertEqual(await anext(turn), ("thread", "c"))
        await turn.aclose()
        await asyncio.sleep(2.3)
        self.assertFalse((self.dir / "late").exists())


class Backup(unittest.IsolatedAsyncioTestCase):
    async def test_helpers_move_to_the_backup_and_the_tutor_does_not(self):
        saved = config.load_settings()
        self.addCleanup(config.save_settings, saved)
        config.save_settings({**saved, "backup": "claude_code"})
        full = mock.AsyncMock(side_effect=llm.LimitError("You've hit the usage limit"))
        spare = mock.AsyncMock(return_value="fine")
        with mock.patch.dict(llm._IMPL, {"codex": full, "claude_code": spare}), mock.patch.dict(llm._limited, clear=True):
            self.assertEqual(await llm.complete("reviewer", "s", [{"role": "user", "content": "x"}]), "fine")
            self.assertEqual(await llm.complete("notes", "s", [{"role": "user", "content": "x"}]), "fine")
            self.assertEqual(full.await_count, 1)  # not asked again right away
            with self.assertRaises(llm.LimitError):
                await llm.complete("tutor", "s", [{"role": "user", "content": "x"}])

    async def test_switching_everything_and_back_restores_the_models(self):
        saved = config.load_settings()
        self.addCleanup(config.save_settings, saved)
        left = mock.patch.object(agents, "limits", mock.AsyncMock(return_value={}))
        left.start()
        self.addCleanup(left.stop)
        mine = {r: {**c, "model": f"mine-{r}"} for r, c in saved["roles"].items()}
        config.save_settings({**saved, "roles": mine})
        self.assertEqual({c["provider"] for c in (await main.switch_all({"provider": "antigravity"}))["roles"].values()}, {"antigravity"})
        self.assertEqual((await main.switch_all({"provider": "codex"}))["roles"], mine)

    async def test_antigravity_without_gemini_quota_gives_its_claude_model(self):
        spare = {"provider": "antigravity", "model": "claude-sonnet-9", "effort": "medium"}
        for left, expected in ((0, spare), (3, llm.preset("antigravity", "notes"))):
            windows = {"antigravity": [{"label": "week", "left": left, "models": "gemini"}, {"label": "week", "left": 90, "models": "other"}]}
            with mock.patch.object(agents, "limits", mock.AsyncMock(return_value=windows)), mock.patch.object(llm, "agy_spare", mock.AsyncMock(return_value=spare)):
                self.assertEqual(await llm.with_quota(llm.preset("antigravity", "notes")), expected)
                self.assertEqual(await llm.with_quota(llm.preset("codex", "notes")), llm.preset("codex", "notes"))

    async def test_the_catalog_names_a_model_to_continue_with(self):
        models = llm.parse_agy_models("gemini-4-neon-high\tGemini Neon (High)\nclaude-sonnet-9-low\tClaude Sonnet 9 (Low)")
        with mock.patch.object(llm, "agy_models", mock.AsyncMock(return_value=(models, True))):
            cat = await llm.model_catalog()
        self.assertEqual(cat["antigravity"]["spare"]["model"], "claude-sonnet-9")
        for p in llm.PRESETS:
            self.assertEqual(cat[p]["preset"]["provider"], p)


class Readings(unittest.TestCase):
    def test_usage_and_model_lists(self):
        got = agents.parse_agy_usage("Gemini Models\tWeekly Limit Remaining\t1%\t2026-12-22T23:08:58Z\nGemini Models\tFive Hour Limit Remaining\tdisabled\t\n"
                                     "Claude and GPT models\tFive Hour Limit Remaining\t96%\t")
        self.assertEqual([(x["models"], x["label"], x["left"]) for x in got], [("gemini", "week", 1), ("other", "5 hours", 96)])
        models = llm.parse_agy_models("Fetching…\nclaude-x-low\tClaude X (Low)\ngemini-helium-high\tGemini Helium (High)\ngemini-helium-low\tGemini Helium (Low)\nplain\tOrchestrator (Neon)")
        self.assertEqual([(m["id"], m["efforts"]) for m in models], [("gemini-helium", ["low", "high"]), ("claude-x", ["low"])])
        self.assertTrue(all(llm.PRESETS[p].keys() == config.DEFAULT_SETTINGS["roles"].keys() for p in llm.PRESETS))


if __name__ == "__main__":
    unittest.main()
