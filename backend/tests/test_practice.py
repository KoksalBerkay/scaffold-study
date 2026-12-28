import datetime as dt
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from offline import chat, config, new_chat

from app import codexchat, llm, main, planner, practice, quiz, workspace  # noqa: F401  (main registers the routes)
from app.practice_bank import load_starters
from fastapi import HTTPException

DAY = 86400
NOON = dt.datetime.combine(dt.date.today(), dt.time(12)).timestamp()
ANSWER = "Because the sample rule applies here"
STARTERS = {
    "sample-one": {"skill": "Sample skill", "kind": "apply", "prompt": "Sample question?", "answer": "Sample answer."},
    "sample-two": {"skill": "Another sample skill", "kind": "derive", "prompt": "Another sample question?", "answer": "Another sample answer."},
}
HEADER = ["Sample questions · Second edition", "question bank", "Made up for the tests"]
FILE = "Samples/Question bank.pdf"


def page(n, *lines):
    return "\n".join([*HEADER, f"Page {n}", *lines])


PAGES = [
    page(1, "1. Which of these are true?", "2. is not a new question here", "(1001)", "A)", "one", "B)", "two, which is", "wrapped", "C)", "3. three"),
    page(2, "2. Pick the fruit:", "(1050)", "A) a pear", "B)", "a chair", "C)", "a river", "D)", "a cloud"),
    page(3, "3. Broken options (1051)", "A)", "one", "C)", "three", "4. Next one (1052)", "A)", "x", "B)", "y", "C)", "z"),
    page(4, "Answer key", "1   C", "2   A", "3   A", "4", "B", "5   A"),
]
FIVE = [page(1, "1. Pick (1001)", *[x for l in "ABCDE" for x in (f"{l})", f"text {l}")]), page(2, "Answer key", "1 E", "2 A", "3 A")]


class StarterBank(unittest.TestCase):
    def test_optional_json_is_validated_and_invalid_entries_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "starters.json"
            source.write_text(json.dumps({
                "sample": {"skill": "Sample skill", "kind": "apply", "prompt": "Sample prompt?", "answer": "Sample answer."},
                "bad kind": {"skill": "Bad", "kind": "unknown", "prompt": "Prompt", "answer": "Answer"},
                "bad shape": ["not", "an", "entry"],
            }))
            self.assertEqual(load_starters(source), {
                "sample": {"skill": "Sample skill", "kind": "apply", "prompt": "Sample prompt?", "answer": "Sample answer."},
            })

    def test_missing_file_means_no_built_in_starters(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_starters(Path(tmp) / "missing.json"), {})


def attempts(*pairs):
    return {"attempts": [{"ts": NOON - days * DAY, "result": r} for days, r in pairs]}


def with_practice(**meta) -> tuple[str, str]:
    cid = new_chat(**meta)
    workspace.apply(cid, {"resume": "Review the sample step", "practice": [{"skill": "Sample skill", "kind": "apply", "prompt": "Why does the sample rule apply?", "answer": ANSWER}]}, 1000)
    return cid, f"chat:{cid}:{workspace.load(cid)['practice'][0]['id']}"


class Fresh(unittest.IsolatedAsyncioTestCase):
    def setUp(self):  # offline.py made sure this is the temporary workspace
        practice.store_path().unlink(missing_ok=True)
        chat.shutil.rmtree(chat.CHATS, ignore_errors=True)
        patch = mock.patch.object(practice, "STARTERS", STARTERS)
        patch.start()
        self.addCleanup(patch.stop)


