from pathlib import Path

from appctx.core import drift, ids, service
from appctx.store.db import Store

DESIGN = """# Bus High-level design

## Components

| Component | Purpose |
|---|---|
| Timetable Service | Serves stops |
| Rider App | Shows stops |

## Data stores

| Data store | Contents |
|---|---|
| Stop Database | Stops |
"""
DIAGRAM = "flowchart LR\n  A[Rider App] -->|calls| B[Timetable Service]\n  B -->|reads| C[(Stop Database)]\n"
DEPLOYMENT = """# Bus deployment design

## Placement

| Component | Zone | Exposure |
|---|---|---|
| Rider App | Public zone | public endpoint |
| Timetable Service | Application subnet | private endpoint |
| Stop Database | Data subnet | private endpoint |
"""
SPEC = (Path(__file__).parent / "fixtures" / "bus_openapi.yaml").read_bytes()


def test_a_post_development_run_draws_the_data_flow_and_compares_with_the_baseline(tmp_path):
    store = Store(tmp_path / "appctx.sqlite")
    quiet = {"data_dir": tmp_path, "log": lambda m: None}
    service.ingest(store, "Bus", [("hld.md", DESIGN.encode()), ("flow.mmd", DIAGRAM.encode())])
    _, before = service.run(store, "Bus", "off", phase="pre_development", **quiet)
    assert not before["run"]["selfcheck"]["failures"] and before["data_flow"] is None
    built = DIAGRAM.replace("  B -->|reads| C[(Stop Database)]\n", "  B -->|reads| D[(Stop Cache)]\n")
    service.ingest(store, "Bus", [("as-built.md", DESIGN.replace("High-level design", "As-built architecture")
                                   .replace("Stop Database | Stops", "Stop Cache | Stops").encode()),
                                  ("built-flow.mmd", built.encode()), ("deployment.md", DEPLOYMENT.replace("Stop Database", "Stop Cache").encode()),
                                  ("api.yaml", SPEC)])
    _, after = service.run(store, "Bus", "off", phase="post_development", baseline=True, **quiet)
    assert not after["run"]["selfcheck"]["failures"]
    assert {e["name"] for e in after["components"]} == {"Rider App", "Timetable Service"}     # the specification's title is the service
    assert "POST /alerts" in {e["name"] for e in after["apis"]}
    flow = after["data_flow"]
    zones = {n["name"]: n["zone"] for n in flow["nodes"]}
    assert zones["Stop Cache"] == "Data subnet" and zones["Rider App"] == "Public zone"
    names = {n["id"]: n["name"] for n in flow["nodes"]}
    assert ("Stop Cache", "Timetable Service", True) in {(names[f["from"]], names[f["to"]], f["crosses_boundary"]) for f in flow["flows"]}
    by_ends = {(names[f["from"]], names[f["to"]]): f for f in flow["flows"]}
    assert by_ends[("Rider App", "Timetable Service")]["authentication"]          # a call into the service
    assert by_ends[("Stop Cache", "Timetable Service")]["authentication"] is None      # the specification says nothing of the database
    assert [f["id"] for f in flow["flows"]] == [f"F{n}" for n in range(1, len(flow["flows"]) + 1)]
    assert any("Stop Cache" == g["subject"] and g["check"] == "store_writer" for g in flow["gaps"])
    assert any(q["kind"] == "data_flow" for q in after["report"]["open_questions"]["items"])
    assert flow["mermaid"].startswith("flowchart") and "<mxfile>" in flow["drawio"]
    assert [v["title"] for v in flow["levels"]][:2] == ["Level 0: context", "Level 1: system"]
    assert {s["filename"] for s in after["sources"]} == {"as-built.md", "built-flow.mmd", "deployment.md", "api.yaml"}
    changed = {(o["change"], o["subject"]) for o in after["drift"]}
    assert {("added", "Stop Cache"), ("removed", "Stop Database")} <= changed          # the design is compared, not merged


def test_drift_lists_what_was_added_removed_and_changed():
    def part(name, value):
        entity = ids.new_entity("Demo", "component", name)
        ids.add_claim(entity, "technology", ids.stated(value, {"unit_id": value, "start": 0}, "rule"))
        return entity
    before = {"entities": [part("Fare Desk", "Java"), part("Old Kiosk", "C")], "relationships": []}
    after = {"entities": [part("Fare Desk", "Go"), part("New Gate", "Go")], "relationships": []}
    found = {(o["change"], o["subject"], o["field"]) for o in drift.compare(before, after)}
    assert found == {("changed", "Fare Desk", "technology"), ("added", "New Gate", None), ("removed", "Old Kiosk", None)}
