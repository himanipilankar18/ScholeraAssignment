"""STEP 7 - Plain-language explanations of three grades: s1004, s1012, s1007.

Every sentence is generated from the audit trail (grades.csv, step3/step4 item tables, regrades,
responses), so each number can be traced. The script re-derives each grade from the numbers it
prints and fails if they do not reproduce grades.csv.

Reads : grades.csv, step3_items_with_penalty.csv, step4_item_contributions.csv,
        step6_scenario_deltas.csv (for the open question about quiz3_q4), data/CSVS/*.csv
Writes: <repo root>/explanations.md, data/inprocessOutputs/step7_checks.txt
"""
import sys

import numpy as np
import pandas as pd

import step2_build_item_table as s2
from common import OUT_DIR, WEIGHTS, Checks, EXPORT
from phase_c_common import (KEY_Q, FINAL_DIR, fdate, fdt, load_grades, load_items, load_tables, plural, pts, short, titles,
                            write_md)

STUDENTS = ["s1004", "s1012", "s1007"]
CATS = [("quiz", "Quizzes"), ("assignment", "Assignments"), ("midterm", "Midterm")]


def wtxt(x):
    """0.4286 -> '42.86%', 0.3 -> '30%'."""
    return f"{100 * x:.2f}".rstrip("0").rstrip(".") + "%"


def qlist(nums):
    nums = sorted(nums)
    return f"question {nums[0]}" if len(nums) == 1 else "questions " + ", ".join(map(str, nums[:-1])) + f" and {nums[-1]}"


