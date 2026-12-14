"""STEP 5 - Independent recompute in SQL, then compare with the Python pipeline.

Runs queries/step5_independent_recompute.sql (written from the syllabus, sharing no code with
steps 2-4) against data/gradebook.duckdb (opened READ-ONLY; the file is never changed).
If the .duckdb file is missing or locked, the same SQL runs on the raw CSVs loaded into memory.

Compares, for every active student:
  - final grade, category percentages and weights   vs grades.csv
  - every item's status, role, lateness and points   vs step3 / step4 outputs

Reads : data/gradebook.duckdb (or data/CSVS), grades.csv, step3_items_with_penalty.csv,
        step4_item_contributions.csv
Writes: data/inprocessOutputs/step5_sql_grades.csv, step5_sql_items.csv, step5_checks.txt
"""
import sys

import duckdb
import numpy as np
import pandas as pd

from common import CSV_DIR, FINAL_DIR, OUT_DIR, ROOT, TABLES, Checks
import os
from pathlib import Path

GRADE_TOL = 1e-8   # grades.csv may store grade_exact with only 8 decimals (error up to 5e-9); a rounded 2-decimal grade is checked separately
DB_PATH = Path(os.environ.get("GB_DB", ROOT / "data" / "gradebook.duckdb"))

def _find_sql():
    """Use GB_SQL if set; otherwise look next to this script, then in queries/."""
    if os.environ.get("GB_SQL"):
        return Path(os.environ["GB_SQL"])
    here = Path(__file__).resolve().parent
    for p in (here / "step5_independent_recompute.sql",
              ROOT / "queries" / "step5_independent_recompute.sql"):
        if p.exists():
            return p
    raise FileNotFoundError(
        "step5_independent_recompute.sql not found in "
        f"{here} or {ROOT / 'queries'}"
    )

SQL_PATH = _find_sql()

def connect():
    """Prefer the real database (read-only). Fall back to the CSVs in memory."""
    if DB_PATH.exists():
        try:
            con = duckdb.connect(str(DB_PATH), read_only=True)
            have = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
            if set(TABLES) <= have:
                return con, f"{DB_PATH.name} (opened read-only)"
            con.close()
            print(f"note: {DB_PATH.name} is missing some tables; using the CSVs instead")
        except Exception as ex:                                  # e.g. file locked by another program
            print(f"note: could not open {DB_PATH.name} ({ex}); using the CSVs instead")
    con = duckdb.connect(":memory:")
    for n in TABLES:
        path = (CSV_DIR / f"{n}.csv").as_posix()
        con.execute(f"CREATE TABLE {n} AS SELECT * FROM read_csv('{path}', header=true, all_varchar=true)")
    return con, "raw CSV files loaded in memory"


def run_sql(con):
    script = SQL_PATH.read_text(encoding="utf-8")
    for stmt in script.split(";\n"):
        if stmt.strip().rstrip(";").strip():
            con.execute(stmt)
    grades = con.execute("SELECT * FROM v_grades ORDER BY student_id").fetchdf()
    items = con.execute("""SELECT student_id, assessment_id, category, status, role, days_late, raw,
                                  earned, points_possible FROM v_final_items
                           ORDER BY student_id, due_at""").fetchdf()
    return grades, items


