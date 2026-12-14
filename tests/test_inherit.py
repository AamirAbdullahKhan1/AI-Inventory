from appctx.core import ids
from appctx.extract import tables, verify
from appctx.resolve import inherit
from helpers import doc_and_index

REGISTER = """# AI register

All models in this register are owned by the Model Governance Board.

| AI component | Type | Purpose |
|---|---|---|
| Quote Drafter | Agent | drafts quotes |
| Price Lookup | Tool | reads the price list |

The Quote Drafter is owned by Sales Engineering. A sales lead approves every quote before it is sent.
"""


def test_register_owner_and_agent_fields_are_inherited_as_inferred():
    (doc,), index, _ = doc_and_index(REGISTER)
    tables.read(doc, index)
    by_name = {e["name"]: e for e in doc.entities.values()}
    agent, tool = by_name["Quote Drafter"], by_name["Price Lookup"]
    unit = next(u for u in doc.ledger["units"] if "A sales lead approves" in u["text"])
    ids.add_claim(agent, "human_approval", ids.stated("A sales lead approves every quote before it is sent",
                                                      verify.unit_evidence(index, unit, "A sales lead approves every quote before it is sent"), "model"))
    owner_unit = next(u for u in doc.ledger["units"] if "owned by Sales Engineering" in u["text"])
    ids.add_claim(agent, "owner", ids.stated("Sales Engineering", verify.unit_evidence(index, owner_unit, "Sales Engineering"), "model"))
    rel = {"id": "r1", "from": agent["id"], "to": tool["id"], "relation": "invokes_tool"}
    inherit.apply(doc.entities, {"r1": rel}, index)
    owner = tool["claims"]["owner"][-1]
    assert (owner["value"], owner["status"], owner["rule"]) == ("Model Governance Board", "inferred", "inherited_from_register")
    approval = tool["claims"]["human_approval"][-1]
    assert approval["status"] == "inferred" and approval["rule"] == "inherited_from_agent"
    assert "Quote Drafter" in approval["note"] and approval["evidence"]
    # the agent's own owner is stated, so the register's does not replace it
    assert [c["value"] for c in agent["claims"]["owner"] if c["status"] == "stated"] == ["Sales Engineering"]


def test_a_server_an_agent_calls_is_not_a_tool_and_inherits_nothing():
    agent, server = ids.new_entity("Demo", "ai_component", "Dispatch Agent"), ids.new_entity("Demo", "ai_component", "Fleet MCP Server")
    ids.add_claim(server, "kind", ids.claim("mcp_server", "inferred", rule="t", evidence=[], inferred_from=["x"]))
    ids.add_claim(agent, "owner", ids.claim("Fleet Team", "stated", evidence=[{"type": "document", "unit_id": "u"}]))
    assert inherit.from_agents({e["id"]: e for e in (agent, server)},
                               {"r": {"from": agent["id"], "to": server["id"], "relation": "invokes_tool"}}) == 0
