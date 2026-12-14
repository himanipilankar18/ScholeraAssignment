# REPORT: CS 115 gradebook (export 2026-11-20 12:00 UTC)

Video link: [Google Drive Folder](https://drive.google.com/drive/folders/1NxfcptuIisLWGgjIhJpmEw0dLYjq3577?usp=sharing)

Result: 49 grades in `grades.csv` (min 52.30, median 76.10, mean 76.90, max 99.40); the 3 dropped students have a blank grade. Rules and their basis ([Syllabus] or [My call]) are in `assumptions.md`; method in `plan.md`. Source data was never edited; every correction is in code.

## 1. Data problems and what each one changes

| ID | Problem | Handling | Effect on the numbers |
|---|---|---|---|
| D08 | `quiz3_q4` looks miskeyed: key B, but most students (and most of the top third) chose C | Graded as keyed, flagged | If key were C: 32 grades move (+2.14 / -2.14); if B or C accepted: 27 rise, up to +2.14 |
| D01 | Regrades are extra rows for the same (student, question); file order is unreliable | Latest `graded_at` wins | Summing every row would lift 5 grades (up to +2.40); ignoring regrades lowers 5 (up to 0.60); last-row-in-file changes 1 |
| D03/D04 | Midterm Q9 ungraded for 5 students; Assignment 3 ungraded for 7 | Whole item left out, weights rescaled (never 0) | Counting them as 0 would lower 12 grades, by up to 27.11 |
| D05 | 9 items due but never submitted | Count as 0; a missing quiz can be the dropped quiz | Leaving them out would raise 9 grades, up to +28.34 |
| D07 | 19 late items (cap never reached) | Penalty off earned points, before the quiz drop | Penalty changes 15 grades (up to +6.00); choosing the dropped quiz before penalties changes 1 (up to 1.50) |
| D02 | `s9001`, `s9002`: internal email, perfect assignments at exactly 23:59:00, enrolled as active | Graded and flagged (syllabus only withholds dropped students) | Rank #1 and #2; class mean 76.90 with, 76.03 without; section A 76.81 vs 75.87, B 77.06 vs 76.15 |
| D06 | 3 dropped students still have submitted work | No grade; in no average | None on other grades |
| D10/D11 | Section C has 3 students; heaps has 1 graded question and sorting 0 | C average not published; topic verdicts hedged | Privacy / evidence limits, not grading effects |
| D09 | Quiz 6 and Assignment 4 not yet due | Not counted | 98 student-item pairs shown as 'coming up' |

## 2. How I checked the grades

1. **Integrity checks on the raw tables** (`step0_preprocess.py`): keys, links, formats, score ranges, timing and regrades; the two flagged results are D02 and D08.
2. **Step checks** (steps 2 to 10): 111 automated checks, all passing. They cover row-ID reconciliation, closure of points, weights summing to 100%, and boundary tests for the late penalty.
3. **Independent recompute in SQL** (step 5), written from the syllabus text with no shared code: every grade and item status agrees.
4. **Sensitivity runs** (step 6): one change per scenario; nobody outside an affected group moves.
5. **Hand traces** of `s1004`, `s1012`, `s1007` and `s1018` back to source rows (`explanations.md`, `student_view.md`).
6. **Limit:** steps 3 to 5 share one reading of the syllabus, so a wrong reading would pass them. Step 6 shows how much each judgement call matters instead.

## 3. Decisions and what I did not do

- `quiz3_q4` is graded as keyed; only the professor can confirm the key.
- No source row was edited or re-graded; stored multiple-choice scores are used as given.
- Test accounts are graded and flagged, not excluded; class-level numbers are shown both ways.
- 'Struggling' and 'needs help' are defined at the top of `professor_view.md`.
- Topic evidence uses quizzes and the midterm only; assignments carry no topic labels.
- The named top 10 was declined; see `reply_to_professor.md`. No UI or charts, as requested.

## 4. What I would do next

- Get the `quiz3_q4` key confirmed and rerun.
- Add one `run_all.py` so the whole pipeline reruns from a clean clone.
- Add unit tests for the late-penalty and drop-lowest rules.

