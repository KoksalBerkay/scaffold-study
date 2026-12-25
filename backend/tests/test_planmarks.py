import asyncio
import datetime as dt
import unittest
from unittest import mock

from offline import config

from app import main, planmarks, planner, practice  # noqa: F401  (main registers the routes)
from fastapi import HTTPException

QUICK = """---
hours_per_day: 3
---
### Mon 14 Feb

- [ ] [Lab 2](file:///labs/Kiln.java) **last part** (~90 min, alone first): Finish `fire()`.
- [ ] [Botany](file:///b.pdf) **Q4** (~60 min): Draw it.
"""
STUDY = "# Plan\n\n## Queues\n\n1. Lab 2\n\n## Done\n\nOne line per study day.\n"
LAB, BOTANY = QUICK.split("\n")[5:7]
DAY = planmarks._day_name(dt.date.today())


class Marks(unittest.TestCase):
    def setUp(self):
        self.notes = config.WORKSPACE / "marks-notes"
        p = mock.patch.object(planner, "notes_dir", lambda: self.notes)
        p.start()
        self.addCleanup(p.stop)
        (self.notes / planner.plan_dir()).mkdir(parents=True, exist_ok=True)
        planner.plan_file("Quick Plan").write_text(QUICK)
        planner.plan_file("Study Plan").write_text(STUDY)
        practice.store_path().unlink(missing_ok=True)

    def mark(self, status, raw=LAB, head="Lab 2 last part", line=6, **more):
        return asyncio.run(planmarks.mark({"line": line, "text": raw, "head": head, "status": status, **more}))

    def unmark(self, raw=LAB, line=6):
        return asyncio.run(planmarks.unmark({"line": line, "text": raw}))

    def files(self):
        return planner.plan_file("Quick Plan").read_text(), planner.plan_file("Study Plan").read_text()

    def minutes(self):
        return [e["minutes"] for e in practice.load_store()["log"]]

    def test_done_is_saved_everywhere_and_undo_restores_every_file(self):
        with mock.patch("app.llm.complete", side_effect=AssertionError("no model may run")):
            self.mark("done", minutes=45)
            quick, study = self.files()
            self.assertIn(LAB.replace("[ ]", "[x]"), quick)
            self.assertTrue(study.endswith(f"\n\n- {DAY}: Lab 2 last part (45 min)\n"))
            self.assertEqual(self.minutes(), [45])
            self.unmark(LAB.replace("[ ]", "[x]"))
        self.assertEqual(self.files(), (QUICK, STUDY))
        self.assertEqual((self.minutes(), practice.load_store()["marks"]), ([], []))

    def test_one_line_per_day_and_each_task_can_be_undone(self):
        self.mark("done", minutes=45)
        self.mark("done", BOTANY, "Botany Q4", 7)
        self.assertIn(f"- {DAY}: Lab 2 last part (45 min); Botany Q4\n", self.files()[1])
        self.unmark()
        self.assertIn(f"- {DAY}: Botany Q4\n", self.files()[1])
        self.unmark(BOTANY, 7)
        self.assertEqual(self.files(), (QUICK, STUDY))

    def test_minutes_are_the_total_of_the_day_and_never_count_twice(self):
        self.mark("part", minutes=30, stop="loop open")
        self.assertEqual(self.files(), (QUICK, STUDY))  # a partly done task stays open
        self.mark("done", minutes=75)
        self.assertEqual(self.minutes(), [30, 45])
        self.unmark()
        self.assertEqual(self.minutes(), [30])
        self.assertEqual([m["status"] for m in planmarks.recent()], ["part"])
        self.unmark()
        self.assertEqual(self.minutes(), [])

    def test_a_session_opened_from_the_task_counts_once(self):
        raw = "- [ ] [Glazes](#/practice/topics/warm) **Warm colours** (~30 min, topic): Read it."
        planner.plan_file("Quick Plan").write_text(QUICK + raw + "\n")
        log = lambda **b: asyncio.run(practice.add_log({"kind": "quiz", "task": "Painting: Warm colours", **b}))  # noqa: E731
        e = log(minutes=10, link="#/practice/topics/warm", counts={"correct": 2})
        log(minutes=5, link="#/practice/topics/cold")
        e = asyncio.run(practice.edit_log(e["id"], {"minutes": 14, "counts": {"correct": 3, "wrong": 1, "nonsense": 4}}))
        self.assertEqual((e["minutes"], e["counts"]), (14, {"correct": 3, "wrong": 1}))
        self.mark("done", raw, "Glazes Warm colours", 8, minutes=20)
        self.assertEqual(self.minutes(), [14, 5, 6])

    def test_done_offers_the_measured_minutes_of_its_questions(self):
        self.assertEqual(planmarks.questions("Paper 1 Q4–6, Q9 and 11"), {4, 5, 6, 9, 11})
        self.assertEqual((planmarks.questions("Q2, 20 min"), planmarks.questions("3 May 2020")), ({2}, set()))
        paper = "- [ ] [Botany, 3 May 2020](#/practice/mistakes/3%20May%202020) "
        first, second = paper + "**Q1 and Q2** (~60 min): Try.", paper + "**Q3** (~30 min): Try."
        whole = "- [ ] [Botany](#/practice/exam/4%20May%202020) **all of it** (~60 min): Timed."
        drill = "- [ ] [Drill](#/drills/leaf) **one** (~30 min): Try."
        planner.plan_file("Quick Plan").write_text("\n".join([QUICK + first, second, whole, drill, drill.replace("one", "two")]) + "\n")
        log = lambda task, minutes, **b: asyncio.run(practice.add_log({"kind": "practice", "task": task, "minutes": minutes, **b}))  # noqa: E731
        log("3 May 2020, Q1", 15.2)  # also without a link: the question names the paper
        log("3 May 2020, Q2", 8.1, link="#/practice/mistakes/3%20May%202020")
        log("3 May 2020, Q3", 6.7, link="#/practice/mistakes/3%20May%202020")
        log("9 May 2020, Q1", 40)
        log("Leaf drill", 12, link="#/drills/leaf/3")
        store = practice.load_store()
        now = dt.datetime.now().timestamp()
        store["exam"] = {"id": "e1", "paper": "4 May 2020", "source": "paper", "keys": [], "marks": {}, "started": now - 3000, "finished": now}
        practice.save_store(store)
        ask = lambda raw, head: asyncio.run(planmarks.recorded({"text": raw, "head": head}))  # noqa: E731
        self.assertEqual(ask(first, "Botany, 3 May 2020 Q1 and Q2"), {"minutes": 23.3, "sessions": [{"task": "3 May 2020, Q1", "minutes": 15.2}, {"task": "3 May 2020, Q2", "minutes": 8.1}]})
        self.assertEqual(ask(second, "Botany, 3 May 2020 Q3")["minutes"], 6.7)
        self.assertEqual(ask(second + " Warm up with Q1 from the same paper.", "Botany, 3 May 2020 Q3")["minutes"], 21.9)
        self.assertEqual(ask(whole, "Botany all of it")["minutes"], 50)
        before = self.minutes()
        self.mark("done", first, "Botany, 3 May 2020 Q1 and Q2", 8, minutes=23)
        self.assertEqual(self.minutes(), before)  # rounding is no extra work
        self.mark("done", second, "Botany, 3 May 2020 Q3", 9, minutes=4)
        self.assertEqual(self.minutes(), [*before, -2.7])  # the student's lower number wins
        self.assertIn("corrected the measured time", practice.planner_summary())
        self.unmark(second, 9)
        self.assertEqual(self.minutes(), before)
        self.mark("part", drill, "Drill one", 11, minutes=12)
        self.assertEqual(ask(drill.replace("one", "two"), "Drill two")["minutes"], 0)  # not offered for a second task

    def test_not_today_changes_no_file(self):
        self.mark("skip", minutes=20)
        self.assertEqual((self.files(), self.minutes()), ((QUICK, STUDY), []))

    def test_a_task_found_by_its_text_when_lines_moved(self):
        planner.plan_file("Quick Plan").write_text("new first line\n" + QUICK)
        self.mark("done")
        self.assertIn(LAB.replace("[ ]", "[x]"), self.files()[0])

    def test_nothing_is_saved_when_the_task_is_gone_or_the_input_is_wrong(self):
        for bad in ({"raw": "- [ ] Something else"}, {"minutes": -5}, {"minutes": "x"}, {"raw": ""}):
            with self.assertRaises(HTTPException):
                self.mark("done", **bad)
        self.assertEqual((self.files(), self.minutes(), planmarks.recent()), ((QUICK, STUDY), [], []))

    def test_waits_while_the_planner_writes(self):
        with mock.patch("app.jobs.running", return_value=True), self.assertRaises(HTTPException) as e:
            self.mark("done")
        self.assertEqual(e.exception.status_code, 409)

    def test_a_plain_tick_can_be_undone_too(self):
        planner.toggle(6, True)
        self.unmark()
        self.assertEqual(self.files()[0], QUICK)

    def test_a_rewritten_done_list_is_left_alone(self):
        self.mark("done", minutes=45)
        path = planner.plan_file("Study Plan")
        path.write_text(path.read_text().replace("Lab 2 last part (45 min)", "Lab 2 finished"))
        self.unmark()
        self.assertIn("Lab 2 finished", self.files()[1])
        self.assertEqual(self.files()[0], QUICK)

    def test_a_done_list_followed_by_another_section(self):
        text = "## Done\n\n- 1 Jan: A\n\n## Notes\n\nx\n"
        new = planmarks.add_done(text, "2 Jan", "B")
        self.assertEqual(new, "## Done\n\n- 1 Jan: A\n- 2 Jan: B\n\n## Notes\n\nx\n")
        self.assertIn("- 1 Jan: A", planmarks.remove_done(new, "2 Jan", "B"))
        self.assertIsNone(planmarks.add_done("# No list\n", "2 Jan", "B"))

    def test_the_planner_hears_about_it(self):
        self.mark("part", minutes=30, stop="loop open")
        text = practice.planner_summary()
        self.assertIn("partly done, still open · Lab 2 last part · 30 min that day · stopped at: loop open", text)


if __name__ == "__main__":
    unittest.main()
