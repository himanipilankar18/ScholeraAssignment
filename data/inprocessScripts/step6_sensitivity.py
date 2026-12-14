"""STEP 6 - Sensitivity runs: how much does each data problem (or rule choice) move the grades?

The Phase A functions (steps 2-4) are re-run unchanged, with ONE thing altered per scenario:
the rule is switched, an input is changed, or a different treatment is applied. Nothing in the
source CSVs or in the Phase A outputs is modified.

Scenarios (issue IDs refer to data_issues.csv):
  D01  regrades_summed        every response row counted, so a regraded question counts twice
  D01  regrades_ignored       keep the ORIGINAL grade, ignore the regrade
  D01  regrades_file_order    keep the last row in the file instead of the latest graded_at
  D03/4 ungraded_item_zero    items with any ungraded part count as 0 (syllabus: leave out)
  D03/4 ungraded_question_zero midterm counted with its ungraded question as 0; ungraded assignment as 0
  D05  missing_excluded       missing work is left out instead of counting as 0
  D07  no_late_penalty        late penalty switched off
  D08  key_flipped_to_C       quiz3_q4 key changed from B to C
  D08  key_both_accepted      quiz3_q4 accepts B and C
  rule no_quiz_drop           the drop-lowest-quiz rule switched off
  rule drop_before_penalty    lowest quiz chosen by raw percentage, penalties applied afterwards
  D02  test accounts          class-level numbers with vs without s9001 / s9002 (grades unchanged)

Reads : data/CSVS/*.csv, grades.csv (to prove the engine reproduces the real grades)
Writes: data/inprocessOutputs/step6_scenario_grades.csv, step6_scenario_deltas.csv,
        step6_sensitivity_summary.csv, step6_aggregate_effects.csv,
        step6_sensitivity_report.md, step6_checks.txt
"""
import sys

import numpy as np
import pandas as pd

import step2_build_item_table as s2
import step3_late_penalty as s3
import step4_final_grades as s4
from common import FINAL_DIR, OUT_DIR, Checks, dt, load_tables, nm

TOL = 1e-9
BASE_TOL = 1e-8     # grades.csv may store grade_exact with 8 decimals; the 2-decimal grade is compared exactly below
KEY_Q = "quiz3_q4"


# ---------------------------------------------------------------------------------------------
# Engine: the real Phase A functions, with optional alterations
# ---------------------------------------------------------------------------------------------
def run(t, resolver=None, items_hook=None, role_hook=None, max_penalty_days=None):
    """Same pipeline as steps 2-4, in memory. Alterations are applied for the duration of the call only."""
    old_resolver, old_cap = s2.resolve_responses, s3.MAX_PENALTY_DAYS
    try:
        if resolver is not None:
            s2.resolve_responses = resolver
        if max_penalty_days is not None:
            s3.MAX_PENALTY_DAYS = max_penalty_days
        items = s2.build_items(t)
        if items_hook:
            items = items_hook(items, t)
        items = s3.apply_late_penalty(items)
        it = s4.assign_roles(items)
        if role_hook:
            it = role_hook(it)
        return s4.compute_grades(it, None), it
    finally:
        s2.resolve_responses, s3.MAX_PENALTY_DAYS = old_resolver, old_cap


def make_resolver(mode):
    """Alternative ways of picking the row for a regraded question."""
    def resolver(t):
        r = t["responses"].copy()
        key = ["student_id", "question_id"]
        r["n_rows"] = r.groupby(key).response_id.transform("count")
        r["graded"] = r.score != ""
        r["graded_ts"] = dt(r.graded_at)
        r["score_num"] = nm(r.score)
        r["file_pos"] = range(len(r))
        if mode == "sum_all":
            kept = r
        elif mode == "earliest":
            kept = r.sort_values(key + ["graded", "graded_ts"], ascending=[True, True, False, True]).groupby(key).head(1)
        elif mode == "last_in_file":
            kept = r.sort_values("file_pos").groupby(key).tail(1)
        else:
            raise ValueError(mode)
        sup = r[~r.response_id.isin(kept.response_id)]
        q = t["questions"][["question_id", "assessment_id"]]
        return kept.merge(q, on="question_id"), sup.merge(q, on="question_id")
    return resolver


