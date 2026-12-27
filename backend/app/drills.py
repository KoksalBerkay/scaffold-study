"""SQL and relational-algebra drills that check themselves: the answer really runs, on small made-up tables.

An answer is compared with the reference query on the tables the student sees and on many random ones, so a query that is right
only by luck is caught, with the smallest tables that show why. No model is involved and nothing is stored here."""
from __future__ import annotations

import asyncio
import random
import re
import sqlite3
import time

from fastapi import Body, HTTPException

from .chat import router

SCHEMAS = {
    "bikes": {
        "RIDER": ["RiderID", "Name", "City", "Plan"],
        "STATION": ["StationID", "SName", "Area"],
        "RIDE": ["RideID", "RiderID", "StationID", "RDate", "Minutes"],
    },
    "courses": {
        "TEACHER": ["TID", "TName", "Dept"],
        "COURSE": ["CID", "Title", "TID", "Level"],
        "STUDENT": ["SID", "SName", "Country"],
        "ENROLL": ["SID", "CID", "Year", "Grade"],
    },
}
KEYS = {"RIDER": 1, "STATION": 1, "RIDE": 1, "TEACHER": 1, "COURSE": 1, "STUDENT": 1, "ENROLL": 3}  # the first n columns are the key
RANDOM_TABLES = 60


def _j(op, a, b="", arg="", a_as="", b_as=""):
    return {"op": op, "a": a, "b": b, "arg": arg, "a_as": a_as, "b_as": b_as}


