from appctx.core import ids
from appctx.resolve.conflicts import gaps
from appctx.resolve.diagram_merge import text_limits
from helpers import doc_and_index

TEXT = """# Design

The Rota Agent only reads from the Shift Ledger; it never writes to it.

The Rota Agent sends reminders to the Pager Gateway.
"""


def named(etype, name):
    entity = ids.new_entity("Demo", etype, name)
    return entity


def diagram_rel(a, relation, b):
    return {"id": ids.stable_id("r", a["id"], relation, b["id"]), "from": a["id"], "to": b["id"], "relation": relation,
            "status": "stated", "source": "diagram", "rule": "diagram_connector", "check": {"outcome": "pass", "reasons": []},
            "evidence": [{"type": "diagram", "artifact_id": "d1", "element_id": "e1", "label": "writes"}]}


def test_a_diagram_arrow_the_text_denies_is_unverified_and_a_conflict():
    _, index, _ = doc_and_index(TEXT)
    agent, ledger, pager = named("ai_component", "Rota Agent"), named("data_store", "Shift Ledger"), named("integration", "Pager Gateway")
    entities = {e["id"]: e for e in (agent, ledger, pager)}
    writes, sends = diagram_rel(agent, "writes_to", ledger), diagram_rel(agent, "sends_data_to", pager)
    rels = {writes["id"]: writes, sends["id"]: sends}
    found = text_limits(rels, entities, index, [])
    assert [c["kind"] for c in found] == ["doc_vs_diagram"] and writes["status"] == "unverified"
    assert sends["status"] == "stated"            # the text agrees with this arrow


def test_identity_provider_needs_more_than_the_sign_on_it_gives_users():
    _, index, _ = doc_and_index("# Design\n\nStaff sign in with the Staff Directory.\n")
    idp = named("integration", "Staff Directory")
    ids.add_claim(idp, "protocol", ids.claim("OpenID Connect", "inferred", rule="test", evidence=[], inferred_from=[]))
    ids.add_claim(idp, "authentication", ids.claim("single sign-on", "inferred", rule="test", evidence=[], inferred_from=[]))
    found = [g for g in gaps({idp["id"]: idp}, index) if g["field"] == "authentication"]
    assert found and "identity provider" in found[0]["reason"]


def test_only_with_the_same_family_of_relation_is_not_a_contradiction():
    _, index, _ = doc_and_index("# Design\n\nThe Note Store must only be readable by the Summary Agent.\n")
    agent, store = named("ai_component", "Summary Agent"), named("data_store", "Note Store")
    rel = diagram_rel(agent, "retrieves_from", store)
    assert text_limits({rel["id"]: rel}, {e["id"]: e for e in (agent, store)}, index, []) == []
    assert rel["status"] == "stated"


def test_an_added_factor_does_not_disagree_with_a_sign_on_mechanism():
    from appctx.resolve.conflicts import disagree
    assert not disagree(("set", frozenset({"OpenID Connect"})), ("set", frozenset({"multi-factor authentication"})))
    assert disagree(("set", frozenset({"API key"})), ("set", frozenset({"SSH key", "multi-factor authentication"})))
