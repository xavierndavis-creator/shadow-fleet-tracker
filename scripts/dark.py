#!/usr/bin/env python3
"""Weekly pull of satellite radar detections of "dark" ships from Global Fishing Watch.

Satellite radar (Sentinel-1 SAR) sees large vessels whether or not their AIS
transponder is on. Global Fishing Watch matches each detection against AIS;
a detection with no AIS match is a ship that was there but was not
broadcasting. Clusters of those in known transfer zones are the signal.

Data: Global Fishing Watch 4Wings API, dataset public-global-sar-presence,
non-commercial use. Detections run about five days behind.

The token is read from GFW_API_TOKEN and never printed or saved. Without it
the script exits quietly so the weekly job still succeeds.
"""
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "dark_detections.json"
API = "https://gateway.api.globalfishingwatch.org/v3/4wings/report"
DATASET = "public-global-sar-presence:latest"
LOOKBACK_DAYS = 35
LAG_DAYS = 5
BASE_FILTER = "matched='false'"
# Global Fishing Watch has no length filter for radar detections, but its classifier
# marks detections as likely non-fishing. Small fishing boats rarely carry AIS and
# crowd busy waters, so the map shows only likely non-fishing detections when the
# filter works. Spellings are tried in order, because the API documents the
# thresholds but not the exact filter syntax.
NON_FISHING_FILTERS = [
    "matched='false' AND neural_vessel_type='Likely non-fishing'",
    "matched='false' AND neural_vessel_type <= 0.1",
]

# Iran's main loading terminal plus ship-to-ship transfer areas named in public
# reporting on Iran's oil trade.
# Boxes are [west, south, east, north].
ZONES = {
    "kharg-island": {"name": "Kharg Island, Iran's main crude export terminal", "bbox": [50.0, 28.9, 50.7, 29.5]},
    "gulf-of-oman": {"name": "Gulf of Oman (off Fujairah and Sohar)", "bbox": [55.5, 23.5, 59.5, 25.8]},
    "strait-of-hormuz": {"name": "Strait of Hormuz approaches", "bbox": [54.5, 25.8, 57.0, 27.2]},
    "eastern-johor": {"name": "Off eastern Johor, Malaysia", "bbox": [103.8, 1.0, 105.6, 2.6]},
    "south-china-sea-east-malaysia": {"name": "South China Sea, off Tanjung Pelepas to Pulau Tioman",
                                      "bbox": [103.9, 2.2, 105.0, 3.2]},
    # Control: busy, well covered by AIS receivers, little reported sanctions activity.
    # The share of detections with no AIS match here is the yardstick for the other areas.
    "control-rotterdam": {"name": "Control area: Rotterdam approaches", "bbox": [3.3, 51.8, 4.1, 52.2], "control": True},
}


def polygon(b):
    w, s, e, n = b
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def query(token, bbox, start, end, flt=BASE_FILTER):
    params = {
        "spatial-resolution": "HIGH", "temporal-resolution": "DAILY", "format": "JSON",
        "datasets[0]": DATASET, **({"filters[0]": flt} if flt else {}),
        "date-range": f"{start},{end}",
    }
    url = API + "?" + urllib.parse.urlencode(params)
    body = json.dumps({"geojson": polygon(bbox)}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json",
        "User-Agent": "ShadowFleetTracker/1.0 (+https://github.com/xavierndavis-creator/shadow-fleet-tracker)"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())


def cells(resp):
    """Pull {date, lat, lon, detections} rows out of a 4Wings JSON report."""
    out = []
    for entry in (resp or {}).get("entries", []):
        for rows in (entry or {}).values():
            for r in rows or []:
                try:
                    out.append({"date": str(r.get("date", ""))[:10],
                                "lat": round(float(r["lat"]), 3), "lon": round(float(r["lon"]), 3),
                                "detections": int(r.get("detections") or 1)})
                except (KeyError, TypeError, ValueError):
                    continue
    return sorted(out, key=lambda c: (c["date"], c["lat"], c["lon"]))


