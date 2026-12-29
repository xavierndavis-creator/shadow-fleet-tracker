import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import listen  # noqa: E402
import regional  # noqa: E402

T = dt.datetime(2026, 11, 30, 12, 0, tzinfo=dt.timezone.utc)


class FakeDetector:
    def __init__(self):
        self.calls = []

    def update(self, mmsi, t, lat, lon, imo=None, name=None, ship_type=None):
        self.calls.append((mmsi, imo, name, ship_type))

    def static(self, mmsi, t, draught):
        pass


def make_sink(targets):
    state = {"vessels": {}, "runs": []}
    det, heard, m2i = FakeDetector(), set(), {}
    return regional.Sink(listen.handle, state, targets, m2i, det, heard), state, det, heard, m2i


def test_static_then_position_tracks_sanctioned_ship():
    sink, state, det, heard, m2i = make_sink({9288708: {"name": "LATIKA", "group": "sanctioned"}})
    sink.static("fi", 613000001, T, imo=9288708, name="NEW NAME", ship_type=80, use_last=False)
    assert m2i[613000001] == 9288708 and 9288708 in heard
    sink.position("fi", 613000001, T, 60.1, 26.9, 11.2)
    rec = state["vessels"]["9288708"]
    assert rec["track"][-1]["src"] == "fi" and rec["track"][-1]["sog"] == 11.2
    assert rec["names_seen"] == ["NEW NAME"]


def test_untracked_ship_feeds_detector_with_known_identity():
    sink, state, det, heard, m2i = make_sink({})
    sink.static("no", 257000000, T, imo=9000003, name="TANKER", ship_type=84)
    sink.position("no", 257000000, T, 69.0, 33.0)
    assert det.calls[-1] == (257000000, 9000003, "TANKER", 84)
    assert state["vessels"] == {}


def test_bad_positions_are_ignored():
    sink, state, det, heard, m2i = make_sink({})
    sink.position("no", 257000000, T, 0, 0)
    sink.position("no", 257000000, T, 91, 10)
    sink.position("no", "x", T, 10, 10)
    assert det.calls == []


def test_finland_parsers():
    f = {"mmsi": 230000000, "type": "Feature", "geometry": {"type": "Point", "coordinates": [24.9, 60.1]},
         "properties": {"mmsi": 230000000, "sog": 0.1, "timestampExternal": 1764504000000}}
    mmsi, t, lat, lon, sog = regional.fin_location(f)
    assert (mmsi, lat, lon, sog) == (230000000, 60.1, 24.9, 0.1) and t.year == 2025
    assert regional.fin_location({"geometry": {}}) is None
    v = regional.fin_vessel({"mmsi": 230000000, "imo": 9288708, "name": " LATIKA ", "shipType": 80,
                             "draught": 124, "destination": "PRIMORSK"})
    assert v == {"mmsi": 230000000, "imo": 9288708, "name": "LATIKA", "ship_type": 80,
                 "dest": "PRIMORSK", "draught_m": 12.4}


def test_nmea_single_and_multipart():
    asm = regional.NmeaAssembler()
    m = asm.feed(b"!AIVDM,1,1,,B,15M67FC000G?ufbE`FepT@3n00Sa,0*5C\r\n")
    assert m.msg_type == 1 and m.mmsi == 366053209
    assert asm.feed(b"!AIVDM,2,1,1,A,55?MbV02;H;s<HtKR20EHE:0@T4@Dn2222222216L961O5Gf0NSQEp6ClRp8,0*1C") is None
    m5 = asm.feed(b"!AIVDM,2,2,1,A,88888888880,2*25")
    assert m5.msg_type == 5
    assert asm.feed(b"garbage") is None


def test_nor_route_sends_positions_and_statics():
    sink, state, det, heard, m2i = make_sink({})
    asm = regional.NmeaAssembler()
    assert regional.nor_route(sink, asm.feed(b"!AIVDM,1,1,,B,15M67FC000G?ufbE`FepT@3n00Sa,0*5C"), T)
    assert det.calls and det.calls[-1][0] == 366053209


def test_public_encounters_hide_rejected(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(listen, "ENCOUNTERS", tmp_path / "encounters.json")
    monkeypatch.setattr(listen, "STATE_DIR", tmp_path / ".state")
    monkeypatch.setattr(listen, "STATE_ENCOUNTERS", tmp_path / ".state" / "full.json")

    class D:
        encounters = {
            "a": {"id": "a", "last_seen": "2026-11-30T10:00:00Z", "qualified": True, "other": {"name": "LEAD"}},
            "b": {"id": "b", "last_seen": "2026-11-30T11:00:00Z", "qualified": False,
                  "not_qualified_because": ["near port", "seen once"], "other": {"name": "INNOCENT"}}}

        def prune(self, t):
            pass

    assert listen.save_encounters(D(), T) == 1
    pub = (tmp_path / "encounters.json").read_text()
    assert "INNOCENT" not in pub and "LEAD" in pub
    assert json.loads(pub)["not_published"] == {"approaches": 1, "reasons": {"near port": 1, "seen once": 1}}
    assert "INNOCENT" in (tmp_path / ".state" / "full.json").read_text()


def test_seeded_radio_id_is_unconfirmed_until_the_ship_broadcasts_its_imo():
    import listen
    state = {"vessels": {}}
    watch = {9304356: {"group": "watch", "name": "YODAN"}}
    m2i = {123456789: 9304356}   # from public records, not yet heard from the ship
    pos = {"MessageType": "PositionReport", "MetaData": {"MMSI": 123456789, "latitude": 25.0, "longitude": 56.0},
           "Message": {"PositionReport": {"Sog": 10}}}
    listen.handle(pos, state, watch, m2i)
    assert state["vessels"]["9304356"]["identity_unconfirmed"]
    static = {"MessageType": "ShipStaticData", "MetaData": {"MMSI": 123456789, "latitude": 25.0, "longitude": 56.0},
              "Message": {"ShipStaticData": {"ImoNumber": 9304356, "Name": "YODAN"}}}
    listen.handle(static, state, watch, m2i)
    assert "identity_unconfirmed" not in state["vessels"]["9304356"]
