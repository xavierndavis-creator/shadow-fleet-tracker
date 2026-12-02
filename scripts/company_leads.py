#!/usr/bin/env python3
"""Check hand-flagged companies against the U.S. Treasury SDN list.

data/company_leads.csv lists companies (owners or managers) flagged as likely
future designations, with their permanent company IMO number and the date
flagged. Each week this downloads Treasury's SDN.CSV and looks for each lead
by company IMO number (in the entry's remarks) and, as a fallback, by name or by
any of the entry's aliases from ALT.CSV. A near spelling of a name (not an
exact match) is reported as a possible match to check by hand, never as a hit.
A lead first found on the list after the date it was flagged is a hit, and the
lead time in days is recorded. A lead already listed on the first check is
marked as such, not counted as a prediction.

Output: data/company_leads.json (state is kept there between runs).
"""
import csv
import datetime as dt
import difflib
import io
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ofac  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LEADS = ROOT / "data" / "company_leads.csv"
OUT = ROOT / "data" / "company_leads.json"
SUFFIX = re.compile(r"\b(LLC|L\.L\.C|LTD|LIMITED|PVT|PRIVATE|CORP|CORPORATION|INC|FZE|FZCO|DMCC|CO|COMPANY|SA|S\.A)\b\.?")


def norm(name):
    n = SUFFIX.sub(" ", (name or "").upper())
    return re.sub(r"[^A-Z0-9]", "", n)


NEAR = 0.9   # similarity of normalized names that counts as a possible match


def sdn_entities(sdn_text, alt_text=""):
    """Map company IMO numbers and normalized names (and aliases) to SDN entries (non-vessel rows)."""
    by_imo, by_name, by_id = {}, {}, {}
    for row in csv.reader(io.StringIO(sdn_text)):
        if len(row) < 12 or ofac.null(row[2]).lower() in ("vessel", "individual", "aircraft"):
            continue
        entry = {"ofac_id": row[0].strip(), "name": ofac.null(row[1]), "programs": ofac.programs(row[3]),
                 "url": f"https://sanctionssearch.ofac.treas.gov/Details.aspx?id={row[0].strip()}"}
        for imo in re.findall(r"IMO\s*(\d{7})\b", ofac.null(row[11])):
            by_imo[imo] = entry
        by_name.setdefault(norm(entry["name"]), entry)
        by_id[entry["ofac_id"]] = entry
    for row in csv.reader(io.StringIO(alt_text or "")):
        if len(row) >= 4 and row[0].strip() in by_id and ofac.null(row[3]):
            by_name.setdefault(norm(row[3]), by_id[row[0].strip()])
    return by_imo, by_name


def near_match(name, by_name):
    """Closest SDN name to a lead, if close enough to be worth a look by hand."""
    key = norm(name)
    if len(key) < 6:
        return None
    best = difflib.get_close_matches(key, list(by_name), n=1, cutoff=NEAR)
    return by_name[best[0]] if best else None


def read_leads():
    if not LEADS.exists():
        return []
    with LEADS.open(newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f) if (r.get("company") or "").strip()]


def check(leads, by_imo, by_name, state, run_date):
    out = []
    for lead in leads:
        key = lead.get("company_imo") or norm(lead["company"])
        prev = state.get(key, {})
        rec = {**lead, "first_checked": prev.get("first_checked", run_date),
               "listed_seen": prev.get("listed_seen"), "match": prev.get("match"),
               "listed_when_flagged": prev.get("listed_when_flagged", False), "lead_days": prev.get("lead_days")}
        rec["possible"] = None
        if not rec["listed_seen"]:
            hit = by_imo.get(lead.get("company_imo", "")) or by_name.get(norm(lead["company"]))
            if not hit:
                rec["possible"] = near_match(lead["company"], by_name)
            if hit:
                rec["listed_seen"], rec["match"] = run_date, hit
                if rec["first_checked"] == run_date:
                    rec["listed_when_flagged"] = True
                else:
                    try:
                        rec["lead_days"] = (dt.date.fromisoformat(run_date) - dt.date.fromisoformat(lead["date_flagged"])).days
                    except (KeyError, ValueError):
                        rec["lead_days"] = None
        state[key] = {k: rec[k] for k in ("first_checked", "listed_seen", "match", "listed_when_flagged", "lead_days")}
        out.append(rec)
    return out, state


def main():
    leads = read_leads()
    if not leads:
        print("no company leads")
        return 0
    try:
        sdn = ofac.fetch("SDN.CSV")
    except Exception as e:
        print("could not download SDN.CSV:", type(e).__name__, file=sys.stderr)
        return 1
    try:
        alt = ofac.fetch("ALT.CSV")
    except Exception as e:
        print("could not download ALT.CSV, checking names only:", type(e).__name__, file=sys.stderr)
        alt = ""
    by_imo, by_name = sdn_entities(sdn, alt)
    known = by_imo.get("0239458", {}).get("name", "not found")
    print(f"SDN list: {len(by_imo)} companies with an IMO number; check entry 0239458 -> {known}")
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    run_date = dt.date.today().isoformat()
    rows, state = check(leads, by_imo, by_name, old.get("state", {}), run_date)
    keep = {(l.get("company_imo") or norm(l["company"])) for l in leads}
    state = {k: v for k, v in state.items() if k in keep}   # drop leads removed from the CSV
    OUT.write_text(json.dumps({"generated": run_date, "list": "U.S. Treasury SDN list",
                               "leads": rows, "state": state}, indent=1, ensure_ascii=False) + "\n")
    for r in rows:
        status = ("already listed when flagged" if r["listed_when_flagged"]
                  else f"LISTED after {r['lead_days']} days" if r["listed_seen"]
                  else f"possible match, check by hand: {r['possible']['name']}" if r.get("possible") else "not listed")
        print(f"{r['company']}: {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
