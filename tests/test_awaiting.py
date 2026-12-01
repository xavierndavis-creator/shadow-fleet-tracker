import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import discover as d  # noqa: E402


def test_candidate_waiting_for_us_list():
    eu_only = {"sanctioned": True, "sanctioned_by": ["eu_sanctions_map", "gb_fcdo_sanctions"]}
    assert not d.on_target(eu_only, "us_ofac_sdn") and d.on_target(eu_only, "")
    h = {"9282493": {"name": "ASTERI", "kind": "manual", "first_seen_unsanctioned": "2026-12-01",
                     "sanctioned_seen": None, "awaiting": "us_ofac_sdn", "date_flagged": "2026-12-01"}}
    d.update_history(h, [], {"9282493": eu_only}, "2026-12-07", "manual")
    assert h["9282493"]["sanctioned_seen"] is None
    d.update_history(h, [], {"9282493": {**eu_only, "sanctioned_by": ["us_ofac_sdn"]}}, "2027-01-10", "manual")
    assert h["9282493"]["lead_days"] == 40