def with_key(t, accepted):
    """Copy of the tables where quiz3_q4 is re-scored with a different set of accepted answers."""
    t2, r = dict(t), t["responses"].copy()
    pts = int(t["questions"].set_index("question_id").points[KEY_Q])
    m = (r.question_id == KEY_Q) & (r.score != "")
    r.loc[m, "score"] = np.where(r.loc[m, "answer"].isin(accepted), str(pts), "0")
    t2["responses"] = r
    return t2


def hook_ungraded_item_zero(items, t):
    m = items.status == "ungraded_excluded"
    items.loc[m, "status"], items.loc[m, "raw_score"] = "counts", 0.0
    return items


def hook_ungraded_question_zero(items, t):
    kept, _ = s2.resolve_responses(t)
    sums = kept.groupby(["student_id", "assessment_id"]).score_num.sum()      # ungraded question adds nothing
    m = items.status == "ungraded_excluded"
    items.loc[m, "raw_score"] = [sums.get((s, a), 0.0) for s, a in zip(items.student_id[m], items.assessment_id[m])]
    items.loc[m, "status"] = "counts"
    return items


def hook_missing_excluded(items, t):
    m = items.status == "missing_zero"
    items.loc[m, "status"], items.loc[m, "raw_score"] = "ungraded_excluded", np.nan   # 'excluded' in the grade logic
    return items


def redrop(it, by):
    """Undo the quiz drop, then optionally redo it by a different measure."""
    it = it.copy()
    it.loc[it.role == "dropped_lowest_quiz", "role"] = "counted"
    if by == "raw":
        q = it[(it.role == "counted") & (it.category == "quiz")]
        for _, g in q.groupby("student_id"):
            if len(g) >= 2:
                g = g.assign(p=g.raw_score.fillna(0) / g.points_possible).sort_values(["p", "due_at"])
                it.loc[g.index[0], "role"] = "dropped_lowest_quiz"
    counted = it.role == "counted"
    it["counted_earned"] = it.points_earned.where(counted, 0.0)
    it["counted_possible"] = it.points_possible.where(counted, 0.0)
    return it


# ---------------------------------------------------------------------------------------------
def build_scenarios(t, base_it):
    """Each scenario: id, issue, label, how to run it, and the set of students who COULD be affected
    (None = anyone). A student outside that set moving would signal a bug."""
    active_ids = set(t["enrollments"].loc[t["enrollments"].status == "active", "student_id"])
    resp = t["responses"]
    ans = resp[(resp.question_id == KEY_Q) & resp.student_id.isin(active_ids)].set_index("student_id").answer
    reg = set(t["regrades"].student_id) & active_ids
    ung = set(base_it[base_it.status == "ungraded_excluded"].student_id)
    mis = set(base_it[base_it.status == "missing_zero"].student_id)
    late = set(base_it[base_it.penalty_applied].student_id)
    chose = lambda *opts: set(ans[ans.isin(opts)].index)
    return [
        dict(id="regrades_summed", issue="D01", label="Regrades counted as extra answers (every row summed)",
             run=lambda: run(t, resolver=make_resolver("sum_all")), could=reg),
        dict(id="regrades_ignored", issue="D01", label="Regrades ignored (original grade kept)",
             run=lambda: run(t, resolver=make_resolver("earliest")), could=reg),
        dict(id="regrades_file_order", issue="D01", label="Last row in the file used instead of latest graded_at",
             run=lambda: run(t, resolver=make_resolver("last_in_file")), could=reg),
        dict(id="ungraded_item_zero", issue="D03/D04", label="Ungraded items count as 0 (whole item)",
             run=lambda: run(t, items_hook=hook_ungraded_item_zero), could=ung, direction="down"),
        dict(id="ungraded_question_zero", issue="D03/D04", label="Midterm counted with its ungraded question as 0; ungraded assignment as 0",
             run=lambda: run(t, items_hook=hook_ungraded_question_zero), could=ung),
        dict(id="missing_excluded", issue="D05", label="Missing work left out instead of counting as 0",
             run=lambda: run(t, items_hook=hook_missing_excluded), could=mis),
        dict(id="no_late_penalty", issue="D07", label="Late penalty switched off",
             run=lambda: run(t, max_penalty_days=0), could=late, direction="up"),
        dict(id="key_flipped_to_C", issue="D08", label=f"{KEY_Q} key changed from B to C",
             run=lambda: run(with_key(t, ["C"])), could=chose("B", "C")),
        dict(id="key_both_accepted", issue="D08", label=f"{KEY_Q} accepts B and C",
             run=lambda: run(with_key(t, ["B", "C"])), could=chose("C"), direction="up"),
        dict(id="no_quiz_drop", issue="rule", label="Drop-lowest-quiz rule switched off",
             run=lambda: run(t, role_hook=lambda it: redrop(it, None)), could=None, direction="down"),
        dict(id="drop_before_penalty", issue="rule", label="Lowest quiz chosen by raw % (before late penalties)",
             run=lambda: run(t, role_hook=lambda it: redrop(it, "raw")), could=None, direction="down"),
    ]


