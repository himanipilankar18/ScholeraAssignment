# CS 115 gradebook: rules and assumptions

Export time: **2026-11-20 12:00 UTC**. All timestamps are UTC. Source data is never edited; every correction below is applied in code and reported.

Verification of these rules is recorded step by step in `checks.md`.

Legend: **[Syllabus]** = stated in the syllabus. **[My call]** = the syllabus is silent, so I chose and will measure the effect.

## A. Who gets a grade

| # | Rule | Basis |
|---|---|---|
| A1 | Students with `status = dropped` (s1100, s1101, s1102) get a **blank** grade, not 0. | [Syllabus] |
| A2 | `s9001` (Test Student) and `s9002` (Sandbox TA) are **active students with real submissions, so they are graded like everyone else**.But They are *flagged* (`is_test_account = true`, from their `@scholera-inc.com` email) and the evidence is kept in the issue register (D02), but nothing is excluded. Their effect on class-level numbers (section averages, rankings) is measured in the sensitivity step. | [Syllabus] (only dropped students are ungraded); flag is [My call] |
| A3 | That gives **49 graded students**: 25 in A, 21 in B, 3 in C. | Derived |

## B. Scoring an item

| # | Rule | Basis |
|---|---|---|
| B1 | A quiz or midterm score = sum of its question scores. An assignment score = its submission `score`. | [Syllabus] |
| B2 | **Regrades:** for each (student, question), use the response row with the latest `graded_at`. Regrades are stored as an extra response row, and the file isn't in time order, so file position is never used. The `regrades` table is used only to cross-check. | [Syllabus] ("most recent score"); mechanism [My call] |
| B3 | A blank `score` never overrides a graded row. | [My call] |
| B4 | The time of a quiz or midterm = the shared `submitted_at` of the sitting. | [Syllabus] |
| B5 | Scores stored in the data are used as given. I do not re-grade multiple choice from `answer_key`. | [My call] |

## C. Late penalty

| # | Rule | Basis |
|---|---|---|
| C1 | `days_late = ceil((submitted_at - due_at) / 24h)`. Anything at or before `due_at` is 0 days; one minute late is 1 day. | [Syllabus] |
| C2 | `penalty = min(10% x days_late, 50%) x points_possible` (so 1 point per day on a 10-point quiz, 10 per day on a 100-point assignment, 5 per day on the 50-point midterm). | [Syllabus] |
| C3 | `adjusted_score = max(0, raw_score - penalty)`. The penalty comes off earned points, floored at 0. It can't make a score negative. | [My call] |
| C4 | The penalty applies to quizzes and the midterm as well as assignments (the syllabus says "item"). 6 quizzes are late in the data. | [Syllabus] |
| C5 | A late item is penalised only once it counts. If it is ungraded, no penalty is computed yet. | Follows from D2 |

## D. Missing, ungraded and not-yet-due work

| # | Rule | Basis |
|---|---|---|
| D1 | **Missing:** `due_at <= export time` and no submission and no responses -> the item counts as **0** out of its possible points. 9 such items exist. | [Syllabus] |
| D2 | **Ungraded:** if a submission exists but any question (or the assignment) has a blank `score`, the **whole item is excluded**: not 0, not a partial sum. This affects 5 midterms (Q9) and 7 Assignment 3 submissions. | [Syllabus] |
| D3 | **Not yet due** (`due_at > export time`: Quiz 6, Assignment 4) -> not counted. | [Syllabus] |
| D4 | Late submission of a missing item can't happen: if a row exists, it's a submission. | Derived |

## E. Category and final grade

| # | Rule | Basis |
|---|---|---|
| E1 | **Drop lowest quiz:** after penalties and the missing/ungraded rules, drop one quiz, the lowest by percentage (adjusted score / points possible), only if the student has at least 2 counting quizzes. A missing-work 0 is a candidate to be dropped. | [Syllabus] |
| E2 | **Ties** for lowest: drop the earlier-due quiz. This has no effect on grades, because every quiz is worth 10 points, so tied quizzes have identical points. It only affects which one is labelled as dropped. | [My call] |
| E3 | **Category score** = sum of earned points / sum of possible points over counting items (pooled, not an average of percentages). Assignments and quizzes have equal points within a category, so they happen to coincide. | [Syllabus] |
| E4 | **Final grade** = weighted average of category scores (quizzes 30, assignments 40, midterm 30). A category with no counting items is left out and the others are rescaled to sum to 100%. If nothing counts, the grade is blank. | [Syllabus] |
| E5 | **Rounding:** full precision throughout; shown as a percentage to 2 decimals in the CSV. No letter grades (the syllabus defines none). | [My call] |

## F. Data decisions I'm deliberately not "fixing"

| # | Issue | Treatment |
|---|---|---|
| F1 | `quiz3_q4` looks miskeyed (key B; 36 of 46 chose C and all scored 0; only 8 chose B). | Graded **as keyed**. Reported to the professor. Sensitivity run: what if C were correct. |
| F2 | Midterm Q9 is ungraded for 5 students. | Midterm excluded for them (D2). Reported. |
| F3 | Section C has 3 students. | Grades computed normally; section reporting handled in the reply to the professor. |