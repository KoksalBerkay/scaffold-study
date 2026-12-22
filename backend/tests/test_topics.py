"""Topic sessions: what is asked, when it returns, corrected keys. All content is made up."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

from offline import config
from app import practice, quiz, topics

DAY = 86400


def raw_bank():
    questions = {n: dict(n=n, id="", text=f"Colour {n}?", page=1, options=["red", "blue", "green"], answer="B") for n in range(1, 6)}
    return dict(questions=questions, skipped=[], path="sample.pdf", file="sample.pdf")


PACK = {"course": "Painting", "helped": [1],
        "topics": [{"id": "warm", "title": "Warm colours", "lesson": "Red is **warm**.", "questions": [1, 2, 99]},
                   {"id": "cold", "title": "Cold colours", "lesson": "Blue.", "questions": [3, 4, 5, 201]}],
        "why": {"2": "Because of the sky."},
        "corrections": {"2": {"answer": "C", "options": ["red", "blue", "dark green"]}, "3": {"answer": "Z"}, "77": {"answer": "A"}},
        "extra": [{"n": 201, "text": "Extra?", "options": ["yes", "no"], "answer": "A", "source": "Old paper"}]}


class Topics(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        bank = raw_bank()
        self.pack = config.WORKSPACE / "topics" / (quiz.fingerprint(bank) + ".json")
        config.write_atomic(self.pack, json.dumps(PACK))
        self.addCleanup(self.pack.unlink)
        practice.store_path().unlink(missing_ok=True)
        self.addCleanup(lambda: practice.store_path().unlink(missing_ok=True))
        for p in (patch.object(quiz, "bank", side_effect=lambda rel=None: quiz.with_pack(raw_bank())), patch.object(quiz, "candidates", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def answered(self, history):
        """{number: [(days ago, right, guess)]}"""
        store = practice.load_store()
        now = dt.datetime.combine(dt.date.today(), dt.time(12)).timestamp()
        store["quiz"] = {str(n): [{"ts": now - d * DAY, "choice": "B", "ok": ok, **({"unsure": True} if guess else {})} for d, ok, guess in rows]
                         for n, rows in history.items()}
        store["quiz_source"] = "sample.pdf"
        practice.save_store(store)

    async def test_corrected_key_counts_and_is_explained(self):
        r = await practice.quiz_answer({"n": 2, "choice": "B"})
        self.assertEqual(r, {"correct": False, "answer": "C", "why": "Because of the sky.", "pdf_key": "B"})
        self.assertTrue((await practice.quiz_answer({"n": 2, "choice": "C"}))["correct"])
        self.assertEqual(quiz.bank()["questions"][3]["answer"], "B")  # a broken correction is ignored
        self.assertTrue((await practice.quiz_answer({"n": 201, "choice": "A"}))["correct"])
        shown = json.dumps(await practice.quiz_bank())
        self.assertNotIn("answer\"", shown)
        self.assertNotIn("Because of the sky", shown)

    async def test_corrected_key_in_a_timed_exam(self):
        await practice.start_exam({"source": "quiz", "minutes": 5, "questions": 6})
        e = await practice.finish_exam({"answers": {"quiz:2": "C", "quiz:1": "A"}})
        self.assertEqual(e["score"]["points"], 1)
        item = next(x for x in e["items"] if x["key"] == "quiz:2")
        self.assertEqual((item["answer"], item["key"], item["why"], item["pdf_key"]), ("C", "quiz:2", "Because of the sky.", "B"))

    async def test_first_session_then_only_what_is_left(self):
        o = await topics.overview()
        self.assertEqual((o["next"], o["due"], o["topics"][0]["helped"], o["topics"][0]["marks"]), ("warm", 0, 1, ["new", "new"]))
        s = await topics.session("warm")
        self.assertEqual(([q["n"] for q in s["questions"]], s["review"], s["read"]), ([1, 2], [], False))
        self.assertNotIn("answer", s["questions"][0])
        await topics.read("warm")
        await practice.quiz_answer({"n": 1, "choice": "B"})
        s = await topics.session("warm")
        self.assertEqual(([q["n"] for q in s["questions"]], s["read"]), ([2], True))
        await practice.quiz_answer({"n": 2, "unsure": True})
        self.assertEqual((await topics.overview())["next"], "cold")
        self.assertNotIn("finished", await topics.session("cold"))

    async def test_a_finished_topic_says_so_and_repeats_only_the_missed(self):
        self.answered({1: [(0, True, False)], 2: [(0, False, False)]})
        s = await topics.session("warm")
        self.assertEqual((s["finished"]["marks"], s["finished"]["next"]), (["once", "missed"], {"id": "cold", "title": "Cold colours"}))
        self.assertEqual([q["n"] for q in s["questions"]], [2])
        self.answered({1: [(0, True, False)], 2: [(1, False, False)]})
        self.assertNotIn("finished", await topics.session("warm"))  # one has come back

    def test_when_a_question_returns(self):
        noon = dt.datetime.combine(dt.date.today(), dt.time(12)).timestamp()
        def after(*rows):
            s = topics.state([{"ts": noon + d * DAY, "ok": ok, **({"unsure": True} if g else {})} for d, ok, g in rows])
            return s["streak"], (s["due"] - dt.date.today()).days
        self.assertEqual(after((0, False, False)), (0, 1))
        self.assertEqual(after((0, True, True)), (0, 1))                       # a right guess is not known
        self.assertEqual(after((0, False, False), (0, True, False)), (0, 1))   # right again the same day neither
        self.assertEqual(after((0, True, False)), (1, 3))
        self.assertEqual(after((0, True, False), (0, True, False)), (1, 3))
        self.assertEqual(after((0, True, False), (3, True, False)), (2, 10))
        self.assertEqual(after((0, True, False), (3, True, False), (10, True, False)), (3, 24))
        self.assertEqual(topics.state([]), {"streak": 0, "due": None})

    async def test_old_questions_come_first_missed_before_right(self):
        self.answered({1: [(4, True, False)], 2: [(1, False, False)], 3: [(1, True, False)]})
        s = await topics.session("cold")
        self.assertEqual([q["n"] for q in s["review"]], [2, 1])
        self.assertEqual([q["n"] for q in s["questions"]], [4, 5, 201])
        self.assertEqual([q["n"] for q in (await topics.session("review"))["questions"]], [2, 1])

    async def test_ready_needs_two_days_for_every_question(self):
        self.answered({n: [(5, True, False), (1, True, False)] for n in (1, 2, 3, 4, 5, 201)} | {5: [(5, True, False), (1, True, True)]})
        o = await topics.overview()
        self.assertEqual([t["ready"] for t in o["topics"]], [True, False])
        self.assertEqual(o["next"], "review")
        self.answered({n: [(5, True, False), (1, True, False)] for n in (1, 2, 3, 4, 5, 201)})
        self.assertEqual((await topics.overview())["next"], "exam")

    async def test_guess_after_a_right_answer(self):
        await practice.quiz_answer({"n": 1, "choice": "B"})
        await practice.quiz_guess({"n": 1})
        self.assertEqual((await topics.overview())["topics"][0]["marks"], ["missed", "new"])
        self.assertEqual((await practice.quiz_bank())["missed"], [1])

    async def test_planner_sees_the_topics(self):
        await practice.quiz_answer({"n": 1, "choice": "A"})
        text = practice.planner_summary()
        self.assertIn("- Warm colours (#/practice/topics/warm): 1 of 2 answered, 1 missed or guessed, 0 safe", text)
        self.assertIn("- Cold colours (#/practice/topics/cold): not started", text)

    async def test_without_a_pack(self):
        with patch.object(quiz, "pack", return_value={}):
            self.assertEqual(topics.summary(practice.load_store()), "")
            with self.assertRaises(Exception):
                await topics.overview()
            self.assertEqual(await practice.quiz_answer({"n": 2, "choice": "B"}), {"correct": True, "answer": "B"})


if __name__ == "__main__":
    unittest.main()