def spots(zone_cells, limit=1500):
    """Merge daily cells into map spots: total detections, days seen, first and last date."""
    m = {}
    for c in zone_cells:
        k = (round(c["lat"], 2), round(c["lon"], 2))
        s = m.setdefault(k, {"lat": k[0], "lon": k[1], "detections": 0, "days": set()})
        s["detections"] += c["detections"]
        s["days"].add(c["date"])
    out = [{"lat": s["lat"], "lon": s["lon"], "detections": s["detections"], "days": len(s["days"]),
            "first": min(s["days"]), "last": max(s["days"])} for s in m.values()]
    return sorted(out, key=lambda s: -s["detections"])[:limit]


def summarise(zone_cells):
    by_day = {}
    for c in zone_cells:
        by_day[c["date"]] = by_day.get(c["date"], 0) + c["detections"]
    return {"detections": sum(by_day.values()), "days_with_detections": len(by_day),
            "busiest_day": max(by_day.items(), key=lambda kv: kv[1])[0] if by_day else None,
            "by_day": dict(sorted(by_day.items()))}


def main():
    token = os.environ.get("GFW_API_TOKEN", "").strip()
    if not token:
        print("GFW_API_TOKEN is not set; skipping the radar pull. Add it as a repository secret to turn this on.")
        return 0
    today = dt.date.today()
    end = today - dt.timedelta(days=LAG_DAYS)
    start = end - dt.timedelta(days=LOOKBACK_DAYS)
    zones, failed = {}, 0
    nf = None  # the non-fishing filter spelling that works, once found
    tried = False
    for zid, z in ZONES.items():
        try:
            rows = cells(query(token, z["bbox"], start.isoformat(), end.isoformat()))
            total = summarise(rows)["detections"]
            shown = rows
            if nf is None and not tried and total:
                tried = True
                for flt in NON_FISHING_FILTERS:
                    try:
                        sub = cells(query(token, z["bbox"], start.isoformat(), end.isoformat(), flt))
                    except Exception as e:
                        print(f"filter not accepted ({getattr(e, 'code', type(e).__name__)}): {flt}", file=sys.stderr)
                        continue
                    # A filter that silently drops every detection is a misspelling, not a result.
                    if summarise(sub)["detections"]:
                        nf, shown = flt, sub
                        break
            elif nf:
                shown = cells(query(token, z["bbox"], start.isoformat(), end.isoformat(), nf))
            try:
                everything = summarise(cells(query(token, z["bbox"], start.isoformat(), end.isoformat(), None)))["detections"]
            except Exception:
                everything = None
            share = round(total / everything, 3) if everything else None
            zones[zid] = {**z, **summarise(shown), "all_unmatched": total, "all_detections": everything,
                          "unmatched_share": share, "spots": spots(shown)}
            print(f"{zid}: {everything} detections, {total} unmatched ({share}), {zones[zid]['detections']} shown")
        except Exception as e:
            failed += 1
            msg = str(getattr(e, "code", "")) or type(e).__name__
            detail = ""
            if hasattr(e, "read"):
                try:
                    detail = e.read().decode("utf-8", "replace")[:300].replace(token, "***")
                except Exception:
                    pass
            print(f"{zid}: request failed ({msg}) {detail}", file=sys.stderr)
    if not zones:
        return 1
    OUT.write_text(json.dumps({
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "source": "Global Fishing Watch, public-global-sar-presence (non-commercial use)",
        "filter": nf or BASE_FILTER,
        "non_fishing_only": bool(nf),
        "note": ("Each detection is a vessel seen by satellite radar that did not match any AIS "
                 "broadcast. It is a lead, not an identification: radar cannot read a ship's name."),
        "zones": zones}, indent=1) + "\n")
    return 0 if failed == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