TASKS = [
    dict(id="join", skill="Join and filter", schema="bikes", columns="RiderID, Name",
         text="Show the ID and name of the riders from Rome who took at least one ride in 2026. Each rider once.",
         sql="SELECT DISTINCT R.RiderID, R.Name FROM RIDER R, RIDE D WHERE R.RiderID = D.RiderID AND R.City = 'Rome' AND D.RDate >= '2026-01-01' AND D.RDate <= '2026-12-31'",
         why="Two rides of the same rider give two joined rows, so the rider would appear twice: that is what DISTINCT is for.",
         algebra=[_j("select", "RIDER", arg="City = 'Rome'"), _j("select", "RIDE", arg="RDate >= '2026-01-01' and RDate <= '2026-12-31'"),
                  _j("join", "T1", "T2", "RIDER.RiderID = RIDE.RiderID"), _j("project", "T3", arg="RIDER.RiderID, Name")]),
    dict(id="never", skill="Never", schema="bikes", columns="RiderID, Name",
         text="Show the ID and name of the riders who have never started a ride from a station in the area 'Centre'.",
         sql="SELECT RiderID, Name FROM RIDER WHERE RiderID NOT IN (SELECT D.RiderID FROM RIDE D, STATION S WHERE D.StationID = S.StationID AND S.Area = 'Centre')",
         why="“Never” is about all rides of a rider, so it cannot be a condition on one row. Area <> 'Centre' finds riders with some other ride. Find those who did it, then take everyone else.",
         algebra=[_j("select", "STATION", arg="Area = 'Centre'"), _j("join", "RIDE", "T1", "RIDE.StationID = STATION.StationID"),
                  _j("anti", "RIDER", "T2", "RIDER.RiderID = RIDE.RiderID"), _j("project", "T3", arg="RIDER.RiderID, Name")]),
    dict(id="never-long", skill="Never, with a condition", schema="bikes", columns="RiderID, Name",
         text="Show the ID and name of the riders with the plan 'Annual' who have never taken a ride longer than 60 minutes.",
         sql="SELECT RiderID, Name FROM RIDER WHERE Plan = 'Annual' AND RiderID NOT IN (SELECT RiderID FROM RIDE WHERE Minutes > 60)",
         why="The condition on the plan belongs to the riders you keep (outside). The condition on the minutes belongs to the rides that disqualify (inside).",
         algebra=[_j("select", "RIDER", arg="Plan = 'Annual'"), _j("select", "RIDE", arg="Minutes > 60"),
                  _j("anti", "T1", "T2", "RIDER.RiderID = RIDE.RiderID"), _j("project", "T3", arg="RIDER.RiderID, Name")]),
    dict(id="having", skill="GROUP BY and HAVING", schema="bikes", columns="RiderID, Name, total minutes",
         text="For each rider with at least 3 rides in 2026, show the ID, the name and the total minutes of those rides.",
         sql="SELECT R.RiderID, R.Name, SUM(D.Minutes) FROM RIDER R, RIDE D WHERE R.RiderID = D.RiderID AND D.RDate >= '2026-01-01' AND D.RDate <= '2026-12-31' GROUP BY R.RiderID, R.Name HAVING COUNT(*) >= 3",
         why="One group is one rider, so group by the key RiderID. Name must be in GROUP BY too because it is in SELECT. The year is a condition on rows (WHERE); the number of rides is a condition on the group (HAVING)."),
    dict(id="distinct-count", skill="COUNT(DISTINCT …)", schema="bikes", columns="RiderID, number of stations",
         text="For each rider who started from at least 3 different stations, show the rider's ID and the number of different stations.",
         sql="SELECT RiderID, COUNT(DISTINCT StationID) FROM RIDE GROUP BY RiderID HAVING COUNT(DISTINCT StationID) >= 3",
         why="COUNT(*) counts rides. Five rides from one station are still one station."),
    dict(id="average-own", skill="Compare with an average", schema="bikes", columns="RideID, Minutes",
         text="Show the ID and minutes of the rides that were longer than the average ride starting from the same station.",
         sql="SELECT D.RideID, D.Minutes FROM RIDE D WHERE D.Minutes > (SELECT AVG(D2.Minutes) FROM RIDE D2 WHERE D2.StationID = D.StationID)",
         why="The average depends on the ride you look at, so the inner query needs the link D2.StationID = D.StationID. An aggregate cannot stand in WHERE without its own SELECT."),
    dict(id="average-total", skill="An average of totals", schema="bikes", columns="average total",
         text="Add up the minutes of each rider with at least one ride. Show the average of these totals, one number.",
         plan=["TOTALS: one row per rider, with the rider's total minutes.", "Final SELECT: the average of the totals in TOTALS."],
         sql="""WITH TOTALS AS (
    SELECT RiderID, SUM(Minutes) AS Total
    FROM RIDE
    GROUP BY RiderID
)
SELECT AVG(Total)
FROM TOTALS""",
         why="A total per rider needs GROUP BY RiderID, and the average runs over the finished totals. One SELECT can't do both, because AVG(SUM(Minutes)) is not allowed there. AVG(Minutes) alone would be the average ride, which is a different number."),
    dict(id="own-shortest", skill="Which row has the minimum", schema="bikes", columns="RiderID, RideID, Minutes",
         text="For each rider with at least one ride, show the shortest ride: the rider's ID, the ride's ID and its minutes. If two rides tie for the shortest, show both.",
         plan=["BEST: one row per rider, with the minutes of the shortest ride.", "Final SELECT: join RIDE with BEST on the rider, and keep the rides whose minutes equal the best."],
         sql="""WITH BEST AS (
    SELECT RiderID, MIN(Minutes) AS MinMinutes
    FROM RIDE
    GROUP BY RiderID
)
SELECT D.RiderID, D.RideID, D.Minutes
FROM RIDE D, BEST B
WHERE D.RiderID = B.RiderID
  AND D.Minutes = B.MinMinutes""",
         why="GROUP BY RiderID gives the shortest time but loses the RideID, so BEST is joined back to RIDE. The link on RiderID is needed too: without it a ride would also pass when it equals the shortest ride of somebody else."),
    dict(id="max-group", skill="Count first, then the best", schema="bikes", columns="Area, StationID, number of rides",
         text="For each area, show the station (or stations) with the most rides, and that number. Ignore stations without rides.",
         plan=["COUNTS: one row per station, with its area and its number of rides.", "BEST: one row per area, with the largest of these numbers.", "Final SELECT: join COUNTS with BEST on the area, and keep the stations whose number equals the best."],
         sql="""WITH COUNTS AS (
    SELECT S.Area, S.StationID, COUNT(*) AS NumRides
    FROM STATION S, RIDE D
    WHERE S.StationID = D.StationID
    GROUP BY S.Area, S.StationID
),
BEST AS (
    SELECT Area, MAX(NumRides) AS MaxRides
    FROM COUNTS
    GROUP BY Area
)
SELECT C.Area, C.StationID, C.NumRides
FROM COUNTS C, BEST B
WHERE C.Area = B.Area
  AND C.NumRides = B.MaxRides""",
         why="No column holds the number of rides, so it is counted first. The first step also carries Area, because the second one groups by it."),
    dict(id="two-years", skill="One total against another", schema="bikes", columns="RiderID, total in 2025, total in 2026",
         text="Consider the riders who rode in both 2025 and 2026. Show those with more total minutes in 2026 than in 2025: the ID and the two totals.",
         plan=["OLD: one row per rider, with the total minutes of 2025.", "NEW: one row per rider, with the total minutes of 2026.", "Final SELECT: join OLD with NEW on the rider, and keep the riders whose new total is larger."],
         sql="""WITH OLD AS (
    SELECT RiderID, SUM(Minutes) AS Total
    FROM RIDE
    WHERE RDate >= '2025-01-01' AND RDate <= '2025-12-31'
    GROUP BY RiderID
),
NEW AS (
    SELECT RiderID, SUM(Minutes) AS Total
    FROM RIDE
    WHERE RDate >= '2026-01-01' AND RDate <= '2026-12-31'
    GROUP BY RiderID
)
SELECT O.RiderID, O.Total, N.Total
FROM OLD O, NEW N
WHERE O.RiderID = N.RiderID
  AND N.Total > O.Total""",
         why="The two totals need different rows of RIDE, so each gets its own WHERE and its own step. Joining RIDE with itself instead would pair every 2025 ride of a rider with every 2026 ride of the same rider and count minutes several times."),
    dict(id="group-average", skill="Total against the average total", schema="bikes", columns="RiderID, total minutes",
         plan=["TOTALS: one row per rider, with the city and the total minutes.", "AVERAGES: one row per city, with the average of these totals.", "Final SELECT: join TOTALS with AVERAGES on the city, and keep the riders whose total is above the average."],
         text="Consider only riders with at least one ride. Show the ID and total minutes of the riders whose total is above the average total of the riders from the same city.",
         sql="""WITH TOTALS AS (
    SELECT R.RiderID, R.City, SUM(D.Minutes) AS Total
    FROM RIDER R, RIDE D
    WHERE R.RiderID = D.RiderID
    GROUP BY R.RiderID, R.City
),
AVERAGES AS (
    SELECT City, AVG(Total) AS AvgTotal
    FROM TOTALS
    GROUP BY City
)
SELECT T.RiderID, T.Total
FROM TOTALS T, AVERAGES A
WHERE T.City = A.City
  AND T.Total > A.AvgTotal""",
         why="There are two levels: first one total per rider, then the average of those totals per city. AVG(Minutes) would be the average ride instead."),
    dict(id="best-per-two", skill="The best for each pair", schema="bikes", columns="SName, Plan, RiderID",
         text="For each station in the area 'Centre', display its name and, for each plan, the ID of the rider who took the longest ride from that station among the riders with that plan. Consider all rides from the station. If riders tie, show all of them, each once.",
         plan=["LONGEST: one row per station, plan and rider, with the rider's longest ride there. Only stations in 'Centre'.", "BEST: one row per station and plan, with the largest of these values.", "Final SELECT: join LONGEST with BEST on the station and the plan, keep the riders whose value equals the best, and join STATION for the name."],
         sql="""WITH LONGEST AS (
    SELECT D.StationID, R.Plan, R.RiderID, MAX(D.Minutes) AS MaxMinutes
    FROM RIDE D, RIDER R, STATION S
    WHERE D.RiderID = R.RiderID
      AND D.StationID = S.StationID
      AND S.Area = 'Centre'
    GROUP BY D.StationID, R.Plan, R.RiderID
),
BEST AS (
    SELECT StationID, Plan, MAX(MaxMinutes) AS BestMinutes
    FROM LONGEST
    GROUP BY StationID, Plan
)
SELECT S.SName, B.Plan, L.RiderID
FROM LONGEST L, BEST B, STATION S
WHERE L.StationID = B.StationID
  AND L.Plan = B.Plan
  AND L.MaxMinutes = B.BestMinutes
  AND L.StationID = S.StationID""",
         why="“For each station … for each plan” means that riders compete inside one station and one plan. So both columns are in the GROUP BY of BEST and both are in the final join. The first step keeps one row per rider, so a rider with two equally long rides appears once. You can also skip it, take the maximum per station and plan straight from the rides, and write SELECT DISTINCT at the end."),
    dict(id="below-overall", skill="Choose, then compare averages", schema="courses", big=True, columns="CID, Country, average grade, number of enrolments",
         text="Consider only the courses taken by at least 3 different students. For each of these courses, show the countries whose average grade in the course is lower than the average of all grades in that course. Every enrolment counts, also when a student took the course twice. Show the course ID, the country, the average grade of that country in the course and its number of enrolments.",
         plan=["CHOSEN: one row per course with at least 3 different students.", "OVERALL: one row per chosen course, with the average of all its grades.", "BYCOUNTRY: one row per chosen course and country, with the average grade and the number of enrolments.", "Final SELECT: join BYCOUNTRY with OVERALL on the course, and keep the rows with the lower average."],
         sql="""WITH CHOSEN AS (
    SELECT CID
    FROM ENROLL
    GROUP BY CID
    HAVING COUNT(DISTINCT SID) >= 3
),
OVERALL AS (
    SELECT E.CID, AVG(E.Grade) AS AvgAll
    FROM ENROLL E, CHOSEN H
    WHERE E.CID = H.CID
    GROUP BY E.CID
),
BYCOUNTRY AS (
    SELECT E.CID, S.Country, AVG(E.Grade) AS AvgCountry, COUNT(*) AS NumEnrol
    FROM ENROLL E, STUDENT S, CHOSEN H
    WHERE E.SID = S.SID
      AND E.CID = H.CID
    GROUP BY E.CID, S.Country
)
SELECT B.CID, B.Country, B.AvgCountry, B.NumEnrol
FROM BYCOUNTRY B, OVERALL O
WHERE B.CID = O.CID
  AND B.AvgCountry < O.AvgAll""",
         why="The course must be chosen on all its enrolments, before they are split by country. A HAVING in the step per country would count the students of one country only. OVERALL reads ENROLL again, because the average of the country averages is another number: a country with one student would weigh as much as a country with ten. A shorter version has no CHOSEN: put its HAVING into OVERALL, and the last join removes the other courses."),
    dict(id="always", skill="Always (only)", schema="courses", columns="SID, SName",
         text="Show the ID and name of the students who enrolled at least once and got a grade of at least 18 every time.",
         sql="SELECT SID, SName FROM STUDENT WHERE SID IN (SELECT SID FROM ENROLL) AND SID NOT IN (SELECT SID FROM ENROLL WHERE Grade < 18)",
         why="“Every time at least 18” means “never below 18”. The other half is easy to forget: a student without enrolments also never failed.",
         algebra=[_j("select", "ENROLL", arg="Grade < 18"), _j("semi", "STUDENT", "ENROLL", "STUDENT.SID = ENROLL.SID"),
                  _j("anti", "T2", "T1", "STUDENT.SID = ENROLL.SID"), _j("project", "T3", arg="STUDENT.SID, SName")]),
    dict(id="all-of", skill="All of a set", schema="courses", columns="SID, SName",
         text="Show the ID and name of the students who enrolled in every course of level 'Basic'. (There is always at least one.)",
         sql="SELECT S.SID, S.SName FROM STUDENT S, ENROLL E, COURSE C WHERE S.SID = E.SID AND E.CID = C.CID AND C.Level = 'Basic' GROUP BY S.SID, S.SName HAVING COUNT(DISTINCT C.CID) = (SELECT COUNT(*) FROM COURSE WHERE Level = 'Basic')",
         why="Count the different Basic courses of each student and compare with how many Basic courses exist. DISTINCT matters because a course can be taken again in another year."),
    dict(id="join-inflation", skill="Counting after a join", schema="courses", columns="TID, TName, number of courses, number of students",
         text="For each teacher with at least 2 courses that have enrolments, show the ID, the name, the number of those courses and the number of different students.",
         sql="SELECT T.TID, T.TName, COUNT(DISTINCT C.CID), COUNT(DISTINCT E.SID) FROM TEACHER T, COURSE C, ENROLL E WHERE T.TID = C.TID AND C.CID = E.CID GROUP BY T.TID, T.TName HAVING COUNT(DISTINCT C.CID) >= 2",
         why="After joining ENROLL, a course appears once per enrolment. Every count needs DISTINCT, also the one in HAVING."),
    dict(id="then-group", skill="First people, then groups", schema="courses", columns="Country, number of students, average grade",
         text="Consider the students with at least 2 enrolments in courses of level 'Advanced'. For each country, show the number of these students and the average grade of all their enrolments, at any level.",
         sql="SELECT S.Country, COUNT(DISTINCT S.SID), AVG(E.Grade) FROM STUDENT S, ENROLL E WHERE S.SID = E.SID AND S.SID IN (SELECT E2.SID FROM ENROLL E2, COURSE C WHERE E2.CID = C.CID AND C.Level = 'Advanced' GROUP BY E2.SID HAVING COUNT(*) >= 2) GROUP BY S.Country",
         why="The sentence has two groupings: one per student to choose them (inside), one per country to report (outside). One GROUP BY cannot do both."),
    dict(id="two-different", skill="At least two different", schema="bikes", columns="RiderID", only="algebra",
         text="Show the ID of the riders who started rides from at least two different stations.",
         sql="SELECT DISTINCT A.RiderID FROM RIDE A, RIDE B WHERE A.RiderID = B.RiderID AND A.StationID <> B.StationID",
         why="Algebra has no COUNT, so “at least two” is a join of the table with itself: same rider, different station. Both conditions are needed.",
         algebra=[_j("join", "RIDE", "RIDE", "A.RiderID = B.RiderID and A.StationID <> B.StationID", "A", "B"), _j("project", "T1", arg="A.RiderID")]),
    dict(id="twice-never", skill="Twice the same, and never", schema="courses", columns="SID", only="algebra",
         text="Show the ID of the students who took the same course in at least two different years and never enrolled in a course of level 'Advanced'.",
         sql="SELECT DISTINCT A.SID FROM ENROLL A, ENROLL B WHERE A.SID = B.SID AND A.CID = B.CID AND A.Year <> B.Year AND A.SID NOT IN (SELECT E.SID FROM ENROLL E, COURSE C WHERE E.CID = C.CID AND C.Level = 'Advanced')",
         why="Two independent parts: a self-join with three conditions (same student, same course, different year), and a difference for “never”. Before a difference, project both sides on the same attribute.",
         algebra=[_j("join", "ENROLL", "ENROLL", "A.SID = B.SID and A.CID = B.CID and A.Year <> B.Year", "A", "B"), _j("project", "T1", arg="A.SID"),
                  _j("select", "COURSE", arg="Level = 'Advanced'"), _j("join", "ENROLL", "T3", "ENROLL.CID = COURSE.CID"),
                  _j("project", "T4", arg="ENROLL.SID"), _j("minus", "T2", "T5")]),
    dict(id="exactly-one", skill="Exactly one", schema="courses", columns="TID", only="algebra",
         text="Show the ID of the teachers who teach exactly one course.",
         sql="SELECT TID FROM COURSE GROUP BY TID HAVING COUNT(*) = 1",
         why="Exactly one = at least one, minus at least two.",
         algebra=[_j("project", "COURSE", arg="TID"), _j("join", "COURSE", "COURSE", "A.TID = B.TID and A.CID <> B.CID", "A", "B"),
                  _j("project", "T2", arg="A.TID"), _j("minus", "T1", "T3")]),
]
BY_ID = {t["id"]: t for t in TASKS}


