from appctx.core import ids
from appctx.extract import verify
from appctx.resolve import admission, glossary
from helpers import doc_and_index

DESIGN = """# Interfaces

Jobs are sent to the Order Routing Service (ORS) over REST. The Route Desk (formerly Dispatch Board) shows them.

| Term | Meaning |
|---|---|
| SLA | Service level agreement |
"""
LATER = """# Operations

ORS authenticates with an API key.
"""


def named(index, ledger, entity_type, name):
    unit = next(u for u in ledger["units"] if verify.locate_name(u, name))
    entity = ids.new_entity("Demo", entity_type, name)
    ids.add_claim(entity, "name", ids.stated(name, verify.evidence(index, unit, *verify.locate_name(unit, name)), "model"))
    entity["sources"] = [ledger["artifact"]["artifact_id"]]
    return entity


def test_glossary_lines_carry_their_words():
    _, index, ledgers = doc_and_index(DESIGN, LATER)
    lines = {(l["kind"], l["term"], l["meaning"]) for l in glossary.build(ledgers, index)}
    assert ("abbreviation", "ORS", "Order Routing Service") in lines
    assert ("former_name", "Dispatch Board", "Route Desk") in lines
    assert ("abbreviation", "SLA", "Service level agreement") in lines


def test_abbreviation_used_alone_in_another_document_is_the_same_entity():
    _, index, ledgers = doc_and_index(DESIGN, LATER)
    full = named(index, ledgers[0], "integration", "Order Routing Service")
    short = named(index, ledgers[1], "integration", "ORS")
    entities = {full["id"]: full, short["id"]: short}
    admission.apply("Demo", entities, {}, [], index, ledgers, glossary_lines=glossary.build(ledgers, index))
    integrations = [e for e in entities.values() if e["type"] == "integration"]
    assert [e["name"] for e in integrations] == ["Order Routing Service"]
    assert "ORS" in integrations[0]["aliases"]
