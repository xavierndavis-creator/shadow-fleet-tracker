#!/usr/bin/env python3
"""Listen to aisstream.io (plus Finland's and Norway's open AIS feeds) for the
watchlist vessels and record what is heard.

How it works
- Connection A subscribes to ShipStaticData for the whole world. Those messages
  carry the IMO number, which survives renaming and reflagging, so a watchlist
  vessel is recognised by IMO whatever MMSI it is using today.
- Connection B subscribes to position reports for the MMSIs learned so far,
  which fills in the track between static messages.
- Everything heard is merged into data/positions.json.

The API key is read from the AISSTREAM_API_KEY environment variable and is
never written to disk or printed.
"""
import asyncio
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VESSELS = ROOT / "data" / "vessels.json"
POSITIONS = ROOT / "data" / "positions.json"
URL = "wss://stream.aisstream.io/v0/stream"
WORLD = [[[-90, -180], [90, 180]]]
MIN_MOVE_KM = 2.0        # skip points closer than this to the last one...
MIN_GAP_MIN = 60         # ...unless this much time has passed
MAX_TRACK = 3000         # points kept per watchlist vessel
MAX_TRACK_OTHER = 60     # points kept per other sanctioned vessel
OTHER_KEEP_DAYS = 14     # track points older than this are dropped for other sanctioned vessels
OTHER_DROP_DAYS = 30     # other sanctioned vessels not heard for this long are removed
SANCTIONED = ROOT / "data" / "sanctioned_vessels.json"
ENCOUNTERS = ROOT / "data" / "encounters.json"
PORTS = ROOT / "data" / "ports.json"
PORTS_EXTRA = ROOT / "data" / "ports_extra.json"
DISCOVERY = ROOT / "data" / "discovery.json"
IRAN_FLEET = ROOT / "data" / "iran_fleet.json"
# Working memory kept in GitHub's private Actions cache, never committed:
# the full position state between runs, and every close approach the detector
# is still weighing (including ships it will reject, which are not published).
STATE_DIR = ROOT / ".state"
STATE_POSITIONS = STATE_DIR / "positions.json"
STATE_ENCOUNTERS = STATE_DIR / "encounters_full.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import encounters as enc  # noqa: E402
import regional  # noqa: E402
import spoofing  # noqa: E402
SPOOF_FILTER_VERSION = 1   # bump to re-clean every stored track with the current rules
_filters = {}              # imo -> spoofing.Filter (in memory, per run)
SPOOF_STATS = {}           # rejections this run, by reason
MAX_RUNS = 120           # run-log entries kept
MAX_MMSI_FILTER = 50     # aisstream's per-subscription MMSI filter limit
RESUBSCRIBE_MIN_S = 300  # minimum seconds between position-feed reconnects


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def km(a_lat, a_lon, b_lat, b_lon):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def pick(d, *names):
    """Read a key whatever its capitalisation (the feed is not consistent)."""
    low = {str(k).lower(): v for k, v in (d or {}).items()}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    return None


def clean(s):
    return str(s or "").replace("@", " ").strip()[:60]


