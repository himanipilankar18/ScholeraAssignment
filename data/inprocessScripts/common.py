"""Shared helpers for the Phase A scripts (steps 2-4).

Folder layout (repo root = two levels above this file):
    data/CSVS/                raw CSV exports (read-only, never edited)
    data/inprocessScripts/    these scripts
    data/inprocessOutputs/    intermediate outputs (step2_*.csv, step3_*.csv, ...)
    grades.csv                final deliverable, written to the repo root

Paths can be overridden with environment variables GB_ROOT, GB_CSV, GB_OUT, GB_FINAL.
"""
import os
from pathlib import Path

import pandas as pd

ROOT = Path(os.environ.get("GB_ROOT", Path(__file__).resolve().parents[2]))
CSV_DIR = Path(os.environ.get("GB_CSV", ROOT / "data" / "CSVS"))
OUT_DIR = Path(os.environ.get("GB_OUT", ROOT / "data" / "inprocessOutputs"))
FINAL_DIR = Path(os.environ.get("GB_FINAL", ROOT))
OUT_DIR.mkdir(parents=True, exist_ok=True)

EXPORT = pd.Timestamp("2026-11-20 12:00:00")      # UTC, from the syllabus
WEIGHTS = {"quiz": 0.30, "assignment": 0.40, "midterm": 0.30}
TABLES = ["students", "enrollments", "assessments", "questions",
          "responses", "assignment_submissions", "regrades"]


def dt(series):
    """Blank strings -> NaT, everything else parsed as a UTC-naive timestamp."""
    return pd.to_datetime(series.where(series != ""))


def nm(series):
    """Blank strings -> NaN, everything else numeric."""
    return pd.to_numeric(series.where(series != ""))


def load_tables():
    """Read the raw CSVs as strings (nothing is converted silently), then type
    only the columns the grading logic needs."""
    t = {n: pd.read_csv(CSV_DIR / f"{n}.csv", dtype=str, keep_default_na=False) for n in TABLES}
    t["assessments"]["due_at"] = pd.to_datetime(t["assessments"]["due_at"])
    t["assessments"]["points_possible"] = t["assessments"]["points_possible"].astype(float)
    t["questions"]["points"] = t["questions"]["points"].astype(float)
    return t


def people(t):
    """One row per account: enrollment info plus the is_test_account flag (rule A2).
    The flag only labels the account; it never changes a grade."""
    p = t["enrollments"][["student_id", "section", "status"]].merge(
        t["students"][["student_id", "name", "email"]], on="student_id")
    p = p.rename(columns={"status": "enrollment_status"})
    p["is_test_account"] = p.email.str.endswith("@scholera-inc.com")
    return p


class Checks:
    """Collects PASS/FAIL checks, prints them (ASCII only), and saves them to
    data/inprocessOutputs/<step>_checks.txt."""

    def __init__(self, step):
        self.step, self.rows = step, []

    def check(self, name, ok, detail=""):
        self.rows.append((bool(ok), name, str(detail)))

    def report(self):
        lines = [f"{self.step} checks", ""]
        for ok, name, detail in self.rows:
            lines.append(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ->  {detail}" if detail else ""))
        fails = sum(not ok for ok, _, _ in self.rows)
        lines += ["", f"{len(self.rows) - fails} of {len(self.rows)} checks passed."]
        text = "\n".join(lines)
        print(text)
        (OUT_DIR / f"{self.step}_checks.txt").write_text(text + "\n", encoding="utf-8")
        return fails