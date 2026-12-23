import json
import shutil
import unittest
from unittest import mock

from offline import chat, config

from app import examnotes, main, practice  # noqa: F401  (main registers the routes)
from app.examnotes import LESSON, Refused, add

NOTE = """# Links
- [[#3 May 2021 Exam]]

## 3 May 2021 Exam
### Exercise 2 (2 pts)
Name the leaf.
#### Solution
My own words about the leaf.
```sql
-- ## 4 June 2021 Exam
SELECT 1;
```
### Exercise 6 (3 pts)
Draw the root.
#### Solution

### Exercise 9 (4 pts)
Label the stem.
#### Solution
**Final Answer**:
```

```

## 4 June 2021 Exam
### Exercise 1 (1 pts)
Old question.
#### Solution
**Final Answer**: A
"""
Q = {"exam": "3 May 2021 Exam", "exercise": 4, "points": 2, "question": "Why is it green?\n![[leaf.png]]",
     "solution": "**Final Answer**:\n```sql\nSELECT 'leaf';\n```", "images": ["leaf.png"]}
L = "Check the colour first."


def section(text, heading):
    return text.split(heading, 1)[1].split("\n### ", 1)[0]


class Add(unittest.TestCase):
    def test_a_missing_exercise_goes_to_its_place_and_nothing_else_changes(self):
        new, did = add(NOTE, Q, L)
        self.assertEqual(did, ["question", "solution", "lesson"])
        block = section(new, "### Exercise 4 (2 pts)")
        self.assertRegex(block, r"Why is it green\?\n!\[\[leaf\.png\]\]\n#### Solution\n\*Self-Reflect Note\* \(\d+ \w+\): Check the colour first\.\n\*\*Final Answer\*\*:\n```sql")
        self.assertLess(new.index("### Exercise 2"), new.index("### Exercise 4"))
        self.assertLess(new.index("### Exercise 4"), new.index("### Exercise 6"))
        self.assertEqual(new.replace("### Exercise 4 (2 pts)" + block + "\n", ""), NOTE)

    def test_after_the_last_exercise_and_in_a_new_paper(self):
        new, _ = add(NOTE, {**Q, "exercise": 11})
        self.assertLess(new.index("### Exercise 11 (2 pts)"), new.index("\n## 4 June 2021 Exam\n### "))
        for exam in ("4 June 2021 Exam", "5 July 2021 Exam"):
            new, _ = add(NOTE, {**Q, "exam": exam})
            self.assertTrue(new.startswith(NOTE) and new.endswith("```\n"))
        self.assertIn("## 5 July 2021 Exam\n### Exercise 4 (2 pts)\n", new)

    def test_an_empty_solution_is_filled_and_a_written_one_only_gets_the_lesson(self):
        for n in (6, 9):  # nothing, and only an empty answer block
            new, did = add(NOTE, {**Q, "exercise": n}, L)
            self.assertEqual(did, ["solution", "lesson"])
            self.assertEqual(section(new, f"### Exercise {n}").count("**Final Answer**"), 1)
            self.assertFalse(examnotes._lost(NOTE, new))
        self.assertEqual(add(NOTE.replace("```\n\n```", "```\nB\n```"), {**Q, "exercise": 9})[1], [])  # one word is an answer
        new, did = add(NOTE, {**Q, "exercise": 2}, L)
        self.assertEqual(did, ["lesson"])
        self.assertNotIn("SELECT 'leaf'", new)
        self.assertIn("My own words about the leaf.\n```sql\n-- ## 4 June", new)
        self.assertEqual("\n".join(l for l in new.split("\n") if not l.startswith(LESSON)), NOTE)

    def test_lessons_stay_together_once_each(self):
        one, _ = add(NOTE, {**Q, "exercise": 2}, L)
        self.assertEqual(add(one, {**Q, "exercise": 2}, L), (one, []))
        two, _ = add(one, {**Q, "exercise": 2}, "Then\nthe  shape.")
        self.assertRegex(section(two, "### Exercise 2"), r"#### Solution\n\*Self.*colour first\.\n\*Self.*Then the shape\.\nMy own words")
        self.assertEqual(add(NOTE, {**Q, "exercise": 2}, ""), (NOTE, []))

    def test_a_note_that_is_not_as_expected_is_refused(self):
        twice = NOTE + "\n## 3 May 2021 Exam\n"
        open_fence = NOTE.replace("# Links", "```\n# Links", 1)
        no_solution = NOTE.replace("Draw the root.\n#### Solution\n", "Draw the root.\n")
        for text, q in ((twice, Q), (open_fence, Q), (no_solution, {**Q, "exercise": 6}), (NOTE.replace("Exercise 9", "Exercise 6"), {**Q, "exercise": 6}), (NOTE, {**Q, "question": ""})):
            with self.assertRaises(Refused):
                add(text, q, L)


