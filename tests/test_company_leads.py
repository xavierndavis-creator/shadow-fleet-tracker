import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import company_leads as cl  # noqa: E402

SDN = '''54883,"BACKSTREET PALM CORP",-0- ,"IRAN-EO13902",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"Organization Type: Sea and coastal freight water transport; Company Number IMO 0239458."
99999,"ACME NAVIGATION L.L.C",-0- ,"IRAN-EO13902",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- 
54891,"YODAN","vessel","IRAN-EO13902",-0- ,-0- ,"Crude Oil Tanker",-0- ,-0- ,"Vanuatu",-0- ,"IMO 9304356"
'''


def test_match_by_imo_and_name_and_lead_days():
    by_imo, by_name = cl.sdn_entities(SDN)
    assert by_imo["0239458"]["name"] == "BACKSTREET PALM CORP" and "9304356" not in by_imo
    leads = [{"company": "Backstreet Palm Corp", "company_imo": "0239458", "date_flagged": "2025-07-01"},
             {"company": "Acme Navigation LLC", "company_imo": "", "date_flagged": "2025-07-01"},
             {"company": "Akara Navigation LLC", "company_imo": "6507523", "date_flagged": "2026-12-01"}]
    rows, state = cl.check(leads, by_imo, by_name, {}, "2026-12-01")
    assert rows[0]["listed_when_flagged"] and rows[1]["listed_when_flagged"] and not rows[2]["listed_seen"]
    by_imo["6507523"] = {"ofac_id": "1", "name": "AKARA NAVIGATION LLC", "programs": ["IRAN-EO13902"], "url": ""}
    rows, state = cl.check(leads, by_imo, by_name, state, "2027-01-15")
    assert rows[2]["lead_days"] == 45 and not rows[2]["listed_when_flagged"]
