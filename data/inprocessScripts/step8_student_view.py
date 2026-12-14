"""STEP 8 - The page for one student (default s1018): what they don't know yet (by topic, with evidence),
what is waiting to be graded, and what is still coming up.

Evidence rule (written on the page too):
  topic evidence = every GRADED question on that topic, from quizzes and the midterm, including a quiz that was
  dropped from the grade (a dropped quiz still shows what you know). Assignments carry no topic, so they are not here.
    enough       4+ graded questions from 2+ different assessments
    limited      2-3 questions, or all from one assessment
    not enough   1 question          -> no verdict
    none yet     0 questions         -> no verdict
  verdict (only with enough or limited evidence):  gap < 50%,  shaky 50-74%,  solid 75%+

Usage : python step8_student_view.py [student_id]
Reads : grades.csv, step3/step4 item tables, data/CSVS/*.csv
Writes: <repo root>/student_view.md, data/inprocessOutputs/step8_topic_evidence.csv, step8_checks.txt
"""
import sys

import numpy as np
import pandas as pd

from common import OUT_DIR, WEIGHTS, Checks, EXPORT
from phase_c_common import (KEY_Q, class_topic_stats, fdate, fdt, graded_responses, load_grades, load_items, load_tables,
                            md_table, plural, pts, short, titles, write_md)

STUDENT = sys.argv[1] if len(sys.argv) > 1 else "s1018"
GAP_BELOW, SOLID_FROM = 50.0, 75.0
CATS = ["quiz", "assignment", "midterm"]


def strength(n_q, n_a):
    if n_q == 0:
        return "none yet"
    if n_q == 1:
        return "not enough"
    return "enough" if (n_q >= 4 and n_a >= 2) else "limited"


def verdict(pct, st):
    if st in ("none yet", "not enough"):
        return "can’t tell yet"
    v = "gap" if pct < GAP_BELOW else ("shaky" if pct < SOLID_FROM else "solid")
    return v if st == "enough" else f"early sign: {v}"


def grade_with(g, extra_earned=0.0, extra_possible=0.0, cat="assignment"):
    """Grade if `cat` had extra points counted (used for what-if on a pending assignment; with 0, 0 it returns the current grade)."""
    present = [c for c in CATS if pd.notna(g[f"{c}_possible"])]
    tw = sum(WEIGHTS[c] for c in present)
    pct = {c: (g[f"{c}_earned"] + (extra_earned if c == cat else 0)) / (g[f"{c}_possible"] + (extra_possible if c == cat else 0)) for c in present}
    return 100 * sum(WEIGHTS[c] / tw * pct[c] for c in present)


def build_topic_table(t, sid, resp, grades):
    d = resp[resp.student_id == sid]
    T = titles(t)
    cls = class_topic_stats(resp, grades, include_test=True)
    rows = []
    for topic in sorted(t["questions"].topic.unique()):
        s = d[d.topic == topic]
        n_q, n_a = s.question_id.nunique(), s.assessment_id.nunique()
        earned, possible = s.score_num.sum(), s.points.sum()
        pct = 100 * earned / possible if possible else np.nan
        st = strength(n_q, n_a)
        ev = "; ".join(f"{short(T, a)} ({plural(n, 'question')})" for a, n in s.groupby("assessment_id").size().items()) or "–"
        note = ""
        if KEY_Q in set(s.question_id):
            s2 = s[s.question_id != KEY_Q]
            if len(s2) and s2.points.sum():
                p2 = 100 * s2.score_num.sum() / s2.points.sum()
                v2 = verdict(p2, strength(s2.question_id.nunique(), s2.assessment_id.nunique()))
                note = (f"includes {short(T, KEY_Q.split('_')[0])} question 4, whose answer key is under review; "
                        f"without it: {p2:.0f}%" + (f", which would make the verdict “{v2}” instead of “{verdict(pct, st)}”" if v2 != verdict(pct, st) else ""))
        rows.append(dict(topic=topic, questions=n_q, assessments=n_a, earned=earned, possible=possible, pct=pct, strength=st,
                         verdict=verdict(pct, st), class_pct=cls.pct.get(topic, np.nan), evidence=ev, note=note))
    out = pd.DataFrame(rows)
    order = {"gap": 0, "early sign: gap": 1, "shaky": 2, "early sign: shaky": 3, "solid": 4, "early sign: solid": 5, "can’t tell yet": 6}
    out["_o"] = out.verdict.map(order)
    return out.sort_values(["_o", "pct"]).drop(columns="_o").reset_index(drop=True)


