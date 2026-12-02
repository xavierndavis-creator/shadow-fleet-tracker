#!/usr/bin/env python3
"""Independent timestamps for the flag record.

Git dates can be rewritten by whoever controls the repository, so each week the
flag files are saved to the Internet Archive's Wayback Machine at a URL pinned to
the exact commit (raw.githubusercontent.com/<owner>/<repo>/<sha>/...). A commit
id is a fingerprint of the file contents, so an archived copy dated by the
Archive shows that those exact flags existed by that date.

Appends to data/flag_snapshots.json. Best effort: if the Archive is slow or
refuses, the run carries on and tries again next week.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "flag_snapshots.json"
FILES = ["data/candidates.csv", "data/company_leads.csv", "data/withdrawn_flags.csv"]
REPO = os.environ.get("GITHUB_REPOSITORY", "xavierndavis-creator/shadow-fleet-tracker")
UA = "ShadowFleetTracker/1.0 (+https://github.com/xavierndavis-creator/shadow-fleet-tracker)"


def last_commit(path):
    return subprocess.run(["git", "log", "-1", "--format=%H", "--", path], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.strip()


def save(url):
    req = urllib.request.Request("https://web.archive.org/save/" + url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        loc = r.headers.get("Content-Location") or r.geturl()
    return loc if loc.startswith("http") else "https://web.archive.org" + loc


def main():
    log = json.loads(OUT.read_text()) if OUT.exists() else {"snapshots": []}
    done = {(s["file"], s["commit"]) for s in log["snapshots"] if s.get("archive_url")}
    today = dt.date.today().isoformat()
    for path in FILES:
        if not (ROOT / path).exists():
            continue
        sha = last_commit(path)
        if not sha or (path, sha) in done:
            print(f"{path}: commit {sha[:7]} already archived")
            continue
        raw = f"https://raw.githubusercontent.com/{REPO}/{sha}/{path}"
        for attempt in range(3):
            try:
                url = save(raw)
                log["snapshots"].append({"date": today, "file": path, "commit": sha, "raw_url": raw, "archive_url": url})
                print(f"{path}: archived {url}")
                break
            except Exception as e:
                print(f"{path}: archive attempt {attempt + 1} failed ({type(e).__name__})", file=sys.stderr)
                time.sleep(20 * (attempt + 1))
    OUT.write_text(json.dumps(log, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
