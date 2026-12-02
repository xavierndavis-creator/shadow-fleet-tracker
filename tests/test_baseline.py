import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import discover as d  # noqa: E402


def test_baseline_counts_us_follow_on():
    cfg = d.DEFAULT_CONFIG
    b = {}
    week1 = {"1111111": {"sanctioned_by": ["eu_sanctions_map"]},
             "2222222": {"sanctioned_by": ["gb_fcdo_sanctions", "us_ofac_sdn"]},
             "3333333": {"sanctioned_by": ["un_sc_sanctions"]}}
    s = d.update_baseline(b, week1, "2026-12-07", cfg)
    assert s["tracked"] == 1 and s["us_added"] == 0
    week5 = {**week1, "1111111": {"sanctioned_by": ["eu_sanctions_map", "us_ofac_sdn"]}}
    s = d.update_baseline(b, week5, "2027-01-04", cfg)
    assert s["us_added"] == 1 and s["median_days"] == 28 and s["share_added"] == 1.0 and s["weeks"] == 4
