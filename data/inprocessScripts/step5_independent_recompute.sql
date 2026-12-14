-- STEP 5 - Independent recompute of every grade, in SQL, written from syllabus.md.
-- It shares no code with the Python pipeline (steps 2-4). It only reads the raw tables.
-- Runs on DuckDB. Statements are separated by semicolons at the end of a line.
-- Syllabus rules are quoted in the comments next to the SQL that implements them.

-- 0. Normalise column types. Works whether a column is stored as text or as a typed value,
--    and turns blank strings into NULL.
CREATE OR REPLACE TEMP VIEW n_resp AS
SELECT response_id, student_id, question_id,
       CAST(submitted_at AS TIMESTAMP) AS submitted_at,
       TRY_CAST(NULLIF(CAST(score AS VARCHAR), '') AS DOUBLE) AS score,
       TRY_CAST(NULLIF(CAST(graded_at AS VARCHAR), '') AS TIMESTAMP) AS graded_at
FROM responses;

CREATE OR REPLACE TEMP VIEW n_subs AS
SELECT submission_id, student_id, assessment_id,
       CAST(submitted_at AS TIMESTAMP) AS submitted_at,
       TRY_CAST(NULLIF(CAST(score AS VARCHAR), '') AS DOUBLE) AS score
FROM assignment_submissions;

CREATE OR REPLACE TEMP VIEW n_asm AS
SELECT assessment_id, category, CAST(due_at AS TIMESTAMP) AS due_at,
       CAST(points_possible AS DOUBLE) AS points_possible
FROM assessments;

CREATE OR REPLACE TEMP VIEW n_q AS
SELECT question_id, assessment_id FROM questions;

CREATE OR REPLACE TEMP VIEW n_enr AS
SELECT student_id, section, status FROM enrollments;

-- 1. "If something was regraded, use the most recent score."
--    One row per (student, question): graded rows first, then the latest graded_at.
CREATE OR REPLACE TEMP VIEW v_latest AS
SELECT * EXCLUDE (rn) FROM (
    SELECT r.*, ROW_NUMBER() OVER (
               PARTITION BY student_id, question_id
               ORDER BY (score IS NOT NULL) DESC, graded_at DESC NULLS LAST) AS rn
    FROM n_resp r)
WHERE rn = 1;

-- 2. "For a quiz or the midterm, the item's score is the sum of its question scores."
--    n_graded < n_q means some part is not graded yet. Assignments are one whole item.
CREATE OR REPLACE TEMP VIEW v_submitted AS
SELECT l.student_id, q.assessment_id, MIN(l.submitted_at) AS submitted_at,
       COUNT(*) AS n_q, COUNT(l.score) AS n_graded, SUM(l.score) AS raw
FROM v_latest l JOIN n_q q USING (question_id)
GROUP BY l.student_id, q.assessment_id
UNION ALL
SELECT student_id, assessment_id, submitted_at, 1,
       CASE WHEN score IS NULL THEN 0 ELSE 1 END, score
FROM n_subs;

-- 3. Every active student x every assessment ("Students who dropped the course don't get a grade").
CREATE OR REPLACE TEMP VIEW v_grid AS
SELECT e.student_id, e.section, a.assessment_id, a.category, a.due_at, a.points_possible
FROM n_enr e CROSS JOIN n_asm a
WHERE e.status = 'active';

-- 4. Status and lateness.
--    Not graded yet -> left out. Due date passed and nothing submitted -> 0. Not due yet -> not counted.
--    "Any part of a day counts as a full day, so 1 minute late is 1 day late."
CREATE OR REPLACE TEMP VIEW v_items AS
SELECT g.*, s.submitted_at, s.raw,
       CASE WHEN g.due_at > TIMESTAMP '2026-11-20 12:00:00' THEN 'not_due'
            WHEN s.student_id IS NULL                        THEN 'missing_zero'
            WHEN s.n_graded < s.n_q                          THEN 'ungraded_excluded'
            ELSE 'counts' END AS status,
       CASE WHEN s.submitted_at > g.due_at
            THEN CEIL(date_diff('second', g.due_at, s.submitted_at) / 86400.0)
            ELSE 0 END AS days_late
FROM v_grid g
LEFT JOIN v_submitted s ON s.student_id = g.student_id AND s.assessment_id = g.assessment_id;

-- 5. "Take off 10% of the item's possible points per day late, up to 50%."
--    Points earned after the penalty (never below 0). Missing work is 0.
CREATE OR REPLACE TEMP VIEW v_scored AS
SELECT *,
       CASE status
            WHEN 'counts'       THEN GREATEST(0, raw - LEAST(days_late, 5) * 0.10 * points_possible)
            WHEN 'missing_zero' THEN 0.0
       END AS earned
FROM v_items;

-- 6. "Drop the lowest quiz, by percentage, from the quizzes that count, if at least 2 count."
--    Ties go to the earlier due date.
CREATE OR REPLACE TEMP VIEW v_quiz_rank AS
SELECT student_id, assessment_id,
       ROW_NUMBER() OVER (PARTITION BY student_id ORDER BY earned / points_possible, due_at) AS rn,
       COUNT(*)     OVER (PARTITION BY student_id) AS n_quizzes
FROM v_scored
WHERE category = 'quiz' AND earned IS NOT NULL;

CREATE OR REPLACE TEMP VIEW v_final_items AS
SELECT s.*, r.rn, r.n_quizzes,
       CASE WHEN s.earned IS NULL AND s.status = 'ungraded_excluded' THEN 'excluded_ungraded'
            WHEN s.earned IS NULL                                    THEN 'not_due'
            WHEN s.category = 'quiz' AND r.rn = 1 AND r.n_quizzes >= 2 THEN 'dropped_lowest_quiz'
            ELSE 'counted' END AS role
FROM v_scored s
LEFT JOIN v_quiz_rank r ON r.student_id = s.student_id AND r.assessment_id = s.assessment_id;

-- 7. "Category score: points earned divided by points possible, over the items that count."
CREATE OR REPLACE TEMP VIEW v_category AS
SELECT student_id, category, SUM(earned) AS earned, SUM(points_possible) AS possible
FROM v_final_items
WHERE role = 'counted'
GROUP BY student_id, category;

-- 8. "Weighted average of the category scores (quizzes 30, assignments 40, midterm 30).
--     If a category has nothing that counts yet, leave it out and scale the other weights up to 100%."
CREATE OR REPLACE TEMP VIEW v_grades AS
SELECT student_id,
       100 * SUM(w * earned / possible) / SUM(w)                          AS grade_sql,
       100 * MAX(CASE WHEN category = 'quiz'       THEN earned / possible END) AS quiz_pct_sql,
       100 * MAX(CASE WHEN category = 'assignment' THEN earned / possible END) AS assignment_pct_sql,
       100 * MAX(CASE WHEN category = 'midterm'    THEN earned / possible END) AS midterm_pct_sql,
       SUM(w) AS weight_present
FROM (SELECT c.*, CASE category WHEN 'quiz' THEN 0.30 WHEN 'assignment' THEN 0.40 ELSE 0.30 END AS w
      FROM v_category c
      WHERE possible > 0)
GROUP BY student_id;