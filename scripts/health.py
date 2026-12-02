#!/usr/bin/env python3
"""Daily health check: is each part of the pipeline still publishing?

Prints one line per data file and exits 1 if any is older than its limit, so
the workflow can open an issue (which notifies the repository owner by email).
"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMITS = {  # file: (what it is, maximum age in hours)
    "data/positions.json": ("ship positions from the listener", 24),
    "data/discovery.json": ("weekly sanctions check", 8 * 24),
    "data/dark_detections.json": ("weekly radar pull", 8 * 24),
    "data/company_leads.json": ("weekly company check", 8 * 24),
}


def age_hours(stamp, now):
    if not stamp:
        return None
    s = str(stamp)
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if "T" in s else dt.datetime.fromisoformat(s + "T00:00:00+00:00")
    return (now - t).total_seconds() / 3600


def main(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    stale = []
    for path, (what, limit) in LIMITS.items():
        p = ROOT / path
        try:
            h = age_hours(json.loads(p.read_text()).get("generated"), now)
        except (OSError, ValueError):
            h = None
        ok = h is not None and h <= limit
        print(f"{'ok   ' if ok else 'STALE'} {what}: {'unknown age' if h is None else f'{h:.0f} hours old'} (limit {limit})")
        if not ok:
            stale.append(what)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
