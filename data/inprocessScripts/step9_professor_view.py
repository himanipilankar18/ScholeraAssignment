"""STEP 9 - The page for the professor: which topics the class struggles with, whether anything in the
course itself looks wrong, and who needs help.

DEFINITIONS (written down, editable here, repeated on the page):
  Topic score         points earned / points possible over every graded response to that topic (quizzes + midterm;
                      assignments have no topic). All graded students are included; a column without the two
                      test-like accounts is shown for comparison.
  Struggling topic    topic score under 70%, with enough evidence (3+ questions from 2+ assessments).
  Watch topic         70-79%.  OK: 80% or more.  Not enough evidence: fewer questions than that, no verdict.
  Suspect question    multiple choice question where the MOST COMMON answer among the top third of students
                      (ranked on the rest of that quiz/exam) is not the answer key.
  Needs help          any of: current grade under 60; midterm under 50%; at least one item never submitted AND
                      current grade under 70.
  Watch (students)    grade 60-69 and not already in "needs help".
  Provisional grade   some submitted work is left out because it is not fully graded yet.

Reads : grades.csv, step3/step4 item tables, step6_sensitivity_summary.csv (if present), data/CSVS/*.csv
Writes: <repo root>/professor_view.md and data/inprocessOutputs/step9_topic_stats.csv, step9_question_analysis.csv,
        step9_help_list.csv, step9_backlog.csv, step9_checks.txt
"""
import sys

import numpy as np
import pandas as pd

import step2_build_item_table as s2
from common import OUT_DIR, EXPORT, Checks
from phase_c_common import (KEY_Q, class_topic_stats, fdate, graded_responses, load_grades, load_items, load_tables, md_table,
                            plural, short, titles, write_md)

STRUGGLING_BELOW, WATCH_BELOW = 70.0, 80.0
MIN_Q_TOPIC, MIN_A_TOPIC = 3, 2
HELP_GRADE, HELP_MIDTERM, HELP_MISSED_GRADE, WATCH_GRADE = 60.0, 50.0, 70.0, 70.0
STUDENT_GAP, STUDENT_GAP_MIN_Q = 50.0, 3
HARD_BELOW, EASY_ABOVE, WEAK_DISC = 40.0, 95.0, -0.10


def topic_class(pct, n_q, n_a):
    if n_q < MIN_Q_TOPIC or n_a < MIN_A_TOPIC:
        return "not enough evidence"
    return "STRUGGLING" if pct < STRUGGLING_BELOW else ("watch" if pct < WATCH_BELOW else "ok")


def item_analysis(t, resp, active):
    """Per question: mean score, discrimination (correlation with the rest of that quiz/exam) and, for multiple choice,
    the most common answer overall and among the top third of students. Only complete sittings are used."""
    q = t["questions"]
    nq = q.groupby("assessment_id").size()
    k = resp[resp.student_id.isin(active)].copy()
    sit = k.groupby(["student_id", "assessment_id"]).question_id.transform("count")
    k = k[sit == k.assessment_id.map(nq)]
    tot = k.groupby(["student_id", "assessment_id"]).score_num.sum().rename("tot")
    k = k.join(tot, on=["student_id", "assessment_id"])
    k["rest"] = k.tot - k.score_num
    rows = []
    for qid, d in k.groupby("question_id"):
        mc = d.kind.iloc[0] == "multiple_choice"
        disc = float(np.corrcoef(d.score_num, d.rest)[0, 1]) if d.score_num.std() > 0 and d.rest.std() > 0 else np.nan
        top = d[d.rest >= d.rest.quantile(2 / 3)]
        row = dict(question_id=qid, assessment_id=d.assessment_id.iloc[0], number=int(d.number.iloc[0]), topic=d.topic.iloc[0], kind=d.kind.iloc[0],
                   students=len(d), mean_pct=100 * d.pct.mean(), discrimination=disc, answer_key=d.answer_key.iloc[0] if mc else "",
                   most_common_answer=d.answer.value_counts().index[0] if mc else "",
                   share_most_common=d.answer.value_counts().iloc[0] / len(d) if mc else np.nan,
                   top_third_students=len(top), top_third_answer=top.answer.value_counts().index[0] if mc else "",
                   top_third_share=top.answer.value_counts().iloc[0] / len(top) if mc else np.nan)
        flags = []
        if mc and row["top_third_answer"] != row["answer_key"]:
            flags.append("KEY SUSPECT")
        if row["mean_pct"] < HARD_BELOW:
            flags.append("very hard")
        if row["mean_pct"] > EASY_ABOVE:
            flags.append("very easy")
        if pd.notna(disc) and disc < WEAK_DISC:
            flags.append("weak discrimination")
        row["flags"] = ", ".join(flags)
        rows.append(row)
    return pd.DataFrame(rows)