# ---------------- the tables ----------------

def _random_rows(schema: str, rng: random.Random, big: bool = False) -> dict[str, list[tuple]]:
    many = 2 if big else 1
    if schema == "bikes":
        riders = [(i, rng.choice(["Ada", "Bruno", "Chiara", "Dario"]), rng.choice(["Rome", "Milan"]), rng.choice(["Annual", "Daily"])) for i in range(1, rng.randint(3, 5) + many)]
        stations = [(10 * i, f"Stop {i}", rng.choice(["Centre", "North"])) for i in range(1, rng.randint(3, 4) + many)]
        rides = [(100 + i, rng.choice(riders)[0], rng.choice(stations)[0], rng.choice(["2025-11-03", "2026-02-10", "2026-05-21"]), rng.choice([15, 30, 45, 75, 90]))
                 for i in range(rng.randint(5, 10) * many)]
        return {"RIDER": riders, "STATION": stations, "RIDE": rides}
    teachers = [(i, rng.choice(["Rossi", "Verdi", "Neri"]), rng.choice(["Maths", "Physics"])) for i in range(1, rng.randint(2, 3) + many)]
    courses = [(10 * i, f"Course {i}", rng.choice(teachers)[0], "Basic" if i == 1 else rng.choice(["Basic", "Advanced"])) for i in range(1, rng.randint(3, 4) + many)]
    students = [(100 + i, rng.choice(["Eva", "Fabio", "Gaia"]), rng.choice(["Italy", "Spain", "France"])) for i in range(rng.randint(3, 4) + many)]
    pairs = [(s[0], c[0], y) for s in students for c in courses for y in (2025, 2026)]
    enroll = [(*k, rng.choice([15, 17, 18, 24, 30])) for k in sorted(rng.sample(pairs, min(len(pairs), rng.randint(5, 9) * many)))]
    return {"TEACHER": teachers, "COURSE": courses, "STUDENT": students, "ENROLL": enroll}


