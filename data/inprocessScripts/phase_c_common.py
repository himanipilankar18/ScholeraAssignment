"""Shared helpers for Phase C (steps 7-11). Everything here only READS what Phases A and B produced.

Final deliverables are written to the repo root (explanations.md, student_view.md,
professor_view.md, reply_to_professor.md, data_problems.md); intermediate files go to
data/inprocessOutputs/.
"""
import numpy as np
import pandas as pd

import step2_build_item_table as s2
from common import EXPORT, FINAL_DIR, OUT_DIR, load_tables  # noqa: F401  (re-exported for the step scripts)

KEY_Q = "quiz3_q4"          # the question whose answer key looks wrong (data issue D08)
TEXT_COLS = ["source_ids", "regraded_questions", "superseded_response_ids", "note"]


# ---------------------------------------------------------------- loading
def load_grades():
    g = pd.read_csv(FINAL_DIR / "grades.csv")
    for c in ["dropped_quiz", "items_counted", "items_missing_zero", "items_ungraded_excluded",
              "items_not_due", "late_items", "regrades_applied", "flags"]:
        g[c] = g[c].fillna("")
    return g


def load_items():
    """Step 3 items (dates, penalties) joined with the Step 4 role of each item in the grade."""
    it3 = pd.read_csv(OUT_DIR / "step3_items_with_penalty.csv", parse_dates=["due_at", "submitted_at"])
    it4 = pd.read_csv(OUT_DIR / "step4_item_contributions.csv", usecols=["student_id", "assessment_id", "role", "points_earned"])
    items = it3.merge(it4, on=["student_id", "assessment_id"], how="left")
    for c in TEXT_COLS:
        items[c] = items[c].fillna("")
    return items


def graded_responses(t):
    """One row per (student, question): the latest GRADED row (regrades resolved, rule B2), only graded ones,
    joined with the question's topic, kind, points, key and number."""
    kept, _ = s2.resolve_responses(t)
    q = t["questions"].copy()
    q["number"] = q.number.astype(int)
    d = kept.merge(q[["question_id", "topic", "kind", "points", "answer_key", "number"]], on="question_id")
    d = d[d.graded].copy()
    d["pct"] = d.score_num / d.points
    return d


def titles(t):
    return dict(zip(t["assessments"].assessment_id, t["assessments"].title))


def short(titles_map, aid):
    """'Quiz 3: Stacks, queues, trees' -> 'Quiz 3'; 'Midterm' -> 'Midterm'."""
    return titles_map[aid].split(":")[0]


# ---------------------------------------------------------------- formatting
def fdt(ts):
    ts = pd.Timestamp(ts)
    return f"{ts:%b} {ts.day}, {ts.year}, {ts:%H:%M} UTC"


def fdate(ts):
    ts = pd.Timestamp(ts)
    return f"{ts:%b} {ts.day}, {ts.year}"


def pts(x):
    """4 -> '4 points', 1 -> '1 point', 2.5 -> '2.5 points'."""
    return f"{x:g} point" + ("" if abs(x - 1) < 1e-12 else "s")


def plural(n, word, many=None):
    return f"{n} {word}" if n == 1 else f"{n} {many or word + 's'}"


def md_table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def write_md(name, text):
    (FINAL_DIR / name).write_text(text.rstrip() + "\n", encoding="utf-8")


def read_md(name):
    return (FINAL_DIR / name).read_text(encoding="utf-8")


def class_topic_stats(resp, grades, include_test=True):
    """Points-weighted class score per topic over graded responses of graded (active) students."""
    ok = set(grades[(grades.enrollment_status == "active") & (include_test | ~grades.is_test_account)].student_id)
    d = resp[resp.student_id.isin(ok)]
    s = d.groupby("topic").agg(questions=("question_id", "nunique"), assessments=("assessment_id", "nunique"),
                               responses=("pct", "size"), earned=("score_num", "sum"), possible=("points", "sum"))
    s["pct"] = 100 * s.earned / s.possible
    return s