def summarize(delta, base):
    ch = delta.abs() > TOL
    movers = delta[ch].reindex(delta[ch].abs().sort_values(ascending=False).index).head(3)
    return {"n_changed": int(ch.sum()), "n_up": int((delta > TOL).sum()), "n_down": int((delta < -TOL).sum()),
            "n_moved_1pt_or_more": int((delta.abs() >= 1).sum()),
            "max_increase": round(float(delta.max()), 2) if (delta > TOL).any() else 0.0,
            "max_decrease": round(float(delta.min()), 2) if (delta < -TOL).any() else 0.0,
            "mean_change_of_those_changed": round(float(delta[ch].mean()), 2) if ch.any() else 0.0,
            "class_mean_change": round(float(delta.mean()), 3),
            "biggest_movers": "; ".join(f"{s} {v:+.2f}" for s, v in movers.items())}


def aggregate_effects(base):
    """D02: the two test-like accounts are graded and flagged. What do they do to class-level numbers?"""
    g = base.copy()
    g["rank"] = g.grade_exact.rank(ascending=False, method="min").astype(int)
    w = g[~g.is_test_account].copy()
    w["rank"] = w.grade_exact.rank(ascending=False, method="min").astype(int)
    rows = [("students", len(g), len(w)), ("class mean", g.grade_exact.mean(), w.grade_exact.mean()),
            ("class median", g.grade_exact.median(), w.grade_exact.median())]
    for s in sorted(g.section.unique()):
        a, b = g[g.section == s], w[w.section == s]
        rows += [(f"section {s}: students", len(a), len(b)), (f"section {s}: mean", a.grade_exact.mean(), b.grade_exact.mean())]
    top_with = g.sort_values(["rank", "student_id"]).head(10)
    top_without = w.sort_values(["rank", "student_id"]).head(10)
    rows.append(("test accounts in the top 10", int(top_with.is_test_account.sum()), 0))
    out = pd.DataFrame(rows, columns=["metric", "with_test_accounts", "without_test_accounts"])
    out["difference"] = out.with_test_accounts - out.without_test_accounts
    tests = g[g.is_test_account].set_index("student_id")["rank"]
    return out, top_with, top_without, tests, g


