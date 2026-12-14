"""Step 0: data understanding and preprocessing.

Reads the raw CSVs (read-only), runs integrity checks, and writes
  data_profile.md   - what the data is and which checks passed
  data_issues.csv   - register of every data problem found, with an ID

Every number in the output is computed here; nothing is typed by hand.
"""
import os
import re
import math
import pandas as pd

DATA = os.environ.get("GB_DATA", r"D:\scholera assignment\data-engineering-take-home\data\CSVS")
OUT = os.environ.get("GB_OUT", r"D:\scholera assignment\data-engineering-take-home\data\inprocessOutputs")
os.makedirs(OUT, exist_ok=True)   # the script writes here, so make sure it exists
EXPORT = pd.Timestamp("2026-11-20 12:00:00")
TS = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
NAMES = ["students", "enrollments", "assessments", "questions",
         "responses", "assignment_submissions", "regrades"]
T = {n: pd.read_csv(f"{DATA}/{n}.csv", dtype=str, keep_default_na=False) for n in NAMES}
NCOLS = {n: len(T[n].columns) for n in NAMES}   # before any helper columns are added
s, e, a, q, r, sub, rg = (T[n] for n in NAMES)
ts = lambda x: pd.to_datetime(x.replace("", None))
num = lambda x: pd.to_numeric(x.replace("", None))

checks = []          # (group, check, result, ok)
def chk(group, name, result, ok):
    checks.append((group, name, str(result), bool(ok)))

# ---------- 1. keys and nulls ----------
for n, k in [("students", "student_id"), ("enrollments", "student_id"), ("assessments", "assessment_id"),
             ("questions", "question_id"), ("responses", "response_id"),
             ("assignment_submissions", "submission_id"), ("regrades", "regrade_id")]:
    d = T[n]
    chk("Keys", f"{n}.{k} unique and non-blank", f"{len(d)} rows, {d[k].nunique()} unique", d[k].is_unique and (d[k] != "").all())
chk("Keys", "assignment_submissions: one row per (student, assessment)", f"{sub.duplicated(['student_id','assessment_id']).sum()} duplicates", not sub.duplicated(["student_id", "assessment_id"]).any())
chk("Keys", "students: names unique, emails unique", f"{s.name.nunique()} / {s.email.nunique()} of {len(s)}", s.name.is_unique and s.email.is_unique)

# ---------- 2. referential integrity ----------
ref = lambda x, y: int((~x.isin(y)).sum())
chk("Links", "responses.student_id in students", f"{ref(r.student_id, s.student_id)} orphans", ref(r.student_id, s.student_id) == 0)
chk("Links", "responses.question_id in questions", f"{ref(r.question_id, q.question_id)} orphans", ref(r.question_id, q.question_id) == 0)
chk("Links", "assignment_submissions.student_id in students", f"{ref(sub.student_id, s.student_id)} orphans", ref(sub.student_id, s.student_id) == 0)
chk("Links", "assignment_submissions.assessment_id in assessments", f"{ref(sub.assessment_id, a.assessment_id)} orphans", ref(sub.assessment_id, a.assessment_id) == 0)
chk("Links", "assignment_submissions point only at assignments", "ok" if set(sub.assessment_id) <= set(a[a.category == 'assignment'].assessment_id) else "bad", set(sub.assessment_id) <= set(a[a.category == 'assignment'].assessment_id))
chk("Links", "questions point only at quizzes/midterm", "ok" if set(q.assessment_id) <= set(a[a.category != 'assignment'].assessment_id) else "bad", set(q.assessment_id) <= set(a[a.category != 'assignment'].assessment_id))
chk("Links", "enrollments.student_id in students (and vice versa)", f"{ref(e.student_id, s.student_id)} / {ref(s.student_id, e.student_id)} orphans", ref(e.student_id, s.student_id) == 0 and ref(s.student_id, e.student_id) == 0)
chk("Links", "regrades.student_id / question_id exist", f"{ref(rg.student_id, s.student_id)} / {ref(rg.question_id, q.question_id)} orphans", ref(rg.student_id, s.student_id) == 0 and ref(rg.question_id, q.question_id) == 0)