def _connect(schema: str, rows: dict[str, list[tuple]]) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    for table, cols in SCHEMAS[schema].items():
        con.execute(f"CREATE TABLE {table} ({', '.join(cols)})")
        con.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", rows[table])
    con.commit()
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    con.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    end = time.monotonic() + 0.5
    con.set_progress_handler(lambda: time.monotonic() > end, 20_000)
    return con


def _run(schema: str, rows: dict, sql: str) -> tuple[list[str], list[tuple]]:
    con = _connect(schema, rows)
    try:
        cur = con.execute(sql)
        out = cur.fetchmany(500)
        return [d[0] for d in cur.description or []], [tuple(round(v, 6) if isinstance(v, float) else v for v in r) for r in out]
    finally:
        con.close()


def shown_tables(task: dict) -> dict[str, list[tuple]]:
    """The tables the student sees: the first random ones where the task has a small but not empty answer."""
    for seed in range(400):
        rows = _random_rows(task["schema"], random.Random(f"{task['id']}{seed}"), big=True)
        if 1 <= len(_run(task["schema"], rows, task["sql"])[1]) <= 5:
            return rows
    raise RuntimeError(f"no tables for {task['id']}")


_shown: dict[str, dict] = {}


def tables_of(task: dict) -> dict[str, list[tuple]]:
    if task["id"] not in _shown:
        _shown[task["id"]] = shown_tables(task)
    return _shown[task["id"]]