def explain(sid, ctx):
    g, T, t = ctx["grades"].loc[sid], ctx["titles"], ctx["t"]
    sh = lambda a: short(T, a)
    it = ctx["items"][ctx["items"].student_id == sid].sort_values("due_at")
    present = [c for c, _ in CATS if pd.notna(g[f"{c}_possible"])]
    tot_w = sum(WEIGHTS[c] for c in present)
    w = {c: (WEIGHTS[c] / tot_w if c in present else 0.0) for c, _ in CATS}
    pct = {c: g[f"{c}_earned"] / g[f"{c}_possible"] for c in present}
    grade_exact = 100 * sum(w[c] * pct[c] for c in present)
    contributions = {c: 100 * w[c] * pct[c] for c in present}

    # ---------------- the table
    rows = []
    for c, label in CATS:
        cnt = it[(it.category == c) & (it.role == "counted")]
        drp = it[(it.category == c) & (it.role == "dropped_lowest_quiz")]
        pend = it[(it.category == c) & (it.role == "excluded_ungraded")]
        if c in present:
            what = "counted: " + ", ".join(sh(a) for a in cnt.assessment_id)
            if len(drp):
                what += f"; dropped: {sh(drp.assessment_id.iloc[0])}"
            if len(pend):
                what += f"; not graded yet, left out: {', '.join(sh(a) for a in pend.assessment_id)}"
            rows.append([label, what, f"{g[f'{c}_earned']:g} / {g[f'{c}_possible']:g}", f"{100 * pct[c]:.2f}%", wtxt(w[c]), f"{contributions[c]:.2f}"])
        else:
            why = "still being graded, so left out for now" if len(pend) else "nothing to count yet"
            rows.append([label, why, "–", "–", "0% (its share goes to the other parts)", "–"])
    table = ["| Part | What counted | Points | Your score | Weight in your grade | Adds to your grade |", "|---|---|---|---|---|---|"]
    table += ["| " + " | ".join(r) + " |" for r in rows]
    table.append(f"| **Total** | | | | 100% | **{g['grade']:.2f}** |")

    # ---------------- what shaped it
    bullets = []
    for r in it[(it.days_late > 0) & it.status.isin(["counts", "ungraded_excluded"])].itertuples():
        d = int(r.days_late)
        if r.status == "counts":
            bullets.append(
                f"**{sh(r.assessment_id)} was handed in late.** It was due {fdt(r.due_at)} and you submitted it {fdt(r.submitted_at)}, "
                f"which is {plural(d, 'day')} late (any part of a day counts as a full day). Each late day takes off 10% of the item’s "
                f"{r.points_possible:g} points, which is {pts(r.points_possible / 10)} a day, so {pts(r.penalty_points)} in total: "
                f"your {r.raw_score:g} became {r.adjusted_score:g}.")
        else:
            bullets.append(f"**{sh(r.assessment_id)} was handed in {plural(d, 'day')} late**, so a late penalty will apply once it is graded.")

    q = t["questions"].set_index("question_id")
    for x in t["regrades"][t["regrades"].student_id == sid].itertuples():
        aid = q.loc[x.question_id, "assessment_id"]
        status = it[it.assessment_id == aid].role.iloc[0]
        tail = f" Your {sh(aid)} total counts as {it[it.assessment_id == aid].raw_score.iloc[0]:g}." if status in ("counted", "dropped_lowest_quiz") else ""
        bullets.append(
            f"**You had a regrade on {sh(aid)}, question {q.loc[x.question_id, 'number']}.** You asked on {fdate(x.requested_at)} "
            f"(reason on file: “{x.reason}”). It was regraded on {fdate(x.regraded_at)} from {x.old_score} to {x.new_score} out of "
            f"{q.loc[x.question_id, 'points']:g}. When a question is regraded, the newest score is the one that counts.{tail}")

    drp = it[it.role == "dropped_lowest_quiz"]
    if len(drp):
        d = drp.iloc[0]
        with_q = (g.quiz_earned + d.adjusted_score) / (g.quiz_possible + d.points_possible)
        pc = dict(pct)
        pc["quiz"] = with_q
        grade_nodrop = 100 * sum(w[c] * pc[c] for c in present)
        what = (f"{sh(d.assessment_id)}, the quiz you never submitted, which counts as 0 out of {d.points_possible:g}" if d.status == "missing_zero"
                else f"{sh(d.assessment_id)} ({d.adjusted_score:g} out of {d.points_possible:g}, {100 * d.adjusted_score / d.points_possible:.0f}%)")
        extra = f" That is the score after its late penalty (it was {d.raw_score:g} before)." if d.penalty_applied else ""
        if d.status == "missing_zero":      # cause first, then the effect of the drop
            bullets.append(f"**{sh(d.assessment_id)} was never submitted.** It was due {fdt(d.due_at)} and nothing was handed in by {fdt(EXPORT)}, so it "
                           f"counts as 0. Because it is your lowest quiz, it is the one that gets dropped, so it did not lower your grade.")
        bullets.append(
            f"**Your lowest quiz was dropped.** The syllabus drops each student’s lowest quiz, as long as at least two quizzes count. "
            f"Yours was {what}.{extra} Dropping it moved your quiz score from {100 * with_q:.2f}% to {100 * pct['quiz']:.2f}% "
            f"and your overall grade from {grade_nodrop:.2f} to {g['grade']:.2f}"
            + (f", so the drop is worth {g['grade'] - round(grade_nodrop, 2):+.2f} points." if abs(grade_nodrop - g.grade_exact) > 0.005 else ", so it made no difference."))

    for r in it[(it.status == "missing_zero") & (it.role == "counted")].itertuples():
        txt = (f"**{sh(r.assessment_id)} was never submitted.** It was due {fdt(r.due_at)} and nothing was handed in by {fdt(EXPORT)}, "
               f"so it counts as 0 out of {r.points_possible:g}.")
        bullets.append(txt)

    key_row = None
    for r in it[it.role == "excluded_ungraded"].itertuples():
        a = r.assessment_id
        if r.category == "assignment":
            bullets.append(f"**{sh(a)} is waiting to be graded.** You submitted it on {fdt(r.submitted_at)}. There is no score yet, so it is left out "
                           f"of your grade (it is not counted as zero) until it is graded.")
            continue
        kept, _ = s2.resolve_responses(t)
        k = kept[(kept.student_id == sid) & (kept.assessment_id == a)].merge(t["questions"][["question_id", "number", "points"]], on="question_id")
        pending, done = k[~k.graded], k[k.graded]
        bullets.append(
            f"**{sh(a)} is still being graded, so it is left out for now.** You submitted it on {fdt(r.submitted_at)}. "
            f"{plural(len(pending), 'question')} {'has' if len(pending) == 1 else 'have'} not been graded yet ({qlist(pending.number.astype(int))}, "
            f"worth {pts(pending.points.sum())}). The syllabus says an item with any ungraded part does not count until every part is graded, "
            f"and it is left out, not counted as zero. So far the graded questions gave you {done.score_num.sum():g} of the {done.points.sum():g} points they are worth "
            f"(the whole {sh(a).lower()} is worth {r.points_possible:g}).")
        if a == "midterm" and "midterm" not in present:
            bullets.append(f"**What that does to the weights.** With the midterm left out, its {wtxt(WEIGHTS['midterm'])} is shared between the other two "
                           f"parts in proportion to their usual weights, so quizzes count {wtxt(w['quiz'])} and assignments {wtxt(w['assignment'])} "
                           f"in your grade right now. When the midterm is graded, it goes back to {wtxt(WEIGHTS['midterm'])} and your grade will change.")

    nd = it[it.role == "not_due"]
    if len(nd):
        bullets.append("**Not counted yet:** " + " and ".join(f"{sh(a)} (due {fdate(d)})" for a, d in zip(nd.assessment_id, nd.due_at))
                       + " are not due until after the date this grade was calculated.")

    kq = ctx["kept"][(ctx["kept"].student_id == sid) & (ctx["kept"].question_id == KEY_Q)]
    if len(kq) and ctx["deltas"] is not None and sid in ctx["deltas"].index:
        ans = kq.answer.iloc[0]
        d_flip, d_both = ctx["deltas"].loc[sid, "key_flipped_to_C"], ctx["deltas"].loc[sid, "key_both_accepted"]
        qa = it[it.assessment_id == KEY_Q.split("_")[0]]
        if abs(d_flip) < 0.005 and abs(d_both) < 0.005:
            eff = (f"If the key changes, your grade will not change, because {sh(qa.assessment_id.iloc[0])} is "
                   + ("the quiz that was dropped." if qa.role.iloc[0] == "dropped_lowest_quiz" else "not affected either way."))
        elif abs(d_flip - d_both) < 0.005:
            eff = f"If the key changes (to C, or to accept both B and C), your grade would change by {d_both:+.2f} points."
        else:
            eff = (f"If the professor accepts both B and C, your grade would change by {d_both:+.2f} points; "
                   f"if the key becomes C, it would change by {d_flip:+.2f} points.")
        bullets.append(f"**One open question about {sh(KEY_Q.split('_')[0])}.** Question 4 may have the wrong answer key: the key says B, but most students, "
                       f"including most of the top scorers, answered C. You answered {ans}. {eff}")

    if not bullets:
        bullets.append("**Nothing unusual affected this grade:** no late work, no regrades, no missing work and nothing waiting to be graded.")

    # ---------------- check it yourself
    if tot_w < 1 - 1e-9:
        wt = {c: f"({int(round(WEIGHTS[c] * 10))}/{int(round(tot_w * 10))})" for c in present}
    else:
        wt = {c: f"{WEIGHTS[c]:.2f}" for c in present}
    expr = " + ".join(f"{wt[c]} × {100 * pct[c]:.2f}" for c in present)

    md = [f"## {sid}", "", f"**Your current grade: {g['grade']:.2f}%**", "",
          f"This is your grade as of {fdt(EXPORT)}, counting only work that is due and fully graded.", "",
          "### How it adds up", "", *table, "", "### What shaped this grade", "",
          *[f"- {b}" for b in bullets], "", "### Check it yourself", "",
          f"{expr} = **{grade_exact:.2f}**", ""]
    return "\n".join(md), {"grade_exact": grade_exact, "weights": w, "contributions": contributions, "bullets": bullets}