# ---------- 3. formats and domains ----------
tcols = [("enrollments", "enrolled_at"), ("enrollments", "dropped_at"), ("assessments", "due_at"),
         ("responses", "submitted_at"), ("responses", "graded_at"), ("assignment_submissions", "submitted_at"),
         ("assignment_submissions", "graded_at"), ("regrades", "requested_at"), ("regrades", "regraded_at")]
bad = sum(int((~T[n][c][T[n][c] != ""].str.match(TS)).sum()) for n, c in tcols)
chk("Formats", "all timestamps are 'YYYY-MM-DD HH:MM:SS' (no mixed formats or zones)", f"{bad} malformed", bad == 0)
chk("Formats", "category in {quiz, assignment, midterm}", sorted(a.category.unique()), set(a.category) <= {"quiz", "assignment", "midterm"})
chk("Formats", "enrollment status in {active, dropped}; section in {A,B,C}", f"{sorted(e.status.unique())} / {sorted(e.section.unique())}", set(e.status) <= {"active", "dropped"} and set(e.section) <= set("ABC"))
chk("Formats", "single course_id", sorted(e.course_id.unique()), e.course_id.nunique() == 1)
mcq = q[q.kind == "multiple_choice"]; wq = q[q.kind == "written"]
chk("Formats", "multiple-choice questions have keys A-D; written have none", f"{len(mcq)} MC, {len(wq)} written", mcq.answer_key.isin(list("ABCD")).all() and (wq.answer_key == "").all())
rj = r.merge(q[["question_id", "kind"]], on="question_id")
chk("Formats", "MC answers in A-D; written answers are '(written answer)'", "ok" if rj[rj.kind == "multiple_choice"].answer.isin(list("ABCD")).all() and (rj[rj.kind == "written"].answer == "(written answer)").all() else "bad",
    rj[rj.kind == "multiple_choice"].answer.isin(list("ABCD")).all() and (rj[rj.kind == "written"].answer == "(written answer)").all())
dom_odd = s[~s.email.str.endswith("@students.northfield.edu")]
chk("Formats", "all emails on the student domain", f"{len(dom_odd)} off-domain: {', '.join(dom_odd.student_id)}", len(dom_odd) == 0)

# ---------- 4. internal consistency ----------
qp = q.assign(points=q.points.astype(float)).groupby("assessment_id").points.sum()
am = a.set_index("assessment_id").points_possible.astype(float)
mism = [i for i in qp.index if qp[i] != am[i]]
chk("Consistency", "sum of question points = points_possible for every quiz/midterm", f"{len(mism)} mismatches", not mism)
rq = r.merge(q[["question_id", "points", "answer_key", "kind", "assessment_id"]], on="question_id")
rq["points"] = rq.points.astype(float); rq["sc"] = num(rq.score)
g = rq[rq.sc.notna()]
chk("Consistency", "response scores within 0..question points", f"{int(((g.sc < 0) | (g.sc > g.points)).sum())} out of range", not ((g.sc < 0) | (g.sc > g.points)).any())
chk("Consistency", "scores are whole numbers", f"{int((g.sc % 1 != 0).sum())} fractional", not (g.sc % 1 != 0).any())
m = g[g.kind == "multiple_choice"]
dis = int((m.sc != (m.answer == m.answer_key) * m.points).sum())
chk("Consistency", "MC stored score = (answer == key) x points", f"{dis} disagreements", dis == 0)
hs = sub.merge(a[["assessment_id", "points_possible"]], on="assessment_id"); hs["sc"] = num(hs.score); hs["pp"] = hs.points_possible.astype(float)
chk("Consistency", "assignment scores within 0..points_possible", f"{int(((hs.sc < 0) | (hs.sc > hs.pp)).sum())} out of range", not ((hs.sc < 0) | (hs.sc > hs.pp)).any())
chk("Consistency", "score blank <=> graded_at blank (responses, submissions)", f"{int(((r.score == '') != (r.graded_at == '')).sum())} / {int(((sub.score == '') != (sub.graded_at == '')).sum())} mismatches",
    not ((r.score == "") != (r.graded_at == "")).any() and not ((sub.score == "") != (sub.graded_at == "")).any())
ee = e.copy(); ee["has_drop"] = ee.dropped_at != ""
chk("Consistency", "dropped_at is set exactly when status = dropped", f"{int((ee.has_drop != (ee.status == 'dropped')).sum())} mismatches", not (ee.has_drop != (ee.status == "dropped")).any())

