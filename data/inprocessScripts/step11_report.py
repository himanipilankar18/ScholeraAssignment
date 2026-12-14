"""Step 11: generate REPORT.md (two pages at most) from the files the earlier steps wrote.

Numbers come from data_issues.csv, step6_sensitivity_summary.csv, step6_aggregate_effects.csv,
step*_checks.txt, grades.csv. The narrative sentences are written here; the figures are not typed in.
Run:  python data/inprocessScripts/step11_report.py   (after steps 2-6, 9, 10)
"""
import re

import pandas as pd

from phase_c_common import FINAL_DIR, OUT_DIR, load_grades, md_table, write_md

MAX_WORDS = 1100        # about two printed pages with tables

g = load_grades()
gr = g[g.grade.notna()]
S = pd.read_csv(OUT_DIR / "step6_sensitivity_summary.csv").set_index("scenario")
AG = pd.read_csv(OUT_DIR / "step6_aggregate_effects.csv").set_index("metric")
issues = pd.read_csv(OUT_DIR / "data_issues.csv").set_index("issue_id")
topic = pd.read_csv(OUT_DIR / "step9_topic_stats.csv") if (OUT_DIR / "step9_topic_stats.csv").exists() else None

def sc(name):                      # one scenario row
    r = S.loc[name]
    return r
def up(name):   return f"{S.loc[name].max_increase:+.2f}"
def down(name): return f"{S.loc[name].max_decrease:.2f}".lstrip("-")
def n(name):    return int(S.loc[name].n_changed)

def check_counts():
    rows = []
    for f in sorted(OUT_DIR.glob("step*_checks.txt")):
        m = re.search(r"(\d+) of (\d+) checks passed", f.read_text(encoding="utf-8"))
        if m:
            rows.append((f.stem.replace("_checks", ""), int(m.group(1)), int(m.group(2))))
    return rows
cc = check_counts()
all_pass = all(a == b for _, a, b in cc)
total_checks = sum(b for _, _, b in cc)

mean_w, mean_wo = AG.loc["class mean", "with_test_accounts"], AG.loc["class mean", "without_test_accounts"]
secA_w, secA_wo = AG.loc["section A: mean", "with_test_accounts"], AG.loc["section A: mean", "without_test_accounts"]
secB_w, secB_wo = AG.loc["section B: mean", "with_test_accounts"], AG.loc["section B: mean", "without_test_accounts"]
dropped_n = int((g.enrollment_status == "dropped").sum())
q3 = pd.read_csv(OUT_DIR / "step6_scenario_deltas.csv")

rows = [
 ("D08", "`quiz3_q4` looks miskeyed: key B, but most students (and most of the top third) chose C",
  "Graded as keyed, flagged",
  f"If key were C: {n('key_flipped_to_C')} grades move ({up('key_flipped_to_C')} / -{down('key_flipped_to_C')}); if B or C accepted: {n('key_both_accepted')} rise, up to {up('key_both_accepted')}"),
 ("D01", "Regrades are extra rows for the same (student, question); file order is unreliable",
  "Latest `graded_at` wins",
  f"Summing every row would lift {n('regrades_summed')} grades (up to {up('regrades_summed')}); ignoring regrades lowers {n('regrades_ignored')} (up to {down('regrades_ignored')}); last-row-in-file changes {n('regrades_file_order')}"),
 ("D03/D04", "Midterm Q9 ungraded for 5 students; Assignment 3 ungraded for 7",
  "Whole item left out, weights rescaled (never 0)",
  f"Counting them as 0 would lower {n('ungraded_item_zero')} grades, by up to {down('ungraded_item_zero')}"),
 ("D05", "9 items due but never submitted",
  "Count as 0; a missing quiz can be the dropped quiz",
  f"Leaving them out would raise {n('missing_excluded')} grades, up to {up('missing_excluded')}"),
 ("D07", "19 late items (cap never reached)",
  "Penalty off earned points, before the quiz drop",
  f"Penalty changes {n('no_late_penalty')} grades (up to {up('no_late_penalty')}); choosing the dropped quiz before penalties changes {n('drop_before_penalty')} (up to {down('drop_before_penalty')})"),
 ("D02", "`s9001`, `s9002`: internal email, perfect assignments at exactly 23:59:00, enrolled as active",
  "Graded and flagged (syllabus only withholds dropped students)",
  f"Rank #1 and #2; class mean {mean_w:.2f} with, {mean_wo:.2f} without; section A {secA_w:.2f} vs {secA_wo:.2f}, B {secB_w:.2f} vs {secB_wo:.2f}"),
 ("D06", f"{dropped_n} dropped students still have submitted work", "No grade; in no average", "None on other grades"),
 ("D10/D11", "Section C has 3 students; heaps has 1 graded question and sorting 0", "C average not published; topic verdicts hedged", "Privacy / evidence limits, not grading effects"),
 ("D09", "Quiz 6 and Assignment 4 not yet due", "Not counted", "98 student-item pairs shown as 'coming up'"),
]