# ---------------- relational algebra ----------------

OPS = {"select": "σ", "project": "π", "join": "⋈", "semi": "⋉", "anti": "▷", "minus": "−", "union": "∪", "intersect": "∩"}
TWO = ("join", "semi", "anti", "minus", "union", "intersect")
WORDS = {"and", "or", "not", "in", "is", "null", "like", "between"}
_TOKEN = re.compile(r"'(?:[^']|'')*'|\d+(?:\.\d+)?|[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)?|<>|!=|<=|>=|[=<>(),+\-*/]|\s+|.")


class AlgebraError(ValueError):
    pass


def _resolve(text: str, columns: list[str]) -> str:
    """The condition with every attribute replaced by its full, quoted name."""
    out = []
    for tok in _TOKEN.findall(text):
        if not re.match(r"[A-Za-z_]", tok) or tok.lower() in WORDS:
            if not re.fullmatch(r"'(?:[^']|'')*'|[\d.]+|<>|!=|<=|>=|[=<>(),+\-*/]|\s+|[A-Za-z]+", tok):
                raise AlgebraError(f"I can't read “{tok}” here.")
            out.append(tok)
            continue
        name = re.sub(r"\s", "", tok).lower()
        hits = [c for c in columns if c.lower() == name] or [c for c in columns if "." not in name and c.lower().split(".")[-1] == name]
        if not hits:
            if name in ("count", "sum", "avg", "min", "max"):
                raise AlgebraError(f"Relational algebra has no {name.upper()}. Compare rows with each other in a join instead.")
            raise AlgebraError(f"There is no attribute “{tok}” here. Available: {', '.join(columns)}.")
        if len(hits) > 1:
            raise AlgebraError(f"“{tok}” could be {' or '.join(hits)}. Write the full name.")
        out.append(f'"{hits[0]}"')
    return "".join(out)


