"""STEP 4 - Drop lowest quiz, category scores, final grade.

Rules (assumptions.md E1-E5, A1):
  E1  drop each student's single lowest quiz by percentage (after penalties, missing = 0),
      only if the student has at least 2 counting quizzes; ties -> earlier due date
  E3  category score = points earned / points possible over the items that count (pooled)
  E4  grade = weighted average of category scores; a category with nothing counting is left out
      and the remaining weights are scaled up to sum to 100%
  A1  dropped students get a blank grade

Reads : data/inprocessOutputs/step3_items_with_penalty.csv
Writes: data/inprocessOutputs/step4_item_contributions.csv   (every item -> its role in the grade)
        data/inprocessOutputs/step4_checks.txt
        <repo root>/grades.csv                                (final deliverable)
"""
import sys

import numpy as np
import pandas as pd

from common import FINAL_DIR, OUT_DIR, WEIGHTS, Checks

CATS = ["quiz", "assignment", "midterm"]
STR_COLS = ["source_ids", "regraded_questions", "superseded_response_ids", "note"]


def assign_roles(items):
    """Give every item a role in the grade, applying the quiz drop (E1)."""
    it = items.copy()
    for c in STR_COLS:
        it[c] = it[c].fillna("")
    it["role"] = np.select(
        [it.status == "dropped_student", it.status == "not_due", it.status == "ungraded_excluded"],
        ["dropped_student", "not_due", "excluded_ungraded"], default="counted")
    it["points_earned"] = it.adjusted_score.where(it.status.isin(["counts", "missing_zero"]))

    quizzes = it[(it.role == "counted") & (it.category == "quiz")]
    for sid, g in quizzes.groupby("student_id"):
        if len(g) >= 2:                                           # E1: need at least 2 counting quizzes
            g = g.assign(pct=g.points_earned / g.points_possible).sort_values(["pct", "due_at"])
            it.loc[g.index[0], "role"] = "dropped_lowest_quiz"    # lowest %, ties -> earliest due (E2)

    counted = it.role == "counted"
    it["counted_earned"] = it.points_earned.where(counted, 0.0)
    it["counted_possible"] = it.points_possible.where(counted, 0.0)
    return it


