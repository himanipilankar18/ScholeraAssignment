# Scholera take-home: plan and method

How the gradebook for **CS 115 (Fall 2026)** is built, checked and written up. **Status: all phases are built and checked** (Phase A grades, Phase B sensitivity, Phase C writing). What is left is the clean-up and submission list in section 6.

## 1. The task and what is being judged

Turn one course export (taken **2026-11-20 12:00 UTC**) into grades that are right and can be explained, a page for one student, and a page for the professor. The brief says there is no single right answer and that **how the work is checked matters more than speed**.

| Deliverable | Produced by | Status |
|---|---|---|
| `grades.csv` | step 4 | Done (49 grades, audit trail in 28 columns) |
| `explanations.md` (s1004, s1012, s1007) | step 7 | Done |
| `student_view.md` (s1018) | step 8 | Done |
| `professor_view.md` | step 9 | Done |
| `reply_to_professor.md` | step 10 | Done (generated) |
| Problems list (brief item 6) | `data_issues.csv`, step 6 report, `REPORT.md` section 1 | Done |
| `REPORT.md` (two pages at most) | step 11 | Done (generated) |
| Demo video (5 minutes) | by hand | Not started |

Working principles: never edit source data; every correction lives in code and is reported; every number in a write-up traces to a file; where the syllabus is silent, choose, write it down, and measure what the choice changes.

## 2. Repository layout

```
data-engineering-take-home/
  plan.md                         this file
  assumptions.md                  the rules, each tagged [Syllabus] or [My call]
  grades.csv                      FINAL (step 4)
  explanations.md                 FINAL (step 7)
  student_view.md                 FINAL (step 8)
  professor_view.md               FINAL (step 9)
  reply_to_professor.md           FINAL (step 10)
  REPORT.md                       FINAL (step 11)
  data/
    gradebook.duckdb              original, untouched
    CSVS/                         raw exports, read-only (moved from data/ in the template)
    inprocessScripts/             step0 ... step11, common.py, phase_c_common.py
    inprocessOutputs/             every intermediate output and step*_checks.txt
  queries/example.sql             from the template
```

The scripts are run from the repo root, one step at a time (there is no `run_all.py` yet; see section 6). Needs Python 3 with `pandas` and `numpy` (`duckdb` for step 5 if the `.duckdb` file is used). Developed on pandas 3.0.

## 3. The data (as profiled in Step 0)

| Table | Rows | Role |
|---|---|---|
| students / enrollments | 52 / 52 | 49 active, 3 dropped (s1100, s1101, s1102); sections A 25, B 21, C 3 |
| assessments | 11 | 6 quizzes, 4 assignments, 1 midterm; 9 due before the export, 2 not yet (quiz6, hw4) |
| questions | 40 | 36 multiple choice, 4 written |
| responses | 1,731 | answers to quiz and midterm questions (297 sittings) |
| assignment_submissions | 146 | |
| regrades | 6 | |

## 4. Pipeline

| Step | Script (in `data/inprocessScripts/`) | Main output | Status |
|---|---|---|---|
| 0 Understand the data | `step0_preprocess.py` | `data_profile.md`, `data_issues.csv` (D01-D11) | Done (42 checks, 2 are findings) |
| 1 Write the rules | by hand | `assumptions.md` | Done |
| 2 Item table | `step2_build_item_table.py` | `step2_items.csv` | Done, 13/13 checks |
| 3 Late penalty | `step3_late_penalty.py` | `step3_items_with_penalty.csv`, `step3_late_items.csv` | Done, 12/12 |
| 4 Grades | `step4_final_grades.py` | `step4_item_contributions.csv`, `grades.csv` | Done, 13/13 |
| 5 Independent recompute | `step5_independent_recompute.sql` + `step5_sql_recompute.py` | `step5_sql_grades.csv`, `step5_sql_items.csv` | Done, 16/16 |
| 6 Sensitivity runs | `step6_sensitivity.py` | scenario files, `step6_sensitivity_report.md` | Done, 19/19 |
| 7 Three explanations | `step7_explanations.py` | `explanations.md` | Done, 13/13 |
| 8 Student page | `step8_student_view.py [student_id]` | `student_view.md`, `step8_topic_evidence.csv` | Done, 8/8 |
| 9 Professor page | `step9_professor_view.py` | `professor_view.md`, topic, question, help and backlog CSVs | Done, 10/10 |
| 10 Reply to professor | `step10_reply_to_professor.py` | `reply_to_professor.md`, `step10_private_ranked_list.csv` | Done, 7/7 |
| 11 Report | `step11_report.py` | `REPORT.md` | Done, 3/3 |

Total: 111 automated checks in steps 2 to 10, all passing. Steps 7 to 11 share `phase_c_common.py`, which only reads what earlier steps wrote.

### Step 0: understand the data
42 checks across keys, links, formats, internal consistency, timing, regrades and course design. 40 pass; the 2 flagged are findings (two off-domain test-like accounts; `quiz3_q4` key). The issue register IDs (D01-D11) are cited by later steps.

