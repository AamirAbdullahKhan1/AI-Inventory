from appctx.core import ids
from appctx.diagrams import dataflow


def part(entity_type, name, **fields):
    entity = ids.new_entity("Demo", entity_type, name)
    for field, value in fields.items():
        ids.add_claim(entity, field, ids.stated(value, {"unit_id": name + field, "quote": value, "start": 0}, "rule"))
    return entity


def build(relationships=(), **sections):
    doc = {"application": {"name": "Claims desk"}, "relationships": list(relationships),
           **{k: list(sections.get(k, [])) for k in ("actors", "integrations", "components", "ai_components", "data_stores",
                                                     "data_entities", "apis")}}
    return dataflow.build(doc)


def rel(a, relation, b, quote="", status="stated"):
    return {"id": ids.stable_id("r", a["id"], relation, b["id"]), "from": a["id"], "to": b["id"], "relation": relation,
            "status": status, "evidence": [{"unit_id": "u", "quote": quote}], "review": {"state": "unreviewed"}}


def named(result):
    name = {n["id"]: n["name"] for n in result["nodes"]}
    return {(name[f["from"]], name[f["to"]]): f for f in result["flows"]}


def test_each_inferred_flow_names_its_rule_and_nothing_else_is_guessed():
    customer, portal = part("actor", "Customer"), part("component", "Customer Portal")
    idp = part("integration", "Entra sign-on")
    retriever, index = part("ai_component", "Policy retriever", kind="rag"), part("data_store", "Policy search index")
    result = build(actors=[customer], components=[portal], integrations=[idp], ai_components=[retriever], data_stores=[index])
    flows = named(result)
    assert flows[("Customer", "Customer Portal")]["rule"] == "user_reaches_front_end"
    assert flows[("Customer Portal", "Entra sign-on")]["rule"] == "front_end_signs_in"
    assert flows[("Policy search index", "Policy retriever")]["rule"] == "retrieval_reads_index"
    assert all(f["status"] in ("inferred", "missing") for f in result["flows"])
    assert set(result["rules"]) <= set(dataflow.RULES)


def test_two_front_ends_give_no_guess_only_a_question():
    customer = part("actor", "Customer")
    result = build(actors=[customer], components=[part("component", "Customer Portal"), part("component", "Agent Console")])
    assert not any(f["rule"] for f in result["flows"])
    assert any(g["check"] == "actor_entry" for g in result["gaps"])


def test_crossing_flows_without_authentication_are_the_first_questions():
    api = part("component", "Claims API", trust_zone="Application subnet")
    store = part("data_store", "Claims database", trust_zone="Data subnet", encryption="TLS 1.2 or later")
    claim = part("data_entity", "Claim record", classification="Confidential")
    result = build([rel(api, "writes_to", store, "The Claims API writes each Claim record")], components=[api], data_stores=[store],
                   data_entities=[claim])
    flow = named(result)[("Claims API", "Claims database")]
    assert flow["crosses_boundary"] and flow["boundary"] == "Application subnet -> Data subnet"
    assert flow["data"] == ["Claim record"] and flow["classification"] == "Confidential" and flow["direction"] == "one way"
    assert flow["encryption"] == "TLS 1.2 or later" and "authentication" in flow["missing"]
    assert result["gaps"][0]["check"] == "crossing_authentication" and result["gaps"][0]["rank"] == 1


def test_the_callers_own_https_setting_does_not_encrypt_its_database_connection():
    api = part("component", "Claims API", encryption="HTTPS only")
    store = part("data_store", "Claims database")
    result = build([rel(api, "writes_to", store)], components=[api], data_stores=[store])
    assert named(result)[("Claims API", "Claims database")]["encryption"] is None


def test_an_ai_component_gets_its_own_view_and_an_unapproved_tool_is_a_question():
    user, agent = part("actor", "Clerk"), part("ai_component", "Triage agent", model_or_provider="gpt-4o")
    tool = part("component", "Payment tool")
    result = build([rel(user, "calls", agent), rel(agent, "invokes_tool", tool)], actors=[user], ai_components=[agent], components=[tool])
    flows = named(result)
    assert flows[("Clerk", "Triage agent")]["ai_role"] == "prompt" and flows[("Triage agent", "Payment tool")]["ai_role"] == "tool call"
    assert flows[("Triage agent", "gpt-4o")]["ai_role"] == "model call"
    assert any(g["check"] == "tool_approval" for g in result["gaps"])
    level2 = result["levels"][2]
    assert level2["title"] == "Level 2: Triage agent" and "Payment tool" in level2["mermaid"] and "Clerk" in level2["mermaid"]
