import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import discover

CSV = """type,caption,imo,risk,countries,flag,mmsi,id,url,datasets,aliases
VESSEL,ARGO MARIS,IMO9041643,sanction,hn,hn,334934000,ofac-58750,https://os/ofac-58750,us_ofac_sdn;us_trade_csl,
VESSEL,GHOST ONE,9276561,mare.shadow;poi,ru,cm,613290000,ua-1,https://os/ua-1,ua_war_sanctions,SHENZHEN;PETRA
VESSEL,PLAIN DETAINED,9321938,mare.detained,pa,pa,1,tok-1,https://os/tok-1,tokyo_mou_detention,
VESSEL,BAD IMO,1234568,,,,,x,,ua_war_sanctions,
ORGANIZATION,SOME CO,IMO6374334,,mh,,,,,ua_war_sanctions,
"""

def test_build():
    vessels = [{"imo": "9041643", "name": "ARGO MARIS", "status": "Designated"},
               {"imo": "9288708", "name": "LATIKA", "status": "Watch"}]
    manual = [{"imo": "9276561", "name": "GHOST ONE", "date_flagged": "2026-11-20"}]
    out, hist = discover.build(CSV, {"version": "t"}, "2026-11-30", vessels=vessels, manual=manual)
    c = out["counts"]
    assert c["vessels_in_file"] == 3, c                      # bad IMO and organisation dropped
    assert c["formally_sanctioned"] == 1 and c["pipeline_candidates"] == 1, c
    assert out["pipeline_candidates"][0]["imo"] == "9276561"  # watchlist-only, not detention-only
    assert out["watchlist_check"][0]["sanctioned_now"] and not out["watchlist_check"][1]["in_opensanctions"]
    assert hist["9276561"]["kind"] == "manual" and hist["9276561"]["date_flagged"] == "2026-11-20"
    # a week later the candidate is sanctioned: it becomes a hit with lead time from the flag date
    later = CSV.replace(",9276561,mare.shadow;poi,", ",9276561,sanction,").replace("ua_war_sanctions,SHENZHEN", "ua_war_sanctions;us_ofac_sdn,SHENZHEN")
    out2, hist2 = discover.build(later, {}, "2026-12-07", vessels=vessels, manual=manual, history=hist)
    assert out2["counts"]["hits"] == 1 and hist2["9276561"]["lead_days"] == 17, hist2
    assert hist2["9276561"]["sanctioned_by"] == ["us_ofac_sdn"]

if __name__ == "__main__":
    test_build(); print("ok")