### Step 1: rules (`assumptions.md`)
Each rule is tagged **[Syllabus]** or **[My call]**. Key calls: latest `graded_at` wins for regrades (file order is unreliable); penalty comes off earned points and is floored at 0; a missing quiz can be the dropped quiz; ties for the lowest quiz go to the earlier one (no effect, every quiz is 10 points); full precision internally, 2 decimals shown.

### Step 2: item table
One row per account x assessment (572 = 52 x 11). Status, first match wins:

| Status | Rule | Rows |
|---|---|---|
| `dropped_student` | enrollment dropped (A1) | 33 |
| `not_due` | due after the export (D3) | 98 |
| `missing_zero` | due, nothing submitted, counts as 0 (D1) | 9 |
| `ungraded_excluded` | submitted but any part ungraded: whole item left out, not 0 (D2) | 12 |
| `counts` | submitted and fully graded | 420 |

Regrades: for each (student, question) keep the graded row with the latest `graded_at`; the replaced row is listed in `superseded_response_ids`. Checks recompute from the raw tables by a different route: 443 submitted rows = 297 sittings + 146 submissions; all 1,877 raw IDs accounted for; all 6 regrades match the regrade log.

### Step 3: late penalty
`days_late = ceil((submitted_at - due_at) / 24h)`; penalty = 10% of points possible per day, cap 50%; `adjusted = max(0, raw - penalty)`. Applied only to items that count. 19 late items (13 assignments, 6 quizzes); 17 penalised, 2 held back because the assignment is ungraded. The cap and the 0-floor never bind. Boundary tests: on time, +1 s, exactly 24 h, 24 h + 1 s, 6 days, floor.

### Step 4: grades
1. Drop each student's lowest counting quiz by percentage, after penalties, only if they have 2+ counting quizzes.
2. Category score = earned / possible, pooled over counting items.
3. Grade = weighted average (quizzes 30, assignments 40, midterm 30); a category with nothing counting is left out and the rest rescaled.
4. Dropped students get a blank grade.

Result: 49 grades, min 52.30, median 76.10, mean 76.90, max 99.40. The 5 students with an ungraded midterm (s1001, s1009, s1012, s1027, s1028) get weights 3/7 and 4/7; s1044's missing midterm counts as 0 out of 50.

### Step 5: independent recompute
The SQL rebuilds every grade from the raw tables, written from the syllabus text and sharing no code with steps 2-4. All 49 grades and all 539 item statuses, roles, days late and points agree. Tolerance is 1e-8 because `grade_exact` can be stored to 8 decimals. It cannot catch a wrong reading of the syllabus; step 6 covers that.

A second recompute in pandas was done during the review of this work (written from the raw CSVs without reading the repo code): all 49 grades match within rounding (largest gap 0.004). Topic scores, the s1018 evidence and the `quiz3_q4` answer counts (38 of 48 chose C) were re-derived too.

### Step 6: sensitivity and problems list
The real Phase A functions are re-run with one change per scenario (regrades summed / ignored / file order, ungraded as 0, missing excluded, no late penalty, `quiz3_q4` re-keyed, no quiz drop, drop before penalty). Nobody outside an affected group moves in any scenario. Headline effects: summing regrade rows lifts 5 grades by up to 2.40; counting ungraded items as 0 would lower 12 grades by up to 27.11; leaving missing work out would raise 9 grades by up to 28.34; the late penalty matters for 15 grades (up to 6.00); re-keying `quiz3_q4` moves 32 grades by up to 2.14; the two test-like accounts rank #1 and #2 and lift the class mean from 76.03 to 76.90.

### Step 7: `explanations.md`
s1004 (73.27: a 4-day-late 10/10 quiz that becomes the dropped quiz, late assignments, a regrade), s1012 (a missing Quiz 5 that is dropped, a midterm waiting on grading), s1007. Every sentence is generated from the audit trail, and the script re-derives each grade from the numbers it prints and fails if they do not reproduce `grades.csv`.

### Step 8: `student_view.md` (s1018)
Topic evidence from every graded quiz and midterm question, including a dropped quiz. Verdict rule: **enough** = 4+ graded questions from 2+ assessments; **limited** = 2-3 questions or one assessment; fewer gets no verdict. Verdicts: gap under 50%, shaky 50-74%, solid 75%+. The page also lists what is waiting to be graded (Assignment 3) and what is coming up (Quiz 6, Assignment 4), and a what-if for the waiting item.

### Step 9: `professor_view.md`
Definitions are written at the top of the script and on the page.

| Term | Definition |
|---|---|
| Struggling topic | topic score under 70% with 3+ questions from 2+ assessments |
| Watch topic / OK | 70-79% / 80%+ |
| Suspect question | multiple choice where the most common answer among the top third (ranked on the rest of that quiz) is not the key |
| Needs help | grade under 60; or midterm under 50%; or an item never submitted and grade under 70 |
| Watch (students) | grade 60-69 and not already in "needs help" |