# ---------- 5. timing ----------
r["sa"], r["ga"] = ts(r.submitted_at), ts(r.graded_at); sub["sa"], sub["ga"] = ts(sub.submitted_at), ts(sub.graded_at)
chk("Timing", "no submission after the export time", f"{int((r.sa > EXPORT).sum())} + {int((sub.sa > EXPORT).sum())}", not (r.sa > EXPORT).any() and not (sub.sa > EXPORT).any())
chk("Timing", "nothing graded after the export time", f"{int((r.ga > EXPORT).sum())} + {int((sub.ga > EXPORT).sum())}", not (r.ga > EXPORT).any() and not (sub.ga > EXPORT).any())
chk("Timing", "nothing graded before it was submitted", f"{int((r.ga < r.sa).sum())} + {int((sub.ga < sub.sa).sum())}", not (r.ga < r.sa).any() and not (sub.ga < sub.sa).any())
enr = e.assign(enrolled=ts(e.enrolled_at), dropped=ts(e.dropped_at)).set_index("student_id")
pre = int((r.sa < r.student_id.map(enr.enrolled)).sum() + (sub.sa < sub.student_id.map(enr.enrolled)).sum())
chk("Timing", "no submission before the student's enrollment", f"{pre} early", pre == 0)
post = int((r.sa > r.student_id.map(enr.dropped)).sum() + (sub.sa > sub.student_id.map(enr.dropped)).sum())
chk("Timing", "no submission after the student's drop date", f"{post} late", post == 0)
r2 = r.merge(q[["question_id", "assessment_id"]], on="question_id")
sit = r2.groupby(["student_id", "assessment_id"]).agg(n=("question_id", "nunique"), t=("submitted_at", "nunique")).reset_index().merge(q.groupby("assessment_id").size().rename("nq").reset_index(), on="assessment_id")
chk("Timing", "each sitting has one shared submitted_at", f"{int((sit.t > 1).sum())} sittings with several", not (sit.t > 1).any())
chk("Timing", "each sitting answers every question", f"{len(sit)} sittings, {int((sit.n < sit.nq).sum())} incomplete", not (sit.n < sit.nq).any())

# ---------- 6. responses: duplicates and regrades ----------
dup = r[r.duplicated(["student_id", "question_id"], keep=False)]
dp = dup.groupby(["student_id", "question_id"]).size()
chk("Regrades", "duplicate (student, question) rows are exactly the regrades", f"{len(dp)} pairs / {len(dup)} rows vs {len(rg)} regrade log entries", set(dp.index) == set(zip(rg.student_id, rg.question_id)) and (dp == 2).all())
orig = r.sort_values("ga").groupby(["student_id", "question_id"]).head(1).set_index(["student_id", "question_id"]).score
latest = r.sort_values("ga").groupby(["student_id", "question_id"]).tail(1).set_index(["student_id", "question_id"]).score
okr = all(orig[(x.student_id, x.question_id)] == x.old_score and latest[(x.student_id, x.question_id)] == x.new_score for x in rg.itertuples())
chk("Regrades", "earliest row = regrades.old_score and latest row = regrades.new_score", f"{len(rg)} of {len(rg)} match" if okr else "mismatch", okr)
chk("Regrades", "INFO: file order is unreliable (regraded row is not always last)", f"{sum(1 for k, gdf in dup.groupby(['student_id','question_id']) if gdf.index[-1] != gdf.sort_values('ga').index[-1])} of {len(dp)} pairs have the older row last", True)

# ---------- 7. population ----------
test = s[s.email.str.endswith("@scholera-inc.com")].student_id.tolist()
dropped = e[e.status == "dropped"].student_id.tolist()
pop = e[e.status == "active"]   # A1: all active students are graded (A2: test-like accounts included, flagged)
sec = pop.section.value_counts().sort_index().to_dict()