# ---------------------------------------------------------------------------------------------
def main():
    t = load_tables()
    chk = Checks("step6")

    # 1. the engine must reproduce the real grades exactly, or nothing below can be trusted
    base_g, base_it = run(t)
    real = pd.read_csv(FINAL_DIR / "grades.csv")
    act = base_g[base_g.enrollment_status == "active"].set_index("student_id")
    real_a = real[real.enrollment_status == "active"].set_index("student_id")
    d0 = (act.grade_exact - real_a.grade_exact.reindex(act.index)).abs().max()
    chk.check("baseline run reproduces grades.csv for all active students (to 1e-8)", d0 < BASE_TOL, f"{len(act)} students, max difference {d0:.1e}")
    chk.check("baseline 2-decimal grades are identical to grades.csv", (act.grade == real_a.grade.reindex(act.index)).all())
    chk.check("dropped students have no grade in the baseline", base_g[base_g.enrollment_status == "dropped"].grade_exact.isna().all())
    n_rg = int(((t["regrades"].question_id == KEY_Q)).sum())
    chk.check(f"no regrade touches {KEY_Q} (so re-keying it cannot clash with a regrade)", n_rg == 0)

    base = act.grade_exact
    ans_active = t["responses"][(t["responses"].question_id == KEY_Q) & t["responses"].student_id.isin(base.index)].set_index("student_id").answer
    scen = build_scenarios(t, base_it)
    wide = base_g[base_g.enrollment_status == "active"][["student_id", "name", "section", "is_test_account"]].set_index("student_id")
    wide["baseline"] = base
    deltas = wide[["name", "section", "is_test_account"]].copy()
    rows = []
    for s in scen:
        g, _ = s["run"]()
        ga = g[g.enrollment_status == "active"].set_index("student_id").grade_exact.reindex(base.index)
        wide[s["id"]] = ga
        delta = ga - base
        deltas[s["id"]] = delta
        res = {"scenario": s["id"], "issue": s["issue"], "what_changes": s["label"], **summarize(delta, base)}
        moved = set(delta[delta.abs() > TOL].index)
        if s["could"] is not None:
            res["students_who_could_change"] = len(s["could"])
            res["absorbed_no_change"] = len(s["could"] - moved)
            chk.check(f"{s['id']}: nobody outside the affected group moves", moved <= s["could"],
                      f"{len(moved)} moved of {len(s['could'])} who could" + ("" if moved <= s["could"] else f"; UNEXPECTED: {sorted(moved - s['could'])}"))
        else:
            res["students_who_could_change"], res["absorbed_no_change"] = len(base), len(base) - len(moved)
        if s.get("direction") == "up":
            chk.check(f"{s['id']}: no grade goes down (direction sanity)", (delta > -TOL).all())
        if s.get("direction") == "down":
            chk.check(f"{s['id']}: no grade goes up (direction sanity)", (delta < TOL).all())
        rows.append(res)
    summary = pd.DataFrame(rows)

    agg, top_with, top_without, tests, gall = aggregate_effects(act.reset_index())
    chk.check("test-account aggregate: class mean computed on 49 vs 47 students", agg.iloc[0].with_test_accounts == 49 and agg.iloc[0].without_test_accounts == 47)

    wide.reset_index().to_csv(OUT_DIR / "step6_scenario_grades.csv", index=False)
    deltas.reset_index().to_csv(OUT_DIR / "step6_scenario_deltas.csv", index=False)
    summary.to_csv(OUT_DIR / "step6_sensitivity_summary.csv", index=False)
    agg.to_csv(OUT_DIR / "step6_aggregate_effects.csv", index=False)
    write_report(summary, agg, top_with, top_without, tests, base_it, t, deltas, ans_active)
    fails = chk.report()
    print("\n" + summary[["scenario", "issue", "n_changed", "n_up", "n_down", "n_moved_1pt_or_more", "max_increase", "max_decrease"]].to_string(index=False))
    return fails