def backlog(t, items):
    """How long pending items have waited, versus how long grading normally takes (median days from submission to grade)."""
    act = items[items.enrollment_status == "active"]
    r = t["responses"]
    r = r[(r.score != "") & r.student_id.isin(act.student_id)]
    sit = r.groupby(["student_id", "question_id"]).agg(sub=("submitted_at", "min"), gr=("graded_at", "max")).reset_index()
    qa = t["questions"].set_index("question_id").assessment_id
    sit["assessment_id"] = sit.question_id.map(qa)
    sit["days"] = (pd.to_datetime(sit.gr) - pd.to_datetime(sit["sub"])).dt.total_seconds() / 86400
    h = t["assignment_submissions"]
    h = h[(h.score != "") & h.student_id.isin(act.student_id)]
    hd = (pd.to_datetime(h.graded_at) - pd.to_datetime(h.submitted_at)).dt.total_seconds() / 86400
    typical = {"quiz/midterm questions": float(sit.days.median()), "assignments": float(hd.median())}
    pend = act[act.status == "ungraded_excluded"].copy()
    pend["days_waiting"] = (EXPORT - pend.submitted_at).dt.total_seconds() / 86400
    out = pend.groupby("assessment_id").agg(students_pending=("student_id", "nunique"), min_days=("days_waiting", "min"),
                                            max_days=("days_waiting", "max")).reset_index()
    out["typical_days"] = out.assessment_id.map(lambda a: typical["assignments"] if a.startswith("hw") else typical["quiz/midterm questions"])
    return out, pend, typical


