"""Extra free AIS feeds that run alongside aisstream during a listen.

- Finland (Fintraffic Digitraffic): open REST API, CC BY 4.0, no key. Baltic
  Sea and Gulf of Finland, near Russia's Primorsk and Ust-Luga oil terminals.
- Norway (Kystverket open AIS): raw NMEA over TCP, NLOD licence, no
  registration. Norwegian coast, Svalbard, Equinor offshore stations and
  Norwegian satellites, which reach the Arctic route out of Murmansk.

Every message is turned into the same shape aisstream uses and passed to the
listener's handle(), so watchlist matching, sanctions matching and the
ship-to-ship detector work the same way whichever feed heard the ship.
"""
import asyncio
import datetime as dt
import gzip
import json
import sys
import urllib.request

FIN_BASE = "https://meri.digitraffic.fi/api/ais/v1"
FIN_USER = "ShadowFleetTracker/1.0"   # identifies the app, no personal data
FIN_POLL_S = 300                      # one poll every five minutes
FIN_MAX_AGE_MIN = 30                  # ignore positions older than this
NOR_HOST, NOR_PORT = "153.44.253.27", 5631


def _utc(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(microsecond=0)


class Sink:
    """Routes decoded messages from any feed into the listener's state."""

    def __init__(self, handle, state, targets, mmsi_to_imo, detector, heard):
        self.handle, self.state, self.targets = handle, state, targets
        self.m2i, self.detector, self.heard = mmsi_to_imo, detector, heard
        self.meta = {}   # mmsi -> {"imo", "name", "type"} learned from static messages
        self.last = {}   # mmsi -> (lat, lon, time) last position, for static messages without one

    def _done(self, imo):
        if imo:
            self.heard.add(imo)

    def static(self, feed, mmsi, t, imo=None, name=None, ship_type=None, dest=None, draught_m=None,
               use_last=True):
        try:
            mmsi = int(mmsi)
        except (TypeError, ValueError):
            return
        imo = imo if isinstance(imo, int) and imo > 0 else 0
        self.meta[mmsi] = {"imo": imo or None, "name": name or None, "type": ship_type}
        pos = self.last.get(mmsi) if use_last else None
        if pos and (t - pos[2]).total_seconds() > 600:   # only attach a fresh position
            pos = None
        meta = {"MMSI": mmsi, "ShipName": name or ""}
        if pos:
            meta.update(latitude=pos[0], longitude=pos[1])
        body = {"ImoNumber": imo, "Name": name or "", "Type": ship_type, "Destination": dest or ""}
        if draught_m:
            body["MaximumStaticDraught"] = draught_m
        msg = {"MessageType": "ShipStaticData", "MetaData": meta,
               "Message": {"ShipStaticData": body}, "_feed": feed}
        self._done(self.handle(msg, self.state, self.targets, self.m2i, t=t, detector=self.detector))

    def position(self, feed, mmsi, t, lat, lon, sog=None):
        try:
            mmsi, lat, lon = int(mmsi), float(lat), float(lon)
        except (TypeError, ValueError):
            return
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return
        self.last[mmsi] = (lat, lon, t)
        if mmsi in self.m2i:
            msg = {"MessageType": "PositionReport",
                   "MetaData": {"MMSI": mmsi, "latitude": lat, "longitude": lon},
                   "Message": {"PositionReport": {"Sog": sog}}, "_feed": feed}
            self._done(self.handle(msg, self.state, self.targets, self.m2i, t=t, detector=self.detector))
        elif self.detector is not None:
            m = self.meta.get(mmsi, {})
            self.detector.update(mmsi, t, round(lat, 4), round(lon, 4),
                                 imo=m.get("imo"), name=m.get("name"), ship_type=m.get("type"))


# ---------------------------------------------------------------- Finland

def _get_json(url):
    req = urllib.request.Request(url, headers={"Digitraffic-User": FIN_USER, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return json.loads(raw)


def fin_vessel(v):
    """One /vessels row -> static fields. Draught is published in tenths of a metre."""
    try:
        imo = int(v.get("imo") or 0)
    except (TypeError, ValueError):
        imo = 0
    d = v.get("draught")
    return dict(mmsi=v.get("mmsi"), imo=imo, name=str(v.get("name") or "").strip()[:60],
                ship_type=v.get("shipType"), dest=str(v.get("destination") or "").strip()[:60],
                draught_m=round(d / 10, 1) if isinstance(d, (int, float)) and d > 0 else None)


def fin_location(f):
    """One /locations GeoJSON feature -> (mmsi, time, lat, lon, sog) or None."""
    try:
        lon, lat = f["geometry"]["coordinates"][:2]
        p = f.get("properties") or {}
        mmsi = p.get("mmsi") or f.get("mmsi")
        return int(mmsi), _utc(int(p["timestampExternal"])), float(lat), float(lon), p.get("sog")
    except (KeyError, TypeError, ValueError, IndexError):
        return None


async def finland(sink, deadline, counter, now):
    since = None
    while now() < deadline:
        started = now()
        try:
            q = f"?from={int(since.timestamp() * 1000)}" if since else ""
            vessels = await asyncio.to_thread(_get_json, f"{FIN_BASE}/vessels{q}")
            locs = await asyncio.to_thread(_get_json, f"{FIN_BASE}/locations{q}")
            parsed = [x for x in (fin_location(f) for f in (locs or {}).get("features", [])) if x]
            cutoff = started - dt.timedelta(minutes=FIN_MAX_AGE_MIN)
            # Identities first, without a position (their timestamps differ), so the
            # positions that follow are already linked to an IMO number.
            for v in vessels or []:
                s = fin_vessel(v)
                sink.static("fi", s.pop("mmsi"), started, use_last=False, **s)
                counter["messages"] += 1
            for mmsi, t, lat, lon, sog in parsed:
                if t >= cutoff:
                    sink.position("fi", mmsi, t, lat, lon, sog)
                    counter["messages"] += 1
            since = started - dt.timedelta(seconds=30)
        except Exception as e:
            counter["errors"] += 1
            print("finland feed problem:", type(e).__name__, str(e)[:120], file=sys.stderr)
        left = (deadline - now()).total_seconds()
        if left <= FIN_POLL_S / 2:
            break
        await asyncio.sleep(min(FIN_POLL_S, left))


# ----------------------------------------------------------------- Norway

class NmeaAssembler:
    """Joins multi-part AIVDM sentences and decodes them with pyais."""

    def __init__(self):
        self.parts = {}

    def feed(self, line):
        from pyais.messages import NMEAMessage
        try:
            m = NMEAMessage.from_bytes(line.strip())
        except Exception:
            return None
        try:
            if m.is_single:
                return m.decode()
            key = (m.seq_id, m.channel)
            self.parts.setdefault(key, []).append(m)
            if len(self.parts[key]) < m.frag_cnt:
                if len(self.parts) > 500:
                    self.parts.clear()
                return None
            frags = sorted(self.parts.pop(key), key=lambda x: x.frag_num)
            return NMEAMessage.assemble_from_iterable(frags).decode()
        except Exception:
            return None


def nor_route(sink, msg, t):
    """Send one decoded pyais message to the sink. Returns True if it was used."""
    kind = getattr(msg, "msg_type", None)
    if kind in (1, 2, 3, 18, 19):
        lat, lon = getattr(msg, "lat", None), getattr(msg, "lon", None)
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            return False
        sog = getattr(msg, "speed", None)
        sink.position("no", msg.mmsi, t, lat, lon, None if sog is None or sog >= 102.3 else sog)
        return True
    if kind == 5:
        d = getattr(msg, "draught", None)
        sink.static("no", msg.mmsi, t, imo=int(getattr(msg, "imo", 0) or 0),
                    name=str(getattr(msg, "shipname", "") or "").strip()[:60],
                    ship_type=int(getattr(msg, "ship_type", 0) or 0),
                    dest=str(getattr(msg, "destination", "") or "").strip()[:60],
                    draught_m=float(d) if d else None)
        return True
    return False


async def norway(sink, deadline, counter, now):
    delay = 2
    while now() < deadline:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(NOR_HOST, NOR_PORT), 30)
            asm, delay = NmeaAssembler(), 2
            try:
                while now() < deadline:
                    left = (deadline - now()).total_seconds()
                    try:
                        line = await asyncio.wait_for(reader.readline(), timeout=max(1, min(60, left)))
                    except asyncio.TimeoutError:
                        continue
                    if not line:
                        break
                    msg = asm.feed(line)
                    if msg is not None and nor_route(sink, msg, now()):
                        counter["messages"] += 1
            finally:
                writer.close()
        except Exception as e:
            counter["errors"] += 1
            print("norway feed problem:", type(e).__name__, str(e)[:120], file=sys.stderr)
        await asyncio.sleep(min(delay, 30))
        delay *= 2
