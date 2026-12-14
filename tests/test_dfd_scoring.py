from appctx.core import evaluate_dfd, ids
from appctx.diagrams import dataflow

from test_data_flow_model import part, rel


def test_the_dfd_block_is_scored_flow_by_flow():
    api = part("component", "Claims API", trust_zone="Application subnet")
    store = part("data_store", "Claims database", trust_zone="Data subnet")
    queue = part("data_store", "Audit log")
    doc = {"application": {"name": "Desk"}, "relationships": [rel(api, "writes_to", store)], "actors": [], "integrations": [],
           "components": [api], "ai_components": [], "data_stores": [store, queue], "data_entities": [], "apis": [], "drift": []}
    doc["data_flow"] = dataflow.build(doc)
    key = {"elements": [{"name": "Claims API", "type": "process", "zone": "Application subnet"},
                        {"name": "Claims database", "type": "store", "zone": "Data subnet"},
                        {"name": "Audit log", "type": "store", "zone": "unplaced"}],
           "flows": [{"from": "Claims API", "to": "Claims database", "crosses": True, "authentication": "managed identity"},
                     {"from": "Claims API", "to": "Audit log"}],
           "gaps": [{"element": "Audit log"}]}
    result = evaluate_dfd.score(doc, key, ids.normalise)
    assert (result["element_recall"], result["boundary_accuracy"], result["crossing_recall"]) == (1.0, 1.0, 1.0)
    assert result["flow_recall"] == 0.5 and result["flow_precision"] == 1.0 and result["attribute_accuracy"] == 0.0
    assert result["gap_recall"] == 1.0 and "flow_recall" in result["below_pass_mark"]
    assert "claim api -> audit log" in result["missed_flows"]
    assert "flow recall 0.5" in evaluate_dfd.format_dfd(result)
