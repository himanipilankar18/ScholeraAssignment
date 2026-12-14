"""STEP 2 - Item table.

One row per student x assessment (all accounts), with:
  status       counts | missing_zero | ungraded_excluded | not_due | dropped_student
  raw_score    score before any late penalty (regrades resolved, rule B2)
  source_ids   the response_ids / submission_id the score came from
Rules: assumptions.md B1-B5 (scoring), D1-D3 (missing / ungraded / not due), A1 (dropped).

Reads : data/CSVS/*.csv
Writes: data/inprocessOutputs/step2_items.csv, step2_checks.txt
"""
import sys

import numpy as np
import pandas as pd

from common import EXPORT, OUT_DIR, Checks, dt, load_tables, nm, people


def resolve_responses(t):
    """B2/B3: one row per (student, question) = the GRADED row with the latest graded_at.
    File order is never used (for one regrade the older row sits last in the file).
    Returns (kept_rows, superseded_rows)."""
    r = t["responses"].copy()
    r["n_rows"] = r.groupby(["student_id", "question_id"]).response_id.transform("count")
    r["graded"] = r.score != ""
    r["graded_ts"] = dt(r.graded_at)
    r = r.sort_values(["student_id", "question_id", "graded", "graded_ts"])
    kept = r.groupby(["student_id", "question_id"], as_index=False).tail(1).copy()
    superseded = r[~r.response_id.isin(kept.response_id)].copy()
    kept["score_num"] = nm(kept.score)
    q = t["questions"][["question_id", "assessment_id"]]
    return kept.merge(q, on="question_id"), superseded.merge(q, on="question_id")


def build_items(t):
    a = t["assessments"]
    kept, superseded = resolve_responses(t)

    # ---- quizzes / midterm: one row per sitting -------------------------------------
    sit = kept.groupby(["student_id", "assessment_id"]).agg(
        submitted_at=("submitted_at", "min"),        # one shared value per sitting
        n_questions=("question_id", "count"),
        n_graded=("graded", "sum"),
        raw_sum=("score_num", "sum"),
        source_ids=("response_id", lambda s: "|".join(sorted(s))),
    ).reset_index()
    sit["raw_score"] = sit.raw_sum.where(sit.n_graded == sit.n_questions)   # D2: any blank -> whole item ungraded
    sit["graded"] = sit.n_graded == sit.n_questions
    rg_q = kept[kept.n_rows > 1].groupby(["student_id", "assessment_id"]).question_id.agg("|".join).rename("regraded_questions")
    sup = superseded.groupby(["student_id", "assessment_id"]).response_id.agg("|".join).rename("superseded_response_ids")
    sit = sit.merge(rg_q, on=["student_id", "assessment_id"], how="left").merge(sup, on=["student_id", "assessment_id"], how="left")

    # ---- assignments: one row per submission ----------------------------------------
    s = t["assignment_submissions"]
    hw = pd.DataFrame({
        "student_id": s.student_id, "assessment_id": s.assessment_id, "submitted_at": s.submitted_at,
        "n_questions": np.nan, "n_graded": np.nan,
        "raw_score": nm(s.score), "graded": s.score != "", "source_ids": s.submission_id,
    })

    cols = ["student_id", "assessment_id", "submitted_at", "n_questions", "n_graded", "raw_score",
            "graded", "source_ids", "regraded_questions", "superseded_response_ids"]
    sub_all = pd.concat([sit.reindex(columns=cols), hw.reindex(columns=cols)], ignore_index=True)
    sub_all["submitted_at"] = pd.to_datetime(sub_all.submitted_at)
    sub_all["has_submission"] = True

    # ---- full grid: every account x every assessment ---------------------------------
    grid = people(t).merge(a[["assessment_id", "category", "due_at", "points_possible"]], how="cross")
    items = grid.merge(sub_all, on=["student_id", "assessment_id"], how="left")
    items["has_submission"] = items.has_submission.fillna(False).astype(bool)
    items["graded"] = items.graded.fillna(False).astype(bool)

    # ---- status (first matching rule wins) -------------------------------------------
    items["status"] = np.select(
        [items.enrollment_status == "dropped",          # A1
         items.due_at > EXPORT,                         # D3
         ~items.has_submission,                         # D1
         ~items.graded],                                # D2
        ["dropped_student", "not_due", "missing_zero", "ungraded_excluded"],
        default="counts")
    items.loc[items.status == "missing_zero", "raw_score"] = 0.0
    items.loc[items.status == "not_due", ["raw_score", "submitted_at"]] = np.nan

    notes = {
        "dropped_student": "dropped from course: no grade",
        "not_due": "not yet due at export",
        "missing_zero": "no submission by export: counts as 0",
        "ungraded_excluded": "submitted but not fully graded: item excluded, not 0",
        "counts": "",
    }
    items["note"] = items.status.map(notes)
    has_rg = items.regraded_questions.notna()
    items.loc[has_rg, "note"] = (items.loc[has_rg, "note"] + " regrade applied on " + items.loc[has_rg, "regraded_questions"]).str.strip()
    for c in ["source_ids", "regraded_questions", "superseded_response_ids"]:
        items[c] = items[c].fillna("")

    out = ["student_id", "name", "section", "enrollment_status", "is_test_account", "assessment_id",
           "category", "due_at", "points_possible", "submitted_at", "status", "raw_score",
           "n_questions", "n_graded", "source_ids", "regraded_questions", "superseded_response_ids", "note"]
    return items[out].sort_values(["student_id", "due_at"]).reset_index(drop=True)