def write_report(summary, agg, top_with, top_without, tests, base_it, t, deltas, ans):
    S = summary.set_index("scenario")
    a = agg.set_index("metric")
    n_dropped = int((base_it.status == "dropped_student").sum() // base_it.assessment_id.nunique())
    n_notdue = int((base_it.status == "not_due").sum())
    f = lambda x: f"{x:.2f}"
    pl = lambda n, w: f"{n} {w}" + ("" if n == 1 else "s")
    n_graded = base_it[base_it.enrollment_status == "active"].student_id.nunique()
    ung = base_it[base_it.status == "ungraded_excluded"]
    n_mid = ung[ung.assessment_id == "midterm"].student_id.nunique()
    hw_ids = ", ".join(sorted(ung[ung.category == "assignment"].assessment_id.unique()))
    n_hw = ung[ung.category == "assignment"].student_id.nunique()
    n_missing = int((base_it.status == "missing_zero").sum())
    n_resp, n_c = len(ans), int((ans == "C").sum())
    key_item = KEY_Q.split("_")[0]
    unch = [x for x in ans[ans == "C"].index if abs(deltas.loc[x, "key_both_accepted"]) < TOL]
    q3_dropped = sum(base_it[(base_it.student_id == x) & (base_it.assessment_id == key_item)].role.iloc[0] == "dropped_lowest_quiz" for x in unch)

    L = ["# Step 6: sensitivity of the grades to each data problem", "",
         "Generated by `step6_sensitivity.py`. Each scenario re-runs the real grading code with **one** change; the baseline is `grades.csv`.",
         f"Students: {n_graded} graded. A grade 'changes' if it moves by more than 0.000000001 points; the column '1+ pt' counts moves of one grade point or more.", "",
         "## 1. Effect of each problem or rule choice", "",
         "| Issue | Scenario | Students changed | Up / down | 1+ pt | Largest rise | Largest fall | Biggest movers |", "|---|---|---|---|---|---|---|---|"]
    for r in summary.itertuples():
        L.append(f"| {r.issue} | {r.what_changes} | {r.n_changed} of {r.students_who_could_change} | {r.n_up} / {r.n_down} | {r.n_moved_1pt_or_more} | +{f(r.max_increase)} | {f(r.max_decrease)} | {r.biggest_movers or '-'} |")
    L += ["", "'of N' is the number of students who could be affected at all (for example, only students with a regrade can be affected by a regrade treatment). The rest are unaffected by construction, and the checks confirm nobody outside that group moved.", ""]

    L += ["## 2. Test-like accounts (D02): class-level numbers", "",
          "Both accounts are graded like everyone else and flagged `is_test_account`. Their grades are not changed by any treatment; what changes is the class picture.", "",
          "| Metric | With s9001 + s9002 | Without | Difference |", "|---|---|---|---|"]
    for r in agg.itertuples():
        fmt = (lambda v: str(int(v))) if r.metric.endswith("students") or "top 10" in r.metric or r.metric == "students" else f
        L.append(f"| {r.metric} | {fmt(r.with_test_accounts)} | {fmt(r.without_test_accounts)} | {r.difference:+.2f} |")
    L += ["", f"Rank of the test accounts among all 49 graded students: " + ", ".join(f"{s} is #{r}" for s, r in tests.items()) + ".",
          f"Top 10 with them: {', '.join(top_with.student_id)}.",
          f"Top 10 without them: {', '.join(top_without.student_id)}.",
          "Section C (3 students) contains neither account, so its numbers do not change.", ""]

    L += ["## 3. Draft problem list with measured effects (brief item 6)", ""]
    def line(i, text): L.append(f"{i}. {text}")
    s = S
    line("D01", f"**Regrades are stored as extra response rows, and file order is unreliable.** Adding every row would change {s.loc['regrades_summed','n_changed']} grades (largest rise +{f(s.loc['regrades_summed','max_increase'])}); ignoring regrades would change {s.loc['regrades_ignored','n_changed']} (largest fall {f(s.loc['regrades_ignored','max_decrease'])}); taking the last row in the file would change {s.loc['regrades_file_order','n_changed']} (the file has one pair where the older row comes last). Handling: latest `graded_at`.")
    line("D02", f"**Two test-like accounts are enrolled as active students** (`@scholera-inc.com`, perfect assignments at 23:59:00). They are graded and flagged. They raise the class mean from {f(a.loc['class mean','without_test_accounts'])} to {f(a.loc['class mean','with_test_accounts'])} and the Section B mean from {f(a.loc['section B: mean','without_test_accounts'])} to {f(a.loc['section B: mean','with_test_accounts'])}; Section A moves from {f(a.loc['section A: mean','without_test_accounts'])} to {f(a.loc['section A: mean','with_test_accounts'])}. They hold {int(a.loc['test accounts in the top 10','with_test_accounts'])} of the top 10 places.")
    line("D03/D04", f"**Midterm Q9 ungraded for {n_mid} students and {hw_ids} ungraded for {n_hw}.** Left out, per the syllabus. If counted as 0 instead, {s.loc['ungraded_item_zero','n_changed']} students would fall (largest fall {f(s.loc['ungraded_item_zero','max_decrease'])}); counting only the ungraded question as 0 changes {s.loc['ungraded_question_zero','n_changed']} students (rises up to +{f(s.loc['ungraded_question_zero','max_increase'])}, falls up to {f(s.loc['ungraded_question_zero','max_decrease'])}).")
    line("D05", f"**{n_missing} items were never submitted** and count as 0. Leaving them out instead would change {s.loc['missing_excluded','n_changed']} of the {s.loc['missing_excluded','students_who_could_change']} affected students" + (f" ({s.loc['missing_excluded','absorbed_no_change']} unchanged)" if s.loc['missing_excluded','absorbed_no_change'] else "") + f"; largest rise +{f(s.loc['missing_excluded','max_increase'])}, largest fall {f(s.loc['missing_excluded','max_decrease'])}.")
    line("D06", f"**{n_dropped} dropped students still have submitted work.** They receive no grade and are in no average or ranking. No other grade depends on them.")
    line("D07", f"**Late submissions.** The penalty changes {s.loc['no_late_penalty','n_changed']} grades; without it the largest rise would be +{f(s.loc['no_late_penalty','max_increase'])}.")
    line("D08", f"**`{KEY_Q}` looks miskeyed** (key B, but {n_c} of the {n_resp} graded students who answered chose C, {100 * n_c / n_resp:.0f}%). Graded as keyed. If the key were C, {s.loc['key_flipped_to_C','n_changed']} grades would change (rises up to +{f(s.loc['key_flipped_to_C','max_increase'])}, falls up to {f(s.loc['key_flipped_to_C','max_decrease'])}); if both B and C were accepted, {s.loc['key_both_accepted','n_changed']} grades would rise (up to +{f(s.loc['key_both_accepted','max_increase'])}); {len(unch)} of the {n_c} students who chose C see no change, and {q3_dropped} of those {len(unch)} had this quiz as their dropped quiz, so the extra points never counted.")
    line("D09", f"**Quiz 6 and Assignment 4 are not yet due** ({n_notdue} student-item pairs). They are not counted and show as 'coming up'.")
    line("D10", "**Section C has 3 students**, so its average would identify them. Not a grading effect; handled in the reply to the professor.")
    line("D11", "**Some topics have thin evidence** (heaps: one graded question; sorting: none yet). Not a grading effect; hedged in the student and professor pages.")
    L += ["", "## 4. Rule choices that move grades (not data problems)", "",
          f"- **Dropping the lowest quiz** helps {s.loc['no_quiz_drop','n_changed']} of {n_graded} students; without the rule the largest fall would be {f(s.loc['no_quiz_drop','max_decrease'])} points.",
          f"- **Order of operations.** Choosing the quiz to drop by raw percentage instead of after late penalties would change {pl(int(s.loc['drop_before_penalty','n_changed']), 'grade')} (largest fall {f(s.loc['drop_before_penalty','max_decrease'])}). The syllabus order (penalty first, drop later) is used.", ""]
    (OUT_DIR / "step6_sensitivity_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(1 if main() else 0)