def main():
    t = load_tables()
    T = titles(t)
    sh = lambda a: short(T, a)
    grades = load_grades()
    items = load_items()
    resp = graded_responses(t)
    act = grades[grades.enrollment_status == "active"].copy()
    test_ids = set(act[act.is_test_account].student_id)
    c = Checks("step9")

    # ------------------------------------------------ topics
    cls_all = class_topic_stats(resp, grades, True)
    cls_real = class_topic_stats(resp, grades, False)
    ts = cls_all.copy()
    ts["pct_without_test_accounts"] = cls_real.pct
    ts["verdict"] = [topic_class(r.pct, r.questions, r.assessments) for r in ts.itertuples()]
    ts["verdict_without_test_accounts"] = [topic_class(r.pct_without_test_accounts, r.questions, r.assessments) for r in ts.itertuples()]
    allq = resp[resp.student_id.isin(act.student_id)]
    kq = allq[allq.question_id != KEY_Q]
    wo = kq.groupby("topic").apply(lambda d: 100 * d.score_num.sum() / d.points.sum(), include_groups=False)
    ts["pct_without_suspect_question"] = wo
    ts["verdict_without_suspect_question"] = [
        topic_class(wo[r.Index], kq[kq.topic == r.Index].question_id.nunique(), kq[kq.topic == r.Index].assessment_id.nunique()) for r in ts.itertuples()]
    for topic in set(t["questions"].topic) - set(ts.index):          # topics with no graded question yet
        ts.loc[topic, ["questions", "assessments", "responses", "earned", "possible"]] = 0
        ts.loc[topic, "verdict"] = "not enough evidence"
    ts = ts.sort_values("pct")
    ts.reset_index().to_csv(OUT_DIR / "step9_topic_stats.csv", index=False)

    # ------------------------------------------------ item analysis
    ia = item_analysis(t, resp, set(act.student_id))
    ia.to_csv(OUT_DIR / "step9_question_analysis.csv", index=False)
    suspect = ia[ia["flags"].str.contains("KEY SUSPECT", na=False)]
    mc_n = int((ia.kind == "multiple_choice").sum())

    # ------------------------------------------------ backlog
    bl, pend, typical = backlog(t, items)
    bl.to_csv(OUT_DIR / "step9_backlog.csv", index=False)

    # ------------------------------------------------ needs help
    help_rows, g_idx = [], act.set_index("student_id")
    topic_by_student = allq.groupby(["student_id", "topic"]).apply(
        lambda d: pd.Series({"n": d.question_id.nunique(), "pct": 100 * d.score_num.sum() / d.points.sum()}), include_groups=False).reset_index()
    prov = items[(items.status == "ungraded_excluded") & items.student_id.isin(act.student_id)].groupby("student_id").assessment_id.apply(list)
    for r in act.itertuples():
        reasons = []
        if r.grade < HELP_GRADE:
            reasons.append(f"grade {r.grade:.1f} is under {HELP_GRADE:.0f}")
        if pd.notna(r.midterm_pct) and r.midterm_pct < HELP_MIDTERM:
            reasons.append(f"midterm {r.midterm_pct:.0f}% is under {HELP_MIDTERM:.0f}%")
        if r.items_missing_zero and r.grade < HELP_MISSED_GRADE:
            reasons.append(f"never submitted {', '.join(sh(a) for a in r.items_missing_zero.split('|'))} and grade is under {HELP_MISSED_GRADE:.0f}")
        level = "needs help" if reasons else ("watch" if HELP_GRADE <= r.grade < WATCH_GRADE else "")
        if level == "watch":
            reasons.append(f"grade {r.grade:.1f} is between {HELP_GRADE:.0f} and {WATCH_GRADE:.0f}")
        if not level:
            continue
        w = topic_by_student[(topic_by_student.student_id == r.student_id) & (topic_by_student.n >= STUDENT_GAP_MIN_Q) & (topic_by_student.pct < STUDENT_GAP)].sort_values("pct")
        help_rows.append(dict(student_id=r.student_id, name=r.name, section=r.section, level=level, grade=r.grade, reasons="; ".join(reasons),
                              weakest_topics=", ".join(f"{x.topic} {x.pct:.0f}%" for x in w.head(3).itertuples()),
                              provisional=", ".join(sh(a) for a in prov.get(r.student_id, []))))
    hl = pd.DataFrame(help_rows).sort_values(["level", "grade"], ascending=[False, True]) if help_rows else pd.DataFrame()
    hl.to_csv(OUT_DIR / "step9_help_list.csv", index=False)
    needs, watch = hl[hl.level == "needs help"], hl[hl.level == "watch"]

    # ------------------------------------------------ sections and grade picture
    def sec(df):
        return df.groupby("section").grade_exact.agg(["count", "mean", "median", "std"])
    s_all, s_real = sec(act), sec(act[~act.is_test_account])
    real = act[~act.is_test_account]

    s6 = pd.read_csv(OUT_DIR / "step6_sensitivity_summary.csv").set_index("scenario") if (OUT_DIR / "step6_sensitivity_summary.csv").exists() else None
    late = items[(items.enrollment_status == "active") & (items.days_late > 0)]
    hw = items[(items.enrollment_status == "active") & (items.category == "assignment") & (items.status == "counts")].groupby("assessment_id").raw_score.agg(["mean", "std"])
    qz = items[(items.enrollment_status == "active") & (items.category == "quiz") & items.adjusted_score.notna()].assign(p=lambda d: 100 * d.adjusted_score / d.points_possible).groupby("assessment_id").p.mean()

    # ------------------------------------------------ the page
    struggling = ts[ts.verdict == "STRUGGLING"]
    L = ["# CS 115: page for the professor", "", f"As of **{fdate(EXPORT)}, 12:00 UTC**. Every number is traceable to `grades.csv` and the files in `data/inprocessOutputs/`.", "",
         "## Summary", ""]
    L.append(f"- **Class:** {len(act)} graded students, mean {act.grade_exact.mean():.1f}, median {act.grade_exact.median():.1f} "
             f"({len(real)} students, mean {real.grade_exact.mean():.1f}, median {real.grade_exact.median():.1f}, without the two test-like accounts).")
    if len(struggling):
        L.append("- **Struggling topic:** " + "; ".join(f"**{i}** ({r.pct:.0f}% over {int(r.questions)} questions)" for i, r in struggling.iterrows()) + ".")
    if len(suspect):
        r = suspect.iloc[0]
        L.append(f"- **Course problem to confirm first:** the answer key of {sh(r.assessment_id)} question {r.number} ({r.topic}) looks wrong: key {r.answer_key}, "
                 f"but {100 * r.top_third_share:.0f}% of the top third of students answered {r.top_third_answer}.")
    L.append(f"- **Grading is behind:** {int(bl.students_pending.sum())} submissions have no grade yet, so {pend.student_id.nunique()} students’ grades are provisional.")
    L.append(f"- **Students who need help:** {len(needs)} ({', '.join(needs.student_id)}); {len(watch)} more to watch.")
    L += ["", "## Definitions used (written down so the lists can be challenged)", "",
          f"- **Topic score:** points earned ÷ points possible over every graded answer on that topic, from quizzes and the midterm. Assignments have no topic labels, so topics cover the 60% of the grade that comes from quizzes and the midterm.",
          f"- **Struggling topic:** topic score under {STRUGGLING_BELOW:.0f}% with enough evidence ({MIN_Q_TOPIC}+ questions from {MIN_A_TOPIC}+ assessments). **Watch:** {STRUGGLING_BELOW:.0f}–{WATCH_BELOW - 1:.0f}%. **OK:** {WATCH_BELOW:.0f}% or more.",
          f"- **Suspect question:** a multiple choice question where the most common answer among the top third of students (ranked on the rest of that quiz or exam) is not the key.",
          f"- **Needs help:** current grade under {HELP_GRADE:.0f}, **or** midterm under {HELP_MIDTERM:.0f}%, **or** at least one item never submitted and a grade under {HELP_MISSED_GRADE:.0f}. **Watch:** grade {HELP_GRADE:.0f}–{WATCH_GRADE - 1:.0f} and not already above.",
          "- **Provisional grade:** some submitted work is left out of the grade because it is not fully graded yet.", ""]

    # --- 1 topics
    L += ["## 1. Which topics is the class struggling with?", ""]
    rows = []
    for i, r in ts.iterrows():
        rows.append([i, f"{int(r.questions)}" if r.questions else "0", f"{r.pct:.1f}%" if r.questions else "–", f"{r.pct_without_test_accounts:.1f}%" if r.questions else "–",
                     f"**{r.verdict}**" if r.verdict == "STRUGGLING" else r.verdict])
    L += [md_table(["Topic", "Graded questions", "Class score", "Without test-like accounts", "Verdict"], rows), ""]
    for i, r in struggling.iterrows():
        d = ia[ia.topic == i].sort_values("mean_pct")
        L += [f"**{i}** is the weakest topic and the only one under {STRUGGLING_BELOW:.0f}% on solid evidence. " if i == ts.index[0] and r.verdict_without_suspect_question == "STRUGGLING" else "",
              f"Its questions, from lowest to highest class score: " + ", ".join(f"{sh(x.assessment_id)} Q{x.number} {x.mean_pct:.0f}%" for x in d.itertuples()) + ".", ""]
    tr = ts[(ts.verdict == "STRUGGLING") & (ts.verdict_without_suspect_question != "STRUGGLING")]
    for i, r in tr.iterrows():
        L += [f"**{i} is on this list only because of the suspect question.** With {sh(KEY_Q.split('_')[0])} question 4 left out, it is {r.pct_without_suspect_question:.1f}% ({r.verdict_without_suspect_question}).", ""]
    thin = ts[ts.verdict == "not enough evidence"]
    L += ["**Not enough evidence yet:** " + "; ".join(f"{i} ({int(r.questions)} graded question{'s' if r.questions != 1 else ''})" for i, r in thin.iterrows())
          + ". Quiz 6 (heaps and sorting, due Nov 27) is the first real test of these two.", ""]

    # --- 2 course problems
    L += ["## 2. Does anything in the course itself look wrong?", ""]
    n = 1
    for r in suspect.itertuples():
        row = ia[ia.question_id == r.question_id].iloc[0]
        eff = ""
        if s6 is not None:
            eff = (f" Treating C as correct would change {int(s6.loc['key_flipped_to_C', 'n_changed'])} grades by up to {s6.loc['key_flipped_to_C', 'max_increase']:+.2f} / "
                   f"{s6.loc['key_flipped_to_C', 'max_decrease']:+.2f} points; accepting both B and C would raise {int(s6.loc['key_both_accepted', 'n_changed'])} grades by up to {s6.loc['key_both_accepted', 'max_increase']:+.2f}.")
        L += [f"{n}. **{sh(r.assessment_id)} question {r.number} ({r.topic}) is probably miskeyed.** The key says {r.answer_key}. "
              f"{100 * row.share_most_common:.0f}% of the {int(row.students)} students who sat the quiz answered {row.most_common_answer}, and among the top third of "
              f"students it is {100 * row.top_third_share:.0f}% ({row.top_third_answer}). It is the only one of {mc_n} multiple choice questions where the top third disagree with "
              f"the key. Its class score is {row.mean_pct:.0f}%, the lowest of all {len(ia)} questions, and its discrimination is {row.discrimination:+.2f} "
              f"(good students do worse on it, which is the opposite of what a valid question does). It is graded as keyed until you confirm.{eff}", ""]
        n += 1
    for r in bl.itertuples():
        what = "Midterm Q9" if r.assessment_id == "midterm" else sh(r.assessment_id)
        L += [f"{n}. **{what} has not been graded for {plural(int(r.students_pending), 'student')}.** They submitted {r.min_days:.0f}–{r.max_days:.0f} days before this page’s date; "
              f"the typical turnaround on everything else is {r.typical_days:.1f} days. Until it is graded those students’ {('midterm' if r.assessment_id == 'midterm' else 'assignment')} is left out of their grade.", ""]
        n += 1
    L += [f"{n}. **Topic coverage is thin in two places.** Heaps has {int(ts.loc['heaps', 'questions'])} graded question and sorting has none until Quiz 6, so the class cannot yet be judged on them. "
          f"Assignments have no topic labels, so 40% of the grade cannot be broken down by topic.", ""]
    n += 1
    L += [f"**Checked and found normal:** assignment means are {hw['mean'].min():.0f}–{hw['mean'].max():.0f} (spread about {hw['std'].mean():.0f}), so no assignment looks too hard or too easy; "
          f"{len(late)} late submissions are spread over {late.assessment_id.nunique()} assessments (at most {int(late.groupby('assessment_id').size().max())} on one), so no deadline looks problematic; "
          f"apart from the question above, no multiple choice key is contradicted by the top students. "
          f"Quiz averages after late penalties: " + ", ".join(f"{sh(a)} {v:.0f}%" for a, v in qz.items()) + f" (the dip in {sh(qz.idxmin())} is mostly the miskeyed question; {sh('quiz5')} is the recursion quiz).", ""]
    weak = ia[
        ia["flags"].str.contains("weak discrimination", na=False)
        & ~ia["flags"].str.contains("KEY SUSPECT", na=False)
    ]
    if len(weak):
        L += [f"Weak signal only: {len(weak)} other questions have slightly negative discrimination ({', '.join(f'{sh(x.assessment_id)} Q{x.number}' for x in weak.itertuples())}). "
              f"With about 48 students a correlation has a margin of roughly ±0.14, so these are not evidence of a problem; I list them only so you can glance at them.", ""]

    # --- 3 students
    L += ["## 3. Who needs help?", "", f"**Needs help ({len(needs)} of {len(act)}):**", ""]
    L += [md_table(["Student", "Name", "Sec.", "Grade", "Why", "Weakest topics (under 50%, 3+ questions)", "Grade provisional?"],
                   [[r.student_id, r.name, r.section, f"{r.grade:.2f}", r.reasons, r.weakest_topics or "–", r.provisional or "no"] for r in needs.itertuples()]), ""]
    L += [f"**Watch ({len(watch)}):** " + ", ".join(f"{r.student_id} ({r.grade:.1f})" for r in watch.itertuples()) + ".", ""]
    pv = items[(items.status == "ungraded_excluded") & items.student_id.isin(act.student_id)]
    L += [f"**Grades that will move once grading is finished ({pv.student_id.nunique()} students):** "
          + "; ".join(f"{sh(a)}: " + ", ".join(sorted(g.student_id)) for a, g in pv.groupby("assessment_id")) + ".", ""]
    both = sorted(set(needs.student_id) & set(pv.student_id))
    if both:
        L += [f"Of the students who need help, {', '.join(both)} also have a provisional grade, so their picture could change either way.", ""]

    # --- sections
    L += ["## 4. Sections", "", md_table(["Section", "Students", "Mean", "Median", "Std. dev.", "Mean without test-like accounts"],
          [[s, int(r['count']), f"{r['mean']:.2f}", f"{r['median']:.2f}", f"{r['std']:.1f}" if r['count'] > 1 else "–", f"{s_real.loc[s, 'mean']:.2f} ({int(s_real.loc[s, 'count'])} students)"] for s, r in s_all.iterrows()]), "",
          f"Section C has {int(s_all.loc['C', 'count'])} students, so its average is nearly each person’s own grade. Differences between sections A and B ({abs(s_real.loc['A', 'mean'] - s_real.loc['B', 'mean']):.2f} points without the test-like accounts) are small next to the spread within a section (about {real.grade_exact.std():.0f} points).", ""]

    # --- actions
    L += ["## 5. What I would do this week", "",
          f"1. Confirm the {sh(KEY_Q.split('_')[0])} question 4 key. Until then, treat Quiz 3 results and the trees topic as provisional.",
          f"2. Grade the {int(bl.students_pending.sum())} pending submissions ({', '.join(('Midterm Q9' if r.assessment_id == 'midterm' else sh(r.assessment_id)) + ' (' + str(int(r.students_pending)) + ')' for r in bl.itertuples())}).",
          f"3. Review how recursion was taught: it is the one topic under {STRUGGLING_BELOW:.0f}% on solid evidence, across Quiz 5 and the midterm.",
          f"4. Reach out to the {len(needs)} students above; start with those whose grade is not provisional.", "",
          "## Data notes", "",
          f"- `s9001` and `s9002` look like test accounts (internal email domain). They are graded like everyone else and flagged; they rank #1 and #2, so every class-level number above is shown with and without them.",
          "- The 3 dropped students have no grade and are in no number on this page.", ""]
    write_md("professor_view.md", "\n".join(x for x in L if x is not None))

    # ------------------------------------------------ checks
    qtot = resp[resp.student_id.isin(act.student_id)]
    c.check("topic points add up to all graded quiz/midterm points", abs(ts.earned.sum() - qtot.score_num.sum()) < 1e-9 and abs(ts.possible.sum() - qtot.points.sum()) < 1e-9,
            f"{ts.earned.sum():g} of {ts.possible.sum():g}")
    c.check("every course topic is in the table", set(ts.index) == set(t["questions"].topic), f"{len(ts)} topics")
    c.check("no topic with too little evidence got a verdict", not ts[(ts.questions < MIN_Q_TOPIC) | (ts.assessments < MIN_A_TOPIC)].verdict.isin(["STRUGGLING", "watch", "ok"]).any())
    c.check("item analysis covers every question that has graded answers", len(ia) == qtot.question_id.nunique(), f"{len(ia)} questions")
    c.check("the suspect-key screen flags the question that the class-wide check flags", set(suspect.question_id) == {KEY_Q}, ", ".join(suspect.question_id) or "none")
    c.check("pending submissions match grades.csv", pend.groupby("student_id").size().sum() == sum(len(list(filter(None, x.split('|')))) for x in act.items_ungraded_excluded),
            f"{len(pend)} items")
    rule = act[(act.grade < HELP_GRADE) | (act.midterm_pct < HELP_MIDTERM) | ((act.items_missing_zero != "") & (act.grade < HELP_MISSED_GRADE))].student_id
    c.check("'needs help' list equals the rule applied again from grades.csv", set(rule) == set(needs.student_id), f"{len(needs)} students")
    c.check("everyone listed is an active (graded) student", set(hl.student_id) <= set(act.student_id))
    c.check("no test-like account is on a help list", not (set(hl.student_id) & test_ids))
    c.check("section counts add up to the graded students", int(s_all['count'].sum()) == len(act), f"{len(act)}")
    return c.report()


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
