"""Demo helper for the live rule change (lives in forVideoDemo/, run from the repo root).
  python forVideoDemo/change.py save      # snapshot grades.csv BEFORE you change the rule
  python forVideoDemo/change.py compare   # show which grades moved since the snapshot
If there is no snapshot, compare uses the grades.csv from your last git commit as the 'before'.
"""
import shutil
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SNAP = HERE / "grades_before.csv"
arg = sys.argv[1] if len(sys.argv) > 1 else ""

if arg == "save":
    shutil.copy(ROOT / "grades.csv", SNAP)
    print(f"saved snapshot -> {SNAP.name}")
elif arg == "compare":
    if SNAP.exists():
        a = pd.read_csv(SNAP); src = f"snapshot {SNAP.name}"
    else:
        try:
            txt = subprocess.run(["git", "show", "HEAD:grades.csv"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
            a = pd.read_csv(StringIO(txt)); src = "last git commit (no snapshot found)"
        except Exception:
            sys.exit("No snapshot and no git copy of grades.csv. Run 'save' BEFORE changing the rule.")
    a = a.set_index("student_id"); b = pd.read_csv(ROOT / "grades.csv").set_index("student_id")
    d = pd.DataFrame({"name": b.name, "before": a.grade, "after": b.grade, "change": (b.grade - a.grade).round(2)}).dropna(subset=["change"])
    d = d[d.change.abs() > 1e-9].sort_values("change")
    print(f"before = {src}")
    print(f"{len(d)} of {int(b.grade.notna().sum())} grades moved:")
    print(d.to_string() if len(d) else "(none)")
else:
    print(__doc__)