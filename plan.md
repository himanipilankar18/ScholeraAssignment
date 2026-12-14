# Scholera take-home: plan and method

How the gradebook for **CS 115 (Fall 2026)** is built, checked and written up. Written as we go: Phase A is done and verified; Phases B and C are planned and not started.

## 1. The task and what is being judged

Turn one course export (taken **2026-11-20 12:00 UTC**) into grades that are right and can be explained, a page for one student, and a page for the professor. The brief says there is no single right answer and that **how the work is checked matters more than speed**.

| Deliverable | What it demonstrates |
|---|---|
| `grades.csv` | The syllabus applied exactly, with an audit trail from any grade back to source rows |
| `explanations.md` (s1004, s1012, s1007) | Plain-language explanation of three tricky grades |
| `student_view.md` (s1018) | Topic-level gaps with evidence, what is waiting to be graded, what is coming up |
| `professor_view.md` | Struggling topics, problems in the course itself, students who need help, with written definitions |
| `reply_to_professor.md` | Handling a privacy-sensitive request (named top 10) and a small-group trap (section averages) |
| Problems list | Every data problem found and how each changes the numbers |

Working principles: never edit source data; every correction lives in code and is reported; every number in a write-up must trace to a file; where the syllabus is silent, choose, write it down, and measure what the choice changes.

## 2. Repository layout

```
data-engineering-take-home/
  PLAN.md                         this file
  assumptions.md                  the rules, each tagged [Syllabus] or [My call]
  preprocess.py                   Step 0: profile + integrity checks
  grades.csv                      FINAL deliverable (written by step 4)
  data/
    CSVS/                         raw exports, read-only
    inprocessScripts/             step2_..., step3_..., step4_..., common.py, run_phase_a.py
    inprocessOutputs/             every intermediate output and *_checks.txt
```

Run Phase A from the repo root: `python data/inprocessScripts/run_phase_a.py` (or each step on its own). Needs Python 3 with `pandas` and `numpy`. Scripts were developed and tested on pandas 3.0; if an older pandas raises an error, report it.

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

| Step | Script | Output | Status |
|---|---|---|---|
| 0 Understand the data | `preprocess.py` | `data_profile.md`, `data_issues.csv` (11 issues, D01-D11) | Done |
| 1 Write the rules | (by hand) | `assumptions.md` | Done |
| 2 Item table | `step2_build_item_table.py` | `step2_items.csv` | Done, 13/13 checks |
| 3 Late penalty | `step3_late_penalty.py` | `step3_items_with_penalty.csv`, `step3_late_items.csv` | Done, 12/12 checks |
| 4 Grades | `step4_final_grades.py` | `step4_item_contributions.csv`, `grades.csv` | Done, 13/13 checks |
| 5 Independent recompute | `queries/step5_independent_recompute.sql` + `step5_sql_recompute.py` | `step5_sql_grades.csv`, `step5_sql_items.csv` | Done, 16/16 checks |
| 6 Sensitivity runs | `step6_sensitivity.py` | scenario grades/deltas, summary, `step6_sensitivity_report.md` | Done, 19/19 checks |
| 7-11 Writing | | the five markdown deliverables + problems list | Planned |

### Step 0: understand the data
42 checks across keys, links, formats, internal consistency, timing, regrades and course design. 40 pass; the 2 flagged are findings (two off-domain test-like accounts; `quiz3_q4` key). Output is a data profile and an issue register whose IDs (D01-D11) later steps cite.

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

Regrades: for each (student, question) keep the graded row with the latest `graded_at`; the replaced row is listed in `superseded_response_ids`.
Checks (each recomputed from raw tables by a different route): 443 submitted rows = 297 sittings + 146 submissions; all 1,877 raw IDs accounted for; missing and ungraded counts match raw; quiz/midterm raw scores equal "sum of all graded rows minus old regrade scores"; all 6 regrades match the regrade log.

### Step 3: late penalty
`days_late = ceil((submitted_at - due_at) / 24h)`; penalty = 10% of points possible per day, cap 50%; `adjusted = max(0, raw - penalty)`. Applied only to items that count; a late but ungraded item records its lateness and gets no penalty yet.
Result: 19 late items (13 assignments, 6 quizzes; 12 are 1 day, 2 are 2 days, 4 are 3 days, 1 is 4 days late). 17 penalised, 2 held back because the assignment is ungraded. The cap and the 0-floor never bind in this data.
Checks: lateness recomputed independently from raw timestamps for all 443 items; boundary test on synthetic rows (on time, +1 s, exactly 24 h, 24 h + 1 s, 6 days, floor); hand-check examples printed (e.g. s1004 quiz3: 4 days late, 10 - 4 = 6).

### Step 4: grades
1. Drop each student's lowest counting quiz by percentage, after penalties, only if they have 2+ counting quizzes.
2. Category score = earned / possible, pooled over counting items.
3. Grade = weighted average (quizzes 30, assignments 40, midterm 30); a category with nothing counting is left out and the rest rescaled.
4. Dropped students get a blank grade.

