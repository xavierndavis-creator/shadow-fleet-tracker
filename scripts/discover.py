#!/usr/bin/env python3
"""Discovery layer: find vessels that are on shadow fleet watchlists but not
formally sanctioned, check our own watchlist and hand-flagged candidates
against the latest sanctions data, and keep a dated scoreboard.

Data: OpenSanctions maritime export (CC BY-NC 4.0, attribution required).
Runs on GitHub Actions; nothing here needs an API key.

Outputs
- data/discovery.json          what the discovery page shows
- data/candidate_history.json  first date each candidate was seen unsanctioned,
                               and the date it was later seen sanctioned
"""
import csv
import datetime as dt
import io
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG = DATA / "discovery_config.json"
OUT = DATA / "discovery.json"
HISTORY = DATA / "candidate_history.json"
MANUAL = DATA / "candidates.csv"
VESSELS = DATA / "vessels.json"
SANCTIONED_OUT = DATA / "sanctioned_vessels.json"
BASELINE = DATA / "allied_baseline.json"
US_LISTS = {"us_ofac_sdn", "us_ofac_cons"}
NOT_ALLIED = US_LISTS | {"un_sc_sanctions"}

INDEX_URL = "https://data.opensanctions.org/datasets/latest/maritime/index.json"
CSV_URL = "https://data.opensanctions.org/datasets/latest/maritime/maritime.csv"
UA = "shadow-fleet-tracker (student research project; github.com/xavierndavis-creator/shadow-fleet-tracker)"

DEFAULT_CONFIG = {
    # A vessel counts as formally sanctioned if its risk value is one of these...
    "sanctioned_risk_values": ["sanction"],
    # ...or it appears in any of these official government sanctions datasets.
    "official_sanctions_datasets": [
        "us_ofac_sdn", "us_ofac_cons", "eu_fsf", "eu_sanctions_map", "eu_journal_sanctions",
        "gb_hmt_sanctions", "gb_fcdo_sanctions", "ch_seco_sanctions", "un_sc_sanctions", "ca_dfatd_sema_sanctions",
        "au_dfat_sanctions", "nz_russia_sanctions", "jp_mof_sanctions", "fr_tresor_gels_avoir",
    ],
    # A vessel that is NOT formally sanctioned becomes a pipeline candidate if it
    # appears in one of these watchlists.
    "watchlist_datasets": ["ua_war_sanctions"],
    # Any dataset id containing one of these words also counts as a watchlist.
    "watchlist_keywords": ["shadow", "dark_fleet"],
    # Risk tags that mark a vessel as a suspected shadow fleet member.
    "watchlist_risk_tags": ["mare.shadow"],
}


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def imo_valid(s):
    if len(s) != 7 or not s.isdigit():
        return False
    d = [int(c) for c in s]
    return sum(d[i] * (7 - i) for i in range(6)) % 10 == d[6]


def clean_imo(v):
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    return s if imo_valid(s) else None


def split_list(v):
    out = []
    for part in str(v or "").replace(",", ";").split(";"):
        part = part.strip()
        if part:
            out.append(part)
    return out


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def download_maritime():
    """Return (csv_text, version_info). Tries the dataset index first."""
    version = None
    url = CSV_URL
    try:
        idx = json.loads(fetch(INDEX_URL))
        version = idx.get("version") or idx.get("updated_at") or idx.get("last_export")
        for res in idx.get("resources", []):
            if str(res.get("name", "")).endswith("maritime.csv") and res.get("url"):
                url = res["url"]
                break
    except Exception as e:  # the plain URL still works without the index
        print("index not read:", type(e).__name__, str(e)[:120], file=sys.stderr)
    return fetch(url).decode("utf-8", errors="replace"), {"version": version, "url": url}