def compare(grades_sql, items_sql):
    c = Checks("step5")
    g = pd.read_csv(FINAL_DIR / "grades.csv")
    it4 = pd.read_csv(OUT_DIR / "step4_item_contributions.csv")
    it3 = pd.read_csv(OUT_DIR / "step3_items_with_penalty.csv")

    active = g[g.enrollment_status == "active"]
    c.check("SQL grades exactly the active students (dropped students get none)",
            set(grades_sql.student_id) == set(active.student_id),
            f"{len(grades_sql)} SQL grades vs {len(active)} active students")
    c.check("SQL item table has one row per active student x assessment",
            len(items_sql) == len(active) * it4.assessment_id.nunique() and not items_sql.duplicated(["student_id", "assessment_id"]).any(),
            f"{len(items_sql)} rows")

    m = active.merge(grades_sql, on="student_id", how="outer", suffixes=("", "_sql"))
    m["diff"] = (m.grade_exact - m.grade_sql).abs()
    exact = (m["diff"] < 1e-12).sum()
    c.check("every final grade matches the Python grade to 1e-8 (grades.csv may store grade_exact to 8 decimals)", (m["diff"] < GRADE_TOL).all(),
            f"{exact} of {len(m)} bit-identical; max difference {m['diff'].max():.2e}")
    c.check("grades also agree when rounded to 2 decimals (what grades.csv shows)",
            (m.grade == m.grade_sql.round(2)).all())

    for cat in ["quiz", "assignment", "midterm"]:
        a, b = m[f"{cat}_pct"], m[f"{cat}_pct_sql"]
        both_nan = a.isna() & b.isna()
        ok = both_nan | ((a - b).abs() < 0.006)                 # grades.csv shows percentages to 2 dp
        c.check(f"{cat} percentage agrees (including 'nothing counts' cases)", ok.all(),
                f"{int(both_nan.sum())} students with no {cat} items counting")
    present = pd.DataFrame({k: m[f"{k}_pct_sql"].notna() * w for k, w in [("quiz", .3), ("assignment", .4), ("midterm", .3)]})
    for cat, w in [("quiz", .3), ("assignment", .4), ("midterm", .3)]:
        exp = np.where(m[f"{cat}_pct_sql"].notna(), w / present.sum(axis=1), 0.0)
        c.check(f"{cat} weight actually used agrees (rescaling)", np.allclose(exp, m[f"{cat}_weight_used"], atol=1e-3))

    # ---- item level ----
    a4 = it4[it4.student_id.isin(active.student_id)]
    j = items_sql.merge(a4, on=["student_id", "assessment_id"], suffixes=("_sql", "_py"))
    c.check("item tables join one-to-one", len(j) == len(items_sql) == len(a4))
    st = j.status_sql == j.status_py
    c.check("every item has the same status (counts / missing_zero / ungraded_excluded / not_due)", st.all(),
            f"{int(st.sum())} of {len(j)}; " + str(j.status_sql.value_counts().to_dict()))
    rl = j.role_sql == j.role_py
    c.check("every item has the same role (counted / dropped_lowest_quiz / excluded / not_due)", rl.all(), f"{int(rl.sum())} of {len(j)}")
    both = j.earned.isna() & j.points_earned.isna()
    pts = both | ((j.earned - j.points_earned).abs() < 1e-9)
    c.check("points earned after penalty agree for every item", pts.all(),
            f"{int(pts.sum())} of {len(j)}; {int(both.sum())} items have no points (left out / not due)")
    sub = it3[it3.student_id.isin(active.student_id) & it3.submitted_at.notna()][["student_id", "assessment_id", "days_late"]]
    d = items_sql.merge(sub, on=["student_id", "assessment_id"], suffixes=("_sql", "_py"))
    c.check("days late agree for every submitted item", (d.days_late_sql == d.days_late_py).all(), f"{len(d)} items compared")
    c.check("dropped-quiz choice agrees", (j[j.role_sql == "dropped_lowest_quiz"].set_index("student_id").assessment_id.sort_index().tolist()
            == j[j.role_py == "dropped_lowest_quiz"].set_index("student_id").assessment_id.sort_index().tolist()))

    out = m[["student_id", "section", "grade_exact", "grade_sql", "diff", "quiz_pct_sql", "assignment_pct_sql", "midterm_pct_sql"]].rename(columns={"grade_exact": "grade_python", "diff": "abs_diff"})
    out["match"] = out.abs_diff < GRADE_TOL
    return c, out, j


if __name__ == "__main__":
    con, source = connect()
    print(f"SQL source: {source}\nSQL file  : {SQL_PATH}\n")
    gs, its = run_sql(con)
    con.close()
    checks, out, joined = compare(gs, its)
    out.to_csv(OUT_DIR / "step5_sql_grades.csv", index=False)
    its.to_csv(OUT_DIR / "step5_sql_items.csv", index=False)
    fails = checks.report()
    bad = out[~out.match]
    if len(bad):
        print("\nSTUDENTS WHOSE GRADE DIFFERS:\n", bad.to_string(index=False))
    sys.exit(1 if fails else 0)