# ---------- 8. work status preview ----------
due = a[ts(a.due_at) <= EXPORT].assessment_id.tolist(); fut = a[ts(a.due_at) > EXPORT].assessment_id.tolist()
have = set(zip(r2.student_id, r2.assessment_id)) | set(zip(sub.student_id, sub.assessment_id))
missing = [(st, x) for st in pop.student_id for x in due if (st, x) not in have]
ung_r = r2[(r2.score == "") & r2.student_id.isin(pop.student_id)].groupby(["student_id", "assessment_id"]).size().reset_index()
ung_h = sub[(sub.score == "") & sub.student_id.isin(pop.student_id)]
# late items (real students)
late = []
for st, aid, tt in list(r2.groupby(["student_id", "assessment_id"]).sa.min().reset_index().itertuples(index=False)) + [(x.student_id, x.assessment_id, x.sa) for x in sub.itertuples()]:
    if st in set(pop.student_id):
        d = (tt - ts(a.set_index("assessment_id").due_at)[aid]).total_seconds()
        if d > 0: late.append((st, aid, math.ceil(d / 86400)))
late_df = pd.DataFrame(late, columns=["student_id", "assessment_id", "days_late"])

# ---------- 9. course design signals ----------
rr = r.merge(q[["question_id", "topic", "kind", "answer_key"]], on="question_id")
rr = rr[rr.student_id.isin(pop.student_id) & (rr.score != "")].copy(); rr["sc"] = num(rr.score)
rr = rr.merge(q[["question_id", "points"]], on="question_id"); rr["pct"] = rr.sc / rr.points.astype(float)
mc_ = rr[rr.kind == "multiple_choice"]
modal = mc_.groupby("question_id").answer.agg(lambda x: x.value_counts().index[0]); mshare = mc_.groupby("question_id").answer.agg(lambda x: x.value_counts().iloc[0] / len(x))
key = q.set_index("question_id").answer_key
suspect = [(i, key[i], modal[i], mshare[i]) for i in modal.index if modal[i] != key[i]]
chk("Course design", "most common student answer equals the key (key sanity)", f"{len(suspect)} questions fail: " + ", ".join(f"{i} key={k} but {m} chosen by {sh:.0%}" for i, k, m, sh in suspect), not suspect)
topic_n = rr.groupby("topic").question_id.nunique().to_dict()
all_topics = sorted(q.topic.unique())

# ---------- issue register ----------
tm = len(dup)
issues = [
    ("D01", "responses", "Regrades are stored as an extra response row for the same (student, question); file order is not chronological.", f"{len(dp)} pairs / {tm} rows; {len(set(dp.index))} students", "Keep the graded row with the latest graded_at (assumption B2). Summing all rows overstates midterms.", "Step 6: double-count vs correct"),
    ("D02", "students/enrollments", "Two accounts look like test/staff accounts (off-domain email; perfect assignments at exactly 23:59:00) but are enrolled as active students.", f"{len(test)} accounts: {', '.join(test)}", "Graded like everyone else and flagged is_test_account (A2). Class-level numbers shown with and without them.", "Step 6: class averages and ranking with vs without"),
    ("D03", "responses", "Midterm Q9 (written) has no score for some sittings.", f"{int((ung_r.assessment_id == 'midterm').sum())} students: {', '.join(ung_r[ung_r.assessment_id == 'midterm'].student_id)}", "Whole midterm excluded; weights rescaled (D2).", "Step 6: excluded vs counted as 0"),
    ("D04", "assignment_submissions", "Assignment 3 submissions with no score.", f"{len(ung_h)} students: {', '.join(ung_h.student_id)}", "Excluded, not 0 (D2).", "Step 6: excluded vs counted as 0"),
    ("D05", "responses/submissions", "Work due before the export with no submission.", f"{len(missing)} items: " + ", ".join(f"{st}/{x}" for st, x in missing), "Counts as 0 (D1); a missing quiz can be the dropped quiz (E1).", "Step 6: 0 vs excluded"),
    ("D06", "enrollments", "Dropped students still have submitted work (all before their drop dates).", f"{len(dropped)} students: {', '.join(dropped)}", "No grade (A1); not in section averages.", "n/a (blank grade)"),
    ("D07", "submissions", "Late submissions (quizzes and assignments); the 50% cap is never reached.", f"{len(late_df)} items; max {late_df.days_late.max()} days late", "Penalty per syllabus (C1-C4).", "Step 3: per-item penalty"),
    ("D08", "questions", "Answer key looks wrong: " + "; ".join(f"{i} key={k} but {m} chosen by {sh:.0%}" for i, k, m, sh in suspect), f"{len(suspect)} question(s)", "Graded as keyed; flagged to professor (F1).", "Step 6: key flipped sensitivity"),
    ("D09", "assessments", "Assessments not yet due at export; no submissions exist.", ", ".join(fut), "Not counted (D3); shown as 'coming up'.", "n/a"),
    ("D10", "enrollments", "Section C is tiny, so its average could identify students.", f"{sec.get('C')} students", "Flagged in the reply to the professor.", "n/a"),
    ("D11", "questions", "Thin topic evidence: topics with few graded questions as of export.", "; ".join(f"{t}: {topic_n.get(t, 0)} graded question(s)" for t in all_topics if topic_n.get(t, 0) <= 2), "Topic claims for these are hedged in the student and professor pages.", "n/a"),
]
idf = pd.DataFrame(issues, columns=["issue_id", "table", "description", "rows_affected", "handling", "effect_to_measure"])
idf.to_csv(f"{OUT}/data_issues.csv", index=False)