INTRO = f"""# Three grades, explained

Grades are as of **{fdt(EXPORT)}**. These explanations are written to the student; each number can be traced to rows in the data
(`grades.csv` for the totals, `data/inprocessOutputs/step4_item_contributions.csv` for every item).

**How every grade is built (the same rules for everyone):**

- Your grade is a weighted average of three parts: quizzes 30%, assignments 40%, midterm 30%.
- Each part is your points earned divided by the points possible, over the items that count.
- Late work loses 10% of the item’s points for each day late (any part of a day counts as a full day), up to 50%.
- Work that was due and never handed in counts as 0.
- Work that was handed in but is not fully graded yet is left out until it is. It is not counted as 0.
- Your single lowest quiz is dropped, as long as at least two quizzes count.
- If a whole part has nothing that counts yet, it is left out and the other parts share its weight.

"""


def run_checks(ctx, facts):
    c = Checks("step7")
    c.check("three explanations written", len(facts) == 3, ", ".join(facts))
    for sid, f in facts.items():
        g = ctx["grades"].loc[sid]
        c.check(f"{sid}: grade re-derived from the printed weights and scores matches grades.csv",
                abs(f["grade_exact"] - g.grade_exact) < 1e-6 and round(f["grade_exact"], 2) == g["grade"],
                f"{f['grade_exact']:.4f} vs {g.grade_exact:.4f}")
        c.check(f"{sid}: weights add up to 100%", abs(sum(f["weights"].values()) - 1) < 1e-9)
        c.check(f"{sid}: each part's contribution adds up to the grade", abs(sum(f["contributions"].values()) - g.grade_exact) < 1e-6)
        c.check(f"{sid}: explanation has at least one 'what shaped this grade' point", len(f["bullets"]) >= 1, f"{len(f['bullets'])} points")
    return c


if __name__ == "__main__":
    t = load_tables()
    kept, _ = s2.resolve_responses(t)
    deltas_path = OUT_DIR / "step6_scenario_deltas.csv"
    ctx = {"t": t, "grades": load_grades().set_index("student_id"), "items": load_items(), "titles": titles(t), "kept": kept,
           "deltas": pd.read_csv(deltas_path).set_index("student_id") if deltas_path.exists() else None}
    parts, facts = [INTRO], {}
    for sid in STUDENTS:
        text, f = explain(sid, ctx)
        parts.append(text)
        facts[sid] = f
    write_md("explanations.md", "\n".join(parts))
    sys.exit(1 if run_checks(ctx, facts).report() else 0)