class Saved(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        practice.store_path().unlink(missing_ok=True)
        for d in (config.notes_dir(), examnotes._folder(), config.WORKSPACE / "backups"):
            shutil.rmtree(d, ignore_errors=True)
        (examnotes._folder() / "images").mkdir(parents=True)
        (examnotes._folder() / "images" / "leaf.png").write_bytes(b"leaf")
        self.note = config.notes_dir() / "Botany" / "Exams.md"
        self.note.parent.mkdir(parents=True)
        self.note.write_text(NOTE)
        self.key = (await practice.add_custom({"prompt": "Why is it green?", "answer": "Because.", "from_exam": True}))["key"]
        self.pack(Q)

    def pack(self, q):
        (examnotes._folder() / "botany.json").write_text(json.dumps({"note": "Botany/Exams.md", "images_folder": "Images", "questions": {self.key: q}}))

    async def hand_in(self, result="partly", lesson=L, **body):
        seen = []

        async def model(role, system, messages, **_):
            seen.append(messages[0]["content"])
            return json.dumps({"result": result, "parts": [], "feedback": "Look at the leaf.", "lesson": lesson, "mistake": "condition"})
        with mock.patch("app.llm.complete", model):
            out = await practice.check({"key": self.key, "text": "my try", **body})
        self.assertNotIn("undo", out["note"] or {})
        return out, seen[0]

    async def test_hand_in_writes_the_note_and_undo_puts_it_back(self):
        out, _ = await self.hand_in()
        self.assertEqual((out["note"]["status"], out["note"]["did"], out["note"]["can_undo"]), ("saved", ["question", "solution", "lesson"], True))
        self.assertIn("Why is it green?", self.note.read_text())
        self.assertEqual((config.notes_dir() / "Images" / "leaf.png").read_bytes(), b"leaf")
        self.assertEqual([p.read_text() for p in (config.WORKSPACE / "backups" / "exam-notes").iterdir()], [NOTE])
        self.assertEqual((await practice.undo_note({"key": self.key}))["note"]["status"], "undone")
        self.assertEqual(self.note.read_text(), NOTE)
        with self.assertRaises(practice.HTTPException):
            await practice.undo_note({"key": self.key})
        self.assertEqual((await practice.save_note({"key": self.key}))["note"]["status"], "saved")  # and it can be added again

    async def test_undo_is_exact_everywhere(self):
        for exam, n in (("3 May 2021 Exam", 2), ("3 May 2021 Exam", 6), ("3 May 2021 Exam", 9), ("3 May 2021 Exam", 11), ("4 June 2021 Exam", 1), ("4 June 2021 Exam", 3), ("5 July 2021 Exam", 1)):
            for text in (NOTE, NOTE.rstrip("\n"), NOTE + "\n\n"):
                self.note.write_text(text)
                self.pack({**Q, "exam": exam, "exercise": n})
                await self.hand_in()
                self.assertNotEqual(self.note.read_text(), text)
                await practice.undo_note({"key": self.key})
                same = (lambda t: t) if exam == "5 July 2021 Exam" else (lambda t: t.rstrip("\n"))
                self.assertEqual(same(self.note.read_text()), same(text), (exam, n))

    async def test_undo_of_one_question_keeps_the_others_of_a_new_paper(self):
        first, second = ({**Q, "exam": "5 July 2021 Exam", "exercise": n} for n in (1, 2))
        self.pack(first)
        saved = examnotes.save(self.key, L)
        self.pack(second)
        examnotes.save(self.key, L)
        self.pack(first)
        self.assertEqual(examnotes.undo(self.key, saved)["status"], "undone")
        text = self.note.read_text()
        self.assertTrue(text.startswith(NOTE))
        self.assertIn("## 5 July 2021 Exam\n### Exercise 2 (2 pts)", text)
        self.assertNotIn("### Exercise 1 (2 pts)", text)

    async def test_undo_leaves_a_section_the_student_changed(self):
        await self.hand_in()
        mine = self.note.read_text().replace("SELECT 'leaf';", "SELECT 'leaf'; -- mine")
        self.note.write_text(mine)
        note = (await practice.undo_note({"key": self.key}))["note"]
        self.assertIn("You changed this exercise", note["message"])
        self.assertTrue(note["can_undo"])
        self.assertEqual(self.note.read_text(), mine)

    async def test_the_marking_is_kept_and_does_not_leak_into_the_list(self):
        await self.hand_in()
        kept = await practice.feedback(self.key)
        self.assertEqual((kept[0]["feedback"], kept[0]["verdict"], kept[0]["text"]), ("Look at the leaf.", "partly", "my try"))
        listed = json.dumps(await practice.overview())
        self.assertNotIn("Look at the leaf.", listed)
        self.assertIn('"feedback": true', listed)
        _, message = await self.hand_in(lesson="")
        self.assertIn(f"LESSONS ALREADY IN THE STUDENT'S NOTES:\n{LESSON}", message)

    async def test_changing_the_result_to_alone_takes_the_lesson_back(self):
        await self.hand_in()
        note = (await practice.correct_mark({"key": self.key, "result": "independent"}))["note"]
        self.assertEqual(note["did"], ["question", "solution"])
        self.assertNotIn(LESSON, self.note.read_text())
        self.assertIn("Why is it green?", self.note.read_text())
        await practice.undo_note({"key": self.key})
        self.assertEqual(self.note.read_text(), NOTE)

    async def test_a_right_answer_adds_no_lesson(self):
        out, _ = await self.hand_in("correct")
        self.assertEqual((out["result"], out["note"]["did"]), ("independent", ["question", "solution"]))
        out, _ = await self.hand_in("correct")
        self.assertEqual((out["note"]["status"], out["note"]["can_undo"]), ("same", False))

    async def test_a_problem_with_the_note_never_costs_the_marking(self):
        self.note.unlink()
        out, _ = await self.hand_in()
        self.assertEqual((out["result"], out["note"]["status"]), ("missed", "error"))
        self.assertFalse(self.note.exists())  # never a new, nearly empty note
        self.note.write_text(NOTE)
        (config.notes_dir() / "Images").mkdir(exist_ok=True)
        (config.notes_dir() / "Images" / "leaf.png").write_bytes(b"mine")
        self.assertIn("different image", (await practice.save_note({"key": self.key}))["note"]["message"])
        self.assertEqual(self.note.read_text(), NOTE)
        (config.notes_dir() / "Images" / "leaf.png").unlink()
        self.assertEqual((await practice.save_note({"key": self.key}))["note"]["did"], ["question", "solution", "lesson"])
        self.assertEqual(len(practice.load_store()["custom"][0]["attempts"]), 1)

    async def test_an_open_code_block_in_the_note_is_refused(self):
        text = NOTE.replace("Label the stem.\n#### Solution\n**Final Answer**:\n```\n\n```\n", "Label the stem.\n#### Solution\n```\nmy code\n").split("\n## 4 June")[0] + "\n"
        self.note.write_text(text)
        self.pack({**Q, "exercise": 11})
        self.assertIn("is not closed", (await self.hand_in())[0]["note"]["message"])
        self.assertEqual(self.note.read_text(), text)

    async def test_an_edit_in_another_app_meanwhile_is_kept(self):
        real, calls = examnotes._backup, []

        def edit_meanwhile(path, text):
            real(path, text)
            if not calls:
                calls.append(1)
                self.note.write_text(NOTE.replace("Name the leaf.", "Name the leaf, please."))
        with mock.patch.object(examnotes, "_backup", edit_meanwhile):
            await self.hand_in()
        self.assertIn("Name the leaf, please.", self.note.read_text())
        self.assertIn("Why is it green?", self.note.read_text())

    async def test_other_questions_and_switched_off_notes_write_nothing(self):
        with mock.patch.object(examnotes, "load_settings", lambda: {"auto_notes": False}):
            self.assertIsNone((await self.hand_in())[0]["note"])
        self.key = (await practice.add_custom({"prompt": "Another one"}))["key"]
        self.assertIsNone((await self.hand_in())[0]["note"])
        self.assertEqual(self.note.read_text(), NOTE)


if __name__ == "__main__":
    unittest.main()