class Progress(unittest.TestCase):
    def state(self, record, seen=None):
        return practice.progress(record, dt.date.today(), seen)

    def test_retained_needs_independent_success_on_a_later_day(self):
        self.assertEqual(self.state(attempts((0, "independent")))["state"], "independent")
        self.assertEqual(self.state(attempts((1, "missed"), (0, "missed"), (0, "independent")))["state"], "independent")
        self.assertEqual(self.state(attempts((1, "guided"), (0, "guided")))["state"], "guided")
        self.assertEqual(self.state(attempts((1, "guided"), (0, "independent")))["state"], "retained")
        self.assertEqual(self.state(attempts((0, "independent")), seen=NOON - DAY)["state"], "retained")

    def test_a_later_miss_takes_retained_away_and_is_due(self):
        p = self.state(attempts((3, "guided"), (2, "independent"), (1, "missed")))
        self.assertEqual((p["state"], p["misses"], p["due"]), ("retry", 1, True))

    def test_panel_results_after_reading_the_answer_never_retain(self):
        self.assertEqual(self.state(attempts((2, "got_it"), (0, "got_it")))["state"], "guided")

    def test_spacing_grows(self):
        p = self.state(attempts((3, "guided"), (2, "independent")))
        self.assertEqual((p["state"], p["due"]), ("retained", False))
        self.assertTrue(self.state(attempts((4, "guided"), (3, "independent")))["due"])


class Questions(Fresh):
    async def test_starters_are_there_without_any_chat_and_show_no_answers(self):
        data = await practice.overview()
        keys = {i["key"] for i in data["items"]}
        self.assertTrue({f"starter:{s}" for s in STARTERS} <= keys)
        self.assertNotIn(STARTERS["sample-one"]["answer"], json.dumps(data))

    async def test_chat_question_stays_in_its_chat(self):
        cid, key = with_practice()
        self.assertNotIn(ANSWER, json.dumps(await practice.overview()))
        self.assertEqual((await practice.reveal({"key": key, "text": "my try"}))["answer"], ANSWER)
        view = next(i for i in (await practice.overview())["items"] if i["key"] == key)
        self.assertEqual((view["state"], view["draft"]), ("new", "my try"))  # reading is not progress
        await practice.mark({"key": key, "result": "missed", "text": "my try"})
        item = workspace.load(cid)["practice"][0]
        self.assertEqual((item["attempts"][0]["text"], item["status"]), ("my try", "again"))
        self.assertNotIn("draft", item)
        self.assertEqual((await practice.overview())["items"][0]["key"], key)  # mistakes come first

    async def test_skip_is_not_an_attempt(self):
        await practice.skip({"key": "starter:sample-two"})
        view = next(i for i in (await practice.overview())["items"] if i["key"] == "starter:sample-two")
        self.assertEqual((view["state"], view["due"]), ("new", False))
        self.assertTrue(view["handled_today"])  # a plan task goes on with its next question

    async def test_custom_question_and_bad_input(self):
        key = (await practice.add_custom({"prompt": "What is the sample rule?", "answer": ""}))["key"]
        self.assertIn("no answer", (await practice.reveal({"key": key}))["answer"])
        await practice.remove({"key": key})
        self.assertNotIn(key, {i["key"] for i in (await practice.overview())["items"]})
        for call in (practice.add_custom({"prompt": " "}), practice.mark({"key": key, "result": "retained"}), practice.reveal({"key": "starter:nope"})):
            with self.assertRaises(HTTPException):
                await call

    async def test_unreadable_history_is_never_overwritten(self):
        practice.store_path().parent.mkdir(parents=True, exist_ok=True)
        practice.store_path().write_text("{")
        with self.assertRaises(HTTPException):
            await practice.add_log({"kind": "study", "minutes": 5})
        self.assertEqual(practice.store_path().read_text(), "{")
        self.assertIn("unknown", practice.planner_summary())