def valid_pos(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return round(lat, 4), round(lon, 4)


def load_watch():
    rows = json.loads(VESSELS.read_text())
    return {int(r["imo"]): {**r, "group": "watch"} for r in rows if r.get("status") in ("Designated", "Watch")}


def load_targets():
    """Watchlist ships plus every vessel on an official sanctions list (from the discovery job)."""
    targets = load_watch()
    if SANCTIONED.exists():
        for r in json.loads(SANCTIONED.read_text()):
            imo = int(r["imo"])
            if imo in targets:
                targets[imo].setdefault("listed_mmsi", r.get("mmsi", []))
                continue
            targets[imo] = {"name": r.get("name", ""), "group": "sanctioned",
                            "sanctioned_by": r.get("sanctioned_by", []), "flag": r.get("flag", "")}
    # Treasury's Iran-linked vessels: marked so the site and the detector can single them out.
    if IRAN_FLEET.exists():
        for r in json.loads(IRAN_FLEET.read_text()).get("vessels", []):
            imo = int(r["imo"])
            if imo not in targets:
                targets[imo] = {"name": r.get("name", ""), "group": "sanctioned",
                                "sanctioned_by": ["us_ofac_sdn"], "flag": r.get("flag", "")}
            targets[imo]["iran"] = True
    return targets


def load_state():
    """Use whichever copy is newer: the committed file or the cached working copy."""
    s = {}
    for f in (POSITIONS, STATE_POSITIONS):
        if f.exists():
            cand = json.loads(f.read_text())
            if cand.get("generated", "") >= s.get("generated", ""):
                s = cand
    s.setdefault("runs", [])
    s.setdefault("vessels", {})
    if s.get("spoof_filter") != SPOOF_FILTER_VERSION:
        # One-off clean of tracks recorded before the spoofing filter existed.
        for rec in s["vessels"].values():
            kept, dropped = spoofing.clean_track(rec.get("track", []))
            if dropped:
                rec["track"] = kept
                rec["spoof_rejected"] = rec.get("spoof_rejected", 0) + dropped
        s["spoof_filter"] = SPOOF_FILTER_VERSION
    return s


def add_point(rec, t, pos, sog, src, key=None):
    """Append a track point unless it barely differs from the last one or looks spoofed."""
    track = rec.setdefault("track", [])
    f = _filters.setdefault(key or id(rec), spoofing.Filter())
    why = f.check(track[-1] if track else None, t, pos[0], pos[1])
    if why:
        rec["spoof_rejected"] = rec.get("spoof_rejected", 0) + 1
        rec["spoof_last"] = iso(t)
        SPOOF_STATS[why] = SPOOF_STATS.get(why, 0) + 1
        return False
    if track:
        last = track[-1]
        age = (t - dt.datetime.strptime(last["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)).total_seconds() / 60
        if km(last["lat"], last["lon"], pos[0], pos[1]) < MIN_MOVE_KM and age < MIN_GAP_MIN:
            rec["last_heard"] = iso(t)
            return False
    point = {"t": iso(t), "lat": pos[0], "lon": pos[1], "src": src}
    if sog is not None:
        try:
            point["sog"] = round(float(sog), 1)
        except (TypeError, ValueError):
            pass
    track.append(point)
    if rec.get("group") == "sanctioned":
        cutoff = iso(t - dt.timedelta(days=OTHER_KEEP_DAYS))
        track[:] = [p for p in track if p["t"] >= cutoff][-MAX_TRACK_OTHER:]
    else:
        del track[:-MAX_TRACK]
    rec["last_heard"] = iso(t)
    return True


def handle(msg, state, watch, mmsi_to_imo, t=None, detector=None):
    """Merge one feed message into state. Returns the IMO matched, or None."""
    t = t or now()
    kind = msg.get("MessageType")
    meta = msg.get("MetaData") or {}
    mmsi = pick(meta, "MMSI")
    pos = valid_pos(pick(meta, "latitude"), pick(meta, "longitude"))
    body = (msg.get("Message") or {}).get(kind) or {}
    if kind == "ShipStaticData":
        try:
            imo = int(pick(body, "ImoNumber") or 0)
        except (TypeError, ValueError):
            imo = 0
        if detector is not None and pos and mmsi is not None:
            detector.update(mmsi, t, pos[0], pos[1], imo=imo or None,
                            name=clean(pick(body, "Name") or pick(meta, "ShipName")) or None,
                            ship_type=pick(body, "Type"))
        if detector is not None and mmsi is not None:
            detector.static(mmsi, t, pick(body, "MaximumStaticDraught"))
        if imo > 0:
            # Diagnostic: proves the feed's IMO field is being read at all.
            state["_imo_seen"] = state.get("_imo_seen", 0) + 1
        if imo not in watch:
            return None
        rec = state["vessels"].setdefault(str(imo), {})
        target = watch[imo]
        rec["group"] = target.get("group", "watch")
        if rec["group"] == "sanctioned":
            rec["list_name"] = target.get("name", "")
            rec["sanctioned_by"] = target.get("sanctioned_by", [])
        if target.get("iran"):
            rec["iran"] = True
        if mmsi is not None:
            seen = rec.setdefault("mmsi_seen", [])
            if mmsi not in seen:
                seen.append(mmsi)
            rec["mmsi"] = mmsi
            mmsi_to_imo[int(mmsi)] = imo
        name = clean(pick(body, "Name") or pick(meta, "ShipName"))
        if name:
            names = rec.setdefault("names_seen", [])
            if name not in names:
                names.append(name)
            rec["name_broadcast"] = name
        dest = clean(pick(body, "Destination"))
        if dest:
            rec["destination"] = dest
        draught = pick(body, "MaximumStaticDraught")
        if isinstance(draught, (int, float)) and draught > 0:
            m = round(float(draught), 1)
            if rec.get("draught_m") != m:
                rec["draught_history"] = (rec.get("draught_history", []) + [{"t": iso(t), "m": m}])[-20:]
            rec["draught_m"] = m
        rec["static_heard"] = iso(t)
        rec.pop("identity_unconfirmed", None)   # the ship itself has now broadcast this IMO number
        if pos:
            add_point(rec, t, pos, None, msg.get("_feed") or "static", key=imo)
        return imo
    if kind != "ShipStaticData" and "_pos_sample" not in state:
        # Diagnostic: keep one raw message from the position feed (public AIS data only).
        state["_pos_sample"] = json.dumps(msg)[:700]
    if not pos:
        pos = valid_pos(pick(body, "Latitude"), pick(body, "Longitude"))
    if mmsi is None:
        mmsi = pick(body, "UserID")
    if mmsi is not None and int(mmsi) in mmsi_to_imo and pos:
        imo = mmsi_to_imo[int(mmsi)]
        if detector is not None:
            detector.update(mmsi, t, pos[0], pos[1], imo=imo)
        rec = state["vessels"].setdefault(str(imo), {})
        # A radio ID taken from public records (not yet confirmed by the ship's own IMO
        # broadcast to this listener) could belong to another ship after reuse, so its
        # positions are kept but marked as unconfirmed until the ship confirms it.
        confirmed = int(mmsi) in {int(x) for x in rec.get("mmsi_seen", [])}
        if not confirmed:
            rec["identity_unconfirmed"] = True
            rec["mmsi_unconfirmed"] = int(mmsi)
        add_point(rec, t, pos, pick(body, "Sog"), (msg.get("_feed") or "position") + ("" if confirmed else "-unconfirmed"),
                  key=imo)
        return imo
    return None


async def stream(sub, on_msg, deadline, counter, stop=None):
    import websockets
    delay = 2
    while now() < deadline and not (stop and stop.is_set()):
        try:
            async with websockets.connect(URL, max_size=2 ** 22, open_timeout=60) as ws:
                await ws.send(json.dumps(sub))
                delay = 2
                while now() < deadline and not (stop and stop.is_set()):
                    left = (deadline - now()).total_seconds()
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=max(1, min(30, left)))
                    except asyncio.TimeoutError:
                        continue
                    data = json.loads(raw)
                    if "error" in data or "Error" in data:
                        print("feed error:", str(data)[:200], file=sys.stderr)
                        counter["errors"] += 1
                        break
                    if data.get("MessageType") == "SubscriptionConfirmation":
                        continue
                    counter["messages"] += 1
                    on_msg(data)
        except Exception as e:  # network drops are routine: reconnect
            counter["errors"] += 1
            print("connection problem:", type(e).__name__, str(e)[:120], file=sys.stderr)
        await asyncio.sleep(min(delay, 30))
        delay *= 2


def build_mmsi_map(targets, state):
    """Radio IDs to follow. Watchlist ships get hand-found and officially listed IDs;
    other sanctioned ships only get IDs this listener has confirmed from their own
    IMO broadcast, so a reused or stale radio ID never puts a sanctioned label on
    the wrong ship."""
    m2i = {}
    for imo, rec in state["vessels"].items():
        if imo.isdigit() and int(imo) in targets:
            for m in rec.get("mmsi_seen", []):
                m2i[int(m)] = int(imo)
    seed_file = ROOT / "data" / "mmsi_seed.json"
    if seed_file.exists():
        for imo, entry in json.loads(seed_file.read_text()).items():
            if imo.isdigit() and targets.get(int(imo), {}).get("group") == "watch":
                for m in entry.get("mmsi", []):
                    m2i[int(m)] = int(imo)
    for imo, t in targets.items():
        if t.get("group") == "watch":
            for m in t.get("listed_mmsi", []):
                if str(m).isdigit() and len(str(m)) == 9:
                    m2i[int(m)] = imo
    return m2i


def priority_mmsis(m2i, targets, limit=MAX_MMSI_FILTER):
    """The position-report filter holds only so many radio IDs: watchlist ships first."""
    watch_first = sorted(m2i, key=lambda m: (targets.get(m2i[m], {}).get("group") != "watch", m))
    return watch_first[:limit]


def make_detector(targets):
    ports = json.loads(PORTS.read_text()).get("ports", []) if PORTS.exists() else []
    if PORTS_EXTRA.exists():
        ports += json.loads(PORTS_EXTRA.read_text()).get("ports", [])
    disc = json.loads(DISCOVERY.read_text()) if DISCOVERY.exists() else {}
    wl = {int(c["imo"]) for c in disc.get("pipeline_candidates", []) if str(c.get("imo", "")).isdigit()}
    src = STATE_ENCOUNTERS if STATE_ENCOUNTERS.exists() else ENCOUNTERS
    old = json.loads(src.read_text()).get("encounters", []) if src.exists() else []
    return enc.Detector(targets, ports=ports, watchlist_imos=wl, encounters={e["id"]: e for e in old})


def save_encounters(detector, t):
    detector.prune(t)
    rows = sorted(detector.encounters.values(), key=lambda e: e["last_seen"], reverse=True)
    rules = {"within_km": enc.ENCOUNTER_KM, "max_skew_min": enc.MAX_SKEW_MIN, "min_obs": enc.QUALIFY_OBS,
             "min_span_min": enc.QUALIFY_SPAN_MIN, "port_km": enc.PORT_KM, "keep_days": enc.KEEP_DAYS,
             "transit_knots": enc.TRANSIT_KNOTS, "spoofed_positions": "dropped"}
    STATE_DIR.mkdir(exist_ok=True)
    STATE_ENCOUNTERS.write_text(json.dumps({"generated": iso(t), "encounters": rows}, ensure_ascii=False) + "\n")
    public = [e for e in rows if e.get("qualified")]
    reasons = {}
    for e in rows:
        if not e.get("qualified"):
            for r in e.get("not_qualified_because", []) or ["other"]:
                reasons[r] = reasons.get(r, 0) + 1
    # Only qualified leads are published. Ships in rejected approaches (often
    # innocent vessels at anchorages) are counted, never named.
    ENCOUNTERS.write_text(json.dumps({"generated": iso(t), "rules": rules,
        "not_published": {"approaches": len(rows) - len(public), "reasons": reasons},
        "encounters": public}, indent=1, ensure_ascii=False) + "\n")
    return len(public)


def prune_others(state, t):
    cutoff = iso(t - dt.timedelta(days=OTHER_DROP_DAYS))
    for imo in [k for k, r in state["vessels"].items()
                if r.get("group") == "sanctioned" and r.get("last_heard", "") < cutoff]:
        del state["vessels"][imo]


async def main():
    key = os.environ.get("AISSTREAM_API_KEY", "").strip()
    if not key:
        print("AISSTREAM_API_KEY is not set. Add it as a repository secret.", file=sys.stderr)
        return 1
    seconds = int(os.environ.get("LISTEN_SECONDS", "1500"))
    watch = load_targets()
    state = load_state()
    detector = make_detector(watch)
    mmsi_to_imo = build_mmsi_map(watch, state)
    started = now()
    deadline = started + dt.timedelta(seconds=seconds)
    heard = set()
    c_static = {"messages": 0, "errors": 0}
    c_pos = {"messages": 0, "errors": 0}

    def on_msg(m):
        imo = handle(m, state, watch, mmsi_to_imo, detector=detector)
        if imo:
            heard.add(imo)

    async def positions():
        # Re-subscribe whenever a new MMSI is learned from the static feed.
        while now() < deadline:
            known = priority_mmsis(mmsi_to_imo, watch)
            if not known:
                await asyncio.sleep(20)
                continue
            stop = asyncio.Event()

            async def watch_for_new(n=len(mmsi_to_imo), started=now()):
                # Reconnecting too often makes the feed refuse new connections, so
                # pick up newly learned radio IDs at most once every few minutes.
                while now() < deadline and (len(mmsi_to_imo) == n or
                                            (now() - started).total_seconds() < RESUBSCRIBE_MIN_S):
                    await asyncio.sleep(15)
                stop.set()

            sub = {"APIKey": key, "BoundingBoxes": WORLD,
                   "FiltersShipMMSI": [str(m) for m in known],
                   "FilterMessageTypes": ["PositionReport", "StandardClassBPositionReport"]}
            await asyncio.gather(stream(sub, on_msg, deadline, c_pos, stop), watch_for_new())

    c_fi = {"messages": 0, "errors": 0}
    c_no = {"messages": 0, "errors": 0}
    sink = regional.Sink(handle, state, watch, mmsi_to_imo, detector, heard)
    extra = []
    if os.environ.get("FEED_FINLAND", "1") == "1":
        extra.append(regional.finland(sink, deadline, c_fi, now))
    if os.environ.get("FEED_NORWAY", "0") == "1":
        extra.append(regional.norway(sink, deadline, c_no, now))

    static_sub = {"APIKey": key, "BoundingBoxes": WORLD, "FilterMessageTypes": ["ShipStaticData"]}
    await asyncio.gather(stream(static_sub, on_msg, deadline, c_static), positions(), *extra)

    prune_others(state, now())
    qualified = save_encounters(detector, now())
    watch_heard = sum(1 for i in heard if watch.get(i, {}).get("group") == "watch")
    state["generated"] = iso(now())
    state["runs"].append({"started": iso(started), "seconds": seconds,
                          "static_messages": c_static["messages"],
                          "static_with_imo": state.pop("_imo_seen", 0),
                          "position_sample": state.pop("_pos_sample", None),
                          "position_messages": c_pos["messages"],
                          "finland_messages": c_fi["messages"],
                          "norway_messages": c_no["messages"] if os.environ.get("FEED_NORWAY", "0") == "1" else "feed off",
                          "watchlist_heard": watch_heard,
                          "sanctioned_heard": len(heard) - watch_heard,
                          "spoofed_positions_dropped": dict(SPOOF_STATS),
                          "spoofed_reports_ignored_by_detector": detector.spoof_skipped,
                          "encounter_observations": detector.new_obs,
                          "qualified_encounters_total": qualified,
                          "errors": c_static["errors"] + c_pos["errors"],
                          "regional_errors": c_fi["errors"] + c_no["errors"]})
    del state["runs"][:-MAX_RUNS]
    POSITIONS.write_text(json.dumps(state, indent=1) + "\n")
    STATE_DIR.mkdir(exist_ok=True)
    STATE_POSITIONS.write_text(json.dumps(state) + "\n")
    print(f"listened {seconds}s: {c_static['messages']} static, {c_pos['messages']} position, "
          f"{c_fi['messages']} Finland, {c_no['messages']} Norway messages, "
          f"{watch_heard} watchlist and {len(heard) - watch_heard} other sanctioned vessels heard")
    # A run that received nothing at all usually means a bad key or a feed outage.
    return 2 if c_static["messages"] == 0 else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
