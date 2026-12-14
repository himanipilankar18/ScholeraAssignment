"""STEP 3 - Late penalty.

Adds to every item: days_late, penalty_pct, penalty_points, adjusted_score.
Rules (assumptions.md C1-C5):
  days_late      = ceil((submitted_at - due_at) / 24h); on time or early = 0; 1 minute late = 1 day
  penalty_pct    = min(10% x days_late, 50%)
  penalty_points = penalty_pct x points_possible
  adjusted_score = max(0, raw_score - penalty_points)
The penalty is applied only to items that count (status 'counts'). A late item that is
still ungraded gets days_late recorded but no penalty yet (C5). Missing work is already 0.

Reads : data/inprocessOutputs/step2_items.csv
Writes: step3_items_with_penalty.csv, step3_late_items.csv, step3_checks.txt
"""
import sys

import numpy as np
import pandas as pd

from common import EXPORT, OUT_DIR, Checks, load_tables

MAX_PENALTY_DAYS = 5            # 10% per day, capped at 50% = 5 days


def apply_late_penalty(items):
    items = items.copy()
    for c in ["source_ids", "regraded_questions", "superseded_response_ids", "note"]:
        items[c] = items[c].fillna("")

    secs = (items.submitted_at - items.due_at).dt.total_seconds()          # NaN when nothing submitted
    days = np.where(secs > 0, (secs + 86399) // 86400, 0.0)                # integer ceiling, whole seconds
    items["secs_late"] = secs.where(secs > 0)
    items["days_late"] = pd.Series(days, index=items.index).where(items.submitted_at.notna())

    capped_days = np.minimum(items.days_late, MAX_PENALTY_DAYS)            # whole days, so no float noise
    items["penalty_pct"] = capped_days / 10                                # 10% per day, capped at 50%
    items["penalty_points"] = capped_days * items.points_possible / 10
    counts = items.status == "counts"
    missing = items.status == "missing_zero"

    items["adjusted_score"] = np.nan
    items.loc[counts, "adjusted_score"] = (items.raw_score - items.penalty_points).clip(lower=0)[counts]
    items.loc[missing, "adjusted_score"] = 0.0
    # penalty columns are only meaningful where the penalty was actually applied
    items.loc[~counts, ["penalty_pct", "penalty_points"]] = np.nan
    items.loc[missing, ["penalty_pct", "penalty_points"]] = 0.0
    items["penalty_applied"] = counts & (items.days_late > 0)
    late_ungraded = (items.status == "ungraded_excluded") & (items.days_late > 0)
    items.loc[late_ungraded, "note"] = items.loc[late_ungraded, "note"] + "; late by " + items.loc[late_ungraded, "days_late"].astype(int).astype(str) + " day(s), penalty not applied yet"
    items.loc[items.penalty_applied, "note"] = (items.loc[items.penalty_applied, "note"] + " late penalty " + items.loc[items.penalty_applied, "days_late"].astype(int).astype(str) + " day(s)").str.strip()
    return items


def late_list(items):
    late = items[items.days_late > 0].copy()
    late["penalty_note"] = np.where(late.penalty_applied, "applied",
                           np.where(late.status == "ungraded_excluded", "not yet (item ungraded)", "n/a (dropped student)"))
    cols = ["student_id", "name", "assessment_id", "category", "due_at", "submitted_at", "days_late", "status",
            "raw_score", "penalty_pct", "penalty_points", "adjusted_score", "penalty_note"]
    return late[cols].sort_values(["student_id", "due_at"]).reset_index(drop=True)


def boundary_test():
    """Run the penalty function on hand-made rows whose answers are known. Returns a list of failures."""
    due = pd.Timestamp("2026-10-01 12:00:00")
    cases = [  # (label, seconds after due, raw, points, expected days, expected adjusted)
        ("on time", 0, 10, 10, 0, 10), ("1 second late", 1, 10, 10, 1, 9),
        ("exactly 24h", 86400, 10, 10, 1, 9), ("24h + 1s", 86401, 10, 10, 2, 8),
        ("6 days late (cap 50%)", 6 * 86400, 100, 100, 6, 50), ("penalty > score (floor 0)", 5 * 86400, 3, 10, 5, 0)]
    df = pd.DataFrame({
        "submitted_at": [due + pd.Timedelta(seconds=s) for _, s, *_ in cases], "due_at": due,
        "points_possible": [float(c[3]) for c in cases], "raw_score": [float(c[2]) for c in cases], "status": "counts",
        "source_ids": "", "regraded_questions": "", "superseded_response_ids": "", "note": ""})
    out = apply_late_penalty(df)
    return [f"{c[0]}: got {int(d)} d / {a:g}, expected {c[4]} d / {c[5]}"
            for c, d, a in zip(cases, out.days_late, out.adjusted_score) if (int(d), a) != (c[4], c[5])]


def run_checks(t, items, late):
    c = Checks("step3")
    # Independent route: recompute lateness straight from the raw tables with timedelta division.
    raw = t["responses"].merge(t["questions"][["question_id", "assessment_id"]], on="question_id")
    ts = pd.concat([
        pd.to_datetime(raw.groupby(["student_id", "assessment_id"]).submitted_at.min()),
        pd.to_datetime(t["assignment_submissions"].set_index(["student_id", "assessment_id"]).submitted_at)])
    due = t["assessments"].set_index("assessment_id").due_at
    delta = ts - pd.Series(ts.index.get_level_values("assessment_id").map(due), index=ts.index)
    exp_days = np.ceil(delta / pd.Timedelta(days=1)).clip(lower=0)
    got = items.set_index(["student_id", "assessment_id"]).days_late.reindex(exp_days.index)
    c.check("days_late matches an independent recomputation from raw timestamps (all submitted items)",
            (got == exp_days).all(), f"{len(exp_days)} items compared")

    live = late[late.penalty_note != "n/a (dropped student)"]
    c.check("late items among current students", True, f"{len(live)} (applied {int((live.penalty_note == 'applied').sum())}, "
            f"not yet because ungraded {int((live.penalty_note != 'applied').sum())})")
    c.check("late items by category", True, str(live.category.value_counts().to_dict()))
    c.check("late items by days late", True, str(live.days_late.astype(int).value_counts().sort_index().to_dict()))

    on_time = items[(items.days_late == 0)]
    c.check("on-time items have zero penalty", (on_time.penalty_points.fillna(0) == 0).all(), f"{len(on_time)} on-time items")
    bad = boundary_test()
    c.check("boundary test on synthetic rows (on time, +1s, exactly 24h, 24h+1s, 6 days, floor at 0)", not bad,
            "all 6 cases correct" if not bad else "; ".join(bad))
    app = items[items.penalty_applied]
    c.check("penalty never exceeds 50% of points_possible", (app.penalty_points <= 0.5 * app.points_possible + 1e-9).all())
    c.check("adjusted_score is between 0 and raw_score", ((app.adjusted_score >= 0) & (app.adjusted_score <= app.raw_score + 1e-9)).all())
    c.check("penalty is exactly 10% x days x points_possible", np.allclose(app.penalty_points, 0.1 * app.days_late * app.points_possible))
    floor = app[app.raw_score - app.penalty_points < 0]
    c.check("items where the floor at 0 mattered", True, f"{len(floor)}")
    cnt = items[items.status.isin(["counts", "missing_zero"])]
    c.check("every counting item has an adjusted_score", cnt.adjusted_score.notna().all(), f"{len(cnt)} items")
    c.check("non-counting items have no adjusted_score",
            items[~items.status.isin(["counts", "missing_zero"])].adjusted_score.isna().all())
    return c


def hand_checks(items):
    """Print three worked examples so they can be verified with a calculator."""
    app = items[items.penalty_applied]
    picks = []
    q = app[(app.student_id == "s1004") & (app.assessment_id == "quiz3")]
    picks.append(("s1004's late quiz", q.iloc[0] if len(q) else app[app.category == "quiz"].sort_values("days_late").iloc[-1]))
    picks.append(("shortest lateness in the data (any part of a day = a full day)", app.sort_values("secs_late").iloc[0]))
    picks.append(("biggest assignment penalty", app[app.category == "assignment"].sort_values("penalty_points").iloc[-1]))
    print("\nHAND-CHECK EXAMPLES")
    for label, r in picks:
        print(f"- {label}: {r.student_id} {r.assessment_id}\n    due {r.due_at}, submitted {r.submitted_at} "
              f"-> {int(r.secs_late)} s late -> {int(r.days_late)} day(s)\n"
              f"    penalty = {int(r.days_late)} x 10% x {r.points_possible:g} = {r.penalty_points:g} points; "
              f"adjusted = {r.raw_score:g} - {r.penalty_points:g} = {r.adjusted_score:g}")


if __name__ == "__main__":
    t = load_tables()
    items = pd.read_csv(OUT_DIR / "step2_items.csv", parse_dates=["due_at", "submitted_at"])
    out = apply_late_penalty(items)
    late = late_list(out)
    out.to_csv(OUT_DIR / "step3_items_with_penalty.csv", index=False)
    late.to_csv(OUT_DIR / "step3_late_items.csv", index=False)
    fails = run_checks(t, out, late).report()
    hand_checks(out)
    sys.exit(1 if fails else 0)