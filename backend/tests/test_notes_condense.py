"""The Notes agent may shorten what it wrote itself in the same chat, and nothing else."""
import asyncio
import unittest
from unittest import mock

from offline import new_chat

from app import notesagent
from app.config import notes_dir

START = "## Leaves\n### Exercise 1\nName the leaf.\n#### Solution\nMy own line.\n"
PATH = "Botany/Past Exams.md"


def edit(body):
    return f"<<<SECTION notes/{PATH}\n#### Solution\n{body}\nSECTION>>>\nSUMMARY: x"


class Lessons(unittest.TestCase):
    def setUp(self):
        self.note = notes_dir() / PATH
        self.note.parent.mkdir(parents=True, exist_ok=True)
        self.note.write_text(START)
        self.cid = new_chat(title="Leaves")

    def lesson(self, *replies, verdict=None):
        replies, seen = list(replies), []

        async def turn(course, folder, message, *a, **k):
            seen.append(message)
            return replies.pop(0) if len(replies) > 1 else replies[0], []

        async def review(role, system, messages, *a, **k):
            seen.append(messages[-1]["content"])
            return verdict or '{"verdict": "approve", "issues": []}'
        with mock.patch.object(notesagent, "_agent_turn", turn), mock.patch.object(notesagent.llm, "complete", review), \
                mock.patch.object(notesagent, "course_folder", lambda c: "Botany"):
            asyncio.run(notesagent.after_answer(self.cid, {"content": "why?"}, {"content": "Because.", "ts": 1.0}))
        card = notesagent.load_cards(self.cid)[-1]
        self.assertEqual(card["status"], "done", card["summary"])
        return seen


class Condense(Lessons):
    def test_its_own_lines_of_this_chat_can_be_merged(self):
        self.lesson(edit("My own line.\nStep one, long.\nStep one again."))
        seen = self.lesson(edit("My own line.\nStep one."))
        self.assertTrue(self.note.read_text().endswith("#### Solution\nMy own line.\nStep one.\n"), self.note.read_text())
        self.assertEqual(len(seen), 2)  # not sent back
        self.assertIn("CONDENSED", seen[1])

    def test_the_students_lines_stay(self):
        self.lesson(edit("My own line.\nStep one, long.\nStep two."))
        self.note.write_text(self.note.read_text().replace("Step two.", "Step two, in my words."))
        self.lesson(edit("Step one."))
        text = self.note.read_text()
        self.assertIn("My own line.", text)
        self.assertIn("Step two, in my words.", text)

    def test_another_chat_may_not_shorten_them(self):
        self.lesson(edit("My own line.\nStep one, long."))
        self.cid = new_chat(title="Roots")
        self.lesson(edit("My own line.\nStep one."))
        self.assertIn("Step one, long.", self.note.read_text())

    def test_after_an_objection_the_corrected_edit_is_saved_as_it_is(self):
        """It used to be pasted under the old text line by line, which left loose code and a stale "In progress"."""
        self.lesson(edit("My own line.\n\n```bash\necho 1\n# TODO: 2\n```\n\n> [!todo] In progress. Next step: 2."))
        done = "My own line.\n\nStep one matters.\n\n```bash\necho 1\necho 2\n```"
        self.lesson(edit("My own line."), edit(done), verdict='{"verdict": "revise", "issues": [{"file": "x", "type": "lost_content", "fix": "keep step one"}]}')
        self.assertTrue(self.note.read_text().endswith(f"#### Solution\n{done}\n"), self.note.read_text())

    def test_a_shorter_full_rewrite_after_an_objection_is_not_saved(self):
        self.note.write_text(START + "Line of mine. " * 40 + "\n")
        before = self.note.read_text()
        self.lesson(edit("My own line.\n" + "Line of mine. " * 40 + "\nNew."), f"<<<FILE notes/{PATH}\n## Leaves\nShort.\nFILE>>>\nSUMMARY: x",
                    verdict='{"verdict": "revise", "issues": [{"file": "x", "type": "other", "fix": "reword"}]}')
        self.assertIn("Line of mine.", self.note.read_text())
        self.assertGreaterEqual(len(self.note.read_text()), len(before))

    def test_a_block_that_must_stay_goes_back_whole(self):
        code = "```c\nint a;\nint b;\n```"
        self.note.write_text(START + f"\n{code}\n\nLast words.\n")
        self.lesson(edit("My own line.\n\n```c\nint a;\nint c;\n```\n\nLast words.\n\nNew."))
        text = self.note.read_text()
        self.assertIn(code, text)
        self.assertIn("```c\nint a;\nint c;\n```", text)
        self.assertEqual(notesagent._problems(text), [])
        self.assertTrue(text.index("int b;") < text.index("Last words.") < text.index("New."))

    def test_a_finished_exercise_is_not_in_progress(self):
        self.lesson(edit("My own line.\n\n> [!todo] In progress. Next step: name it.\n\n**Final Answer**: *pending*"))
        self.assertIn("In progress", self.note.read_text())
        self.lesson(edit("My own line.\n\n> [!todo] In progress. Next step: name it.\n\n**Final Answer**:\nAn oak leaf."))
        self.assertNotIn("In progress", self.note.read_text())

    def test_a_broken_layout_is_sent_back_and_never_saved(self):
        before = self.note.read_text()
        seen = self.lesson(edit("My own line.\n\n```c\nint a;"), edit("My own line.\n\n```c\nint a;\n```"))
        self.assertIn("never closed", seen[2])
        self.assertIn("int a;\n```", self.note.read_text())
        self.note.write_text(before)
        with self.assertRaises(AssertionError):  # the card reports the error
            self.lesson(edit("My own line.\n\n```c\nint b;"))
        self.assertEqual(self.note.read_text(), before)

    def test_the_agent_is_told_which_sections_are_its_own(self):
        self.lesson(edit("My own line.\n##### Steps\nStep one."))
        seen = self.lesson(edit("My own line.\n##### Steps\nStep one.\nStep two."))
        self.assertIn(f"notes/{PATH}: ##### Steps", seen[0])
        self.assertNotIn("· #### Solution", seen[0])