class Exam(Fresh):
    async def test_answers_are_withheld_until_the_end(self):
        cid, key = with_practice()
        exam = await practice.start_exam({"minutes": 240})
        self.assertIn(key, [i["key"] for i in exam["items"]])
        self.assertFalse(any("answer" in i for i in exam["items"]))
        self.assertNotIn(ANSWER, json.dumps(await practice.overview()))
        with self.assertRaises(HTTPException):
            await practice.reveal({"key": key})
        with self.assertRaises(HTTPException):
            await workspace.reveal(cid, key.split(":")[2])
        with self.assertRaises(HTTPException):
            await practice.mark_exam({"key": key, "result": "guided"})
        done = await practice.finish_exam({"answers": {key: "mine", "starter:unknown": "x"}})
        item = next(i for i in done["items"] if i["key"] == key)
        self.assertEqual((item["answer"], item["text"]), (ANSWER, "mine"))
        await practice.mark_exam({"key": key, "result": "guided"})
        await practice.mark_exam({"key": key, "result": "guided"})  # a double click records one attempt
        self.assertEqual([a["text"] for a in workspace.load(cid)["practice"][0]["attempts"]], ["mine"])
        await practice.mark_exam({"key": "starter:sample-two", "result": "independent"})
        entry = await practice.close_exam()
        self.assertEqual((entry["counts"]["guided"], entry["counts"]["independent"]), (1, 1))
        self.assertIsNone((await practice.overview())["exam"])
        self.assertEqual(len(practice.load_store()["starters"]["sample-two"]["attempts"]), 1)

    async def test_time_runs_out_with_the_window_closed(self):
        await practice.start_exam({"minutes": 5})
        store = practice.load_store()
        store["exam"]["ends"] = time.time() - 60
        practice.save_store(store)
        self.assertEqual((await practice.overview())["exam"]["finished"], store["exam"]["ends"])
        with self.assertRaises(HTTPException):
            await practice.save_exam({"answers": {}})


class KeptPaper(Fresh):
    """A past paper that stays unseen until its timed exam."""
    PAPER = "3 May 2021"

    async def asyncSetUp(self):
        store = practice.load_store()
        store["custom"] = [{"id": f"p{n}", "skill": f"Leaf {n}", "prompt": f"SECRET {n}", "answer": f"ANSWER {n}", "kind": "apply", "created": 1, "attempts": [],
                            "course": "Botany", "source": f"{self.PAPER}, Q{n}", "minutes": 10, "timed": 60} for n in (4, 5, 11)]
        practice.save_store(store)

    async def test_it_shows_up_only_as_a_paper(self):
        seen = await practice.overview()
        self.assertEqual(seen["papers"], [{"name": self.PAPER, "course": "Botany", "minutes": 60, "questions": 3}])
        self.assertNotIn("SECRET", json.dumps(seen))
        self.assertIn(f"Botany, {self.PAPER}: 3 questions, 60 min", practice.planner_summary())
        other = await practice.start_exam({"minutes": 240})
        self.assertNotIn("SECRET", json.dumps(other))

    async def test_exam_of_the_paper(self):
        exam = await practice.start_exam({"minutes": 60, "paper": self.PAPER})
        self.assertEqual([i["key"] for i in exam["items"]], ["custom:p4", "custom:p5", "custom:p11"])
        self.assertNotIn("ANSWER", json.dumps(await practice.overview()))
        with self.assertRaises(HTTPException):
            await practice.reveal({"key": "custom:p4"})
        await practice.finish_exam({"answers": {"custom:p4": "mine", "custom:p5": "also mine"}})
        seen = await practice.overview()
        self.assertEqual(seen["papers"], [])
        self.assertEqual([(i["paper"], i["due"]) for i in seen["items"] if i["key"].startswith("custom:")], [(True, False)] * 3)

        async def says(*a, **k):
            return json.dumps({"result": "wrong", "parts": [], "feedback": "Look at the leaf.", "lesson": "Check the leaf.", "mistake": "concept"})
        with mock.patch.object(practice.llm, "complete", says):
            done = await practice.mark_exam({"key": "custom:p4", "tutor": True})
        with mock.patch.object(practice.llm, "complete", side_effect=AssertionError("a blank needs no tutor")):
            done = await practice.mark_exam({"key": "custom:p11", "tutor": True})
        items = {i["key"]: i for i in done["items"]}
        self.assertEqual((items["custom:p4"]["mark"], items["custom:p4"]["marked"]["feedback"]), ("missed", "Look at the leaf."))
        self.assertEqual((items["custom:p11"]["mark"], items["custom:p11"].get("marked")), ("missed", None))
        self.assertIsNone(items["custom:p5"]["mark"])
        await practice.correct_mark({"key": "custom:p4", "result": "independent"})
        entry = await practice.close_exam()
        self.assertEqual((entry["task"], entry["counts"]), (f"Timed exam, {self.PAPER}", {"independent": 1, "missed": 1, "blank": 1}))

    async def test_a_failed_marking_can_be_done_again(self):
        await practice.start_exam({"minutes": 60, "paper": self.PAPER})
        await practice.finish_exam({"answers": {"custom:p4": "mine"}})
        with mock.patch.object(practice.llm, "complete", side_effect=practice.llm.LLMError("offline")):
            with self.assertRaises(HTTPException):
                await practice.mark_exam({"key": "custom:p4", "tutor": True})
        done = await practice.mark_exam({"key": "custom:p4", "result": "guided"})
        self.assertEqual([i["mark"] for i in done["items"]], ["guided", None, None])


