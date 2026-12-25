"""The SQL and algebra drills: reference answers pass, typical exam mistakes are caught, and only reading is possible."""
import unittest

from offline import config  # noqa: F401

from app import drills


def sql(tid, text):
    return drills.check_answer({"id": tid, "sql": text})


class References(unittest.TestCase):
    def test_every_reference_answer_is_correct(self):
        for t in drills.TASKS:
            with self.subTest(t["id"]):
                self.assertTrue(sql(t["id"], t["sql"])["ok"])
                if t.get("algebra"):
                    self.assertTrue(drills.check_answer({"id": t["id"], "steps": t["algebra"]})["ok"])
                self.assertEqual(drills.solution(t["id"])["sql"].split(), t["sql"].split())

    def test_the_random_tables_can_tell_answers_apart(self):
        for t in drills.TASKS:  # an answer that is always empty must never pass
            n = len(drills._run(t["schema"], drills.tables_of(t), t["sql"])[0])
            self.assertFalse(sql(t["id"], f"SELECT {', '.join('1' * n)} WHERE 1 = 0")["ok"], t["id"])


class Mistakes(unittest.TestCase):
    WRONG = [
        ("join", "SELECT R.RiderID, R.Name FROM RIDER R, RIDE D WHERE R.RiderID = D.RiderID AND City = 'Rome' AND RDate LIKE '2026%'"),
        ("never", "SELECT DISTINCT R.RiderID, R.Name FROM RIDER R, RIDE D, STATION S WHERE R.RiderID = D.RiderID AND D.StationID = S.StationID AND S.Area <> 'Centre'"),
        ("never-long", "SELECT RiderID, Name FROM RIDER WHERE RiderID NOT IN (SELECT RiderID FROM RIDE WHERE Minutes > 60)"),
        ("having", "SELECT R.RiderID, R.Name, SUM(Minutes) FROM RIDER R, RIDE D WHERE R.RiderID = D.RiderID GROUP BY R.RiderID, R.Name HAVING COUNT(*) >= 3"),
        ("distinct-count", "SELECT RiderID, COUNT(StationID) FROM RIDE GROUP BY RiderID HAVING COUNT(StationID) >= 3"),
        ("average-own", "SELECT RideID, Minutes FROM RIDE WHERE Minutes > (SELECT AVG(Minutes) FROM RIDE)"),
        ("average-total", "SELECT AVG(Minutes) FROM RIDE"),
        ("own-shortest", "SELECT RiderID, RideID, Minutes FROM RIDE WHERE Minutes IN (SELECT MIN(Minutes) FROM RIDE GROUP BY RiderID)"),
        ("max-group", "SELECT Area, S.StationID, COUNT(*) FROM STATION S, RIDE D WHERE S.StationID = D.StationID GROUP BY Area, S.StationID HAVING COUNT(*) = (SELECT MAX(C) FROM (SELECT COUNT(*) AS C FROM RIDE GROUP BY StationID))"),
        ("two-years", "SELECT A.RiderID, SUM(A.Minutes), SUM(B.Minutes) FROM RIDE A, RIDE B WHERE A.RiderID = B.RiderID AND A.RDate < '2026-01-01' AND B.RDate >= '2026-01-01' GROUP BY A.RiderID HAVING SUM(B.Minutes) > SUM(A.Minutes)"),
        ("best-per-two", "WITH B AS (SELECT StationID, MAX(Minutes) AS M FROM RIDE GROUP BY StationID) SELECT DISTINCT S.SName, R.Plan, R.RiderID FROM RIDE D, RIDER R, STATION S, B WHERE D.RiderID = R.RiderID AND D.StationID = S.StationID AND S.Area = 'Centre' AND B.StationID = D.StationID AND D.Minutes = B.M"),
        ("below-overall", "WITH O AS (SELECT CID, AVG(Grade) AS A FROM ENROLL GROUP BY CID) SELECT E.CID, S.Country, AVG(E.Grade), COUNT(*) FROM ENROLL E, STUDENT S, O WHERE E.SID = S.SID AND E.CID = O.CID GROUP BY E.CID, S.Country, O.A HAVING AVG(E.Grade) < O.A AND COUNT(DISTINCT E.SID) >= 3"),
        ("below-overall", "WITH H AS (SELECT CID FROM ENROLL GROUP BY CID HAVING COUNT(DISTINCT SID) >= 3), C AS (SELECT E.CID, S.Country, AVG(E.Grade) AS A, COUNT(*) AS N FROM ENROLL E, STUDENT S, H WHERE E.SID = S.SID AND E.CID = H.CID GROUP BY E.CID, S.Country), O AS (SELECT CID, AVG(A) AS M FROM C GROUP BY CID) SELECT C.CID, C.Country, C.A, C.N FROM C, O WHERE C.CID = O.CID AND C.A < O.M"),
        ("below-overall", "WITH H AS (SELECT CID FROM ENROLL GROUP BY CID HAVING COUNT(DISTINCT SID) >= 3), P AS (SELECT CID, SID, AVG(Grade) AS G FROM ENROLL GROUP BY CID, SID), O AS (SELECT CID, AVG(G) AS M FROM P GROUP BY CID) SELECT E.CID, S.Country, AVG(E.Grade), COUNT(*) FROM ENROLL E, STUDENT S, H, O WHERE E.SID = S.SID AND E.CID = H.CID AND E.CID = O.CID GROUP BY E.CID, S.Country, O.M HAVING AVG(E.Grade) < O.M"),
        ("group-average", "SELECT RiderID, SUM(Minutes) FROM RIDE GROUP BY RiderID HAVING SUM(Minutes) > (SELECT AVG(Minutes) FROM RIDE)"),
        ("always", "SELECT SID, SName FROM STUDENT WHERE SID NOT IN (SELECT SID FROM ENROLL WHERE Grade < 18)"),
        ("all-of", "SELECT S.SID, S.SName FROM STUDENT S, ENROLL E, COURSE C WHERE S.SID = E.SID AND E.CID = C.CID AND Level = 'Basic' GROUP BY S.SID, S.SName HAVING COUNT(*) = (SELECT COUNT(*) FROM COURSE WHERE Level = 'Basic')"),
        ("join-inflation", "SELECT T.TID, TName, COUNT(*), COUNT(DISTINCT SID) FROM TEACHER T, COURSE C, ENROLL E WHERE T.TID = C.TID AND C.CID = E.CID GROUP BY T.TID, TName HAVING COUNT(*) >= 2"),
    ]

    def test_typical_mistakes_are_not_accepted(self):
        for tid, text in self.WRONG:
            with self.subTest(tid):
                r = sql(tid, text)
                self.assertNotIn("error", r)
                self.assertFalse(r["ok"])
                self.assertTrue(r["missing"] or r["extra"])

    def test_what_sqlite_forgives_and_an_exam_does_not(self):
        for text in ("SELECT R.RiderID, R.Name, SUM(D.Minutes) FROM RIDER R, RIDE D WHERE R.RiderID = D.RiderID AND D.RDate >= '2026-01-01' AND D.RDate <= '2026-12-31' GROUP BY R.RiderID HAVING COUNT(*) >= 3",):
            r = sql("having", text)
            self.assertFalse(r["ok"])
            self.assertIn("R.Name is in SELECT but not in GROUP BY", r["warnings"][0])
        fine = drills.group_problems
        self.assertEqual(fine("SELECT a.x AS k, COUNT(DISTINCT y) n, 'Total' FROM t a WHERE y > (SELECT AVG(y) FROM t) GROUP BY a.x HAVING COUNT(*) > 1"), [])
        self.assertEqual(fine("SELECT x FROM t WHERE x IN (SELECT x FROM t GROUP BY x HAVING MAX(COALESCE(y, 0)) > 1)"), [])
        self.assertEqual(len(fine("SELECT x FROM t WHERE x IN (SELECT z FROM t GROUP BY x)")), 1)
        self.assertEqual(len(fine("SELECT x, COUNT(*) FROM t")), 1)
        self.assertEqual(len(fine("SELECT x, COUNT(*) FROM t GROUP BY x, COUNT(*)")), 1)

    def test_other_ways_to_write_the_same_steps(self):
        for tid, text in [
            ("own-shortest", "SELECT D.RiderID, D.RideID, D.Minutes FROM RIDE D WHERE D.Minutes = (SELECT MIN(D2.Minutes) FROM RIDE D2 WHERE D2.RiderID = D.RiderID)"),
            ("below-overall", "WITH O AS (SELECT CID, AVG(Grade) AS A FROM ENROLL GROUP BY CID HAVING COUNT(DISTINCT SID) >= 3), C AS (SELECT E.CID, S.Country, AVG(E.Grade) AS A, COUNT(*) AS N FROM ENROLL E, STUDENT S WHERE E.SID = S.SID GROUP BY E.CID, S.Country) SELECT C.CID, C.Country, C.A, C.N FROM C, O WHERE C.CID = O.CID AND C.A < O.A"),
            ("average-total", "SELECT AVG(T) FROM (SELECT SUM(Minutes) AS T FROM RIDE GROUP BY RiderID) X"),
            ("best-per-two", "WITH B AS (SELECT D.StationID, R.Plan, MAX(D.Minutes) AS M FROM RIDE D, RIDER R WHERE D.RiderID = R.RiderID GROUP BY D.StationID, R.Plan) SELECT DISTINCT S.SName, R.Plan, R.RiderID FROM RIDE D, RIDER R, STATION S, B WHERE D.RiderID = R.RiderID AND D.StationID = S.StationID AND S.Area = 'Centre' AND B.StationID = D.StationID AND B.Plan = R.Plan AND D.Minutes = B.M"),
        ]:
            self.assertTrue(sql(tid, text)["ok"], tid)

    def test_a_first_step_shows_its_rows(self):
        r = sql("max-group", "SELECT StationID, COUNT(*) FROM RIDE GROUP BY StationID")
        self.assertFalse(r["ok"])
        self.assertTrue(r["rows"])
        self.assertTrue(next(t for t in drills.drills()["sql"] if t["id"] == "max-group")["plan"])

    def test_messages(self):
        self.assertIn("can't stand in WHERE", sql("average-own", "SELECT RideID, Minutes FROM RIDE WHERE Minutes > AVG(Minutes)")["error"])
        self.assertIn("Show 2 columns", sql("join", "SELECT RiderID FROM RIDER")["message"])
        self.assertIn("error", sql("join", ""))
        self.assertIn("no such column", sql("join", "SELECT Nme, City FROM RIDER")["error"].lower())

    def test_only_reading(self):
        for text in ("DELETE FROM RIDER", "DROP TABLE RIDER", "ATTACH 'x.db' AS x", "PRAGMA table_info(RIDER)", "SELECT 1; SELECT 2",
                     "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*), 1 FROM n"):
            self.assertIn("error", sql("join", text), text)


