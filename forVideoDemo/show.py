"""Demo helper: prints the actual rows used in the video, one section at a time.
Usage (from the repo root):  python forVideoDemo/show.py grade [student_id] | flow | key | regrade | ungraded
  grade prints EVERY column of that student's row in grades.csv (default s1004), grouped into sections.
Read-only: it never writes anything.
"""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CSV, OUT = ROOT / "data" / "CSVS", ROOT / "data" / "inprocessOutputs"
pd.set_option("display.width", 220, "display.max_columns", 30, "display.max_colwidth", 60)
what = sys.argv[1] if len(sys.argv) > 1 else "grade"

if what == "grade":                      # segment 1: the whole grades.csv row for one student
    sid = sys.argv[2] if len(sys.argv) > 2 else "s1004"
    g = pd.read_csv(ROOT / "grades.csv")
    row = g[g.student_id == sid]
    if row.empty:
        sys.exit(f"{sid} is not in grades.csv")
    r = row.iloc[0]
    groups = [
        ("WHO", ["student_id", "name", "section", "enrollment_status", "is_test_account"]),
        ("GRADE", ["grade", "grade_exact"]),
        ("QUIZZES", ["quiz_earned", "quiz_possible", "quiz_pct", "quiz_weight_used", "dropped_quiz", "dropped_quiz_pct"]),
        ("ASSIGNMENTS", ["assignment_earned", "assignment_possible", "assignment_pct", "assignment_weight_used"]),
        ("MIDTERM", ["midterm_earned", "midterm_possible", "midterm_pct", "midterm_weight_used"]),
        ("WHERE IT CAME FROM", ["items_counted", "items_missing_zero", "items_ungraded_excluded", "items_not_due",
                                "late_items", "regrades_applied", "flags"]),
    ]
    shown = {c for _, cols in groups for c in cols}
    groups.append(("OTHER", [c for c in g.columns if c not in shown]))      # anything not listed above
    for title, cols in groups:
        cols = [c for c in cols if c in g.columns]
        if not cols:
            continue
        print(f"--- {title} ---")
        for c in cols:
            v = r[c]
            print(f"{c:<26} {'(none)' if pd.isna(v) or v == '' else v}")
        print()

elif what == "flow":                     # segment 2: one answer -> one item -> grade
    r = pd.read_csv(CSV / "responses.csv"); q = pd.read_csv(CSV / "questions.csv")
    print("1) an answer (s1004, quiz3_q4) joined to its question:")
    print(r[(r.student_id == "s1004") & (r.question_id == "quiz3_q4")].merge(q, on="question_id")[
        ["response_id", "question_id", "answer", "answer_key", "points", "topic", "score", "submitted_at"]].to_string(index=False))
    it = pd.read_csv(OUT / "step4_item_contributions.csv")
    print("\n2) s1004's items after late penalty, drop and weighting (step4_item_contributions.csv):")
    print(it[it.student_id == "s1004"][["assessment_id", "role", "points_possible", "raw_score", "days_late", "penalty_points", "adjusted_score", "counted_earned", "counted_possible"]].to_string(index=False))
    print("\n3) the grade row (grades.csv):")
    g = pd.read_csv(ROOT / "grades.csv"); print(g[g.student_id == "s1004"][["student_id", "quiz_earned", "quiz_possible", "assignment_earned", "assignment_possible", "midterm_earned", "midterm_possible", "grade"]].to_string(index=False))

elif what == "key":                      # problem 1: quiz3_q4
    r = pd.read_csv(CSV / "responses.csv"); e = pd.read_csv(CSV / "enrollments.csv")
    act = e[e.status == "active"].student_id
    x = r[(r.question_id == "quiz3_q4") & r.student_id.isin(act)]
    print("answer key for quiz3_q4 is B. What 48 active students answered:")
    print(x.answer.value_counts().to_string())

elif what == "regrade":                  # problem 2: regrades are extra rows, file order is wrong
    r = pd.read_csv(CSV / "responses.csv"); rg = pd.read_csv(CSV / "regrades.csv")
    x = r[(r.student_id == "s1004") & (r.question_id == "midterm_q7")].copy(); x["row_in_file"] = x.index
    print("two response rows for the same question (note row_in_file: the NEWER grade sits EARLIER in the file):")
    print(x[["row_in_file", "response_id", "score", "graded_at"]].to_string(index=False))
    print("\nregrade log:"); print(rg[rg.student_id == "s1004"][["regrade_id", "question_id", "old_score", "new_score", "regraded_at"]].to_string(index=False))

elif what == "ungraded":                 # problem 3: ungraded vs missing
    r = pd.read_csv(CSV / "responses.csv"); s = pd.read_csv(CSV / "assignment_submissions.csv")
    print("midterm_q9, s1012: submitted, score and graded_at are empty ->"); print(r[(r.student_id == "s1012") & (r.question_id == "midterm_q9")][["response_id", "submitted_at", "score", "graded_at"]].to_string(index=False))
    print("\nhw3, s1018: submitted, score empty ->"); print(s[(s.student_id == "s1018") & (s.assessment_id == "hw3")][["submission_id", "submitted_at", "score", "graded_at"]].to_string(index=False))
    m = r[(r.student_id == "s1044") & r.question_id.str.startswith("midterm")]
    print(f"\ns1044 midterm: {len(m)} response rows at all (never submitted -> counts as 0)")
    d = pd.read_csv(OUT / "step6_sensitivity_summary.csv").set_index("scenario")
    print("\nWhat the choice is worth (step 6):"); print(d.loc[["ungraded_item_zero", "missing_excluded"], ["n_changed", "max_increase", "max_decrease"]].to_string())
else:
    print(__doc__)