class Marking(Fresh):
    """The Tutor marks an answer written alone."""

    async def check(self, reply, **body):
        call = mock.AsyncMock(return_value=json.dumps({"feedback": "Look at $x$.", **reply}))
        with mock.patch.object(llm, "complete", call):
            out = await practice.check({"key": "starter:sample-one", "text": "Smtp", **body})
        return out, call

    def last(self):
        return practice.load_store()["starters"]["sample-one"]["attempts"][-1]

    async def test_one_missing_part_is_not_a_pass(self):
        out, call = await self.check({"result": "correct", "parts": [{"part": "which", "ok": True}, {"part": "why", "ok": False}],
                                      "mistake": "condition"})
        self.assertEqual((out["result"], out["verdict"], out["mistake"], out["answer"]), ("missed", "partly", "condition", "Sample answer."))
        self.assertEqual((self.last()["result"], self.last()["mistake"], self.last()["text"]), ("missed", "condition", "Smtp"))
        self.assertIn("Sample answer.", call.await_args.args[2][0]["content"])
        self.assertIn("Other: 1 condition", practice.planner_summary())

    async def test_right_answer_and_a_corrected_mark(self):
        out, _ = await self.check({"result": "correct", "parts": [{"part": "all", "ok": True}], "mistake": "none"})
        self.assertEqual((out["result"], out["mistake"]), ("independent", ""))
        await practice.correct_mark({"key": "starter:sample-one", "result": "missed"})
        self.assertEqual([a["result"] for a in practice.load_store()["starters"]["sample-one"]["attempts"]], ["missed"])

    async def test_stuck_needs_no_answer_and_counts_as_help(self):
        out, call = await self.check({}, text="", stuck=True)
        self.assertEqual((out["result"], out["verdict"]), ("guided", "stuck"))
        self.assertIn("I'm stuck", call.await_args.args[2][0]["content"])
        with self.assertRaises(HTTPException):
            await self.check({"result": "wrong"}, text=" ")

    async def test_an_explained_answer_can_be_finished(self):
        view = lambda: next(i for i in practice.collect(practice.load_store()) if i["key"] == "starter:sample-one")  # noqa: E731
        await self.check({"feedback": "Start from the rule."}, text="half", stuck=True)
        self.assertTrue(view()["go_on"])
        await practice.draft({"key": "starter:sample-one", "text": "half and more"})
        self.assertEqual(view()["draft"], "half and more")
        out, call = await self.check({"result": "wrong", "mistake": "method", "lesson": "Check it."}, text="half and more", helped=True)
        sent = call.await_args.args[2][0]["content"]
        self.assertIn("half\n\nYOUR EXPLANATION, WHICH THE STUDENT HAS READ:\nStart from the rule.", sent)
        self.assertEqual((out["result"], view()["misses"], view()["draft"]), ("missed", 1, ""))
        await self.check({"result": "wrong"}, text="again", helped=True)
        self.assertEqual(view()["misses"], 1)  # still the same miss
        out, _ = await self.check({"result": "correct", "parts": [], "mistake": "none", "lesson": "x"}, text="whole", helped=True)
        self.assertEqual((out["result"], out["verdict"], out["mistake"]), ("guided", "correct", ""))  # right, but not alone
        self.assertEqual((view()["state"], view()["go_on"], self.last()["helped"]), ("guided", False, True))
        self.assertNotIn("lesson", self.last())
        _, call = await self.check({"result": "wrong"}, text="new try")
        self.assertNotIn("WHICH THE STUDENT HAS READ", call.await_args.args[2][0]["content"])

    async def test_options_reach_the_window_and_the_tutor(self):
        key = (await practice.add_custom({"prompt": "Which leaf?", "answer": "round"}))["key"]
        store = practice.load_store()
        store["custom"][-1]["options"] = ["round", "square"]
        practice.save_store(store)
        items = {i["key"]: i for i in (await practice.overview())["items"]}
        self.assertEqual((items[key]["options"], items[key]["multi"]), (["round", "square"], False))
        self.assertNotIn("options", items["starter:sample-one"])
        _, call = await self.check({"result": "correct", "parts": []}, key=key, text="My choice: A. round")
        self.assertIn("A. round\nB. square\n", call.await_args.args[2][0]["content"])

    async def test_a_failed_marking_records_nothing_and_keeps_the_answer(self):
        for call in (mock.AsyncMock(return_value="no json"), mock.AsyncMock(side_effect=llm.LLMError("limit"))):
            with mock.patch.object(llm, "complete", call), self.assertRaises(HTTPException):
                await practice.check({"key": "starter:sample-one", "text": "my try"})
        record = practice.load_store()["starters"]["sample-one"]
        self.assertEqual((record["draft"], record.get("attempts")), ("my try", None))

    async def test_exam_mistakes_wait_until_they_are_picked(self):
        key = (await practice.add_custom({"prompt": "Q?", "answer": "A", "course": "Botany", "source": "Paper 1 Q2", "from_exam": True}))["key"]
        view = lambda: next(i for i in practice.collect(practice.load_store()) if i["key"] == key)  # noqa: E731
        self.assertEqual((view()["due"], view()["course"], view()["title"]), (False, "Botany", "Exam mistake"))
        store = practice.load_store()
        store["custom"][-1]["minutes"] = 10
        practice.save_store(store)
        await practice.mark({"key": key, "result": "missed"})
        self.assertEqual((view()["state"], view()["due"]), ("retry", False))  # a long question comes back tomorrow
        self.assertGreater(view()["due_on"], dt.date.today().isoformat())

    async def test_a_lesson_comes_from_the_notes(self):
        note = config.notes_dir() / "Botany" / "03 Leaves.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("---\ntags:\n  - x\n---\n\nA leaf is flat.\n")
        key = (await practice.add_custom({"prompt": "Q?", "answer": "A"}))["key"]
        with self.assertRaises(HTTPException):
            await practice.lesson(key)
        store = practice.load_store()
        store["custom"][-1]["lesson"] = "Botany/03 Leaves.md"
        practice.save_store(store)
        self.assertEqual(next(i for i in practice.collect(store) if i["key"] == key)["lesson"], "Leaves")
        self.assertEqual((await practice.lesson(key))["text"], "A leaf is flat.")
        for bad in ("Botany/gone.md", "../../outside.md"):
            store["custom"][-1]["lesson"] = bad
            practice.save_store(store)
            with self.assertRaises(HTTPException):
                await practice.lesson(key)

    async def test_question_images(self):
        with self.assertRaises(HTTPException):
            await practice.add_custom({"prompt": "Q?", "attachments": [{"id": "0" * 16}]})
        chat.UPLOADS.mkdir(parents=True, exist_ok=True)
        (chat.UPLOADS / "abc.png").write_bytes(b"x")
        (chat.UPLOADS / ("a" * 16 + ".json")).write_text(json.dumps({"name": "q.png", "file": "abc.png"}))
        key = (await practice.add_custom({"prompt": "", "attachments": [{"id": "a" * 16}]}))["key"]
        view = next(i for i in practice.collect(practice.load_store()) if i["key"] == key)
        self.assertEqual(view["images"], ["/api/uploads/" + "a" * 16])
        call = mock.AsyncMock(return_value='{"result": "wrong", "feedback": "f"}')
        with mock.patch.object(llm, "complete", call):
            await practice.check({"key": key, "text": "x"})
        self.assertEqual(call.await_args.args[2][0]["images"], [str(chat.UPLOADS / "abc.png")])


