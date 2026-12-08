"""Ship-to-ship encounter detector.

Every ship in coverage broadcasts an identity message with its position every
few minutes. This module keeps the latest position of every ship heard, and
records an encounter whenever a sanctioned or watchlist ship and another ship
are reported within ENCOUNTER_KM of each other within MAX_SKEW_MIN minutes.

An encounter "qualifies" as a lead only when it looks like a transfer at sea:
seen repeatedly over a span of time, away from major ports, and with a tanker
or gas carrier on the other side. Everything else is kept as context.

AIS proximity has innocent explanations (anchorages, bunkering, port work,
shared berths). A qualifying encounter is a lead to check, not a finding.
"""
import datetime as dt
import math

import spoofing
from landmask import inland

ENCOUNTER_KM = 0.4        # two hulls alongside report positions well inside this
MAX_SKEW_MIN = 10         # the two position reports must be this close in time
OBS_GAP_MIN = 5           # count a new observation for a pair at most this often
QUALIFY_OBS = 2           # observations needed to qualify
QUALIFY_SPAN_MIN = 20     # first-to-last span needed to qualify
PORT_KM = 8               # closer than this to a major port counts as port operations
KEEP_DAYS = 90            # encounters not seen for this long are dropped
MAX_SAMPLES = 20
DRAUGHT_FOLLOW_H = 48     # keep recording draught changes this long after two ships part
TRANSIT_KNOTS = 5         # ships moving faster than this together are passing in traffic, not transferring cargo
CELL_DEG = 0.05           # grid cell size for neighbour lookups (about 5 km)


def km(a_lat, a_lon, b_lat, b_lon):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def is_tanker(ship_type):
    try:
        return 80 <= int(ship_type) <= 89
    except (TypeError, ValueError):
        return False


class PortIndex:
    def __init__(self, ports):
        self.cells = {}
        for lat, lon, name in ports:
            self.cells.setdefault((math.floor(lat), math.floor(lon)), []).append((lat, lon, name))

    def nearest(self, lat, lon):
        best = (None, None)
        fl, fo = math.floor(lat), math.floor(lon)
        for dlat in (-1, 0, 1):
            for dlon in (-1, 0, 1):
                for plat, plon, name in self.cells.get((fl + dlat, (fo + dlon + 180) % 360 - 180), []):
                    d = km(lat, lon, plat, plon)
                    if best[0] is None or d < best[0]:
                        best = (d, name)
        return best