`grades.csv` has 52 rows and 28 columns: `student_id`, `grade` (2 dp), `grade_exact`, per-category earned/possible/percent/weight used, `dropped_quiz`, lists of counted / missing / ungraded / not-due items, `late_items`, `regrades_applied`, and plain-text `flags`. `step4_item_contributions.csv` gives every item's role and source IDs, so any grade traces back to rows.
Result: 49 grades, min 52.30, median 76.10, mean 76.90, max 99.40. Checks: closure of points between the item table and `grades.csv`; weights sum to 100% for everyone; the 5 students with an ungraded midterm (s1001, s1009, s1012, s1027, s1028) get weights 3/7 and 4/7; s1044's missing midterm counts as 0 out of 50; grades equal an independent weighted-average recomputation.

### Step 5: independent recompute
`queries/step5_independent_recompute.sql` rebuilds every grade from the raw tables, written from the syllabus text and sharing no code with steps 2-4. The wrapper opens `data/gradebook.duckdb` read-only (falls back to the CSVs) and compares with the Python outputs.
Result: all 49 grades agree, and so do all 539 item statuses, roles, days late and points. The grade check uses a tolerance of 1e-8 because `grades.csv` can store `grade_exact` to 8 decimals: in the first run the Python column equalled the SQL value rounded to 8 decimals for all 49 students, so the strict 1e-9 check failed on storage precision, not on logic.
What it cannot catch: a wrong reading of the syllabus, since both versions come from the same reader. Step 6 covers that.

### Step 6: sensitivity and problems list
The real Phase A functions are re-run with one change per scenario (regrade handling x3, ungraded as 0 x2, missing excluded, no late penalty, quiz3_q4 re-keyed x2, no quiz drop, drop before penalty). The baseline must reproduce `grades.csv` first.
Checks: nobody outside an affected group moves in any scenario; direction sanity (for example, removing penalties never lowers a grade).
Headline effects: summing regrade rows lifts 5 grades by up to 2.40; counting ungraded items as 0 would lower 12 grades by up to 27.11; leaving missing work out would raise 9 grades by up to 28.34; the late penalty matters for 15 grades (up to 6.00); re-keying `quiz3_q4` moves up to 32 grades by about 2.14; the two test-like accounts rank #1 and #2 and lift the class mean from 76.03 to 76.90.
`step6_sensitivity_report.md` holds the draft problems list (brief item 6) with these numbers.

### Steps 7-11 (planned): writing
- `explanations.md`: s1004 (4-day-late quiz that gets dropped, late assignment, regrade), s1012 (missing quiz 5 that is dropped, midterm waiting on grading), s1007 (to be traced from the data). Every number quoted from `step4_item_contributions.csv`.
- `student_view.md` (s1018): topic-level evidence from their responses, hedged where evidence is thin (heaps has one graded question; sorting none yet); Assignment 3 waiting on grading; quiz 6 and assignment 4 coming up.
- `professor_view.md`: definitions of "struggling" and "needs help" written down first; the `quiz3_q4` key; midterm Q9 ungraded for 5 students; Section C size.
- `reply_to_professor.md`: decline a named public top 10 (student grades are education records; offer opt-in or anonymised alternatives); give section averages with the test-like accounts shown both ways and a warning on Section C (3 students).
- Final read-through: every claim matched to a number in a file.

## 5. Decision log

| Decision | Why | Where |
|---|---|---|
| Latest `graded_at` wins for regrades | Regrades are stored as extra response rows; file order is wrong for 1 of 6 pairs | A/B2, step 2 |
| `s9001`, `s9002` are **graded and flagged**, not excluded | The syllabus only withholds grades from dropped students; excluding them was an unsupported guess. The flag `is_test_account` lets class-level numbers be shown both ways | A2, step 6 |
| Dropped students appear in the item table as `dropped_student` | Lets every raw row be reconciled (443 = 297 + 146) | step 2 |
| Penalty before the quiz drop | Syllabus order; it is why s1004's 4-day-late 10/10 quiz (6/10 after penalty) is the one dropped | step 4 |
| Ungraded = left out, never 0; missing = 0 | Syllabus rules 3 and 4 | step 2 |
| Penalty in whole tenths, not `0.1 * days` | Avoids float noise like 0.30000000000000004 | step 3 |
| `quiz3_q4` graded as keyed, flagged | Cannot prove the key is wrong; only the professor can confirm | F1 |
| Step 5/6 tolerance 1e-8 (not 1e-9) | `grades.csv` may store `grade_exact` to 8 decimals; evidence: Python value == SQL value rounded to 8 dp for all 49. The 2-decimal grade is still compared exactly | step 5, 6 |
| Step 6 'could be affected' groups use graded students only | A first version counted dropped students' answers, inflating 'of 49 / of 40' to 'of 46 / of 38' | step 6 |

## 6. Open items
- Definitions of "struggling" and "needs help" (to be written at the start of Step 9).
- Confirmation from the professor of the `quiz3_q4` key.
- `assumptions.md` A1 should add: dropped students stay in the item table, marked `dropped_student`, with no grade.