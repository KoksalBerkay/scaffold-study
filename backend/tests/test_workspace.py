import asyncio
import json
import unittest
from unittest import mock

from offline import chat, new_chat

from app import llm, main, workspace  # noqa: F401  (main registers the routes)
from fastapi import HTTPException

ANSWER = "The boundary term vanishes since the test function is zero there"
LONG = "Integration by parts moves the derivative. " * 40


def block(**over) -> dict:
    return {"source": "sheet3.pdf, page 2, question 1", "exercise": "Compute $\\int_0^1 x e^x\\,dx$", "objective": "Integrate by parts",
            "solution": "- [x] Chose $u = x$\n- [ ] Evaluate the boundary term", "decision": "What to do with the boundary term",
            "resume": "Evaluate the boundary term in question 1",
            "practice": [{"skill": "Choosing u", "kind": "derive", "prompt": "Why is it zero here?", "answer": ANSWER, "source": "sheet3.pdf"}], **over}


def reply(data=None, summary="## Topic and material\nIntegration") -> str:
    return f"{summary}\n\n<<<WORKSPACE\n{json.dumps(data or block())}\nWORKSPACE>>>"


def talk(n=4):
    return [("user" if i % 2 == 0 else "assistant", LONG) for i in range(n)]


def model(text):
    return mock.patch.object(llm, "complete", mock.AsyncMock(return_value=text))


class SplitOutput(unittest.TestCase):
    def test_block_is_removed_and_parsed(self):
        summary, data = workspace.split_output(reply())
        self.assertEqual(summary, "## Topic and material\nIntegration")
        self.assertEqual(data["practice"][0]["answer"], ANSWER)

    def test_cut_off_block_never_reaches_the_summary(self):
        out = reply()
        summary, data = workspace.split_output(out[:out.index("vanishes") + 8])
        self.assertIsNone(data)
        self.assertNotIn("boundary term vanishes", summary)
        self.assertNotIn("WORKSPACE", summary)

    def test_fenced_block_and_unescaped_latex(self):
        raw = 'Sum\n```json\n<<<WORKSPACE\n{"exercise": "Find $\\lambda$ of $\\frac{a}{b}$", "practice": []}\nWORKSPACE>>>\n```'
        summary, data = workspace.split_output(raw)
        self.assertEqual(summary, "Sum")
        self.assertEqual(data["exercise"], "Find $\\lambda$ of $\\frac{a}{b}$")

    def test_old_prompt_output_is_only_a_summary(self):
        self.assertEqual(workspace.split_output("Just a summary"), ("Just a summary", None))


