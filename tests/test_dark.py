import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import dark  # noqa: E402


def test_cells_and_summary():
    r = {"entries": [{"public-global-sar-presence:v4.0": [
        {"date": "2026-11-01", "lat": 25.1234, "lon": 56.5, "detections": 2},
        {"date": "2026-11-02", "lat": 25.2, "lon": 56.6}, {"bad": 1}]}]}
    c = dark.cells(r)
    assert len(c) == 2 and c[0]["lat"] == 25.123
    s = dark.summarise(c)
    assert s["detections"] == 3 and s["busiest_day"] == "2026-11-01"
    assert dark.cells({}) == [] and dark.summarise([])["busiest_day"] is None


def test_polygon_closes():
    p = dark.polygon([1, 2, 3, 4])["coordinates"][0]
    assert p[0] == p[-1] and len(p) == 5


def test_no_token_skips(monkeypatch):
    monkeypatch.setenv("GFW_API_TOKEN", "")
    assert dark.main() == 0


def test_spots_merge_days():
    c = [{"date": "2026-11-01", "lat": 25.1234, "lon": 56.5, "detections": 2},
         {"date": "2026-11-03", "lat": 25.1231, "lon": 56.5, "detections": 1},
         {"date": "2026-11-02", "lat": 26.0, "lon": 56.0, "detections": 1}]
    s = dark.spots(c)
    assert s[0] == {"lat": 25.12, "lon": 56.5, "detections": 3, "days": 2, "first": "2026-11-01", "last": "2026-11-03"}
    assert len(s) == 2