class Algebra(unittest.TestCase):
    def go(self, tid, *steps):
        return drills.check_answer({"id": tid, "steps": [drills._j(*s) for s in steps]})

    def test_missing_join_condition_is_caught(self):
        r = self.go("two-different", ("join", "RIDE", "RIDE", "A.StationID <> B.StationID", "A", "B"), ("project", "T1", "", "A.RiderID"))
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["steps"]), 2)

    def test_clear_errors(self):
        for steps, text in [
            ([("join", "RIDE", "RIDE", "RiderID = RiderID")], "different names"),
            ([("join", "RIDE", "RIDER", "RiderID = 1")], "RIDE.RiderID or RIDER.RiderID"),
            ([("join", "RIDE", "RIDER", "")], "needs its condition"),
            ([("select", "RIDE", "", "COUNT(RideID) > 2")], "has no COUNT"),
            ([("select", "RIDE", "", "Km > 2")], "no attribute “Km”"),
            ([("minus", "RIDE", "RIDER")], "same attributes"),
            ([("project", "T1", "", "RideID")], "earlier step"),
            ([("select", "RIDE", "", "Minutes > ")], "T1:"),
            ([("select", "RIDE", "", "Minutes > 1; DROP")], "can't read"),
        ]:
            with self.subTest(text):
                self.assertIn(text, self.go("two-different", *steps)["error"])


if __name__ == "__main__":
    unittest.main()
