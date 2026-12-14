from appctx.core import ids
from appctx.diagrams import dataflow, observations

from test_data_flow_model import part, rel


def observe(relationships=(), requirements=(), drift=None, **sections):
    doc = {"application": {"name": "Claims desk"}, "relationships": list(relationships), "sources": [{"artifact_id": "a"}],
           "requirements": list(requirements), "drift": drift,
           **{k: list(sections.get(k, [])) for k in ("actors", "integrations", "components", "ai_components", "data_stores",
                                                     "data_entities", "apis")}}
    doc["data_flow"] = dataflow.build(doc)
    return observations.observe(doc)


def rules(found):
    return {o["rule"] for o in found}


def test_a_user_writable_retrieval_source_and_an_unapproved_tool_are_observations():
    user, portal = part("actor", "Clerk"), part("component", "Upload Portal")
    index, agent = part("data_store", "Claims search index"), part("ai_component", "Triage agent")
    tool = part("component", "Payment tool")
    found = observe([rel(user, "calls", portal), rel(portal, "writes_to", index), rel(agent, "retrieves_from", index),
                     rel(agent, "invokes_tool", tool)], actors=[user], components=[portal, tool], data_stores=[index],
                    ai_components=[agent])
    assert {"writable_retrieval", "tool_without_approval"} <= rules(found)
    assert all(o["sources"] and o["severity"] in ("high", "medium") for o in found)


def test_region_exposure_and_control_drift_are_observations():
    store = part("data_store", "Claims database", exposure="public endpoint", hosting_or_region="eastus")
    requirement = part("requirement", "Claim data must remain in the UK")
    change = {"change": "changed", "what": "data_store", "subject": "Claims database", "field": "encryption",
              "before": "TLS 1.2", "after": "none"}
    found = observe(data_stores=[store], requirements=[requirement], drift=[change])
    assert rules(found) == {"store_reachable_from_internet", "outside_stated_region", "control_changed_since_design"}


def test_nothing_is_reported_for_a_well_described_internal_flow():
    a = part("component", "Claims API", trust_zone="Application subnet")
    b = part("data_store", "Claims database", trust_zone="Application subnet")
    assert not observe([rel(a, "writes_to", b)], components=[a], data_stores=[b])