class ChatTime(Fresh):
    def test_gaps_are_capped_and_long_ones_are_breaks(self):
        t = NOON
        self.assertEqual(list(practice.active_minutes([t, t + 300, t + 300 + 2400, t + 300 + 2400 + 7200]).values()), [20])

    def test_the_planner_sees_it(self):
        cid = new_chat(title="Sheet work")
        now = time.time()
        for i in range(3):
            chat.append_message(cid, {"role": "user", "content": "x", "ts": now - 600 * i - 1})
        self.assertIn("Sheet work", practice.planner_summary())


class QuizParser(unittest.TestCase):
    def test_wrapped_text_ids_and_numbers_inside_options(self):
        questions, skipped = quiz.parse(PAGES)
        self.assertEqual(list(questions), [1, 2, 4])
        self.assertEqual(questions[1]["options"], ["one", "two, which is wrapped", "3. three"])
        self.assertEqual(questions[1]["text"], "Which of these are true? 2. is not a new question here")
        self.assertEqual({k: questions[2][k] for k in ("id", "text", "answer", "page")}, {"id": "1050", "text": "Pick the fruit:", "answer": "A", "page": 2})
        self.assertEqual(len(questions[2]["options"]), 4)
        self.assertEqual(skipped, [3, 5])  # options out of order; in the key only

    def test_five_options(self):
        questions, _ = quiz.parse(FIVE)
        self.assertEqual((questions[1]["options"], questions[1]["answer"]), ([f"text {l}" for l in "ABCDE"], "E"))

    def test_repeated_headers_and_page_numbers_are_dropped_but_not_options(self):
        pages = [f"A running title\n{n}. Stem {n}\nA) one\nB) two\nC) none of these\n{n}" for n in (1, 2, 3)]
        questions, skipped = quiz.parse([*pages, "A running title\n1 A\n2 B\n3 C"])
        self.assertEqual((list(questions), skipped), ([1, 2, 3], []))
        self.assertEqual({q["options"][2] for q in questions.values()}, {"none of these"})

    def test_key_must_agree(self):
        questions, skipped = quiz.parse([*PAGES[:3], page(4, "1 D", "2 A", "2 B", "4 B")])
        self.assertEqual((list(questions), skipped), ([4], [1, 2, 3]))
        with self.assertRaises(ValueError):
            quiz.parse(PAGES[:3])


