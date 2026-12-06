"""Reject AIS positions that cannot be real.

GPS jamming and spoofing around Russia make ships broadcast fake positions. In
this tracker's own data (December 2026) ships in the Gulf of Finland kept
reporting fixed points far inland (near Tver, near Tula, and a ring of points
around St Petersburg), switching back and forth between the fake point and
their real position several times an hour. Unrelated ships all "meet" at those
points, which produced fake close approaches.

Two checks, applied to every ship's own sequence of positions:
- inland: a point well inside a land mass (see landmask.py) is rejected unless
  the ship's last accepted position is within INLAND_REACH_KM. A ship really
  sailing up a river or canal reports a chain of short steps and is still
  tracked; a jump from a berth or the sea to a point inland is not.
- impossible jump: a point more than JUMP_KM from the last accepted one that
  would need a speed above MAX_KNOTS is rejected.
If the ship keeps reporting a consistent new position at sea (RECOVER_POINTS
reports within RECOVER_KM of each other over RECOVER_MIN minutes), the filter
accepts it and starts again from there, so one bad accepted point cannot freeze
a track.
"""
import datetime as dt
import math

from landmask import inland

MAX_KNOTS = 45.0
JUMP_KM = 10.0
INLAND_REACH_KM = 6.0
RECOVER_POINTS = 3
RECOVER_KM = 10.0
RECOVER_MIN = 30


def km(a_lat, a_lon, b_lat, b_lon):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _t(x):
    if isinstance(x, dt.datetime):
        return x
    return dt.datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def reason(last, t, lat, lon):
    """Why this position is not believable after `last` ({"t","lat","lon"} or None); None if fine."""
    d = km(last["lat"], last["lon"], lat, lon) if last else None
    if inland(lat, lon) and (d is None or d > INLAND_REACH_KM):
        return "inland"
    if d is not None and d > JUMP_KM:
        hours = max((_t(t) - _t(last["t"])).total_seconds() / 3600, 1 / 60)
        if d / 1.852 / hours > MAX_KNOTS:
            return "jump"
    return None


class Filter:
    """Per-ship filter that remembers rejected points so it can recover."""

    def __init__(self):
        self.pending = []

    def check(self, last, t, lat, lon):
        """Return None to accept the point, or the rejection reason."""
        why = reason(last, t, lat, lon)
        if why is None:
            self.pending = []
            return None
        if why == "jump":
            p = {"t": _t(t), "lat": lat, "lon": lon}
            self.pending = [q for q in self.pending if km(q["lat"], q["lon"], lat, lon) <= RECOVER_KM] + [p]
            span = (self.pending[-1]["t"] - self.pending[0]["t"]).total_seconds() / 60
            if len(self.pending) >= RECOVER_POINTS and span >= RECOVER_MIN:
                self.pending = []
                return None
        return why


def clean_track(track):
    """Re-run the filter over a stored track. Returns (kept, rejected_count)."""
    f, kept = Filter(), []
    for p in track:
        if f.check(kept[-1] if kept else None, p["t"], p["lat"], p["lon"]) is None:
            kept.append(p)
    return kept, len(track) - len(kept)