# ---------- write data_profile.md ----------
L = ["# CS 115 data profile (Step 0)", "",
     f"Generated by `preprocess.py` from the raw CSVs. Export time: **{EXPORT} UTC**. Source files are never edited.", "",
     "## 1. What is in the data", "",
     "| Table | Rows | Columns | Role |", "|---|---|---|---|"]
roles = {"students": "accounts", "enrollments": "section, status, drop date", "assessments": "quizzes, assignments, midterm",
         "questions": "quiz/midterm questions with topic and key", "responses": "one row per answered question",
         "assignment_submissions": "one row per submitted assignment", "regrades": "log of regrades"}
for n in NAMES: L.append(f"| {n} | {len(T[n])} | {NCOLS[n]} | {roles[n]} |")
L += ["", f"Timeline: {len(due)} assessments are due before the export ({', '.join(due)}); {len(fut)} are not yet due ({', '.join(fut)}).", "",
      "## 2. Who gets graded", "",
      f"- {len(s)} accounts: {len(e)} enrollments ({(e.status=='active').sum()} active, {len(dropped)} dropped).",
      f"- Dropped (no grade): {', '.join(dropped)}.",
      f"- Test-like accounts (flagged `is_test_account`, still graded): {', '.join(test)}.",
      f"- **Graded population: {len(pop)}** (Section A {sec.get('A')}, B {sec.get('B')}, C {sec.get('C')}).", "",
      "## 3. Integrity checks", "", "| Group | Check | Result | |", "|---|---|---|---|"]
for grp, nm, res, ok in checks: L.append(f"| {grp} | {nm} | {res} | {'PASS' if ok else '**FLAG**'} |")
npass = sum(c[3] for c in checks)
L += ["", f"{npass} of {len(checks)} checks pass; the {len(checks)-npass} flagged are data findings, listed in the register below.", "",
      "## 4. Derived layer (what preprocessing builds, without touching the source)", "",
      "| Derived view | How | Used for |", "|---|---|---|",
      "| Resolved responses | one row per (student, question); latest `graded_at` wins (B2) | item scores |",
      "| Sittings | responses grouped by (student, quiz/midterm); one shared `submitted_at` | lateness |",
      "| Population | all active students; test-like accounts flagged, not removed (A1, A2) | who gets a grade |",
      "| Item table (`items.csv`) | population x assessments, with status and source IDs | all grading steps |", "",
      "Preprocessing never changes, deletes or re-grades a source row.", "",
      "## 5. Data issue register", "", "Full detail in `data_issues.csv`. Each issue has an ID that later steps cite.", "",
      "| ID | Where | Issue | Rows affected | Handling | Effect measured in |", "|---|---|---|---|---|---|"]
for x in issues: L.append(f"| {x[0]} | {x[1]} | {x[2]} | {x[3]} | {x[4]} | {x[5]} |")
open(f"{OUT}/data_profile.md", "w").write("\n".join(L) + "\n")
print(f"checks: {npass}/{len(checks)} pass; issues: {len(issues)}")
for c in checks:
    if not c[3]: print("FLAG:", c[0], "|", c[1], "|", c[2])