def compute_grades(it, people_cols):
    rows = []
    for sid, g in it.groupby("student_id"):
        base = g.iloc[0]
        row = {"student_id": sid, "name": base["name"], "section": base.section,
               "enrollment_status": base.enrollment_status, "is_test_account": base.is_test_account}
        flags = []
        pct, earned, poss = {}, {}, {}
        for cat in CATS:
            gc = g[(g.category == cat) & (g.role == "counted")]
            earned[cat], poss[cat] = gc.counted_earned.sum(), gc.counted_possible.sum()
            pct[cat] = earned[cat] / poss[cat] if poss[cat] > 0 else np.nan
            row[f"{cat}_earned"] = earned[cat] if poss[cat] > 0 else np.nan
            row[f"{cat}_possible"] = poss[cat] if poss[cat] > 0 else np.nan
            row[f"{cat}_pct"] = round(pct[cat] * 100, 2) if poss[cat] > 0 else np.nan

        present = [c for c in CATS if poss[c] > 0]
        if row["enrollment_status"] == "dropped":
            grade, w_eff = np.nan, {c: np.nan for c in CATS}
            flags.append("dropped student: no grade")
        elif not present:
            grade, w_eff = np.nan, {c: 0.0 for c in CATS}
            flags.append("nothing counts yet")
        else:
            tot_w = sum(WEIGHTS[c] for c in present)
            w_eff = {c: (WEIGHTS[c] / tot_w if c in present else 0.0) for c in CATS}
            grade = 100 * sum(w_eff[c] * pct[c] for c in present)
            missing_cats = [c for c in CATS if c not in present]
            if missing_cats:
                flags.append(f"{'/'.join(missing_cats)} not counted yet; weights rescaled")
        for cat in CATS:
            row[f"{cat}_weight_used"] = round(w_eff[cat], 4) if not np.isnan(w_eff[cat]) else np.nan
        row["grade_exact"] = grade
        row["grade"] = round(grade, 2) if not np.isnan(grade) else np.nan

        d = g[g.role == "dropped_lowest_quiz"]
        row["dropped_quiz"] = d.assessment_id.iloc[0] if len(d) else ""
        row["dropped_quiz_pct"] = round(100 * d.points_earned.iloc[0] / d.points_possible.iloc[0], 2) if len(d) else np.nan
        row["items_counted"] = "|".join(g[g.role == "counted"].assessment_id)
        row["items_missing_zero"] = "|".join(g[g.status == "missing_zero"].assessment_id)
        row["items_ungraded_excluded"] = "|".join(g[g.role == "excluded_ungraded"].assessment_id)
        row["items_not_due"] = "|".join(g[g.role == "not_due"].assessment_id)
        late = g[(g.days_late > 0) & (g.role != "dropped_student")]
        row["late_items"] = "|".join(f"{r.assessment_id}:{int(r.days_late)}d" + (f"(-{r.penalty_points:g}pts)" if r.penalty_applied else "(not applied)") for r in late.itertuples())
        row["regrades_applied"] = "|".join(x for x in g.regraded_questions if x)

        if row["items_missing_zero"]:
            flags.append("missing work counted as 0: " + row["items_missing_zero"].replace("|", ", "))
        if row["items_ungraded_excluded"]:
            flags.append("waiting on grading, left out: " + row["items_ungraded_excluded"].replace("|", ", "))
        if row["dropped_quiz"]:
            flags.append(f"lowest quiz dropped: {row['dropped_quiz']}")
        if row["late_items"]:
            flags.append("late penalty applied")
        if row["regrades_applied"]:
            flags.append("regrade applied")
        if base.is_test_account:
            flags.append("test-like account (graded, flagged)")
        row["flags"] = "; ".join(flags)
        rows.append(row)

    cols = ["student_id", "name", "section", "enrollment_status", "is_test_account", "grade", "grade_exact"]
    for cat in CATS:
        cols += [f"{cat}_earned", f"{cat}_possible", f"{cat}_pct", f"{cat}_weight_used"]
    cols += ["dropped_quiz", "dropped_quiz_pct", "items_counted", "items_missing_zero",
             "items_ungraded_excluded", "items_not_due", "late_items", "regrades_applied", "flags"]
    return pd.DataFrame(rows)[cols].sort_values("student_id").reset_index(drop=True)