Findings: recursion is the weakest topic (61.9%, solid evidence); trees (69.3%) is on the list only because of `quiz3_q4` (78.1% without it); heaps (1 question) and sorting (0) have no verdict yet; 8 students need help and 7 are on watch; 12 grades will move once grading is finished.

### Step 10: `reply_to_professor.md`
Declines a named public top 10 (grades are education records; FERPA in the US needs written consent) and offers opt-in, anonymous or improvement-based alternatives. The named ranked list goes to the professor privately in `step10_private_ranked_list.csv`. The email says that the two test accounts hold #1 and #2, that two top-10 grades are provisional, that #7 and #8 are 0.01 apart, and that the order is fragile because of the `quiz3_q4` key. Section averages are shown with and without test accounts; Section C (3 students) is withheld (`MIN_GROUP = 5`). The email contains no student names (checked).

### Step 11: `REPORT.md`
Generated from `data_issues.csv`, the step 6 summaries and the check files, so effects update if a rule changes and step 6 is rerun. Contains the problems table with effects, how the grades were checked, decisions and what was not done, and next steps. Word count is checked against a limit that fits two pages.

## 5. Decision log

| Decision | Why | Where |
|---|---|---|
| Latest `graded_at` wins for regrades | Regrades are stored as extra response rows; file order is wrong for 1 of 6 pairs | A/B2, step 2 |
| `s9001`, `s9002` are **graded and flagged**, not excluded | The syllabus only withholds grades from dropped students; the flag `is_test_account` lets class-level numbers be shown both ways | A2, step 6 |
| Dropped students appear in the item table as `dropped_student` | Lets every raw row be reconciled (443 = 297 + 146) | step 2 |
| Penalty before the quiz drop | Syllabus order; it is why s1004's 4-day-late 10/10 quiz (6/10 after penalty) is the one dropped | step 4 |
| Ungraded = left out, never 0; missing = 0 | Syllabus rules 3 and 4 | step 2 |
| Penalty in whole tenths, not `0.1 * days` | Avoids float noise like 0.30000000000000004 | step 3 |
| `quiz3_q4` graded as keyed, flagged | Cannot prove the key is wrong; only the professor can confirm | F1 |
| Step 5/6 tolerance 1e-8 (not 1e-9) | `grade_exact` stored to 8 decimals; the 2-decimal grade is still compared exactly | step 5, 6 |
| Step 6 "could be affected" groups use graded students only | A first version counted dropped students' answers, inflating "of 49 / of 40" to "of 46 / of 38" | step 6 |
| No named top 10 on a public page | Education-record privacy, plus 37 students outside the list; test accounts and provisional grades are in the top 10 | step 10 |
| Group averages withheld below 5 students | Section C average is nearly each student's own grade | step 10 |
| Named list sent only to the professor, as a separate file | The instructor may see their own course's grades; the email body stays free of names | step 10 |

## 6. Open items (before submitting)

Fixes:
- `step0_preprocess.py` has a hardcoded `D:\scholera assignment\...` default path; make it relative to the repo (as the other steps are) so it runs from a clean clone.
- Add `run_all.py` (steps 0 to 11, stop on the first failed check). Until then, run the steps one by one.
- Re-run step 9: `professor_view.md` has a line "Its questions, from lowest to highest class score..." with no lead-in sentence for the trees topic.
- Make the evidence thresholds consistent: step 8 uses 4+ questions for "enough", step 9 uses 3+. Use one rule, or explain the difference on the pages.
- `assumptions.md`: F1 says "36 of 46 chose C"; the data says 38 of 48. A1 should add that dropped students stay in the item table, marked `dropped_student`, with no grade. Remove the reference to a `checks.md` that does not exist.
- The template put the CSVs in `data/`; they are now in `data/CSVS/`, so `starter.py` and `queries/example.sql` no longer find them. Note this in `REPORT.md`, or move them back.
- Rename `plan.md` to match the references in the README/report, and remove `.git/.COMMIT_EDITMSG.swp` and any tracked `__pycache__`.

Submission:
- Commit steps 7 to 11 and the three finished pages (the last commit is "Phase B done"), and push to a **public** repo with the history kept.
- Replace `[Your name]` in `reply_to_professor.md`.
- Record the demo video (5 minutes at most; order and timings as in the brief). For "one thing your AI tool got wrong", use a real example from your own work (for example the first step 6 version that counted dropped students' answers: 46 instead of 49).
- Email the repo link, `REPORT.md` and the video link to patelharshil@scholera-inc.com with the subject `Data Engineering take-home: <your name>`.

Still unresolved on the course side:
- Confirmation from the professor of the `quiz3_q4` key.
- Grading of Midterm Q9 (5 students) and Assignment 3 (7 students); these are the 12 provisional grades.