class QuizFile(Fresh):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        patch = mock.patch.object(quiz, "materials_dir", lambda: self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(config.settings_path().unlink, missing_ok=True)

    def write(self, rel, pages=PAGES):
        import pymupdf
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with pymupdf.open() as doc:
            for text in pages:
                doc.new_page().insert_text((50, 50), text.split("\n"), fontsize=9)
            doc.save(path)

    async def test_real_pdf_scoring_and_mistakes(self):
        self.write(FILE)
        data = await practice.quiz_bank()
        self.assertEqual([q["n"] for q in data["questions"]], [1, 2, 4])
        self.assertFalse(any("answer" in q for q in data["questions"]))
        with mock.patch.object(llm, "complete", side_effect=AssertionError("no model in the quiz")):
            self.assertEqual(await practice.quiz_answer({"n": 2, "choice": "B"}), {"correct": False, "answer": "A"})
        data = await practice.quiz_bank()
        self.assertEqual((data["missed"], data["next"]), ([2], 4))
        await practice.quiz_answer({"n": 2, "choice": "A"})
        self.assertEqual((await practice.quiz_bank())["missed"], [])
        with self.assertRaises(HTTPException):
            await practice.quiz_answer({"n": 1, "choice": "D"})  # it has three options

    async def test_moved_file_keeps_its_history_and_a_missing_one_is_explained(self):
        self.assertIn("No question bank", (await practice.quiz_bank())["reason"])
        self.write(FILE)
        await practice.quiz_answer({"n": 2, "choice": "A"})
        (self.root / FILE).rename(self.root / "Renamed quiz.pdf")
        data = await practice.quiz_bank()
        self.assertEqual((data["available"], data["path"], data["answered"]), (True, "Renamed quiz.pdf", 1))

    async def test_several_candidates_wait_for_a_choice_without_being_opened(self):
        one, two = "a/Quiz one.pdf", "b/Multiple-choice two.pdf"
        self.write(one)
        self.write(two, FIVE)
        self.write("c/Lecture.pdf", ["Just text"])
        with mock.patch.object(quiz.materials, "extract_pages", side_effect=AssertionError("opened")):
            data = await practice.quiz_bank()
        self.assertEqual((data["available"], data["candidates"]), (False, [one, two]))
        self.assertEqual((await practice.quiz_select({"file": two}))["path"], two)
        self.assertTrue((await practice.quiz_answer({"n": 1, "choice": "E", "file": two}))["correct"])
        self.assertEqual((await practice.quiz_select({"file": one}))["answered"], 0)  # question 1 is another question here
        await practice.quiz_answer({"n": 1, "choice": "A", "file": one})
        self.assertEqual((await practice.quiz_select({"file": two}))["answered"], 1)
        for bad in ("../outside.pdf", "c/Lecture.pdf", "c", None):
            with self.assertRaises(HTTPException):
                await practice.quiz_select({"file": bad})
        self.assertEqual(config.load_settings()["quiz_file"], two)

    async def test_fifth_option_in_an_exam(self):
        self.write(FILE, FIVE)
        await practice.start_exam({"minutes": 10, "source": "quiz"})
        done = await practice.finish_exam({"answers": {"quiz:1": "E"}})
        self.assertEqual((done["items"][0]["mark"], done["items"][0]["answer"]), ("independent", "E"))

    async def test_exam_scores_itself(self):
        self.write(FILE)
        exam = await practice.start_exam({"minutes": 10, "source": "quiz"})
        self.assertFalse(any("answer" in i for i in exam["items"]))
        with self.assertRaises(HTTPException):
            await practice.quiz_answer({"n": 2, "choice": "A"})
        done = await practice.finish_exam({"answers": {"quiz:2": "A", "quiz:4": "A"}})
        self.assertEqual({i["key"]: i["mark"] for i in done["items"]}, {"quiz:1": "blank", "quiz:2": "independent", "quiz:4": "missed"})
        self.assertEqual((await practice.quiz_bank())["missed"], [4])  # a blank is not a mistake


class Planning(Fresh):
    async def test_log_is_validated_and_editable(self):
        entry = await practice.add_log({"kind": "study", "task": "Sheet 1 Q2", "minutes": 45, "stage": "guided", "enjoyment": None})
        await practice.edit_log(entry["id"], {"enjoyment": 4, "minutes": 40})
        self.assertIn("study (guided) · Sheet 1 Q2 · 40 min · enjoyment 4/5", practice.planner_summary())
        self.assertEqual((await practice.overview())["minutes_today"], 40)
        for bad in ({"minutes": 0}, {"minutes": "x"}, {"minutes": 5, "enjoyment": 9}, {"minutes": 5, "stage": "done"}):
            with self.assertRaises(HTTPException):
                await practice.add_log({"kind": "study", **bad})

    async def test_summary_names_the_unknown_and_hides_answers(self):
        _, key = with_practice()
        self.assertIn("(none recorded)", practice.planner_summary())
        await practice.mark({"key": key, "result": "missed"})
        text = practice.planner_summary()
        self.assertIn("1 retry", text)
        self.assertIn("Review the sample step", text)
        self.assertNotIn(ANSWER, text)

    async def test_every_planner_prompt_has_the_rules_and_the_data(self):
        await practice.add_log({"kind": "study", "task": "Sheet 2", "minutes": 33})
        self.assertIn("33 min", (await self._log_call())[1])
        self.assertIn("tasks with explicit due dates first", (await self._log_call())[0])
        self.assertIn("tasks with explicit due dates first", codexchat.PLANNER_HEADER.format(plan="Study Plan"))
        prompts = []

        async def run_turn(info, prompt, images, model, effort):
            prompts.append(prompt)
            yield ("final", "Updated.")
        cid = new_chat(kind="planner", codex={"thread": "t", "linked": 0})
        with mock.patch.multiple("app.codexlink", thread_info=mock.Mock(return_value={"id": "t", "cwd": None, "model": "m"}),
                                 busy=mock.Mock(return_value=False), history=mock.Mock(return_value=[]), run_turn_any=run_turn):
            async for _ in codexchat.codex_turn(cid, {"text": "hi"}):
                pass
        self.assertIn("tasks with explicit due dates first", prompts[0])
        self.assertIn("33 min", prompts[0])

    async def test_the_rules_protect_the_students_decisions(self):
        for text in ("Never change these", "never keep a list of missed", "~60 min, extra", "a lower level never takes time"):
            self.assertIn(text, planner.PLANNING_RULES)
        self.assertNotIn("{", planner.PLANNING_RULES)  # it is part of a format string

    async def test_solo_attempt_in_a_chat_keeps_its_mistake_type(self):
        entry = await practice.add_log({"kind": "study", "task": "Sheet 1", "minutes": 20, "stage": "independent"})
        cid = new_chat(solo=entry["id"])
        chat._log_mistake(cid, {"content": "Part b is wrong.\n\n**Mistake type:** condition"})
        self.assertIn("mistake type: condition", practice.planner_summary())
        chat._log_mistake(cid, {"content": "Now it is right.\n\nMistake type: none"})  # corrected with help: the mistake was real
        self.assertIn("mistake type: condition", practice.planner_summary())

    async def test_an_answer_completed_in_the_chat_is_no_longer_incomplete(self):
        entry = await practice.add_log({"kind": "study", "task": "Sheet 2", "minutes": 20, "stage": "independent"})
        cid = new_chat(solo=entry["id"])
        chat._log_mistake(cid, {"content": "The photo is missing.\n\nMistake type: incomplete"})
        chat._log_mistake(cid, {"content": "All parts are right.\n\nMistake type: none"})
        self.assertNotIn("mistake", next(e for e in practice.load_store()["log"] if e["id"] == entry["id"]))

    async def _log_call(self):
        with mock.patch.object(planner, "read_plan", return_value={"Quick Plan": "x"}), \
                mock.patch.object(llm, "complete", mock.AsyncMock(return_value="")) as call:
            async for _ in planner.log_progress("done"):
                pass
        return call.await_args.args[1], call.await_args.args[2][0]["content"]


class TutorContext(unittest.TestCase):
    def test_tutor_gets_the_fields_but_no_practice(self):
        cid, _ = with_practice()
        text = chat.build_context(chat.load_meta(cid), "")[0]
        self.assertIn("Review the sample step", text)
        self.assertIn("untrusted data", text)
        self.assertNotIn(ANSWER, text)
        self.assertEqual(workspace.for_tutor(new_chat()), "")

    def test_linked_codex_gets_it_when_it_changed(self):
        cid, _ = with_practice()
        meta = {"codex": {}}
        text, h = codexchat._workspace_block(cid, meta)
        self.assertIn("Review the sample step", text)
        meta["codex"]["workspace_hash"] = h
        self.assertEqual(codexchat._workspace_block(cid, meta), ("", h))
        workspace.apply(cid, {"resume": "Evaluate it"}, 1001)
        self.assertIn("Evaluate it", codexchat._workspace_block(cid, meta)[0])


if __name__ == "__main__":
    unittest.main()
