from appctx.core import ids
from appctx.extract import roles, verify
from appctx.resolve.admission import Context, section_roles
from helpers import doc_and_index

DOC = """# Dispatch Planner - Design

## Revision history

| Version | Date | Author | Change |
|---|---|---|---|
| 0.3 | 2026-01-04 | Lee Marsh | Added the Route Optimiser |

## 1. Architecture overview

The Route Optimiser calls the Fleet Register.

## 2. Options considered

Option B was a hosted Depot Scheduler product; it was not chosen.

## 3. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| RK-04 the Fleet Register is slow | Medium | cache results |
"""


def entity_on(index, ledger, etype, name, text):
    unit = next(u for u in ledger["units"] if text in u["text"])
    entity = ids.new_entity("Demo", etype, name)
    ids.add_claim(entity, "name", ids.stated(name, verify.unit_evidence(index, unit, name), "model"))
    return entity


def test_sections_get_roles_and_non_system_sections_are_not_sent():
    (doc,), index, (ledger,) = doc_and_index(DOC)
    sections = {s["heading"].split(" > ")[-1]: s["role"] for s in roles.classify(ledger)}
    assert sections["Revision history"] == "document_control"
    assert sections["2. Options considered"] == "options" and sections["3. Risks"] == "risks"
    assert sections["1. Architecture overview"] == "architecture"
    unsent = roles.unsent(ledger)
    assert any("Lee Marsh" in u["text"] for u in ledger["units"] if u["id"] in unsent)
    assert not any("calls the Fleet Register" in u["text"] for u in ledger["units"] if u["id"] in unsent)


def test_entities_named_only_in_non_system_sections_are_not_admitted():
    (doc,), index, (ledger,) = doc_and_index(DOC)
    roles.classify(ledger)
    people = entity_on(index, ledger, "actor", "Lee Marsh", "Lee Marsh")
    option = entity_on(index, ledger, "component", "Depot Scheduler", "Depot Scheduler")
    risk = entity_on(index, ledger, "requirement", "RK-04", "RK-04")
    kept = entity_on(index, ledger, "component", "Route Optimiser", "calls the Fleet Register")
    in_risk = entity_on(index, ledger, "integration", "Fleet Register", "is slow")       # a system named in a risk stays
    entities = {e["id"]: e for e in (people, option, risk, kept, in_risk)}
    ctx = Context("Demo", entities, {}, [], index)
    section_roles(ctx)
    assert set(e["name"] for e in entities.values()) == {"Route Optimiser", "Fleet Register"}
    reasons = {r["proposal"]["name"]: r["reason"] for r in ctx.rejected}
    assert "document control" in reasons["Lee Marsh"] and "options" in reasons["Depot Scheduler"]
    assert "risks" in reasons["RK-04"]


def test_requirement_kind_comes_from_the_id_scheme_then_the_document_type():
    assert roles.kind_from_id("FR-12", "NFR")[0] == "functional"      # an FR- item is functional whatever its topic
    assert roles.kind_from_id("SEC-3", "FRD")[0] == "security"
    assert roles.kind_from_id("REQ-7", "NFR")[0] == "non_functional"
    assert roles.kind_from_id("REQ-7", "HLD") is None
