import datetime as dt, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import encounters as enc
import listen

T = dt.datetime(2026, 11, 30, 6, 0, tzinfo=dt.timezone.utc)
TARGETS = {9187667: {"name": "ARGO I", "group": "sanctioned", "sanctioned_by": ["us_ofac_sdn"]}}
PORTS = [[1.30, 103.80, "Singapore"]]

def static(imo, mmsi, lat, lon, name, typ):
    return {"MessageType": "ShipStaticData", "MetaData": {"MMSI": mmsi, "ShipName": name, "latitude": lat, "longitude": lon},
            "Message": {"ShipStaticData": {"ImoNumber": imo, "Name": name, "Type": typ}}}

def run(lat, lon, minutes, other_type=80):
    det = enc.Detector(TARGETS, ports=PORTS, watchlist_imos={9300000})
    state, m2i = {"vessels": {}, "runs": []}, {}
    for i, m in enumerate(minutes):
        t = T + dt.timedelta(minutes=m)
        listen.handle(static(9187667, 256843000, lat, lon, "AMOL", 80), state, TARGETS, m2i, t, detector=det)
        listen.handle(static(9300000, 111222333, lat + 0.001, lon + 0.001, "HELPER", other_type), state, TARGETS, m2i,
                      t + dt.timedelta(minutes=1), detector=det)
    return det

def test_transfer_at_sea_qualifies():
    det = run(1.9, 104.6, [0, 6, 12, 24])            # about 80 km from the listed port
    e = det.encounters["9187667-9300000"]
    assert e["obs"] >= 2 and e["span_min"] >= 20 and e["qualified"], e
    assert e["other"]["status"] == "watchlist" and e["other"]["name"] == "HELPER"
    assert e["min_km"] < 0.2

def test_port_and_short_and_non_tanker_do_not_qualify():
    e = run(1.31, 103.81, [0, 6, 12, 24]).encounters["9187667-9300000"]
    assert not e["qualified"] and "near port" in e["not_qualified_because"]
    e = run(1.9, 104.6, [0]).encounters["9187667-9300000"]
    assert not e["qualified"] and "seen once" in e["not_qualified_because"]
    det = enc.Detector(TARGETS, ports=PORTS)
    state, m2i = {"vessels": {}, "runs": []}, {}
    for m in (0, 6, 12, 24):
        t = T + dt.timedelta(minutes=m)
        listen.handle(static(9187667, 256843000, 1.9, 104.6, "AMOL", 80), state, TARGETS, m2i, t, detector=det)
        listen.handle(static(9411111, 555, 1.9005, 104.6, "TUG", 52), state, TARGETS, m2i, t, detector=det)
    e = det.encounters["9187667-9411111"]
    assert not e["qualified"] and "other ship not a tanker" in e["not_qualified_because"]

def test_far_or_stale_is_ignored():
    det = enc.Detector(TARGETS)
    state, m2i = {"vessels": {}, "runs": []}, {}
    listen.handle(static(9187667, 256843000, 1.9, 104.6, "AMOL", 80), state, TARGETS, m2i, T, detector=det)
    listen.handle(static(9300000, 1, 1.9, 104.61, "FAR", 80), state, TARGETS, m2i, T, detector=det)          # ~1.1 km
    listen.handle(static(9300001, 2, 1.9, 104.6, "LATE", 80), state, TARGETS, m2i, T + dt.timedelta(minutes=30), detector=det)
    assert det.encounters == {}

if __name__ == "__main__":
    test_transfer_at_sea_qualifies(); test_port_and_short_and_non_tanker_do_not_qualify(); test_far_or_stale_is_ignored(); print("ok")


def test_added_port_clears_stored_lead():
    import encounters as enc
    e = {"id": "x", "first_seen": "2026-11-30T18:00:00Z", "last_seen": "2026-12-01T05:00:00Z", "obs": 5,
         "lat": 40.84, "lon": 29.27, "other": {"type": 80, "status": "sanctioned"}, "qualified": True}
    det = enc.Detector({}, ports=[[40.835, 29.285, "Tuzla"]], encounters={"x": e})
    assert det.encounters["x"]["qualified"] is False and "near port" in det.encounters["x"]["not_qualified_because"]


if __name__ == "__main__":
    test_added_port_clears_stored_lead()
