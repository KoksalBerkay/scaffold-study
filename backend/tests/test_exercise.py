"""The chat beside an exercise: one per exercise, and the Tutor gets the current answer with every message."""
import asyncio
import shutil
import unittest

from offline import chat

from fastapi import HTTPException

from app import drills, exercise, practice

SQL = {"kind": "sql", "id": "max-group"}
go = asyncio.run


def ask(cid, text="What now?"):
    chat.append_message(cid, {"role": "user", "content": text, "ts": exercise.time.time()})


class OneChat(unittest.TestCase):
    def setUp(self):
        exercise._path().unlink(missing_ok=True)

    def test_an_exercise_keeps_its_chat(self):
        first = go(exercise.open_chat({"exercise": SQL, "title": "SQL: x"}))
        self.assertFalse(first["asked_today"])
        self.assertNotIn(first["chat"], [c["id"] for c in chat.list_chats()])  # nothing asked yet
        ask(first["chat"])
        self.assertEqual(go(exercise.open_chat({"exercise": SQL})), {"chat": first["chat"], "asked_today": True})
        self.assertTrue(exercise.find("sql", "max-group")["asked_today"])
        self.assertIn(first["chat"], [c["id"] for c in chat.list_chats()])
        self.assertNotEqual(go(exercise.open_chat({"exercise": {"kind": "sql", "id": "join"}}))["chat"], first["chat"])

    def test_a_deleted_chat_is_replaced(self):
        cid = go(exercise.open_chat({"exercise": SQL}))["chat"]
        shutil.rmtree(chat.CHATS / cid)
        self.assertNotEqual(go(exercise.open_chat({"exercise": SQL}))["chat"], cid)

    def test_unknown_exercises_are_refused(self):
        for e in (None, {}, {"kind": "sql", "id": "nope"}, {"kind": "x", "id": "join"}, {"kind": "practice", "id": "custom:nope"}):
            with self.assertRaises(HTTPException):
                go(exercise.open_chat({"exercise": e}))

    def test_the_course_folder(self):
        fid = chat.ensure_folder("Intro to Pottery")
        self.assertEqual(exercise.course_folder("Pottery"), fid)
        self.assertIsNone(exercise.course_folder("Botany"))
        self.assertIsNone(exercise.course_folder(""))


class WhatTheTutorSees(unittest.TestCase):
    def setUp(self):
        exercise._path().unlink(missing_ok=True)

    def test_a_drill_with_the_query_its_result_and_the_earlier_try(self):
        bad = "SELECT Area, COUNT(*) AS n FROM STATION GROUP BY Area, n"
        now = "SELECT S.Area, S.StationID, COUNT(*) FROM STATION S, RIDE D WHERE S.StationID = D.StationID GROUP BY S.Area, S.StationID"
        go(drills.check_and_keep({"id": "max-group", "sql": bad}))
        go(exercise.save_work({"exercise": SQL, "work": now}))
        text, images, _ = exercise.context(SQL)
        for part in (bad, now, "calculated value", "Not the right rows", "It returns", "STATION (", "COUNTS: one row per station", "BEST AS"):
            self.assertIn(part, text)
        self.assertEqual(images, [])

    def test_algebra_and_nothing_written(self):
        e = {"kind": "algebra", "id": "join"}
        self.assertIn("nothing written yet", exercise.context(e)[0])
        go(exercise.save_work({"exercise": e, "work": "T1 = select", "steps": drills.BY_ID["join"]["algebra"]}))
        self.assertIn("Check says: Correct", exercise.context(e)[0])

    def test_a_practice_question_with_its_attempts(self):
        store = practice.load_store()
        store["custom"].append({"id": "aa11", "skill": "Glazes", "prompt": "Which glaze?", "answer": "The blue one.", "kind": "apply",
                                "attempts": [{"ts": 1.0, "result": "missed", "text": "red", "feedback": "Look at the heat."}]})
        practice.save_store(store)
        e = {"kind": "practice", "id": "custom:aa11"}
        go(exercise.save_work({"exercise": e, "work": "green?"}))
        text = exercise.context(e)[0]
        for part in ("Which glaze?", "The blue one.", "red", "Look at the heat.", "green?"):
            self.assertIn(part, text)

    def test_the_context_of_a_message_is_the_exercise(self):
        cid = go(exercise.open_chat({"exercise": SQL}))["chat"]
        built = chat.build_context(chat.load_meta(cid), "help")
        self.assertIn("The exercise beside this chat", built[0])
        self.assertFalse(chat.auto_notes_here(cid, {}))


class Messages(unittest.TestCase):
    CASES = [("WITH A (SELECT 1 AS x) SELECT x FROM A", "Write A AS ("),
             ("WITH A AS (SELECT 1 AS x), SELECT x FROM A", "comma before the last SELECT"),
             ("SELECT Area FROM STATION GROUP BY Area; HAVING COUNT(*) > 1", "semicolon in the middle"),
             ("SELECT Area, COUNT(*) AS n FROM STATION GROUP BY Area, n", "calculated value"),
             ("SELECT Area FROM COUNTZ", "no table or step called COUNTZ")]

    def test_typing_mistakes_are_named(self):
        for sql, said in self.CASES:
            with self.subTest(sql):
                self.assertIn(said, drills.run_check({"id": "max-group", "sql": sql}).get("error", ""))
