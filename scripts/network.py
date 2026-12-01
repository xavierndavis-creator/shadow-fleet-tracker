#!/usr/bin/env python3
"""Find vessels tied to a network of companies, and flag the unsanctioned ones.

Reads OpenSanctions' copy of Ukraine's war-sanctions register (dataset
ua_war_sanctions, FollowTheMoney entities), which records which companies
owned or managed each shadow-fleet vessel. For each company in
data/network_companies.json, it finds every vessel linked to it, directly or
through a relationship entity, and checks each vessel against the sanctioned
set the weekly discovery job builds (data/sanctioned_vessels.json).

Only company and vessel records are written out, never people.
Output: data/network_matches.json
"""
import datetime as dt
import json
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPANIES = ROOT / "data" / "network_companies.json"
SANCTIONED = ROOT / "data" / "sanctioned_vessels.json"
OUT = ROOT / "data" / "network_matches.json"
URL = "https://data.opensanctions.org/datasets/latest/{ds}/entities.ftm.json"
DATASETS = ["ua_war_sanctions"]
ORG_SCHEMAS = {"Company", "Organization", "LegalEntity"}
SUFFIX = re.compile(r"\b(THE|LLC|L\.L\.C|LTD|LIMITED|PVT|PRIVATE|CORP|CORPORATION|INC|FZE|FZCO|FZ|DMCC|CO|COMPANY|"
                    r"SA|S\.A|SOLE|PROPRIETORSHIP|AND|OPERATION|LLC-FZ)\b\.?")


def norm(name):
    return re.sub(r"[^A-Z0-9]", "", SUFFIX.sub(" ", (name or "").upper()))


def stream(ds):
    req = urllib.request.Request(URL.format(ds=ds), headers={"User-Agent": "ShadowFleetTracker/1.0 (research)"})
    with urllib.request.urlopen(req, timeout=300) as r:
        for line in r:
            line = line.strip()
            if line:
                yield json.loads(line)


def imo_of(e):
    for v in e.get("properties", {}).get("imoNumber", []):
        m = re.search(r"(\d{7})", v)
        if m:
            return m.group(1)
    return None


def build(entities, targets):
    """entities: iterable of FTM dicts. targets: list of {"name", "aliases"?}."""
    ents, refs = {}, defaultdict(set)
    for e in entities:
        ents[e["id"]] = e
        for prop, vals in e.get("properties", {}).items():
            for v in vals:
                if isinstance(v, str) and " " not in v and not v.startswith("http"):
                    refs[e["id"]].add(v)
    back = defaultdict(set)
    for a, bs in refs.items():
        for b in bs:
            if b in ents:
                back[b].add(a)
                back[a].add(b)

    want = {}
    for t in targets:
        for n in [t["name"], *t.get("aliases", [])]:
            want[norm(n)] = t["name"]
    companies = {}
    for eid, e in ents.items():
        if e.get("schema") not in ORG_SCHEMAS:
            continue
        for n in e.get("properties", {}).get("name", []):
            if norm(n) in want:
                companies[eid] = want[norm(n)]

    def role_of(link):
        p = link.get("properties", {})
        return ", ".join(sorted(set(p.get("role", []) + p.get("relationship", [])))) or link.get("schema", "")

    vessels = {}
    for cid, cname in companies.items():
        for hop in back[cid]:
            h = ents.get(hop)
            cands = [(hop, None)] if h and h.get("schema") == "Vessel" else \
                [(v, h) for v in back[hop] if ents.get(v, {}).get("schema") == "Vessel"] if h else []
            for vid, link in cands:
                v = ents[vid]
                imo = imo_of(v)
                if not imo:
                    continue
                rec = vessels.setdefault(imo, {"imo": imo, "name": (v["properties"].get("name") or [""])[0],
                                               "links": [], "topics": sorted(set(v["properties"].get("topics", [])))})
                item = {"company": cname, "role": role_of(link) if link else "direct"}
                if item not in rec["links"]:
                    rec["links"].append(item)
    return vessels, sorted(set(companies.values()))


def main():
    targets = json.loads(COMPANIES.read_text())
    sanctioned = {str(r["imo"]): r for r in json.loads(SANCTIONED.read_text())} if SANCTIONED.exists() else {}
    allv, found = {}, set()
    for ds in DATASETS:
        try:
            vessels, matched = build(stream(ds), targets)
        except Exception as e:
            print(f"{ds}: download or parse failed ({type(e).__name__})", file=sys.stderr)
            continue
        found |= set(matched)
        for imo, v in vessels.items():
            cur = allv.setdefault(imo, {**v, "links": []})
            cur["links"] += [l for l in v["links"] if l not in cur["links"]]
    rows = []
    for imo, v in sorted(allv.items(), key=lambda kv: kv[1]["name"]):
        s = sanctioned.get(imo)
        rows.append({**v, "sanctioned": bool(s), "sanctioned_by": s.get("sanctioned_by", []) if s else [],
                     "us_sanctioned": bool(s and "us_ofac_sdn" in s.get("sanctioned_by", []))})
    out = {"generated": dt.date.today().isoformat(), "source": "OpenSanctions, ua_war_sanctions (CC BY-NC 4.0)",
           "companies_searched": [t["name"] for t in targets], "companies_found": sorted(found),
           "vessels": rows,
           "unsanctioned": [r for r in rows if not r["sanctioned"]],
           "not_us_sanctioned": [r for r in rows if r["sanctioned"] and not r["us_sanctioned"]]}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"companies found: {len(found)} of {len(targets)}; vessels linked: {len(rows)}; "
          f"unsanctioned: {len(out['unsanctioned'])}; sanctioned but not by the U.S.: {len(out['not_us_sanctioned'])}")
    for r in out["unsanctioned"]:
        print("UNSANCTIONED", r["imo"], r["name"], "|", "; ".join(f"{l['company']} ({l['role']})" for l in r["links"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
