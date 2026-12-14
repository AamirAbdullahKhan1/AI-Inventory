import json
from pathlib import Path

from appctx.core.phases import classify
from appctx.extract import apispec, passes, verify
from appctx.ledger import parser, yamlread

SPEC = (Path(__file__).parent / "fixtures" / "bus_openapi.yaml").read_bytes()


def read(data, name):
    ledger = parser.parse(data, name)
    doc = passes.Doc("Demo", ledger)
    index = verify.Index([ledger])
    apispec.read(doc, index)
    return ledger, doc, index


def values(entity, field):
    return [c["value"] for c in entity["claims"].get(field, [])]


def test_endpoints_authentication_and_data_are_read_by_rule():
    ledger, doc, index = read(SPEC, "timetable.yaml")
    assert ledger["artifact"]["role"] == "api_spec" and classify(ledger)["doc_type"] == "API_SPEC"
    by = {e["name"]: e for e in doc.entities.values()}
    assert values(by["GET /stops/{stopId}"], "authentication") == ["OAuth 2.0 client credentials"]
    assert values(by["POST /alerts"], "authentication") == ["API key"]
    assert values(by["GET /alerts"], "authentication") == ["none (the specification sets no security)"]
    assert values(by["RiderProfile"], "classification") == ["personal data"]
    assert values(by["Timetable Service API"], "protocol") == ["REST over HTTPS"]
    points = [p for e in doc.entities.values() for claims in e["claims"].values() for c in claims for p in c["evidence"]]
    assert points and all(index.blocks[p["block_id"]]["original_text"][p["start"]:p["end"]] == p["quote"] for p in points)


def test_json_specifications_read_the_same_way_and_other_json_stays_text():
    spec = {"openapi": "3.0.0", "info": {"title": "Fare API"}, "paths": {"/fares": {"get": {"summary": "List fares"}}}}
    _, doc, _ = read(json.dumps(spec, indent=2).encode(), "fares.json")
    assert "GET /fares" in {e["name"] for e in doc.entities.values()}
    assert parser.parse(b'{"bomFormat": "CycloneDX"}', "sbom.json")["artifact"]["role"] == "document"


def test_anchors_are_refused():
    try:
        yamlread.parse("a: &x 1\nb: *x\n")
    except yamlread.Unsupported:
        return
    raise AssertionError("expected a refusal")