def compile_algebra(schema: str, steps: list[dict]) -> list[tuple[list[str], str]]:
    """(columns, SQL) for every step. Each step may use the tables and the results before it."""
    done: list[tuple[list[str], str]] = []
    ctes: list[str] = []

    def source(name: str, alias: str, i: int) -> tuple[list[str], str]:
        alias = (alias or "").strip()
        if alias and not re.fullmatch(r"[A-Za-z_]\w{0,20}", alias):
            raise AlgebraError(f"“{alias}” can't be a name. Use letters and digits.")
        m = re.fullmatch(r"T(\d+)", name or "")
        if name in SCHEMAS[schema]:
            cols, table, names = SCHEMAS[schema][name], name, SCHEMAS[schema][name]
        elif m and 1 <= int(m[1]) <= i:
            names, table = done[int(m[1]) - 1][0], name
            cols = [c.split(".")[-1] for c in names]
            if not alias:
                return names, "SELECT " + ", ".join(f'"{c}"' for c in names) + f" FROM {table}"
            if len(set(cols)) < len(cols):
                raise AlgebraError(f"{name} has two attributes with the same name, so it can't be renamed. Project it first.")
        else:
            raise AlgebraError("Choose a table or an earlier step.")
        new = [f"{alias or name}.{c}" for c in cols]
        return new, "SELECT " + ", ".join(f'"{old}" AS "{n}"' for old, n in zip(names, new)) + f" FROM {table}"

    for i, st in enumerate(steps):
        try:
            op = st.get("op")
            if op not in OPS:
                raise AlgebraError("Choose an operator.")
            arg = str(st.get("arg") or "").strip()
            a_cols, a = source(st.get("a"), st.get("a_as"), i)
            if op == "select":
                if not arg:
                    raise AlgebraError("A selection needs a condition.")
                cols, sql = a_cols, f"SELECT * FROM ({a}) WHERE {_resolve(arg, a_cols)}"
            elif op == "project":
                if not arg:
                    raise AlgebraError("List the attributes to keep.")
                cols = [_resolve(x.strip(), a_cols).strip('"') for x in arg.split(",")]
                if any(c not in a_cols for c in cols) or len(set(cols)) < len(cols):
                    raise AlgebraError("List attributes separated by commas, each once.")
                sql = "SELECT DISTINCT " + ", ".join(f'"{c}"' for c in cols) + f" FROM ({a})"
            else:
                b_cols, b = source(st.get("b"), st.get("b_as"), i)
                if op in ("join", "semi", "anti"):
                    if set(a_cols) & set(b_cols):
                        raise AlgebraError(f"Both sides have {sorted(set(a_cols) & set(b_cols))[0]}. Give the two sides different names, for example A and B.")
                    if not arg:
                        raise AlgebraError("A join needs its condition, for example A.ID = B.ID.")
                    cond = _resolve(arg, a_cols + b_cols)
                    cols = a_cols + b_cols if op == "join" else a_cols
                    sql = (f"SELECT DISTINCT * FROM ({a}), ({b}) WHERE {cond}" if op == "join"
                           else f"SELECT DISTINCT * FROM ({a}) WHERE {'NOT ' if op == 'anti' else ''}EXISTS (SELECT 1 FROM ({b}) WHERE {cond})")
                else:
                    short = [[c.split(".")[-1].lower() for c in x] for x in (a_cols, b_cols)]
                    if short[0] != short[1]:
                        raise AlgebraError(f"{OPS[op]} needs the same attributes on both sides. Left: {', '.join(a_cols)}. Right: {', '.join(b_cols)}. Project first.")
                    cols, sql = a_cols, f"{a} {dict(minus='EXCEPT', union='UNION', intersect='INTERSECT')[op]} {b}"
        except AlgebraError as e:
            raise AlgebraError(f"T{i + 1}: {e}")
        done.append((cols, (f"WITH {', '.join(ctes)} " if ctes else "") + sql))
        ctes.append(f"T{i + 1} AS ({sql})")
    return done


