import copy

from appctx.extract import roles
from appctx.resolve import search
from appctx.resolve.admission import Context, labelled_rules
from helpers import doc_and_index, ledger


def test_revision_history_headers_are_recognised_however_they_are_worded():
    for headers in (["Version", "Date", "Summary of change"], ["Rev", "Date issued", "Change"]):
        assert roles.table_role(headers) == "document_control", headers
    assert roles.table_role(["ID", "Requirement", "Priority"]) is None


def test_the_field_search_reads_picture_uploads_and_the_row_that_names_the_thing():
    pictured = copy.deepcopy(ledger("# Screen\n\nDepot Helper may read parcel weights only.\n", "shot.md"))
    pictured["artifact"]["role"] = "diagram"
    for unit in pictured["units"]:
        unit["origin"] = "image_ocr"
    tabled = ledger("# Tools\n\n| Name | Data |\n|---|---|\n| Depot Helper | parcel weights |\n", "tools.md")
    entity = {"name": "Depot Helper", "aliases": []}
    found = [u["text"] for _, u in search.mentions(entity, [pictured, tabled], frozenset())]
    assert any("parcel weights only" in t for t in found) and "parcel weights" in found


def test_an_unlabelled_condition_in_a_requirements_document_is_a_business_rule():
    _, index, (brd,) = doc_and_index("# Rules\n\nIf a route plan fails the check twice, the planner must be told.\n")
    brd["artifact"]["doc_type"] = "BRD"
    ctx = Context("Demo", {}, {}, [], index)
    labelled_rules(ctx, [brd])
    assert [e["type"] for e in ctx.entities.values()] == ["business_rule"]
