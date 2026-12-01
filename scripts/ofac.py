#!/usr/bin/env python3
"""Build the Iran-linked fleet from the U.S. Treasury (OFAC) SDN list.

Downloads Treasury's public SDN.CSV and ALT.CSV, keeps vessel entries listed
under an Iran-related sanctions program, and writes data/iran_fleet.json with
each ship's IMO number, OFAC names and aliases (former names), flag, type,
programs and any radio ID (MMSI) Treasury published.

Program rule: a vessel counts as Iran-linked when any of its programs
mentions IRAN, IRGC or IFSR (the Iranian Financial Sanctions Regulations).
Vessels listed only under counterterrorism (SDGT) programs are left out,
even though some carry Iranian oil, because the list itself does not say so.

Only vessel entries are kept, and no person's name is stored.
"""
import csv
import datetime as dt
import io
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "iran_fleet.json"
BASE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/"
UA = "ShadowFleetTracker/1.0 (+https://github.com/xavierndavis-creator/shadow-fleet-tracker)"
IRAN_MARKERS = ("IRAN", "IRGC", "IFSR")
COMPANY_WORDS = re.compile(r"\b(LTD|LIMITED|CO|COMPANY|CORP|CORPORATION|INC|LLC|L\.L\.C|S\.A|SA|FZE|FZCO|FZC|"
                           r"SHIPPING|SHIPMANAGEMENT|MARITIME|MARINE|NAVIGATION|TANKER|TANKERS|TRADING|"
                           r"HOLDINGS?|GROUP|LINES?|PTE|GMBH|DMCC|JSC|PJSC|OJSC)\b", re.I)


def fetch(name):
    req = urllib.request.Request(BASE + name, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read().decode("utf-8", "replace")


def null(v):
    v = (v or "").strip()
    return "" if v in ("-0-", "-0- ") else v


def programs(field):
    return [p.strip(" []") for p in null(field).split("] [") if p.strip(" []")]


def is_iran(progs):
    return any(m in p.upper() for p in progs for m in IRAN_MARKERS)


def imo_of(remarks):
    m = re.search(r"IMO\s*(\d{7})\b", remarks or "")
    return m.group(1) if m else None


def mmsi_of(remarks):
    return sorted(set(re.findall(r"MMSI\s*(\d{9})\b", remarks or "")))


def company(owner):
    """Keep the registered owner only when it is clearly a company, never a person."""
    owner = null(owner)
    return owner if owner and COMPANY_WORDS.search(owner) else ""


def check_digit_ok(imo):
    if not imo or len(imo) != 7 or not imo.isdigit():
        return False
    return sum(int(d) * w for d, w in zip(imo[:6], range(7, 1, -1))) % 10 == int(imo[6])


def build(sdn_text, alt_text, run_date):
    aliases = {}
    for row in csv.reader(io.StringIO(alt_text or "")):
        if len(row) >= 4 and null(row[3]):
            aliases.setdefault(row[0].strip(), []).append(null(row[3]))
    ships, skipped = {}, {"no_imo": 0, "bad_check_digit": 0, "not_iran": 0}
    for row in csv.reader(io.StringIO(sdn_text)):
        if len(row) < 12 or null(row[2]).lower() != "vessel":
            continue
        progs = programs(row[3])
        if not is_iran(progs):
            skipped["not_iran"] += 1
            continue
        remarks = null(row[11])
        imo = imo_of(remarks)
        if not imo:
            skipped["no_imo"] += 1
            continue
        if not check_digit_ok(imo):
            skipped["bad_check_digit"] += 1
            continue
        ent = row[0].strip()
        ships[imo] = {
            "imo": imo, "name": null(row[1]), "aliases": sorted(set(aliases.get(ent, [])))[:20],
            "vessel_type": null(row[6]), "flag": null(row[9]), "owner": company(row[10]),
            "programs": progs, "mmsi": mmsi_of(remarks), "ofac_id": ent,
            "url": f"https://sanctionssearch.ofac.treas.gov/Details.aspx?id={ent}",
        }
    rows = sorted(ships.values(), key=lambda s: s["name"])
    return {"generated": run_date, "source": "U.S. Treasury OFAC SDN list (public domain)",
            "rule": "Vessel entries whose sanctions programs mention IRAN, IRGC or IFSR.",
            "count": len(rows), "skipped": skipped, "vessels": rows}


def main():
    try:
        sdn = fetch("SDN.CSV")
    except Exception as e:
        print("could not download SDN.CSV:", type(e).__name__, str(getattr(e, "code", "")), file=sys.stderr)
        return 1
    try:
        alt = fetch("ALT.CSV")
    except Exception:
        alt = ""
    out = build(sdn, alt, dt.date.today().isoformat())
    if out["count"] == 0:
        print("no Iran-linked vessels parsed; leaving the old file in place", file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{out['count']} Iran-linked vessels; skipped {out['skipped']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
