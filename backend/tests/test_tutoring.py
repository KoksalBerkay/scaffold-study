"""The fast path, the review loop around it, and the teaching style reaching both kinds of Tutor and the Reviewer."""
import unittest
from unittest import mock

from offline import chat, config, new_chat

from app import codexchat, fastpath, llm

PRIOR = [{"role": "user", "content": "Help me with exercise 2 about the matrix $A$"},
         {"role": "assistant", "content": "We look at the matrix $A$ first and choose a method.", "review": {"final": "approved"}}]
ROUTINE = "Good. Now choose a method for the matrix $A$ in exercise 2."


class Continuation(unittest.TestCase):
    def test_only_plain_continuations_count(self):
        for t in ("ok", "Okay, next", "continue", "Got it, let's move on!", "done. next step", "let’s go"):
            self.assertTrue(fastpath.is_continuation(t), t)
        for t in ("", "yes", "no", "ok but why?", "next: 42", "I got 3", "okay so the answer is A", "explain again", "x"):
            self.assertFalse(fastpath.is_continuation(t), t)


class Substance(unittest.TestCase):
    known = "\n".join(m["content"] for m in PRIOR)

    def test_routine_draft(self):
        self.assertEqual(fastpath.new_substance(ROUTINE, self.known), "")

    def test_anything_checkable_is_reviewed(self):
        for draft in ("Use `qsort` here.", "```c\nint x;\n```", "Then $x = 2$.", "The value is 7.", "Use $B$ now.", "That is correct.",
                      "It works because the matrix is symmetric.", "See [the sheet](a.pdf).", "| a | b |", "Runtime is O(n).", "\\(y\\)", "",
                      "word " * 100):
            self.assertTrue(fastpath.new_substance(draft, self.known), draft)

    def test_known_symbol_in_a_new_relation_is_reviewed(self):
        self.assertTrue(fastpath.new_substance("So $A = B$.", self.known + " $A = B$"))


class Routine(unittest.TestCase):
    def ok(self, msg=None, prior=PRIOR, draft=ROUTINE, tools=False):
        return fastpath.routine({"content": "okay, next", **(msg or {})}, prior, draft, tools)

    def test_conditions(self):
        self.assertTrue(self.ok())
        self.assertFalse(self.ok(tools=True))
        self.assertFalse(self.ok({"steer": True}))
        self.assertFalse(self.ok({"image_paths": ["a.png"]}))
        self.assertFalse(self.ok(prior=[]))
        self.assertFalse(self.ok(prior=[PRIOR[0], {**PRIOR[1], "review": {"final": "best_effort"}}]))


class ReviewLoop(unittest.IsolatedAsyncioTestCase):
    async def run_loop(self, draft, text="okay, next", **settings):
        review = {"rounds": [], "student_note": ""}
        approve = mock.AsyncMock(return_value='{"verdict": "approve", "issues": []}')
        with mock.patch.object(llm, "complete", approve):
            async for _ in chat.review_loop(draft, {"content": text}, PRIOR, "", [], None, {"review": True, **settings},
                                            lambda kind, text, **k: {"type": "activity"}, None, review, used_tools=False):
                pass
        return approve.await_count, review

    async def test_routine_reply_skips_the_reviewer_and_says_so(self):
        calls, review = await self.run_loop(ROUTINE)
        self.assertEqual((calls, review["skipped"], review["final"]), (0, "routine", "skipped"))

    async def test_new_math_after_okay_is_reviewed(self):
        calls, review = await self.run_loop("Next, $\\det A = 5$.")
        self.assertEqual((calls, review["final"]), (1, "approved"))

    async def test_opt_out(self):
        calls, _ = await self.run_loop(ROUTINE, fast_path=False)
        self.assertEqual(calls, 1)


class TeachingStyle(unittest.TestCase):
    def test_tutor_and_reviewer_share_it(self):
        style = config.default_prompt("teaching").strip()
        for name in ("tutor", "reviewer"):
            text = config.render_prompt(name)
            self.assertIn(style, text)
            self.assertNotIn("{{", text)
        self.assertNotIn("Asking for the answer is NOT permission", config.render_prompt("reviewer"))

    def test_linked_codex_gets_it_once_until_it_changes(self):
        meta = {"codex": {}}
        text, h = codexchat._memory_block(meta, None)
        self.assertIn("Decisions, not microsteps", text)
        meta["codex"]["memory_hash"] = h
        self.assertEqual(codexchat._memory_block(meta, None), ("", h))
        with mock.patch.object(codexchat, "get_prompt", return_value="another style"):
            self.assertIn("another style", codexchat._memory_block(meta, None)[0])


class LinkedCodexTurn(unittest.IsolatedAsyncioTestCase):
    async def turn(self, events):
        cid = new_chat([("user", PRIOR[0]["content"]), ("assistant", PRIOR[1]["content"])], codex={"thread": "t", "linked": 0})

        async def run_turn(info, prompt, images, model, effort):
            for e in events:
                yield ("event", e)
            yield ("final", ROUTINE)
        approve = mock.AsyncMock(return_value='{"verdict": "approve", "issues": []}')
        with mock.patch.multiple("app.codexlink", thread_info=mock.Mock(return_value={"id": "t", "cwd": None, "model": "m"}),
                                 busy=mock.Mock(return_value=False), history=mock.Mock(return_value=[]), run_turn_any=run_turn), \
                mock.patch.object(chat, "background", mock.AsyncMock()), mock.patch.object(llm, "complete", approve):
            async for _ in codexchat.codex_turn(cid, {"text": "okay, next"}):
                pass
        return approve.await_count, chat.load_messages(cid)[-1], chat.load_meta(cid)

    async def test_fast_path_works_in_linked_chats(self):
        calls, answer, meta = await self.turn([])
        self.assertEqual((calls, answer["review"]["skipped"]), (0, "routine"))
        self.assertTrue(meta["codex"]["memory_hash"])

    async def test_a_turn_that_ran_commands_is_reviewed(self):
        calls, _, _ = await self.turn([{"kind": "output", "text": "$ ls", "command": "ls", "output": "a"}])
        self.assertEqual(calls, 1)

    async def test_style_is_sent_again_after_a_compaction(self):
        _, _, meta = await self.turn([{"kind": "compaction", "text": "Context compacted"}])
        self.assertIsNone(meta["codex"]["memory_hash"])


if __name__ == "__main__":
    unittest.main()