def run_checks(it, grades):
    c = Checks("step4")
    active = grades[grades.enrollment_status == "active"]
    dropped = grades[grades.enrollment_status == "dropped"]
    c.check("one grades row per account", len(grades) == it.student_id.nunique(), f"{len(grades)} rows")
    c.check("every active student has a grade", active.grade.notna().all(), f"{len(active)} graded")
    c.check("every dropped student has a blank grade", dropped.grade.isna().all(), f"{len(dropped)} blank: {', '.join(dropped.student_id)}")
    c.check("grades lie between 0 and 100", active.grade.between(0, 100).all(),
            f"min {active.grade.min():.2f}, max {active.grade.max():.2f}, mean {active.grade.mean():.2f}")

    w = active[[f"{k}_weight_used" for k in CATS]].sum(axis=1)
    c.check("weights actually used add up to 100% for every graded student", np.allclose(w, 1.0, atol=1e-3))

    # quiz drop: exactly one dropped when >=2 counting quizzes, none otherwise
    nq = it[(it.category == "quiz") & it.role.isin(["counted", "dropped_lowest_quiz"])].groupby("student_id").size()
    nd = it[it.role == "dropped_lowest_quiz"].groupby("student_id").size()
    nq, nd = nq.reindex(grades.student_id).fillna(0), nd.reindex(grades.student_id).fillna(0)
    c.check("exactly one quiz dropped when a student has 2+ counting quizzes", (nd[nq >= 2] == 1).all() and (nd[nq < 2] == 0).all(),
            f"{int((nd == 1).sum())} students had a quiz dropped; {int((nq < 2).sum())} had fewer than 2")

    # ungraded midterms -> weights rescaled
    mt = it[(it.assessment_id == "midterm") & (it.status == "ungraded_excluded")].student_id.unique()
    gm = grades[grades.student_id.isin(mt)]
    ok = (gm.midterm_weight_used == 0).all() and np.allclose(gm.quiz_weight_used, 0.30 / 0.70, atol=1e-3) \
         and np.allclose(gm.assignment_weight_used, 0.40 / 0.70, atol=1e-3)
    c.check("students with an ungraded midterm: midterm left out, weights 3/7 quizzes + 4/7 assignments", ok and len(mt) > 0,
            f"{len(mt)} students: {', '.join(sorted(mt))}")
    # missing midterm counts as 0
    mm = it[(it.assessment_id == "midterm") & (it.status == "missing_zero")].student_id.unique()
    gmm = grades[grades.student_id.isin(mm)]
    c.check("a missing midterm counts as 0 out of 50 (not skipped)", (gmm.midterm_earned == 0).all() and (gmm.midterm_possible == 50).all(), ", ".join(mm))

    # closure: points in grades.csv = points in the contribution table
    for cat in CATS:
        a = it[(it.category == cat) & (it.role == "counted")].counted_earned.sum()
        b = grades[f"{cat}_earned"].sum()
        c.check(f"{cat}: earned points in grades.csv equal the item table", abs(a - b) < 1e-9, f"{b:g}")
    # recompute grade a second way (loop-free, from item level)
    g2 = it[(it.role == "counted")].groupby(["student_id", "category"])[["counted_earned", "counted_possible"]].sum()
    g2["pct"] = g2.counted_earned / g2.counted_possible
    g2["w"] = g2.index.get_level_values("category").map(WEIGHTS)
    g2["wp"] = g2.w * g2.pct
    num = g2.groupby("student_id").wp.sum()
    den = g2.groupby("student_id").w.sum()
    alt = (100 * num / den).reindex(active.student_id)
    diff = (alt.values - active.grade_exact.values)
    c.check("grades equal an independent weighted-average recomputation", np.nanmax(np.abs(diff)) < 1e-9, f"max difference {np.nanmax(np.abs(diff)):.2e}")
    c.check("grade is rounded from grade_exact to 2 decimals", (active.grade == active.grade_exact.round(2)).all())
    return c


def show(it, grades, sid):
    g = grades[grades.student_id == sid].iloc[0]
    print(f"\n{sid} ({g['name']}), section {g.section}: grade {g.grade:.2f}")
    print(it[(it.student_id == sid)][["assessment_id", "role", "raw_score", "days_late", "penalty_points", "points_earned", "points_possible"]].to_string(index=False))
    print(f"  quiz {g.quiz_pct}% (w {g.quiz_weight_used}), assignment {g.assignment_pct}% (w {g.assignment_weight_used}), midterm {g.midterm_pct}% (w {g.midterm_weight_used})")
    print(f"  flags: {g["flags"]}")


if __name__ == "__main__":
    raw = pd.read_csv(OUT_DIR / "step3_items_with_penalty.csv", parse_dates=["due_at", "submitted_at"])
    it = assign_roles(raw)
    grades = compute_grades(it, None)
    keep = ["student_id", "assessment_id", "category", "due_at", "status", "role", "points_possible", "raw_score",
            "days_late", "penalty_points", "adjusted_score", "points_earned", "counted_earned", "counted_possible",
            "source_ids", "regraded_questions", "superseded_response_ids", "note"]
    it[keep].to_csv(OUT_DIR / "step4_item_contributions.csv", index=False)
    grades.to_csv(FINAL_DIR / "grades.csv", index=False)
    fails = run_checks(it, grades).report()
    for sid in ["s1004", "s1012", "s1007"]:
        show(it, grades, sid)
    sys.exit(1 if fails else 0)