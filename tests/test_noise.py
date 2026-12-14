from datetime import date

from appctx.core import ids
from appctx.extract import verify
from appctx.resolve import authority
from appctx.resolve.admission import Context, group_labels, module_headings, out_of_scope
from helpers import doc_and_index

TEXT = """# Depot design

## Route planning

Route planning keeps the run sheet.

## Loading bay

The Gate Service opens the barrier. LegacyYard is switched off after go-live. The Gate Service replaces the Paper Log.

Guidance for authors: replace the example below.

[Example card: Sample Sorter - describe it here.]
"""


def add(index, ledger, etype, name, phrase, entities):
    unit = next(u for u in ledger["units"] if phrase in u["text"] and (etype != "component" or name != "Loading bay" or u["kind"] == "heading"))
    entity = ids.new_entity("Demo", etype, name)
    ids.add_claim(entity, "name", ids.stated(name, verify.unit_evidence(index, unit, name), "model"))
    entities[entity["id"]] = entity


def test_group_labels_replaced_systems_and_module_headings_are_not_entities():
    _, index, (ledger,) = doc_and_index(TEXT)
    entities = {}
    add(index, ledger, "component", "Gate Service", "opens the barrier", entities)
    add(index, ledger, "component", "Loading bay", "Loading bay", entities)
    add(index, ledger, "integration", "LegacyYard", "LegacyYard", entities)
    add(index, ledger, "integration", "Paper Log", "Paper Log", entities)
    group = ids.new_entity("Demo", "data_store", "Data stores")
    entities[group["id"]] = group
    ctx = Context("Demo", entities, {}, [], index)
    group_labels(ctx)
    out_of_scope(ctx)
    module_headings(ctx)
    assert [e["name"] for e in entities.values()] == ["Gate Service"]


def test_template_guidance_is_excluded():
    _, index, (ledger,) = doc_and_index(TEXT)
    _, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    gone = " ".join(u["text"] for u in ledger["units"] if u["id"] in excluded)
    assert "replace the example" in gone and "Sample Sorter" in gone and "opens the barrier" not in gone


def test_a_module_named_after_a_feature_and_a_not_selected_heading_are_not_design():
    from appctx.extract import roles
    from appctx.resolve.admission import feature_modules
    assert roles.heading_role("Appendix C: Plan B (not selected)")[0] == "options"
    _, index, (ledger,) = doc_and_index("# Needs\n\nRun planning covers the daily run.\n")
    ledger["artifact"]["doc_type"] = "FRD"
    entities = {}
    add(index, ledger, "feature", "Run planning", "daily run", entities)
    add(index, ledger, "component", "Run planning", "daily run", entities)
    feature_modules(Context("Demo", entities, {}, [], index))
    assert [e["type"] for e in entities.values()] == ["feature"]