TWO = ("# Papers\n\n## 3 May\n\n### Exercise 1\nName it.\n\n#### Solution\n\nA leaf.\n\n### Exercise 2\nDraw it.\n\n"
       "#### Solution\n\nA root.\n\n# Memorize\n\nx\n")


class Repeated(unittest.TestCase):
    """Every exercise has a Solution: an edit goes to the right one or is sent back."""

    def plan(self, block, unclear=None):
        path = notes_dir() / PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TWO)
        changes = notesagent.plan_changes(f"<<<SECTION notes/{PATH}{block}\nSECTION>>>", "Botany", unclear=unclear)[0]
        return changes[0]["new"] if changes else TWO

    def test_named_with_its_parents(self):
        want = TWO.replace("A root.", "A root.\nIt is long.")
        for name in ("### Exercise 2 > #### Solution", "# Papers > ## 3 May > ### Exercise 2 > #### Solution"):
            self.assertEqual(self.plan(f"\n{name}\n\nA root.\nIt is long."), want)

    def test_found_by_its_text_or_sent_back(self):
        self.assertEqual(self.plan("\n#### Solution\n\nA root.\nIt is long."), TWO.replace("A root.", "A root.\nIt is long."))
        unclear = []
        self.assertEqual(self.plan("\n#### Solution\n\nSomething else.", unclear), TWO)
        self.assertEqual(unclear, [(PATH, "#### Solution")])

    def test_the_agent_reads_the_right_one(self):
        self.plan("\n#### Nothing\n")
        (notes_dir() / PATH).write_text(TWO)
        read = lambda h: notesagent._read_note_tool({"path": PATH, "heading": h}, "Botany")
        self.assertIn("A root.", read("### Exercise 2 > #### Solution"))
        self.assertIn("appears 2 times", read("#### Solution"))
        self.assertIn("A leaf.", read("exercise 1"))

    def test_a_new_section_of_one_exercise(self):
        want = TWO.replace("A leaf.\n", "A leaf.\n\n##### Steps\n\nLook.\n")
        self.assertEqual(self.plan("\n### Exercise 1 > #### Solution > ##### Steps\n\nLook."), want)
        self.assertEqual(self.plan(" AFTER ### Exercise 1 > #### Solution\n##### Steps\n\nLook."), want)


CODE_LIST = "- ```bash\n  echo 1\n  ```"