def main():
    t = load_tables()
    grades = load_grades()
    g = grades.set_index("student_id").loc[STUDENT]
    items = load_items()
    it = items[items.student_id == STUDENT].sort_values("due_at")
    T = titles(t)
    sh = lambda a: short(T, a)
    resp = graded_responses(t)
    topics = build_topic_table(t, STUDENT, resp, grades)
    d = resp[resp.student_id == STUDENT]
    present = [c for c in CATS if pd.notna(g[f"{c}_possible"])]
    tw = sum(WEIGHTS[c] for c in present)
    labels = {"quiz": "Quizzes", "assignment": "Assignments", "midterm": "Midterm"}

    L = [f"# Your CS 115 page ({STUDENT})", "",
         f"As of **{fdt(EXPORT)}**. Everything here comes from graded work only; nothing waiting to be graded is counted as a zero.", "",
         "## 1. Where you stand", "", f"**Current grade: {g['grade']:.2f}%**", ""]
    rows = []
    for c in CATS:
        if c in present:
            rows.append([labels[c], f"{g[f'{c}_earned']:g} / {g[f'{c}_possible']:g}", f"{g[f'{c}_pct']:.2f}%", f"{100 * WEIGHTS[c] / tw:.0f}%"])
        else:
            rows.append([labels[c], "not graded yet", "–", "–"])
    L += [md_table(["Part", "Points", "Score", "Weight"], rows), ""]
    parts = {c: g[f"{c}_pct"] for c in present}
    low = min(parts, key=parts.get)
    L += [f"Your lowest part right now is the {labels[low].lower()} at {parts[low]:.2f}%, which carries {100 * WEIGHTS[low] / tw:.0f}% of the grade.", ""]
    if g["dropped_quiz"]:
        L += [f"Your lowest quiz ({sh(g['dropped_quiz'])}, {g['dropped_quiz_pct']:.0f}%) is dropped from the grade, as the syllabus says. "
              f"Its questions still count as evidence below, because they show what you know.", ""]

    # ---------------- topics
    L += ["## 2. What you don’t know yet, by topic", "",
          "**How to read this.** Each row uses every graded question on that topic from the quizzes and the midterm (assignments have no topic labels, "
          "so they are not in this table). A topic gets a verdict only with enough evidence: **enough** = 4 or more questions from at least 2 different "
          "quizzes/exams; **limited** = 2 or 3 questions, or all from one; with 1 question or none, I can’t tell yet. "
          f"Verdicts: **gap** = under {GAP_BELOW:.0f}%, **shaky** = {GAP_BELOW:.0f}–{SOLID_FROM - 1:.0f}%, **solid** = {SOLID_FROM:.0f}% or more. "
          "The class column is the average of all graded students on the same questions.", ""]
    trows = []
    for r in topics.itertuples():
        score = f"{r.earned:g} / {r.possible:g} ({r.pct:.0f}%)" if r.questions else "–"
        trows.append([r.topic, r.evidence, score, r.strength, f"**{r.verdict}**" if "gap" in r.verdict else r.verdict,
                      f"{r.class_pct:.0f}%" if pd.notna(r.class_pct) else "–"])
    L += [md_table(["Topic", "Evidence (graded questions)", "Your points", "Evidence", "Verdict", "Class"], trows), ""]
    notes = [f"- **{r.topic}**: {r.note}." for r in topics.itertuples() if r.note]
    notes.append("- Sorting has no questions yet because Quiz 6 is not due. Heaps has one graded question so far, which is too little to judge.")
    L += notes + [""]

    # ---------------- waiting
    L += ["## 3. Waiting to be graded", ""]
    pend = it[it.role == "excluded_ungraded"]
    if len(pend) == 0:
        L += ["Nothing. Everything you handed in has been graded.", ""]
    for r in pend.itertuples():
        L += [f"**{T[r.assessment_id]}.** You submitted it on {fdt(r.submitted_at)}; it has no score yet. It is left out of your grade, not counted as zero. "
              + ("It was on time, so no late penalty will apply." if (pd.isna(r.days_late) or r.days_late == 0)
                 else f"It was {plural(int(r.days_late), 'day')} late, so a late penalty will apply once it is graded."), ""]
        if r.category == "assignment" and pd.notna(g["assignment_possible"]):
            pen = 0.0 if pd.isna(r.penalty_points) else r.penalty_points
            avg = g["assignment_earned"] / g["assignment_possible"] * r.points_possible
            wi = []
            for s in sorted({50.0, 70.0, 90.0, 100.0, round(avg)}):
                wi.append([f"{s:g} out of {r.points_possible:g}" + (" (your average on the graded assignments)" if s == round(avg) else ""),
                           f"{grade_with(g, max(0, s - pen), r.points_possible):.2f}%"])
            L += [f"What it could do to your grade (a what-if, not a prediction; the rest of your grade stays as it is):", "",
                  md_table(["If it comes back as", "Your grade would be"], wi), ""]

    # ---------------- coming up
    L += ["## 4. Still coming up", ""]
    up = it[it.role == "not_due"]
    gaps = set(topics[topics.verdict.str.contains("gap|shaky")].topic)
    qn = t["questions"]
    for r in up.itertuples():
        days = (r.due_at - EXPORT).days
        line = f"**{T[r.assessment_id]}**, due {fdt(r.due_at)} ({days} days after this page’s date, worth {r.points_possible:g} points)."
        qs = qn[qn.assessment_id == r.assessment_id]
        if len(qs):
            cov = qs.groupby("topic").size()
            line += " Questions cover: " + ", ".join(f"{k} ({v})" for k, v in cov.items()) + "."
            hit = [k for k in cov.index if k in gaps]
            if hit:
                line += f" Topics from your table that show up: {', '.join(hit)}."
        else:
            line += " The data has no question list for assignments, so I can’t say which topics it will use."
        L += [f"- {line}"]
    L += [""]

    # ---------------- where to start
    L += ["## 5. Where I’d start", ""]
    start = topics[topics.verdict.isin(["gap", "early sign: gap"])].assign(lost=lambda x: x.possible - x.earned).sort_values("lost", ascending=False).head(3)
    if len(start):
        L += ["Based only on the evidence above, the topics where you lost the most points and the verdict is a gap:", ""]
        for r in start.itertuples():
            L += [f"- **{r.topic}**: {r.earned:g} of {r.possible:g} points ({r.pct:.0f}%), class {r.class_pct:.0f}%."]
        L += [""]
    else:
        L += ["No topic has a gap verdict with enough evidence.", ""]

    # ---------------- appendix
    order = {a: i for i, a in enumerate(t["assessments"].sort_values("due_at").assessment_id)}
    ap = d.assign(o=d.assessment_id.map(order)).sort_values(["topic", "o", "number"])
    arows = []
    for r in ap.itertuples():
        if r.kind == "multiple_choice":
            ok = r.score_num == r.points
            ans = f"{r.answer}, " + ("correct" if ok else f"missed (key: {r.answer_key})") + (" — key under review" if r.question_id == KEY_Q else "")
        else:
            ans = "written answer"
        arows.append([r.topic, f"{sh(r.assessment_id)} Q{r.number}", f"{r.score_num:g} / {r.points:g}", ans])
    L += ["## Appendix: every graded question behind the topic table", "", md_table(["Topic", "Question", "Points", "Your answer"], arows), ""]

    write_md("student_view.md", "\n".join(L))
    topics.drop(columns=["note"]).to_csv(OUT_DIR / "step8_topic_evidence.csv", index=False)

    # ---------------- checks
    c = Checks("step8")
    c.check("grade on the page equals grades.csv", f"{g['grade']:.2f}%" in "\n".join(L), f"{g['grade']:.2f}")
    c.check("what-if function reproduces the current grade when nothing is added", abs(grade_with(g) - g.grade_exact) < 1e-6)
    exp_rows = sum(len(qn[qn.assessment_id == a]) for a in it[(it.category != "assignment") & it.role.isin(["counted", "dropped_lowest_quiz"])].assessment_id)
    c.check("every graded quiz/midterm question appears in the appendix exactly once", len(ap) == exp_rows and not ap.duplicated("question_id").any(), f"{len(ap)} rows, expected {exp_rows}")
    c.check("topic table points add up to the appendix", abs(topics.earned.sum() - ap.score_num.sum()) < 1e-9 and abs(topics.possible.sum() - ap.points.sum()) < 1e-9,
            f"{topics.earned.sum():g} of {topics.possible.sum():g}")
    c.check("no topic with 0-1 questions received a verdict", not topics[topics.questions <= 1].verdict.str.contains("gap|shaky|solid").any())
    c.check("every topic in the course is listed", set(topics.topic) == set(qn.topic), f"{len(topics)} topics")
    c.check("'waiting to be graded' matches grades.csv", set(pend.assessment_id) == set(filter(None, g["items_ungraded_excluded"].split("|"))), ", ".join(pend.assessment_id) or "none")
    c.check("'coming up' matches grades.csv", set(up.assessment_id) == set(filter(None, g["items_not_due"].split("|"))), ", ".join(up.assessment_id))
    return c.report()


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
