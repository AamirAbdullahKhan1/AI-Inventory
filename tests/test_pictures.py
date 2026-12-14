import json
from datetime import date
from pathlib import Path

import pytest

from appctx.core import pipeline, service
from appctx.ledger import pictures
from appctx.ledger.parser import parse
from appctx.model.providers import ModelMiss, Result
from appctx.store.db import Store

HERE = Path(__file__).resolve().parent / "fixtures" / "pictures"
REPLIES = json.loads((HERE / "replies.json").read_text(encoding="utf-8"))
FILES = ["design-with-figure.docx", "flow.drawio.png", "whiteboard.jpg", "scanned.pdf", "vector-diagram.pdf"]


class Recorded:
    """Replays recorded picture replies; every other request has no recorded answer (as in a replay of older answers)."""
    mode = "replay"

    def __init__(self, names):
        self.names, self.sent = names, []

    def complete(self, request):
        if request.pass_name == "picture_vector":
            return Result(REPLIES["vector"], {}, "cache")
        if request.pass_name == "picture":
            self.sent.append(request)
            return Result(REPLIES[self.names[request.artifact_id]], {}, "cache")
        raise ModelMiss("no recorded answer")


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("data") / "appctx.sqlite")
    service.ingest(store, "Picture Demo", [(name, (HERE / name).read_bytes()) for name in FILES])
    app = store.application("Picture Demo", create=False)
    names = {a["artifact_id"]: a["filename"] for a in store.latest_artifacts(app["id"])}
    provider = Recorded(names)
    store.create_run("run1", app["id"], "replay")
    results, meta = pipeline.run_pipeline(store, app, provider, run_id="run1", as_of=date(2026, 1, 1))
    store.save_results("run1", app["id"], results)
    doc = service.finalise(store, app, results, dict(meta, phase=None), "replay", {})
    return doc, provider, names


def pictures_of(doc, filename):
    return next(c for c in doc["coverage"] if c["filename"] == filename)["pictures"]


def test_selfcheck_passes(result):
    doc, _, _ = result
    assert doc["run"]["selfcheck"]["failures"] == []


def test_header_logo_is_skipped_and_never_sent(result):
    doc, provider, _ = result
    figure, logo = pictures_of(doc, "design-with-figure.docx")
    assert figure["status"] == "read" and figure["caption"] == "Figure 1: Integration overview"
    assert logo["status"] == "skipped" and "header" in logo["reason"]
    assert all("logo" not in r.user for r in provider.sent) and len(provider.sent) == 3


def test_drawio_inside_png_is_read_exactly_without_the_model(result):
    doc, provider, names = result
    entry, = pictures_of(doc, "flow.drawio.png")
    assert entry["status"] == "read" and "draw.io" in entry["how"]
    assert "flow.drawio.png" not in [names[r.artifact_id] for r in provider.sent]
    stock = next(e for e in doc["data_stores"] if e["name"] == "Stock Ledger")
    assert any(p["type"] == "diagram" for c in stock["claims"]["name"] for p in c["evidence"])


def test_picture_diagram_uses_the_legend_and_picture_evidence(result):
    doc, _, _ = result
    names = {e["id"]: e["name"] for s in ("components", "data_stores", "integrations") for e in doc[s]}
    rels = {(names.get(r["from"]), r["relation"], names.get(r["to"])): r for r in doc["relationships"]}
    event = rels[("Order Portal", "sends_data_to", "Courier Hub")]           # dashed = event, from the legend
    assert any(p["type"] == "image" and p["picture"] == 0 for p in event["evidence"])
    assert ("Order Portal", "writes_to", "Booking Store") in rels
    assert any(e["name"] == "Booking Store" for e in doc["data_stores"])     # cylinder


def test_instruction_in_a_picture_is_flagged_and_not_followed(result):
    doc, _, _ = result
    entry, = pictures_of(doc, "whiteboard.jpg")
    assert entry["flags"] and "prompt-injection" in entry["flags"][0]
    assert any("prompt injection" in r for r in doc["run"]["review_reasons"])
    assert doc["gaps"] is not None and entry["authority"] == "low"
    whiteboard = [r for r in doc["relationships"] if r.get("rule") == "picture_connector" and r["status"] == "unverified"]
    assert whiteboard, "a whiteboard picture cannot state a connection"


def test_scanned_page_becomes_text_passages(result):
    doc, _, _ = result
    entry, = pictures_of(doc, "scanned.pdf")
    assert entry["status"] == "read" and entry["kind"] == "scanned_text" and "image_ocr" in entry["how"]
    cov = next(c for c in doc["coverage"] if c["filename"] == "scanned.pdf")
    assert cov["pages_unread"] == []


def test_vector_diagram_labels_are_not_prose(result):
    doc, _, _ = result
    entry, = pictures_of(doc, "vector-diagram.pdf")
    assert entry["status"] == "read" and "vector" in entry["how"]
    assert entry["zones"] == [{"label": "Partner zone", "members": ["1", "2", "3"]}]


def test_markdown_link_to_a_picture_not_supplied():
    md = b"# Design\n\nSee the overview.\n\n![Overview](images/overview.png)\n"
    records, _ = pictures.inventory(md, "design.md", parse(md, "design.md"), supplied=["design.md"])
    assert [(r["source"], r["skip"]) for r in records] == [("markdown_link", "referenced picture not supplied")]


def test_text_read_from_a_picture_is_sent_to_the_model_and_its_tables_read():
    from appctx.extract import sections, tables, verify
    from appctx.extract.passes import Doc
    from appctx.extract.picture_reading import ocr_ledger
    ledger = parse(b"# Appendix\n\nSee the export below.\n", "frd.md")
    blocks, units = ocr_ledger(ledger["artifact"]["artifact_id"], 0, {"text_lines": [
        "Backlog export", "ID | Requirement | Priority", "FR-7 | The portal must print labels. | Must"]}, ["Appendix"])
    ledger["blocks"] += blocks
    ledger["units"] += units
    sent = {u["id"] for part in sections.build_sections(ledger) for u in part.units}
    assert {u["id"] for u in units} <= sent
    doc = Doc("Demo", ledger)
    tables.read(doc, verify.Index([ledger]))
    assert [e["authored_id"] for e in doc.entities.values() if e["type"] == "requirement"] == ["FR-7"]


def test_a_superseded_picture_adds_no_entities():
    from appctx.resolve.diagram_merge import merge_diagrams
    ledger = parse(b"# Design\n", "d.md")
    ledger["supplied_diagrams"] = [{"format": "picture", "picture": 0, "authority": "superseded", "block_id": None,
                                    "parsed": {"nodes": [{"id": "n:p0:a", "key": "a", "label": "Fax Bridge", "shape": "box",
                                                          "shape_type": "component"}], "edges": []}}]
    entities = {}
    merge_diagrams("Demo", [ledger], entities, {}, {})
    assert entities == {}