class Pieces(unittest.TestCase):
    """The parts that keep a note whole, each with a case a review found."""

    def test_a_line_goes_back_to_its_own_exercise(self):
        old = "## 3 May\n### Exercise 1\n#### Solution\nA leaf.\n### Exercise 2\n#### Solution\nMy own words.\nA root."
        new = notesagent._merge_section(old, old.replace("My own words.\nA root.", "A long root."), ["My own words."])
        self.assertGreater(new.index("My own words."), new.index("### Exercise 2"))

    def test_lists_and_tables_are_not_doubled(self):
        merge = notesagent._merge_section
        self.assertEqual(merge("# L\n- one\n- two\n- three", "# L\n- one\n- three\n- four", ["- two"]), "# L\n\n- one\n- two\n- three\n- four")
        table = "# T\n\n| a | b |\n| --- | --- |\n| 1 | x |\n| 2 | y |"
        self.assertEqual(merge(table, table.replace("| 1 | x |\n", ""), ["| 1 | x |"]), table)
        self.assertEqual(merge(table, table.replace("| 2 | y |", "| 2 | z |"), ["| 2 | y |"]).count("| a | b |"), 1)

    def test_correct_layouts_are_left_alone(self):
        for ok in (CODE_LIST, "1. ```c\n   int a;\n   ```", "```x```", "$$\n|f(x)| \\le |x|\n$$", "$$\n              \\alpha &= 1\n$$", "`echo $$`\n\n| a |\n| --- |\n| 1 |"):
            self.assertEqual(notesagent._problems(ok + "\n"), [], ok)
        self.assertEqual([h for h, _ in notesagent._sections(f"# A\n{CODE_LIST}\n# B\n")], ["# A", "# B"])
        self.assertEqual(len(notesagent._problems("```c\nint a;")), 1)

    def marker(self, old, new):
        c = {"path": PATH, "old": old, "new": new, "sections": []}
        notesagent._drop_old_markers([c])
        return c["new"]

    def test_only_a_stale_marker_goes(self):
        todo = "> [!todo] In progress. Next step: y."
        keep = [f"## Exercise 1\n### Question 1\n**Final Answer**: 4\n### Question 2\n{todo}\n",
                f"### Exercise 1\n**Final Answer**:\n\n{todo}\n", "### Exercise 1\n**Final Answer**:\n```py\na=1\n\n\nb=2\n```\n"]
        for text in keep:
            self.assertEqual(self.marker(todo + "\n", text), text)
        self.assertEqual(self.marker(f"### Exercise 1\n{todo}\n", f"### Exercise 1\n\n{todo}\n> More of it.\n\n**Final Answer**: 4\n"),
                         "### Exercise 1\n\n**Final Answer**: 4\n")

    def test_a_section_right_under_the_named_one_is_meant(self):
        text = "## A\n#### S\nfirst\n### B\n#### S\nsecond\n"
        self.assertEqual(notesagent.delete_section(text, "## A > #### S"), "## A\n### B\n#### S\nsecond\n")
        self.assertIsNone(notesagent.delete_section(text, "#### S"))

    def test_the_section_of_another_exercise_is_not_given(self):
        note = notes_dir() / "Botany/One.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("### Exercise 1\n#### Solution\nA leaf.\n### Exercise 2\nName it.\n")
        self.assertIn("No heading", notesagent._read_note_tool({"path": "Botany/One.md", "heading": "### Exercise 2 > #### Solution"}, "Botany"))


class Whole(Lessons):
    def test_a_fact_the_reviewer_wants_stays(self):
        self.lesson(edit("My own line.\nCommon mistake: counting the stem twice."))
        self.lesson(edit("My own line.\nShort."), verdict='{"verdict": "revise", "issues": [{"file": "x", "type": "lost_content", "fix": "restore the common mistake about counting the stem twice"}]}')
        self.assertIn("counting the stem twice", self.note.read_text())

    def test_a_rename_never_loses_the_note(self):
        """The new copy is refused for its open code block: the old file has to stay."""
        (self.note.parent / "Old.md").write_text("# Old\nMine.\n")
        out = ("<<<RENAME notes/Botany/Old.md -> notes/Botany/New.md RENAME>>>\n<<<SECTION notes/Botany/New.md\n# Old\nMine.\n```c\nint a;\nSECTION>>>\n"
               + edit("My own line.\nNew."))
        self.lesson(out)
        self.assertEqual((self.note.parent / "Old.md").read_text(), "# Old\nMine.\n")
        self.assertIn("New.", self.note.read_text())
        self.assertIn("not saved: Botany/New.md", notesagent.load_cards(self.cid)[-1]["summary"])

    def test_a_renamed_note_is_still_the_students(self):
        (self.note.parent / "Mine.md").write_text("# Mine\nMy words.\n```c\nopen")
        self.lesson("<<<RENAME notes/Botany/Mine.md -> notes/Botany/Moved.md RENAME>>>\nSUMMARY: x")
        self.assertFalse((self.note.parent / "Mine.md").exists())
        self.assertIn("My words.", (self.note.parent / "Moved.md").read_text())
        self.assertNotIn("My words.", notesagent._own_lines(self.cid).get("Botany/Moved.md", set()))


if __name__ == "__main__":
    unittest.main()
