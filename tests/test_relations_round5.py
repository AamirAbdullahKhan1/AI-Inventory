from appctx.core import ids
from appctx.resolve.admission import Context, deployment_tables, sign_ins
from appctx.resolve.conflicts import target_conflicts
from appctx.resolve.diagram_merge import text_limits
from helpers import doc_and_index


def thing(entities, etype, name):
    entity = ids.new_entity("Demo", etype, name)
    entities[entity["id"]] = entity
    return entity


def test_an_arrow_the_text_denies_as_direct_is_a_conflict():
    _, index, _ = doc_and_index("# D\n\nThe Kiosk Helper never connects to the Fare Database directly; it reads only through the Fare API.\n")
    entities = {}
    a, b = thing(entities, "ai_component", "Kiosk Helper"), thing(entities, "data_store", "Fare Database")
    rel = {"r": {"from": a["id"], "to": b["id"], "relation": "reads_from", "status": "stated", "source": "diagram",
                 "evidence": [{"type": "diagram", "artifact_id": "x", "element_id": "e1", "label": "reads"}]}}
    assert len(text_limits(rel, entities, index, [])) == 1 and not rel          # the arrow is not admitted as well


def test_the_component_that_signs_users_in_authenticates_and_tables_give_hosting():
    _, index, _ = doc_and_index("# D\n\nRiders use the Ride Portal, which signs users in with TownPass.\n\n"
                                "| Part | Runs on | Region |\n|---|---|---|\n| Ride Portal, Kiosk Helper | App Service | North Zone |\n")
    entities = {}
    portal, idp = thing(entities, "component", "Ride Portal"), thing(entities, "integration", "TownPass")
    helper = thing(entities, "ai_component", "Kiosk Helper")
    ctx = Context("Demo", entities, {}, [], index)
    sign_ins(ctx)
    deployment_tables(ctx)
    assert [(r["from"], r["relation"], r["to"]) for r in ctx.relationships.values()] == [(portal["id"], "authenticates_with", idp["id"])]
    assert helper["claims"]["hosting_or_region"][0]["value"] == "North Zone"


def test_a_design_figure_weaker_than_the_requirement_is_a_conflict():
    _, index, (nfr, hld) = doc_and_index("# N\n\nThe Ride Portal shall be available at least 99.9% of each month.\n",
                                         "# H\n\nThe Ride Portal is designed for 99.5% availability.\n")
    nfr["artifact"]["doc_type"], hld["artifact"]["doc_type"] = "NFR", "HLD"
    index.artifacts[nfr["artifact"]["artifact_id"]]["doc_type"], index.artifacts[hld["artifact"]["artifact_id"]]["doc_type"] = "NFR", "HLD"
    entities = {}
    thing(entities, "component", "Ride Portal")
    unit = next(u for u in nfr["units"] if "99.9" in u["text"])
    requirement = thing(entities, "requirement", "NFR-9")
    ids.add_claim(requirement, "text", ids.stated(unit["text"], {"type": "document", "artifact_id": unit["id"].split(":")[0],
                                                                 "unit_id": unit["id"], "quote": unit["text"]}, "parser"))
    ids.add_claim(requirement, "metric", ids.stated({"name": "availability", "operator": ">=", "value": "99.9", "unit": "%"},
                                                    requirement["claims"]["text"][0]["evidence"][0], "rule"))
    (row,) = target_conflicts("Demo", entities, index)
    assert (row["entity_name"], row["field"]) == ("Ride Portal", "availability")


def test_a_recovery_target_in_a_cell_is_named_and_two_meaning_legend_goes_by_the_start():
    from appctx.extract.picture_reading import legend_relations
    from appctx.extract.tables import cell_metric
    from appctx.resolve.diagram_merge import connector_relation
    assert cell_metric("RTO 2 hours or less") == {"name": "rto", "operator": "<=", "value": "2", "unit": "h"}
    assert legend_relations([{"style": "dashed", "meaning": "Event or approval"}]) == [("dashed", "event_or_approval")]
    edge = {"label": "chargebacks", "relation": "event_or_approval"}
    assert connector_relation(edge, {"type": "integration"}, {"type": "component"}) == "sends_data_to"
    assert connector_relation(edge, {"type": "actor"}, {"type": "component"}) == "approves"
