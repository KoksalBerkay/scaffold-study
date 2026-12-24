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


class Condense(unittest.TestCase):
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

    def test_the_reviewer_can_still_object(self):
        self.lesson(edit("My own line.\nStep one, long."))
        self.lesson(edit("My own line."), verdict='{"verdict": "revise", "issues": [{"file": "x", "type": "lost_content", "fix": "keep step one"}]}')
        self.assertIn("Step one, long.", self.note.read_text())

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

    def test_a_new_section_of_one_exercise(self):
        want = TWO.replace("A leaf.\n", "A leaf.\n\n##### Steps\n\nLook.\n")
        self.assertEqual(self.plan("\n### Exercise 1 > #### Solution > ##### Steps\n\nLook."), want)
        self.assertEqual(self.plan(" AFTER ### Exercise 1 > #### Solution\n##### Steps\n\nLook."), want)


if __name__ == "__main__":
    unittest.main()