class Detector:
    def __init__(self, targets, ports=None, watchlist_imos=None, encounters=None):
        """targets: {imo: {"name", "group", "sanctioned_by"}} for sanctioned and watchlist ships."""
        self.targets = targets
        self.watchlist_imos = set(watchlist_imos or [])
        self.ports = PortIndex(ports or [])
        self.encounters = encounters if encounters is not None else {}
        self.latest = {}   # mmsi -> {"t", "lat", "lon", "imo", "name", "type"}
        self.grid = {}     # cell -> set of mmsi
        self.cell_of = {}  # mmsi -> cell
        self.new_obs = 0
        self.spoof_skipped = 0
        self.draughts = {}  # mmsi -> (time, metres) from the latest static broadcast
        self.filters = {}  # mmsi -> spoofing.Filter
        # Re-check stored approaches against the current port list, so a place
        # added later (a shipyard, an anchorage) also clears older leads there.
        for e in self.encounters.values():
            if e.get("lat") is not None and e.get("lon") is not None and e.get("first_seen") and e.get("last_seen"):
                pk, pname = self.ports.nearest(e["lat"], e["lon"])
                e["port_km"] = None if pk is None else round(pk, 1)
                e["port_name"] = pname
                self._qualify(e)

    def _cell(self, lat, lon):
        return (math.floor(lat / CELL_DEG), math.floor(lon / CELL_DEG))

    def _ident(self, mmsi):
        return self.latest.get(mmsi, {})

    def _target_imo(self, info):
        imo = info.get("imo")
        return imo if imo in self.targets else None

    def update(self, mmsi, t, lat, lon, imo=None, name=None, ship_type=None):
        """Record a position report for a ship and check for nearby ships."""
        if mmsi is None or lat is None or lon is None:
            return
        mmsi = int(mmsi)
        prev = self.latest.get(mmsi, {})
        # Spoofed positions (see spoofing.py) never count. A transfer at sea cannot
        # happen inland, so inland reports are ignored outright for this purpose.
        last = {"t": prev["t"], "lat": prev["lat"], "lon": prev["lon"]} if prev.get("t") else None
        if inland(lat, lon) or self.filters.setdefault(mmsi, spoofing.Filter()).check(last, t, lat, lon):
            self.spoof_skipped += 1
            return
        info = {"t": t, "lat": lat, "lon": lon,
                "imo": int(imo) if imo else prev.get("imo"),
                "name": name or prev.get("name"),
                "type": ship_type if ship_type not in (None, 0) else prev.get("type")}
        self.latest[mmsi] = info
        cell = self._cell(lat, lon)
        old = self.cell_of.get(mmsi)
        if old != cell:
            if old is not None:
                self.grid.get(old, set()).discard(mmsi)
            self.grid.setdefault(cell, set()).add(mmsi)
            self.cell_of[mmsi] = cell
        a_target = self._target_imo(info)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for other in list(self.grid.get((cell[0] + dy, cell[1] + dx), ())):
                    if other == mmsi:
                        continue
                    o = self.latest[other]
                    if o.get("imo") and o.get("imo") == info.get("imo"):
                        continue  # same hull on two radio IDs
                    if abs((t - o["t"]).total_seconds()) > MAX_SKEW_MIN * 60:
                        continue
                    b_target = self._target_imo(o)
                    if not a_target and not b_target:
                        continue
                    d = km(lat, lon, o["lat"], o["lon"])
                    if d > ENCOUNTER_KM:
                        continue
                    # the listed ship is the "target"; if both are listed, order by IMO
                    if a_target and (not b_target or a_target <= b_target):
                        self._record(a_target, mmsi, other, t, lat, lon, d)
                    else:
                        self._record(b_target, other, mmsi, t, o["lat"], o["lon"], d)

    def static(self, mmsi, t, draught):
        """Note a ship's broadcast draught. A change during or soon after an approach is
        the best free sign that cargo moved: the ship giving oil rises, the one taking it sinks."""
        if mmsi is None or not isinstance(draught, (int, float)) or draught <= 0:
            return
        mmsi, m = int(mmsi), round(float(draught), 1)
        old = self.draughts.get(mmsi)
        self.draughts[mmsi] = (t, m)
        if old and old[1] == m:
            return
        for e in self.encounters.values():
            if (t - parse(e["last_seen"])).total_seconds() > DRAUGHT_FOLLOW_H * 3600:
                continue
            for side in ("target", "other"):
                if e[side].get("mmsi") == mmsi:
                    self._draught(e, side, t, m)

    @staticmethod
    def _draught(e, side, t, m):
        h = e.setdefault("draughts", {}).setdefault(side, [])
        if h and h[-1]["m"] == m:
            return
        h.append({"t": iso(t), "m": m})
        del h[:-10]

    def _status(self, info):
        imo = info.get("imo")
        if imo in self.targets:
            return self.targets[imo].get("group", "sanctioned")
        if imo in self.watchlist_imos:
            return "watchlist"
        return "none"

    def _record(self, target_imo, target_mmsi, other_mmsi, t, lat, lon, d):
        other = self._ident(other_mmsi)
        key = f"{target_imo}-{other.get('imo') or 'm' + str(other_mmsi)}"
        e = self.encounters.get(key)
        if e is None:
            tgt = self.targets[target_imo]
            e = self.encounters[key] = {
                "id": key,
                "target": {"imo": str(target_imo), "name": tgt.get("name", ""), "group": tgt.get("group", "sanctioned"),
                           "sanctioned_by": tgt.get("sanctioned_by", []), "mmsi": target_mmsi,
                           "iran": bool(tgt.get("iran"))},
                "other": {"mmsi": other_mmsi},
                "first_seen": iso(t), "last_seen": iso(t), "obs": 0, "min_km": round(d, 3), "samples": []}
        elif (t - parse(e["last_seen"])).total_seconds() < OBS_GAP_MIN * 60:
            e["min_km"] = min(e["min_km"], round(d, 3))
            return
        e["other"].update({k: v for k, v in {"imo": str(other["imo"]) if other.get("imo") else None,
                                             "name": other.get("name"), "type": other.get("type")}.items() if v})
        e["other"]["status"] = self._status(other)
        e["target"]["name_broadcast"] = self._ident(target_mmsi).get("name") or e["target"].get("name_broadcast")
        e["last_seen"] = iso(t)
        e["obs"] += 1
        e["min_km"] = min(e["min_km"], round(d, 3))
        e["lat"], e["lon"] = round(lat, 4), round(lon, 4)
        e["samples"] = (e["samples"] + [{"t": iso(t), "lat": round(lat, 4), "lon": round(lon, 4), "km": round(d, 3)}])[-MAX_SAMPLES:]
        pk, pname = self.ports.nearest(lat, lon)
        e["port_km"] = None if pk is None else round(pk, 1)
        e["port_name"] = pname
        for side, mm in (("target", target_mmsi), ("other", other_mmsi)):
            if mm in self.draughts:
                self._draught(e, side, *self.draughts[mm])
        self._qualify(e)
        self.new_obs += 1

    @staticmethod
    def _qualify(e):
        reasons = []
        span = (parse(e["last_seen"]) - parse(e["first_seen"])).total_seconds() / 60
        if e["obs"] < QUALIFY_OBS:
            reasons.append("seen once")
        if span < QUALIFY_SPAN_MIN:
            reasons.append("short")
        if e.get("port_km") is not None and e["port_km"] < PORT_KM:
            reasons.append("near port")
        if not is_tanker(e["other"].get("type")) and e["other"].get("status") == "none":
            reasons.append("other ship not a tanker")
        sm = e.get("samples", [])
        if len(sm) >= 2:
            hours = (parse(sm[-1]["t"]) - parse(sm[0]["t"])).total_seconds() / 3600
            moved = sum(km(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(sm, sm[1:]))
            if hours > 0 and moved / 1.852 / hours > TRANSIT_KNOTS:
                reasons.append("moving in traffic")
        if any(inland(p["lat"], p["lon"]) for p in sm):
            reasons.append("position on land (GPS spoofing)")
        e["span_min"] = round(span)
        e["qualified"] = not reasons
        e["not_qualified_because"] = reasons

    def prune(self, now):
        cutoff = iso(now - dt.timedelta(days=KEEP_DAYS))
        for k in [k for k, e in self.encounters.items() if e["last_seen"] < cutoff]:
            del self.encounters[k]
