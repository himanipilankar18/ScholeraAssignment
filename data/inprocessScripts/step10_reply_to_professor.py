"""Step 10: generate reply_to_professor.md (and a private ranked list for the professor).

Reads only grades.csv and step6 outputs. Every number in the email is computed here.
Run from anywhere:  python data/inprocessScripts/step10_reply_to_professor.py
"""
import numpy as np
import pandas as pd

from phase_c_common import FINAL_DIR, OUT_DIR, load_grades, md_table, write_md

MIN_GROUP = 5          # [My call] a group smaller than this is never published as an average
TIE_GAP = 0.05         # [My call] neighbouring grades closer than this are called "too close to rank"
TOP_N = 10

g = load_grades()
g = g[g.grade.notna()].copy()                       # 49 graded students (dropped = blank grade)
g["provisional"] = g.items_ungraded_excluded.astype(str).str.len() > 0
real = g[~g.is_test_account].sort_values("grade", ascending=False).reset_index(drop=True)
withtest = g.sort_values("grade", ascending=False).reset_index(drop=True)

# ------------------------------------------------ ranking facts
top_all = withtest.head(TOP_N)
top_real = real.head(TOP_N)
tests_in_top = top_all[top_all.is_test_account]
test_ranks = {r.student_id: i + 1 for i, r in withtest.iterrows() if r.is_test_account}
prov_in_top = top_real[top_real.provisional]
ranks = {r.student_id: i + 1 for i, r in real.iterrows()}
near = []                                           # adjacent pairs inside the top N+1 that are nearly tied
for i in range(TOP_N):
    a, b = real.iloc[i], real.iloc[i + 1]
    if a.grade - b.grade < TIE_GAP:
        near.append((a, b, i + 1))
top_sections = top_real.section.value_counts()
small_in_top = [r for _, r in top_real.iterrows() if (real.section == r.section).sum() < MIN_GROUP]

# key sensitivity, from step 6
deltas = pd.read_csv(OUT_DIR / "step6_scenario_deltas.csv")
kd = deltas.key_flipped_to_C
key_n, key_max = int((kd.abs() > 1e-9).sum()), float(kd.abs().max())

# ------------------------------------------------ section averages
rows, suppressed = [], []
for sec, grp in g.groupby("section"):
    nt = grp[~grp.is_test_account]
    if len(nt) < MIN_GROUP:
        suppressed.append((sec, len(nt)))
        rows.append((sec, len(grp), "not shown", "not shown"))
    else:
        extra = f" ({len(nt)} students)" if len(nt) != len(grp) else ""
        rows.append((sec, len(grp), f"{grp.grade.mean():.2f}", f"{nt.grade.mean():.2f}{extra}"))
big = real[real.section.map(real.section.value_counts()) >= MIN_GROUP]
means = big.groupby("section").grade.mean()
sds = big.groupby("section").grade.std()
test_lift = (g[g.section.isin(means.index)].groupby("section").grade.mean() - means)
gap = float(means.max() - means.min())
ids = lambda df: ", ".join(f"`{s}`" for s in df.student_id)
rank_of = lambda s: ranks[s]

# ------------------------------------------------ private list for the professor
priv = withtest[["student_id", "name", "section", "grade", "is_test_account", "provisional"]].copy()
priv.insert(0, "rank_incl_test_accounts", range(1, len(priv) + 1))
priv["rank_excl_test_accounts"] = priv.student_id.map(ranks)
priv.to_csv(OUT_DIR / "step10_private_ranked_list.csv", index=False)

# ------------------------------------------------ write the email
L = []
L += ["**Subject:** Re: Class ranking and section averages", "", "Hi Professor,", "",
      "Thanks for the email. Short version: I'd recommend against posting named grades publicly, but I can "
      "give you what you need to motivate the class, and the section averages are below with two caveats.", "",
      "**1. Ranked list with names and grades**", "",
      "I'd suggest we don't post a named top 10 on the course page. Grades are education records, and in the US "
      "(FERPA) publishing a student's grade with their name generally needs that student's written consent. "
      f"Even setting the legal point, a public list means {len(real) - TOP_N} students see themselves outside it. "
      "Please check with your registrar before posting names in any form.", "",
      "You are entitled to see names and grades for your own course, so the full ranked list is attached "
      "privately (`step10_private_ranked_list.csv`; please don't forward it). Before you use it:", ""]
