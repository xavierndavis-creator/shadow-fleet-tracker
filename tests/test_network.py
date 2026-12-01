import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import network  # noqa: E402

ENTS = [
    {"id": "c1", "schema": "Company", "properties": {"name": ["The Zulu Ships Management And Operation - Sole Proprietorship LLC"]}},
    {"id": "p1", "schema": "Person", "properties": {"name": ["Somebody"]}},
    {"id": "v1", "schema": "Vessel", "properties": {"name": ["ALPHA"], "imoNumber": ["IMO9387279"]}},
    {"id": "v2", "schema": "Vessel", "properties": {"name": ["BRAVO"], "imoNumber": ["IMO9282493"]}},
    {"id": "l1", "schema": "UnknownLink", "properties": {"subject": ["v1"], "object": ["c1"], "role": ["commerce_manager"]}},
    {"id": "l2", "schema": "Ownership", "properties": {"owner": ["c1"], "asset": ["v2"]}},
    {"id": "l3", "schema": "UnknownLink", "properties": {"subject": ["p1"], "object": ["v2"]}},
]


def test_links_vessels_through_relationships_and_skips_people():
    vessels, found = network.build(ENTS, [{"name": "Zulu Ships Management"}])
    assert found == ["Zulu Ships Management"]
    assert set(vessels) == {"9387279", "9282493"}
    assert vessels["9387279"]["links"] == [{"company": "Zulu Ships Management", "role": "commerce_manager"}]
    assert "Somebody" not in str(vessels)
