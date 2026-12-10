from appctx.core import ids
from appctx.extract import verify
from appctx.model.providers import Gateway, OffProvider
from appctx.resolve import search, conflicts as _  # noqa: F401  (loads the attribute taxonomy module)
from helpers import doc_and_index

HLD = "# Integrations\n\nThe Tariff Feed integration supplies daily rates.\n"
SEC = "# Security\n\nTariff Feed requests are authenticated with OAuth 2.0 client credentials.\n\nThe Tariff Feed is owned by the Pricing Team.\n"
NFR = "# Performance\n\nPages load in two seconds.\n"


def test_fields_stated_in_another_document_are_found_before_a_gap():
    _, index, ledgers = doc_and_index(HLD, SEC, NFR)
    unit = next(u for u in ledgers[0]["units"] if "Tariff Feed" in u["text"])
    entity = ids.new_entity("Demo", "integration", "Tariff Feed")
    ids.add_claim(entity, "name", ids.stated("Tariff Feed", verify.evidence(index, unit, *verify.locate_name(unit, "Tariff Feed")), "model"))
    search.search(Gateway(OffProvider()), {entity["id"]: entity}, index, ledgers)
    auth = [c for c in entity["claims"]["authentication"] if c["status"] == "stated"]
    assert [c["value"] for c in auth] == ["OAuth 2.0 client credentials"]
    assert auth[0]["evidence"][0]["artifact_id"] == ledgers[1]["artifact"]["artifact_id"]
    note = entity["claims"]["protocol"][-1]["note"]
    assert note.startswith(search.NOT_STATED) and "doc0.md" in note and "doc1.md" in note and "doc2.md" not in note


def test_an_ai_component_owner_stated_elsewhere_is_found_by_rule():
    _, index, ledgers = doc_and_index("# AI\n\nThe Rate Advisor suggests prices.\n", "# Governance\n\nRate Advisor is owned by Revenue Operations.\n")
    entity = ids.new_entity("Demo", "ai_component", "Rate Advisor")
    search.search(Gateway(OffProvider()), {entity["id"]: entity}, index, ledgers)
    assert [c["value"] for c in entity["claims"]["owner"] if c["status"] == "stated"] == ["Revenue Operations"]
    for field in ("human_approval", "permitted_data"):
        assert entity["claims"][field][-1]["status"] == "missing"