# ---------------- what SQLite forgives and an examiner does not ----------------

_AGG = re.compile(r"\b(?:count|sum|avg|min|max)\s*\(", re.I)


def _split(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in text:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [x.strip() for x in out + [cur] if x.strip()]


def group_problems(sql: str) -> list[str]:
    """GROUP BY mistakes that SQLite runs without complaint."""
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
    text = re.sub(r"'(?:[^']|'')*'", "''", text)
    blocks = []
    while True:  # take the innermost bracket out again and again; one with a SELECT is a query of its own
        m = re.search(r"\(([^()]*)\)", text)
        if not m:
            break
        inner = m[1]
        if re.match(r"\s*(?:select|with)\b", inner, re.I):
            blocks.append(inner)
            text = text[:m.start()] + " 0 " + text[m.end():]
        else:
            text = text[:m.start()] + "\x01" + inner.replace(",", "\x03") + "\x02" + text[m.end():]
    blocks.append(text)
    out = []
    for b in blocks:
        b = b.replace("\x01", "(").replace("\x02", ")").replace("\x03", ",")
        for q in re.split(r"\b(?:union(?:\s+all)?|intersect|minus|except)\b", b, flags=re.I):
            m = re.search(r"\bselect\b(?:\s+distinct\b)?(.*?)\bfrom\b(.*)", q, re.I | re.S)
            if not m:
                continue
            g = re.search(r"\bgroup\s+by\b(.*?)(?:\bhaving\b|\border\s+by\b|\blimit\b|;|$)", m[2], re.I | re.S)
            items = [re.sub(r"\s+(?:as\s+)?\w+$", "", x, flags=re.I) if re.search(r"[\w)]\s+(?:as\s+)?\w+$", x, re.I) else x for x in _split(m[1])]
            plain = [x for x in items if not _AGG.search(x) and re.search(r"[A-Za-z_*]", x)]
            if g:
                if _AGG.search(g[1]):
                    out.append(GROUP_BY_COLUMNS)
                keys = {x.split(".")[-1].strip().lower() for x in _split(g[1])}
                for x in plain:
                    if x.split(".")[-1].strip().lower() not in keys:
                        out.append(f"{x} is in SELECT but not in GROUP BY. An exam marks this as a serious mistake.")
            elif plain and any(_AGG.search(x) for x in items):
                out.append(f"{plain[0]} stands next to a calculated value (COUNT, SUM, MIN, …), but this SELECT has no GROUP BY of its own. A GROUP BY in another SELECT doesn't count for it.")
    return list(dict.fromkeys(out))


# ---------------- checking ----------------

GROUP_BY_COLUMNS = ("GROUP BY can only have columns of the tables. This one has a calculated value (COUNT, SUM, MAX, …, or the name you gave it). "
                    "The groups are made first, and the value is calculated for each group after that.")


def _error(e: Exception, sql: str = "") -> str:
    text = str(e)
    if m := re.search(r"\b(?:with|,)\s*(\w+)\s*\(\s*select\b", sql, re.I) if "syntax error" in text else None:
        return f"AS is missing after the name of the step. Write {m[1]} AS ( … )."
    if "syntax error" in text and re.search(r"\)\s*,\s*select\b", sql, re.I):
        return "There is a comma before the last SELECT. Commas only stand between the steps."
    if "syntax error" in text and re.search(r";\s*\w", sql):
        return "There is a semicolon in the middle. It ends the query, so delete it or move it to the very end."
    if "not allowed in the GROUP BY" in text:
        return GROUP_BY_COLUMNS
    if "misuse of aggregate" in text:
        return "An aggregate function (COUNT, SUM, AVG, MIN, MAX) can't stand in WHERE. Use HAVING, or compare with a subquery."
    if "interrupted" in text:
        return "This takes too long. Is a join condition missing?"
    if "one statement" in text and ";" in sql:
        return "There is a semicolon in the middle. It ends the query, so delete it or move it to the very end."
    if "not authorized" in text or "one statement" in text:
        return "Write one SELECT query (WITH is fine)."
    if m := re.match(r"no such table: (\w+)", text):
        return f"There is no table or step called {m[1]}. Check the spelling, and that the step stands before the SELECT that uses it."
    return text[:1].upper() + text[1:] + "."


def _diff(want: list[tuple], got: list[tuple]) -> tuple[list[tuple], list[tuple]]:
    missing, extra = list(want), []
    for r in got:
        if r in missing:
            missing.remove(r)
        else:
            extra.append(r)
    return missing, extra


def check(task: dict, sql: str, sets: bool = False) -> dict:
    """Run the answer on the shown tables and on random ones. `sets`: repeated rows do not count (algebra)."""
    schema, shown = task["schema"], tables_of(task)
    columns, rows = _run(schema, shown, sql)
    want_cols, _ = _run(schema, shown, task["sql"])
    out = {"columns": columns, "rows": rows, "ok": False, "warnings": [] if sets else group_problems(sql)}
    if len(columns) != len(want_cols):
        return {**out, "message": f"Show {len(want_cols)} column{'s' if len(want_cols) > 1 else ''}: {task['columns']}. Yours has {len(columns)}."}
    worst = None
    for i in range(RANDOM_TABLES + 1):
        data = shown if i == 0 else _random_rows(schema, random.Random(f"{task['id']}-check-{i}"), big=task.get("big", False))
        want, got = _run(schema, data, task["sql"])[1], rows if i == 0 else _run(schema, data, sql)[1]
        missing, extra = _diff(list(dict.fromkeys(want)), list(dict.fromkeys(got))) if sets else _diff(want, got)
        if not missing and not extra:
            continue
        found = {"missing": missing, "extra": extra, "repeats": not missing and not set(extra) - set(want)}
        if i == 0:
            return {**out, **found, "message": "The right rows, but some appear more than once." if found["repeats"] else "Not the right rows yet."}
        size = sum(map(len, data.values()))
        if not worst or size < worst[0]:
            worst = (size, {**found, "tables": _tables(schema, data), "result": got})
    if worst:
        return {**out, **worst[1], "message": "Right on the tables above, but not in general. These small tables show it."}
    if out["warnings"]:
        return {**out, "message": "The rows are right, but the exam would take points for this:"}
    return {**out, "ok": True, "message": f"Correct, also on {RANDOM_TABLES} other sets of tables."}


def _tables(schema: str, rows: dict) -> list[dict]:
    return [{"name": t, "columns": cols, "keys": KEYS[t], "rows": rows[t]} for t, cols in SCHEMAS[schema].items()]


def _task(tid) -> dict:
    if tid not in BY_ID:
        raise HTTPException(404, "This task does not exist.")
    return BY_ID[tid]


@router.get("/api/drills")
def drills():
    def view(t):
        return {k: t[k] for k in ("id", "skill", "text", "columns")} | {"plan": t.get("plan") or [], "tables": _tables(t["schema"], tables_of(t))}
    return {"sql": [view(t) for t in TASKS if t.get("only") != "algebra"], "algebra": [view(t) for t in TASKS if t.get("algebra")]}


@router.post("/api/drills/check")
async def check_and_keep(body: dict = Body(...)):
    """The student pressed Check: the result, and the try is kept for the Tutor. `text`: the algebra steps in words."""
    from . import exercise
    result = await asyncio.to_thread(run_check, body)
    exercise.note_try("algebra" if "steps" in body else "sql", body["id"], str(body.get("text") or body.get("sql") or ""), result)
    return result


def run_check(body: dict) -> dict:
    """{"id", "sql"} or {"id", "steps"}. A mistake in the answer itself comes back as {"error"}."""
    task = _task(body.get("id"))
    try:
        if "steps" in body:
            steps = [s for s in body["steps"] if isinstance(s, dict)][:15]
            if not steps:
                return {"error": "Add a step first."}
            compiled = compile_algebra(task["schema"], steps)
            shown = tables_of(task)
            parts = []
            for i, (_, sql) in enumerate(compiled):
                try:
                    cols, rows = _run(task["schema"], shown, sql)
                except sqlite3.Error as e:
                    return {"error": f"T{i + 1}: {_error(e)}", "steps": parts}
                parts.append({"columns": cols, "rows": rows})
            return {**check(task, compiled[-1][1], sets=True), "steps": parts}
        sql = str(body.get("sql") or "").strip().rstrip(";")
        if not sql:
            return {"error": "Write a query first."}
        return check(task, sql[:5000])
    except AlgebraError as e:
        return {"error": str(e)}
    except (sqlite3.Error, sqlite3.Warning) as e:
        return {"error": _error(e, sql)}


@router.get("/api/drills/{tid}/solution")
def solution(tid: str):
    t = _task(tid)
    if "\n" in t["sql"]:  # written with its own line breaks
        return {"sql": t["sql"], "why": t["why"], "steps": t.get("algebra")}
    pretty = re.sub(r"\s+(?=(?:FROM|WHERE|GROUP BY|HAVING)\b)", "\n", t["sql"])
    pretty = re.sub(r"\s+(?=AND\b)", "\n  ", pretty)
    return {"sql": re.sub(r"\) SELECT", ")\nSELECT", pretty), "why": t["why"], "steps": t.get("algebra")}
