"""Local annotations are specific to one key and appear only after answering."""
import json
import unittest
from unittest.mock import patch

from offline import config
from app import practice, quiz


class QuizNotes(unittest.IsolatedAsyncioTestCase):
    async def test_reveal_only_and_no_transfer_to_new_answer_key(self):
        questions = {n: dict(n=n, id=str(n), text="Pick a color", page=1,
                             options=["red", "blue", "green"], answer="B") for n in (1, 2)}
        bank = dict(questions=questions, skipped=[], path="sample.pdf", file="sample.pdf")
        notes = config.WORKSPACE / "quiz-notes" / (quiz.fingerprint(bank) + ".json")
        config.write_atomic(notes, json.dumps({"start": 2, "2": "Short explanation"}))
        with patch.object(quiz, "bank", return_value=bank), patch.object(quiz, "candidates", return_value=[]), \
                patch.object(practice, "store_path", return_value=config.WORKSPACE / "notes-test.json"):
            view = await practice.quiz_bank()
            self.assertEqual(view["next"], 2)
            self.assertNotIn("Short explanation", json.dumps(view))
            self.assertNotIn("answer", view["questions"][0])
            response = await practice.quiz_answer({"n": 2, "choice": "A"})
            self.assertEqual(response["note"], "Short explanation")
            questions[2]["answer"] = "A"
            response = await practice.quiz_answer({"n": 2, "choice": "A"})
            self.assertNotIn("note", response)