if len(tests_in_top):
    L.append(f"- **{len(tests_in_top)} test accounts rank " + " and ".join(f"#{test_ranks[s]}" for s in tests_in_top.student_id)
             + f"** ({ids(tests_in_top)}, internal email addresses). They must not appear on any public list. "
             f"Without them, the top {TOP_N} is {ids(top_real)}.")
if len(prov_in_top):
    L.append(f"- **{len(prov_in_top)} of those {TOP_N} are provisional.** " + " and ".join(f"`{r.student_id}` (#{rank_of(r.student_id)})" for _, r in prov_in_top.iterrows())
             + " have work that is submitted but not graded yet and left out of the grade, so their grades will move when it is graded.")
for a, b, pos in near:
    L.append(f"- **Rank #{pos} and #{pos + 1} are nearly tied:** `{a.student_id}` ({a.grade:.2f}) and `{b.student_id}` ({b.grade:.2f}), "
             f"{a.grade - b.grade:.2f} apart.")
L.append(f"- **The order is fragile.** Quiz 3 question 4 looks miskeyed; if its key changes, {key_n} grades move by up to "
         f"{key_max:.2f} points, which could reshuffle the order.")
if small_in_top:
    L.append("- " + ", ".join(f"`{r.student_id}`" for r in small_in_top) + f" is in a section with fewer than {MIN_GROUP} students, so naming them also reveals that section's results.")
L += ["", "If you still want something motivating and public, these are safer:", "",
      "- An **opt-in** leaderboard: only students who say yes appear.",
      "- An **anonymous** one: the score distribution, or each student's own rank sent privately.",
      "- Recognition for **improvement** (biggest gain between quizzes and the midterm) rather than raw rank.",
      f"- Wait until the {int(g.provisional.sum())} provisional grades are finished and the Quiz 3 key is settled, so what you publish is stable.", "",
      "**2. Average grade for each section**", "",
      md_table(["Section", "Students", "Mean", "Mean without the test accounts"], rows), "",
      f"- **Use the last column.** The test accounts add about "
      + (f"{test_lift.min():.1f}" if round(test_lift.min(), 1) == round(test_lift.max(), 1) else f"{test_lift.min():.1f} to {test_lift.max():.1f}")
      + " points to the section means. "
      f"The difference between {' and '.join(means.index)} is about {gap:.1f} points, small next to the spread inside a section "
      f"(about {sds.mean():.0f} points), so I would not read anything into it."]
for sec, n in suppressed:
    L.append(f"- **Section {sec} has {n} students**, so its average is almost each student's own grade and I've left it out. "
             "If you need it for your records I can send it privately; please don't post it.")
L += [f"- These are current grades as of Nov 20, 12:00 UTC; Quiz 6 and Assignment 4 are not due yet.", "",
      "Happy to put together the anonymous version or the opt-in list if you'd like.", "", "Best,", "[Your name]"]
write_md("reply_to_professor.md", "\n".join(L))

# ------------------------------------------------ checks
checks = []
def chk(name, ok, detail=""): checks.append((bool(ok), name, detail))
chk("49 graded students", len(g) == 49, len(g))
chk("top 10 without test accounts has no test account", not top_real.is_test_account.any())
chk("top 10 is sorted descending", top_real.grade.is_monotonic_decreasing)
chk("section means recomputed from grades.csv", all(abs(float(r[3].split()[0]) - g[(g.section == r[0]) & ~g.is_test_account].grade.mean()) < 0.006 for r in rows if r[3] != "not shown"))
chk("no section below MIN_GROUP is published", all(r[2] == "not shown" for r in rows if r[1] - g[(g.section == r[0]) & g.is_test_account].shape[0] < MIN_GROUP))
chk("email contains no student name", not any(n in (FINAL_DIR / "reply_to_professor.md").read_text(encoding="utf-8") for n in g.name))
chk("private list has one row per graded student", len(priv) == len(g))
passed = sum(c[0] for c in checks)
(OUT_DIR / "step10_checks.txt").write_text("step10 checks\n\n" + "\n".join(f"[{'PASS' if o else 'FAIL'}] {n}" + (f"  ->  {d}" if d != "" else "") for o, n, d in checks)
                                            + f"\n\n{passed} of {len(checks)} checks passed.\n", encoding="utf-8")
print(f"reply_to_professor.md written; {passed} of {len(checks)} checks passed")
