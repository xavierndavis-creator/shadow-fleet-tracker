#!/usr/bin/env python3
"""Keep the flag record honest: no flag may disappear without a trace.

Reads every committed version of data/candidates.csv (ships) and
data/company_leads.csv (companies) from git history. Every flag that was ever
committed must still be in the current file or be listed in
data/withdrawn_flags.csv with the date and reason it was withdrawn. Otherwise
the check fails, so a wrong call cannot be quietly deleted and the hit rate can
only be read against every prediction made.

Also writes data/flag_record.json: every flag ever made, with the date it was
first committed and its current status.
"""
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = {"ship": "data/candidates.csv", "company": "data/company_leads.csv"}
WITHDRAWN = ROOT / "data" / "withdrawn_flags.csv"
OUT = ROOT / "data" / "flag_record.json"


def keys(kind, row):
    """Every identifier a flag can be known by: a ship's IMO number; a company's IMO
    number and its name (a company flagged before its IMO number was found keeps
    its identity when the number is added)."""
    if kind == "ship":
        k = (row.get("imo") or "").strip()
        return [k] if k else []
    out = [(row.get("company_imo") or "").strip(), " ".join((row.get("company") or "").upper().split())]
    return [k for k in out if k]


def label(kind, row):
    return (row.get("name") if kind == "ship" else row.get("company")) or ""


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def history(path):
    """(date, sha) for each commit touching path, oldest first."""
    out = git("log", "--reverse", "--format=%H %cs", "--", path)
    return [line.split() for line in out.splitlines() if line.strip()]


def rows_at(sha, path):
    try:
        text = git("show", f"{sha}:{path}")
    except subprocess.CalledProcessError:
        return []
    return list(csv.DictReader(io.StringIO(text)))


def read(path):
    p = ROOT / path
    if not p.exists():
        return []
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def main():
    withdrawn = {(r["kind"].strip(), r["key"].strip()): r for r in read("data/withdrawn_flags.csv")}
    record, missing = [], []
    for kind, path in FILES.items():
        first, alias = {}, {}
        for sha, day in history(path):
            for row in rows_at(sha, path):
                ks = keys(kind, row)
                if not ks:
                    continue
                known = next((alias[k] for k in ks if k in alias), None)
                if known is None:
                    known = ks[0]
                    first[known] = {"kind": kind, "key": known, "name": label(kind, row), "first_committed": day}
                for k in ks:
                    alias.setdefault(k, known)
        current = {k for r in read(path) for k in keys(kind, r)}
        for k, rec in first.items():
            ids = {a for a, home in alias.items() if home == k}
            w = next((withdrawn[(kind, a)] for a in ids if (kind, a) in withdrawn), None)
            if ids & current:
                rec["status"] = "current"
            elif w:
                rec.update(status="withdrawn", date_withdrawn=w.get("date_withdrawn", ""), reason=w.get("reason", ""))
            else:
                rec["status"] = "missing"
                missing.append(rec)
            record.append(rec)
    OUT.write_text(json.dumps({"flags": record, "withdrawn": sum(r["status"] == "withdrawn" for r in record)},
                              indent=1, ensure_ascii=False) + "\n")
    print(f"{len(record)} flags ever made, {sum(r['status'] == 'withdrawn' for r in record)} withdrawn")
    for r in missing:
        print(f"MISSING: {r['kind']} {r['name']} ({r['key']}), first committed {r['first_committed']}: "
              "add it to data/withdrawn_flags.csv with a date and reason", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