class State(unittest.TestCase):
    def test_public_view_has_no_answers(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        self.assertNotIn(ANSWER, json.dumps(workspace.public(cid)))
        self.assertNotIn(ANSWER, json.dumps(chat.get_chat(cid)))
        self.assertNotIn(ANSWER, workspace.for_model(workspace.load(cid), []))

    def test_question_that_contains_its_answer_is_refused(self):
        cid = new_chat()
        workspace.apply(cid, block(practice=[{"skill": "s", "prompt": f"Explain: {ANSWER}.", "answer": ANSWER}]), 1000)
        self.assertEqual(workspace.load(cid)["practice"], [])

    def test_one_question_per_skill_and_at_most_two_per_pass(self):
        cid = new_chat()
        many = [{"skill": f"skill {i}", "prompt": "q", "answer": "a"} for i in range(5)]
        workspace.apply(cid, block(practice=many), 1000)
        workspace.apply(cid, block(practice=[{"skill": "Skill 0", "prompt": "other", "answer": "a"}]), 1001)
        self.assertEqual([p["skill"] for p in workspace.load(cid)["practice"]], ["skill 0", "skill 1"])

    def test_older_pass_does_not_replace_a_newer_one(self):
        cid = new_chat()
        self.assertTrue(workspace.apply(cid, block(resume="new"), 2000))
        self.assertFalse(workspace.apply(cid, block(resume="old"), 1000))
        self.assertEqual(workspace.public(cid)["fields"]["resume"]["value"], "new")

    def test_missing_field_keeps_its_text_and_bad_types_are_ignored(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        workspace.apply(cid, {"objective": "", "resume": ["no"], "practice": "no"}, 1001)
        ws = workspace.load(cid)
        self.assertEqual(ws["auto"]["objective"], "")
        self.assertEqual(ws["auto"]["resume"], block()["resume"])
        self.assertEqual(len(ws["practice"]), 1)

    def test_damaged_file_loads_as_empty(self):
        cid = new_chat()
        workspace.path(cid).write_text('{"rev": "x", "auto": [], "practice": [{"id": 1}, 3]}')
        self.assertEqual(workspace.load(cid)["practice"], [])
        workspace.path(cid).write_text("{")
        self.assertEqual(workspace.public(cid)["rev"], 0)

    def test_rewind_drops_what_saw_removed_messages_but_keeps_pins(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        workspace.apply(cid, block(practice=[{"skill": "later", "prompt": "q", "answer": "a"}]), 2000)
        ws = workspace.load(cid)
        ws["override"]["objective"] = {"value": "mine", "base": "", "ts": 1}
        workspace.save(cid, ws)
        workspace.rewind(cid, 1500)
        view = workspace.public(cid)
        self.assertEqual(view["fields"]["objective"]["value"], "mine")
        self.assertEqual(view["fields"]["solution"]["value"], "")
        self.assertEqual([p["skill"] for p in view["practice"]], ["Choosing u"])
        self.assertGreater(view["rev"], ws["rev"])

    def test_save_does_not_bring_back_a_deleted_chat(self):
        cid = new_chat()
        ws = workspace.load(cid)
        chat.shutil.rmtree(chat.chat_dir(cid))
        with self.assertRaises(chat.ChatGone):
            workspace.save(cid, ws)
        self.assertFalse(chat.chat_dir(cid).exists())


class Endpoints(unittest.IsolatedAsyncioTestCase):
    async def test_edit_wins_over_updates_until_unpinned(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        await workspace.edit_workspace(cid, {"set": {"resume": "my own step"}})
        workspace.apply(cid, block(resume="automatic step"), 1001)
        field = workspace.public(cid)["fields"]["resume"]
        self.assertEqual(field, {"value": "my own step", "pinned": True, "newer": True})
        view = await workspace.edit_workspace(cid, {"unpin": ["resume"]})
        self.assertEqual(view["fields"]["resume"], {"value": "automatic step", "pinned": False, "newer": False})

    async def test_pin_keeps_the_current_text(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        await workspace.edit_workspace(cid, {"pin": ["exercise"]})
        workspace.apply(cid, block(exercise="another"), 1001)
        self.assertEqual(workspace.public(cid)["fields"]["exercise"]["value"], block()["exercise"])

    async def test_unknown_field_is_refused(self):
        with self.assertRaises(HTTPException):
            await workspace.edit_workspace(new_chat(), {"set": {"practice": "x"}})

    async def test_reveal_result_and_dismiss_are_recorded(self):
        cid = new_chat()
        workspace.apply(cid, block(), 1000)
        pid = workspace.load(cid)["practice"][0]["id"]
        with mock.patch.object(workspace, "broadcast") as sent:
            shown = await workspace.reveal(cid, pid)
        self.assertEqual(shown["answer"], ANSWER)
        self.assertNotIn(ANSWER, json.dumps(shown["workspace"]))
        self.assertNotIn(ANSWER, str(sent.call_args_list))
        await workspace.record_result(cid, pid, {"result": "again"})
        await workspace.record_result(cid, pid, {"result": "got_it"})
        item = workspace.load(cid)["practice"][0]
        self.assertEqual([a["result"] for a in item["attempts"]], ["again", "got_it"])
        self.assertTrue(item["revealed_at"])
        view = await workspace.dismiss(cid, pid)
        self.assertEqual(view["practice"], [])
        workspace.apply(cid, block(), 1001)  # the same skill is not written again
        self.assertEqual(len(workspace.load(cid)["practice"]), 1)


class SummaryPass(unittest.IsolatedAsyncioTestCase):
    async def test_one_call_writes_summary_and_workspace(self):
        cid = new_chat(talk())
        with model(reply()) as call:
            self.assertTrue(await chat.summary_job(cid))
            self.assertFalse(await chat.summary_job(cid))  # nothing new: no second call
        self.assertEqual(call.await_count, 1)
        self.assertNotIn(ANSWER, chat.read_summary(cid))
        self.assertEqual(workspace.public(cid)["covers_ts"], 1003.0)

    async def test_chat_with_an_older_summary_gets_a_workspace_at_its_next_answer(self):
        cid = new_chat(talk(), summary_upto=4)
        (chat.chat_dir(cid) / "summary.md").write_text("Old summary of question 1")
        with model(reply()) as call:
            self.assertTrue(await chat.summary_job(cid))
        sent = call.await_args.args[2][0]["content"]
        self.assertIn("Old summary of question 1", sent)
        self.assertIn("none yet", sent)

    async def test_reply_without_a_block_still_updates_the_summary(self):
        cid = new_chat(talk())
        with model("Only a summary") as call:
            self.assertFalse(await chat.summary_job(cid))
            await chat.summary_job(cid)
        self.assertEqual(call.await_count, 1)  # not tried again on every answer
        self.assertEqual(chat.read_summary(cid), "Only a summary")

    async def test_a_failed_or_empty_pass_does_not_count_and_is_made_up_for(self):
        cid = new_chat(talk())
        for failure in (mock.AsyncMock(side_effect=llm.LLMError("down")), mock.AsyncMock(return_value="")):
            with mock.patch.object(llm, "complete", failure):
                self.assertFalse(await chat.summary_job(cid))
                with self.assertRaises(llm.LLMError):
                    await chat.summary_job(cid, force=True)
            self.assertNotIn("summary_upto", chat.load_meta(cid))
        with model(reply()):
            self.assertTrue(await chat.summary_job(cid))
        self.assertEqual(chat.load_meta(cid)["summary_upto"], 4)

    async def test_passes_of_one_chat_never_overlap(self):
        cid, calls, started, release = new_chat(talk()), [], asyncio.Event(), asyncio.Event()

        async def slow(*_):
            calls.append(1)
            started.set()
            await release.wait()
            return reply()
        with mock.patch.object(llm, "complete", slow):
            first = asyncio.create_task(chat.summary_job(cid))
            await started.wait()
            self.assertFalse(await chat.summary_job(cid))  # steps aside
            forced = asyncio.create_task(chat.summary_job(cid, force=True))
            await asyncio.sleep(0)
            release.set()
            self.assertEqual((await first, await forced), (True, True))
        self.assertEqual(len(calls), 1)  # the forced one waited and found everything covered

    async def test_result_for_a_deleted_chat_is_dropped(self):
        cid = new_chat(talk())

        async def slow(*_):
            chat.shutil.rmtree(chat.chat_dir(cid))
            return reply()
        with mock.patch.object(llm, "complete", slow):
            self.assertFalse(await chat.summary_job(cid))
        self.assertFalse(chat.chat_dir(cid).exists())

    async def test_result_for_rewound_messages_is_dropped(self):
        cid = new_chat(talk())

        async def slow(*_):
            kept = chat.load_messages(cid)[:2]
            chat._rewrite_transcript(cid, kept)
            chat._forget_removed(cid, chat.load_meta(cid), kept, 1002.0)
            return reply()
        with mock.patch.object(llm, "complete", slow):
            self.assertFalse(await chat.summary_job(cid))
        self.assertEqual(chat.read_summary(cid), "")
        self.assertEqual(workspace.public(cid)["covers_ts"], 0)

    async def test_rewind_removes_the_summary_and_workspace_of_removed_messages(self):
        cid = new_chat(talk())
        with model(reply()):
            await chat.summary_job(cid)
        kept = chat.load_messages(cid)[:2]
        chat._rewrite_transcript(cid, kept)
        chat._forget_removed(cid, chat.load_meta(cid), kept, 1002.0)
        self.assertEqual(chat.read_summary(cid), "")
        self.assertEqual(workspace.public(cid)["fields"]["solution"]["value"], "")

    async def test_linked_codex_chat_includes_messages_from_the_codex_app(self):
        cid = new_chat(talk(2), codex={"thread": "t", "linked": 0})
        outside = [{"role": "user", "content": "Question 4 from the app", "ts": 900.0, "source": "codex"}]
        with mock.patch("app.codexchat.display_messages", return_value=outside), model(reply()) as call:
            self.assertTrue(await chat.summary_job(cid))
        self.assertIn("Question 4 from the app", call.await_args.args[2][0]["content"])

    async def test_planner_chat_has_no_workspace(self):
        cid = new_chat(talk(), kind="planner")
        with model("Plan summary") as call:
            await chat.summary_job(cid, force=True)
        self.assertNotIn("WORKSPACE", call.await_args.args[1])
        self.assertIsNone(chat.get_chat(cid)["workspace"])


class Resume(unittest.TestCase):
    def test_a_finished_task_is_not_offered_again(self):
        from app import practice
        ws = {**workspace.load("0" * 12), "auto": {"resume": "Draw it"}, "covers_ts": 5.0, "updated": 5.0}
        chats = [("a", {"task": "Leaves Q1 (~30 min): Read."}, "Botany", ws)]
        mark = {"task": "[Leaves](file:///x) **Q1** (~30 min): Read.", "status": "done", "ts": 6.0}
        self.assertEqual(len(practice.resume_points(chats)), 1)
        self.assertEqual(practice.resume_points(chats, [mark]), [])
        self.assertEqual(practice.resume_points(chats, [{**mark, "task": "Leaves **Q1** (~30 min): Read page 2."}]), [])
        review = [("a", {"task": "Review: chapter 2"}, "Botany", ws)]  # another task with the same first word
        self.assertEqual(len(practice.resume_points(review, [{**mark, "task": "Review: chapter 1"}])), 1)
        for other in ({**mark, "status": "part"}, {**mark, "ts": 4.0}):  # still open, or worked on again since
            self.assertEqual(len(practice.resume_points(chats, [mark, other])), 1)


class CatchUp(unittest.TestCase):
    def test_the_end_of_a_chat_is_covered_when_it_rests(self):
        import asyncio
        cid = new_chat([("user", "a"), ("assistant", "b"), ("user", "it works"), ("assistant", "Finished.")], summary_upto=2)
        (chat.chat_dir(cid) / "summary.md").write_text("old")
        ran = []

        async def job(c, force=False):
            ran.append((c, force))

        async def go():
            chat.catch_up_later(cid)
            chat.catch_up_later(cid)  # a new answer: the first pass is not needed any more
            await asyncio.sleep(0.05)
            chat.save_meta({**chat.load_meta(cid), "summary_upto": 4})
            chat.catch_up_later(cid)
            await asyncio.sleep(0.05)
        with mock.patch.object(chat, "CATCH_UP", 0.01), mock.patch.object(chat, "summary_job", job):
            asyncio.run(go())
        self.assertEqual(ran, [(cid, True)])
        self.assertNotIn(cid, chat._resting)

    def test_a_chat_that_ended_just_before_closing_is_caught_up_at_startup(self):
        cid = new_chat([("user", "it works"), ("assistant", "Finished.")])
        no_summary = new_chat([("user", "a"), ("assistant", "b")])
        (chat.chat_dir(cid) / "summary.md").write_text("old")
        with mock.patch.object(chat, "catch_up_later") as later:
            chat.catch_up_recent()
        started = [c.args[0] for c in later.call_args_list]
        self.assertIn(cid, started)
        self.assertNotIn(no_summary, started)


if __name__ == "__main__":
    unittest.main()