def run_checks(t, items):
    """Every expected number is recomputed from the RAW tables by a different route."""
    c = Checks("step2")
    a, e = t["assessments"], t["enrollments"]
    n_acc, n_asm = len(e), len(a)
    c.check("one row per account x assessment", len(items) == n_acc * n_asm, f"{len(items)} rows = {n_acc} x {n_asm}")
    c.check("no duplicate (student, assessment)", not items.duplicated(["student_id", "assessment_id"]).any())

    raw = t["responses"].merge(t["questions"][["question_id", "assessment_id"]], on="question_id")
    n_sit = raw.groupby(["student_id", "assessment_id"]).ngroups
    n_hw = len(t["assignment_submissions"])
    submitted = items.source_ids != ""
    c.check("every raw sitting and submission appears exactly once", submitted.sum() == n_sit + n_hw,
            f"{submitted.sum()} rows with source IDs = {n_sit} sittings + {n_hw} submissions")

    used = set("|".join(items.source_ids).split("|")) | set("|".join(items.superseded_response_ids).split("|"))
    used.discard("")
    raw_ids = set(t["responses"].response_id) | set(t["assignment_submissions"].submission_id)
    c.check("every raw response_id / submission_id is accounted for (used or superseded)", used == raw_ids,
            f"{len(used)} of {len(raw_ids)}")

    active = set(e[e.status == "active"].student_id)
    due = set(a[a.due_at <= EXPORT].assessment_id)
    have = set(zip(raw.student_id, raw.assessment_id)) | set(zip(t["assignment_submissions"].student_id, t["assignment_submissions"].assessment_id))
    exp_missing = sum((st, x) not in have for st in active for x in due)
    got = (items.status == "missing_zero").sum()
    c.check("missing_zero equals (due, active, nothing submitted) recomputed from raw", got == exp_missing, f"{got} vs {exp_missing}")

    blank_sit = raw[(raw.score == "") & raw.student_id.isin(active)].groupby(["student_id", "assessment_id"]).ngroups
    blank_hw = ((t["assignment_submissions"].score == "") & t["assignment_submissions"].student_id.isin(active)).sum()
    got = (items.status == "ungraded_excluded").sum()
    c.check("ungraded_excluded equals sittings/submissions with a blank score (active)", got == blank_sit + blank_hw,
            f"{got} vs {blank_sit} + {blank_hw}")

    n_active = len(active)
    c.check("not_due = active students x not-yet-due assessments",
            (items.status == "not_due").sum() == n_active * (a.due_at > EXPORT).sum(),
            f"{(items.status == 'not_due').sum()}")
    c.check("dropped_student rows = dropped accounts x all assessments",
            (items.status == "dropped_student").sum() == (e.status == "dropped").sum() * n_asm)
    c.check("no submission exists for a not-yet-due assessment",
            not ((items.status == "not_due") & (items.source_ids != "")).any())

    # Independent route for raw scores: sum of ALL graded rows minus the superseded (old) regrade scores.
    tot = raw[raw.score != ""].assign(s=lambda d: nm(d.score)).groupby(["student_id", "assessment_id"]).s.sum()
    old = t["regrades"].merge(t["questions"][["question_id", "assessment_id"]], on="question_id")
    old = old.assign(o=old.old_score.astype(float)).groupby(["student_id", "assessment_id"]).o.sum()
    exp = (tot - old.reindex(tot.index).fillna(0))
    ci = items[(items.category != "assignment") & (items.status.isin(["counts", "dropped_student"])) & (items.source_ids != "")]
    ci = ci.set_index(["student_id", "assessment_id"]).raw_score.dropna()
    diff = (ci - exp.reindex(ci.index)).abs()
    c.check("quiz/midterm raw scores = (sum of all graded rows - old regrade scores)", (diff < 1e-9).all(),
            f"{len(ci)} items compared, max difference {diff.max()}")

    res, _ = resolve_responses(t)
    ok = 0
    for x in t["regrades"].itertuples():
        row = res[(res.student_id == x.student_id) & (res.question_id == x.question_id)].iloc[0]
        ok += (float(row.score) == float(x.new_score)) and (row.graded_at == x.regraded_at)
    c.check("regrade resolution matches regrades.new_score and regraded_at", ok == len(t["regrades"]), f"{ok} of {len(t['regrades'])}")

    cnt = items[items.status == "counts"]
    c.check("counted raw scores lie within 0..points_possible", ((cnt.raw_score >= 0) & (cnt.raw_score <= cnt.points_possible)).all())
    c.check("raw_score is blank for ungraded / not_due items",
            items[items.status.isin(["ungraded_excluded", "not_due"])].raw_score.isna().all())
    return c


if __name__ == "__main__":
    tables = load_tables()
    result = build_items(tables)
    result.to_csv(OUT_DIR / "step2_items.csv", index=False)
    print(result.status.value_counts().to_string(), "\n")
    sys.exit(1 if run_checks(tables, result).report() else 0)