def parse_maritime(text):
    rows = []
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        r = {str(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if r.get("type", "").upper() != "VESSEL":
            continue
        imo = clean_imo(r.get("imo"))
        if not imo:
            continue
        rows.append({
            "imo": imo,
            "name": r.get("caption") or r.get("name") or "",
            "risk": r.get("risk", ""),
            "flag": r.get("flag", ""),
            "mmsi": r.get("mmsi", ""),
            "url": r.get("url", ""),
            "datasets": split_list(r.get("datasets")),
            "aliases": split_list(r.get("aliases"))[:8],
        })
    return rows


def classify(rows, cfg):
    """Merge rows by IMO and decide sanctioned / watchlist-only / other."""
    risk_set = {x.lower() for x in cfg["sanctioned_risk_values"]}
    official = set(cfg["official_sanctions_datasets"])
    watch = set(cfg["watchlist_datasets"])
    words = [w.lower() for w in cfg["watchlist_keywords"]]
    tags = {t.lower() for t in cfg.get("watchlist_risk_tags", [])}
    by_imo = {}
    for r in rows:
        m = by_imo.setdefault(r["imo"], {**r, "datasets": [], "risks": []})
        for d in r["datasets"]:
            if d not in m["datasets"]:
                m["datasets"].append(d)
        if r["risk"] and r["risk"] not in m["risks"]:
            m["risks"].append(r["risk"])
        for k in ("flag", "mmsi", "url", "name"):
            if not m.get(k) and r.get(k):
                m[k] = r[k]
    for m in by_imo.values():
        ds = set(m["datasets"])
        risk_tags = {t.strip().lower() for x in m["risks"] for t in x.split(";") if t.strip()}
        m["sanctioned"] = bool(risk_tags & risk_set) or bool(ds & official)
        m["sanctioned_by"] = sorted(ds & official)
        m["watchlists"] = sorted(d for d in ds if d in watch or any(w in d.lower() for w in words))
        m["watchlists"] += sorted("tag:" + t for t in risk_tags & tags)
        m.pop("risk", None)
    return by_imo


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def read_manual():
    if not MANUAL.exists():
        return []
    with MANUAL.open(newline="") as f:
        out = []
        for r in csv.DictReader(f):
            imo = clean_imo(r.get("imo"))
            if imo:
                out.append({**{k: (v or "").strip() for k, v in r.items()}, "imo": imo})
        return out


def on_target(m, awaiting=""):
    """True when the vessel is on the list a candidate waits for (any official list if none named)."""
    if not m:
        return False
    return awaiting in m["sanctioned_by"] if awaiting else bool(m["sanctioned"])


def update_history(history, pool, by_imo, run_date, kind):
    """Record first-seen-unsanctioned dates and later sanction dates."""
    for c in pool:
        h = history.setdefault(c["imo"], {"name": c["name"], "kind": kind,
                                          "first_seen_unsanctioned": run_date, "sanctioned_seen": None})
        if kind == "manual":
            h["kind"] = "manual"
            if c.get("date_flagged"):
                h["date_flagged"] = c["date_flagged"]
            if c.get("awaiting"):
                h["awaiting"] = c["awaiting"]
    for imo, h in history.items():
        if h.get("sanctioned_seen"):
            continue
        now = by_imo.get(imo)
        if on_target(now, h.get("awaiting", "")):
            h["sanctioned_seen"] = run_date
            h["sanctioned_by"] = now["sanctioned_by"]
            start = h.get("date_flagged") or h["first_seen_unsanctioned"]
            try:
                h["lead_days"] = (dt.date.fromisoformat(run_date) - dt.date.fromisoformat(start)).days
            except ValueError:
                h["lead_days"] = None
    return history


def update_baseline(baseline, by_imo, run_date, cfg):
    """Baseline for the hit rate: vessels listed by U.S. allies but not by the U.S.,
    and the first weekly check that finds the U.S. has added them. A flagged ship that
    allies already list is only a meaningful call if it is designated sooner or more
    often than this group as a whole."""
    allied = set(cfg["official_sanctions_datasets"]) - NOT_ALLIED
    baseline.setdefault("started", run_date)
    ships = baseline.setdefault("vessels", {})
    for imo, m in by_imo.items():
        ds = set(m["sanctioned_by"])
        if ds & allied and not ds & US_LISTS and imo not in ships:
            ships[imo] = {"first_seen": run_date, "us_listed": None}
    for imo, b in ships.items():
        m = by_imo.get(imo)
        if not b["us_listed"] and m and set(m["sanctioned_by"]) & US_LISTS:
            b["us_listed"] = run_date
            b["days"] = (dt.date.fromisoformat(run_date) - dt.date.fromisoformat(b["first_seen"])).days
    added = [b for b in ships.values() if b["us_listed"]]
    days = sorted(b["days"] for b in added)
    weeks = max(1, (dt.date.fromisoformat(run_date) - dt.date.fromisoformat(baseline["started"])).days // 7)
    return {"started": baseline["started"], "weeks": weeks, "tracked": len(ships),
            "us_added": len(added), "still_allied_only": len(ships) - len(added),
            "share_added": round(len(added) / len(ships), 4) if ships else None,
            "median_days": days[len(days) // 2] if days else None}


def build(text, version, run_date, cfg=None, vessels=None, manual=None, history=None, baseline=None):
    cfg = {**DEFAULT_CONFIG, **(cfg or {})}
    by_imo = classify(parse_maritime(text), cfg)
    vessels = vessels or []
    manual = manual or []
    history = history or {}

    risk_counts, ds_counts = {}, {}
    for m in by_imo.values():
        for r in m["risks"] or ["(none)"]:
            risk_counts[r] = risk_counts.get(r, 0) + 1
        for d in m["datasets"]:
            ds_counts[d] = ds_counts.get(d, 0) + 1

    pipeline = sorted((m for m in by_imo.values() if not m["sanctioned"] and m["watchlists"]),
                      key=lambda m: m["name"])
    manual_out = []
    for c in manual:
        m = by_imo.get(c["imo"])
        manual_out.append({**c, "sanctioned_now": on_target(m, c.get("awaiting", "")),
                           "sanctioned_by": m["sanctioned_by"] if m else [],
                           "opensanctions_url": m["url"] if m else ""})
    open_manual = [c for c in manual_out if not c["sanctioned_now"]]

    update_history(history, [{"imo": m["imo"], "name": m["name"]} for m in pipeline], by_imo, run_date, "pipeline")
    update_history(history, [{"imo": c["imo"], "name": c.get("name", ""), "date_flagged": c.get("date_flagged"),
                              "awaiting": c.get("awaiting", "")}
                             for c in open_manual], by_imo, run_date, "manual")

    watch_check = []
    for v in vessels:
        m = by_imo.get(str(v["imo"]))
        watch_check.append({"imo": str(v["imo"]), "name": v["name"], "status": v.get("status"),
                            "in_opensanctions": bool(m), "sanctioned_now": bool(m and m["sanctioned"]),
                            "sanctioned_by": m["sanctioned_by"] if m else [],
                            "watchlists": m["watchlists"] if m else [],
                            "opensanctions_url": m["url"] if m else ""})

    baseline_summary = update_baseline(baseline if baseline is not None else {}, by_imo, run_date, cfg)
    hits = sorted(({"imo": k, **h} for k, h in history.items() if h.get("sanctioned_seen")),
                  key=lambda h: h["sanctioned_seen"], reverse=True)
    out = {
        "generated": run_date,
        "source": {"name": "OpenSanctions maritime export", "license": "CC BY-NC 4.0", **version},
        "counts": {"vessels_in_file": len(by_imo),
                   "formally_sanctioned": sum(1 for m in by_imo.values() if m["sanctioned"]),
                   "pipeline_candidates": len(pipeline), "manual_candidates": len(manual_out),
                   "hits": len(hits)},
        "manual_candidates": manual_out,
        "pipeline_candidates": [{k: m[k] for k in ("imo", "name", "flag", "mmsi", "url", "watchlists", "datasets", "aliases")}
                                | {"first_seen_unsanctioned": history[m["imo"]]["first_seen_unsanctioned"]}
                                for m in pipeline],
        "watchlist_check": watch_check,
        "scoreboard": hits,
        "baseline": baseline_summary,
        "diagnostics": {"risk_values": risk_counts,
                        "top_datasets": dict(sorted(ds_counts.items(), key=lambda kv: -kv[1])[:40])},
    }
    out["_sanctioned"] = [{"imo": m["imo"], "name": m["name"], "flag": m["flag"],
                           "mmsi": [x for x in split_list(m["mmsi"]) if x.isdigit() and len(x) == 9],
                           "sanctioned_by": m["sanctioned_by"]}
                          for m in sorted(by_imo.values(), key=lambda m: m["imo"]) if m["sanctioned"]]
    return out, history


def main():
    run_date = today().isoformat()
    text, version = download_maritime()
    cfg = load_json(CONFIG, {})
    baseline = load_json(BASELINE, {})
    out, history = build(text, version, run_date, cfg, load_json(VESSELS, []), read_manual(), load_json(HISTORY, {}), baseline)
    BASELINE.write_text(json.dumps(baseline, ensure_ascii=False) + "\n")
    SANCTIONED_OUT.write_text(json.dumps(out.pop("_sanctioned"), ensure_ascii=False) + "\n")
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    HISTORY.write_text(json.dumps(history, indent=1, ensure_ascii=False) + "\n")
    c = out["counts"]
    print(f"{c['vessels_in_file']} vessels in file, {c['formally_sanctioned']} formally sanctioned, "
          f"{c['pipeline_candidates']} pipeline candidates, {c['manual_candidates']} manual, {c['hits']} hits")
    print("allied-only baseline:", json.dumps(out["baseline"]))
    print("risk values:", json.dumps(out["diagnostics"]["risk_values"]))
    for w in out["watchlist_check"]:
        if not w["sanctioned_now"]:
            print("watchlist vessel not shown as sanctioned:", w["imo"], w["name"], w["status"])
    return 0 if c["vessels_in_file"] else 2


if __name__ == "__main__":
    sys.exit(main())