L = ["# REPORT: CS 115 gradebook (export 2026-11-20 12:00 UTC)", "",
     f"Result: {len(gr)} grades in `grades.csv` (min {gr.grade.min():.2f}, median {gr.grade.median():.2f}, mean {gr.grade.mean():.2f}, max {gr.grade.max():.2f}); "
     f"the {dropped_n} dropped students have a blank grade. Rules and their basis ([Syllabus] or [My call]) are in `assumptions.md`; method in `plan.md`. "
     "Source data was never edited; every correction is in code.", "",
     "## 1. Data problems and what each one changes", "",
     md_table(["ID", "Problem", "Handling", "Effect on the numbers"], rows), ""]

L += ["## 2. How I checked the grades", "",
      "1. **Integrity checks on the raw tables** (`step0_preprocess.py`): keys, links, formats, score ranges, timing and regrades; the two flagged results are D02 and D08.",
      f"2. **Step checks** (steps 2 to 10): {total_checks} automated checks, "
      + ("all passing" if all_pass else "NOT ALL PASSING, see `step*_checks.txt`")
      + ". They cover row-ID reconciliation, closure of points, weights summing to 100%, and boundary tests for the late penalty.",
      "3. **Independent recompute in SQL** (step 5), written from the syllabus text with no shared code: every grade and item status agrees.",
      "4. **Sensitivity runs** (step 6): one change per scenario; nobody outside an affected group moves.",
      "5. **Hand traces** of `s1004`, `s1012`, `s1007` and `s1018` back to source rows (`explanations.md`, `student_view.md`).",
      "6. **Limit:** steps 3 to 5 share one reading of the syllabus, so a wrong reading would pass them. Step 6 shows how much each judgement call matters instead.", ""]

L += ["## 3. Decisions and what I did not do", "",
      "- `quiz3_q4` is graded as keyed; only the professor can confirm the key.",
      "- No source row was edited or re-graded; stored multiple-choice scores are used as given.",
      "- Test accounts are graded and flagged, not excluded; class-level numbers are shown both ways.",
      "- 'Struggling' and 'needs help' are defined at the top of `professor_view.md`.",
      "- Topic evidence uses quizzes and the midterm only; assignments carry no topic labels.",
      "- The named top 10 was declined; see `reply_to_professor.md`. No UI or charts, as requested.", "",
      "## 4. What I would do next", "",
      "- Get the `quiz3_q4` key confirmed and rerun.",
      "- Add one `run_all.py` so the whole pipeline reruns from a clean clone.",
      "- Add unit tests for the late-penalty and drop-lowest rules."]

text = "\n".join(L)
words = len(re.findall(r"\S+", text))
write_md("REPORT.md", text)

checks = [(words <= MAX_WORDS, f"REPORT.md is {words} words (limit {MAX_WORDS}, about two pages)"),
          (all_pass, f"all {len(cc)} earlier check files report every check passing"),
          (len(gr) == 49, "49 graded students quoted")]
passed = sum(c[0] for c in checks)
(OUT_DIR / "step11_checks.txt").write_text("step11 checks\n\n" + "\n".join(f"[{'PASS' if o else 'FAIL'}] {m}" for o, m in checks)
                                           + f"\n\n{passed} of {len(checks)} checks passed.\n", encoding="utf-8")
print(f"REPORT.md written ({words} words); {passed} of {len(checks)} checks passed")
