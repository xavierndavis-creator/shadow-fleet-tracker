import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ofac  # noqa: E402

SDN = '''36216,"ADRIAN DARYA 1","vessel","IRAN-EO13846] [SDGT",-0- ,"9DAB4","Crude Oil Tanker",-0- ,-0- ,"Iran","ACME SHIPPING LTD","Vessel Registration Identification IMO 9116412; MMSI 422301000; Linked To: ACME SHIPPING LTD."
40001,"SOME TANKER","vessel","SDGT",-0- ,-0- ,"Crude Oil Tanker",-0- ,-0- ,"Panama",-0- ,"Vessel Registration Identification IMO 9288708."
40002,"NO IMO SHIP","vessel","IRGC",-0- ,-0- ,"Tanker",-0- ,-0- ,"Comoros",-0- ,"Linked To: X."
40003,"BAD DIGIT","vessel","IRAN",-0- ,-0- ,"Tanker",-0- ,-0- ,"Comoros",-0- ,"Vessel Registration Identification IMO 9116413."
40004,"A PERSON","individual","IRAN",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"IMO 9116412"
40005,"OWNED BY PERSON","vessel","IFSR",-0- ,-0- ,"Tanker",-0- ,-0- ,"Togo","John Smith","Vessel Registration Identification IMO 9321938."
'''
ALT = '''36216,1001,"f.k.a.","GRACE 1",-0-
'''


def test_build_filters_and_parses():
    out = ofac.build(SDN, ALT, "2026-12-01")
    by = {v["imo"]: v for v in out["vessels"]}
    assert set(by) == {"9116412", "9321938"}
    a = by["9116412"]
    assert a["programs"] == ["IRAN-EO13846", "SDGT"] and a["mmsi"] == ["422301000"]
    assert a["aliases"] == ["GRACE 1"] and a["owner"] == "ACME SHIPPING LTD" and a["flag"] == "Iran"
    assert by["9321938"]["owner"] == ""          # a person's name is never stored
    assert out["skipped"] == {"no_imo": 1, "bad_check_digit": 1, "not_iran": 1}


def test_helpers():
    assert ofac.programs("IRAN] [IRGC") == ["IRAN", "IRGC"]
    assert ofac.is_iran(["SDGT", "IRGC"]) and not ofac.is_iran(["SDGT", "RUSSIA-EO14024"])
    assert ofac.check_digit_ok("9116412") and not ofac.check_digit_ok("911641")
