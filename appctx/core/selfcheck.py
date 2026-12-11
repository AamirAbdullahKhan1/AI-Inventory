"""Self-check: the export is verified against the documents and its own contract. Any failure fails the run."""
import json
from pathlib import Path

import jsonschema

from ..extract import verify
from .context import SECTION_ORDER

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "app_context.schema.json"
CLASSIFIED = {"modality", "polarity", "kind", "autonomy"}


def read_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


# Read once, when this code is loaded: a long-running server then always checks a document against the schema that matches
# the code that built it, even if the files on disk are updated while it runs (a newer schema would reject an older document).
SCHEMA = read_schema()


def load_schema():
    return SCHEMA


def all_entities(doc):
    for name in SECTION_ORDER:
        for entity in doc[name]:
            yield entity
            for child in entity.get("acceptance_criteria", []):
                yield child


def check(doc, index):
    failures, count = [], 0

    def fail(where, message):
        failures.append({"where": where, "message": message})

    def expect(ok, where, message):
        nonlocal count
        count += 1
        if not ok:
            fail(where, message)

    try:
        jsonschema.Draft202012Validator(load_schema()).validate(doc)
        count += 1
    except jsonschema.ValidationError as error:
        fail("/".join(str(p) for p in error.absolute_path) or "(root)", f"schema: {error.message[:200]}")
    except jsonschema.SchemaError as error:
        fail("schema", f"the schema itself is invalid: {error.message[:200]}")

    ids_seen, entity_ids = set(), set()
    for entity in all_entities(doc):
        expect(entity["id"] not in entity_ids, entity["id"], "duplicate entity id")
        entity_ids.add(entity["id"])
        for field, claims in entity["claims"].items():
            for item in claims:
                where = f"{entity['name']}.{field}"
                check_claim(item, where, index, expect, field)
    for rel in doc["relationships"]:
        expect(rel["id"] not in ids_seen, rel["id"], "duplicate relationship id")
        ids_seen.add(rel["id"])
        expect(rel["from"] in entity_ids and rel["to"] in entity_ids, rel["id"], "relationship endpoint does not exist")
        expect(bool(rel["evidence"]) or rel["extractor"] == "human", rel["id"], "relationship has no evidence")
        for point in rel["evidence"]:
            expect(check_point(point, index) is None, rel["id"], f"relationship evidence: {check_point(point, index)}")
        expect(rel["status"] != "stated" or rel["check"]["outcome"] == "pass", rel["id"],
               "a stated relationship must have passed its checks")
    loose_ids = set()
    for fact in doc.get("unattached_facts", []):
        loose_ids.add(fact["id"])
        for field, claims in fact["claims"].items():
            for item in claims:
                check_claim(item, f"unattached {fact['name']}.{field}", index, expect, field)
    for row in doc["conflicts"]:
        for side in row["sides"]:
            for point in side["evidence"]:
                expect(check_point(point, index) is None, row["id"], f"conflict evidence: {check_point(point, index)}")
        expect(row["entity"] in entity_ids | loose_ids, row["id"], "conflict names an unknown entity")
    for row in doc["gaps"]:
        expect(row["entity"] in entity_ids, row["id"], "gap names an unknown entity")
        for point in row["evidence"]:
            expect(check_point(point, index) is None, row["id"], f"gap evidence: {check_point(point, index)}")
    for line in doc.get("glossary", []):
        for point in line["evidence"]:
            expect(check_point(point, index) is None, line["id"], f"glossary evidence: {check_point(point, index)}")
        quoted = " ".join(p["quote"] for p in line["evidence"])
        expect(verify.squash(line["term"]) in verify.squash(quoted) and verify.squash(line["meaning"]) in verify.squash(quoted),
               line["id"], "a glossary line must be in its quote")
    for row in doc["merge_suggestions"]:
        expect(all(e in entity_ids for e in row["entities"]), row["id"], "merge suggestion names an unknown entity")
    for diagram in doc["diagrams"]:
        mapped = set(diagram["element_map"])
        for element in diagram["nodes"] + diagram["edges"]:
            expect(element["id"] in mapped, diagram["id"], f"diagram element {element['id']} has no element_map entry")
        for key, entry in diagram["element_map"].items():
            for point in entry.get("evidence", []):
                expect(check_point(point, index) is None, diagram["id"], f"diagram evidence: {check_point(point, index)}")
    check_report(doc, index, entity_ids, expect)
    return {"checks": count, "failures": failures, "passed": not failures, "warnings": warnings(doc)}


def warnings(doc):
    """Signs of a reading problem that do not make the file wrong, only incomplete. Shown with the run, never fail it."""
    out = []
    ai = doc["ai_components"]
    without_kind = [e["name"] for e in ai if not any(c["status"] in ("stated", "inferred") for c in e["claims"].get("kind", []))]
    if ai and len(without_kind) * 2 > len(ai):
        out.append(f"{len(without_kind)} of {len(ai)} AI components have no kind; an AI register may not have been read "
                   "(for example a table with one column per component)")
    return out


def check_report(doc, index, entity_ids, expect):
    """Every report sentence is templated over known facts: it has sources, and each source and reference exists."""
    by_type = {e["id"]: e["type"] for e in all_entities(doc)}
    known = set(entity_ids) | {r["id"] for r in doc["relationships"]} | {r["id"] for r in doc["conflicts"]} |         {r["id"] for r in doc["gaps"]} | {r["id"] for r in doc["merge_suggestions"]} | set(index.units) |         {s["artifact_id"] for s in doc["sources"]} | {element for _, element in index.diagram_labels} | \
        {u["id"] for u in doc.get("unattached_facts", [])}
    for rel in doc["relationships"]:
        for item in rel.get("data_carried", []):
            unit = index.units.get(item["unit_id"])
            expect(by_type.get(item["data_entity"]) == "data_entity", rel["id"], "data_carried names an unknown data entity")
            expect(unit is not None and item["quote"].casefold() in unit["text"].casefold(), rel["id"],
                   "data_carried quote is not in its unit")
    for key, section in doc.get("report", {}).items():
        where = f"report.{key}"
        expect(bool(section["items"] or section["text"] or section["missing"]), where, "an empty section must say what is missing")
        for line in section["text"]:
            expect(bool(line["sources"]), where, f"sentence without sources: '{line['sentence'][:50]}'")
            for source in line["sources"]:
                expect(source in known, where, f"sentence source {source} does not exist")
        for item in walk_items(section["items"]):
            ref = item.get("ref")
            expect(ref is None or ref in known, where, f"item reference {ref} does not exist")


def walk_items(items):
    for item in items:
        yield item
        for child_key in ("items", "steps"):
            if isinstance(item.get(child_key), list):
                yield from walk_items([c for c in item[child_key] if isinstance(c, dict)])


def check_point(point, index):
    if point.get("type") == "image":
        actual = index.diagram_labels.get((point.get("artifact_id"), point.get("element")))
        if actual is None:
            return "picture element does not exist"
        return None if actual == point.get("label") else "picture label does not match the element"
    if point.get("type") == "diagram":
        actual = index.diagram_labels.get((point.get("artifact_id"), point.get("element_id")))
        if actual is None:
            return "diagram element does not exist"
        return None if actual == point.get("label") else "diagram label does not match the element"
    return verify.check_evidence(index, point)


def check_claim(item, where, index, expect, field):
    status = item["status"]
    for point in item["evidence"]:
        expect(check_point(point, index) is None, where, f"evidence: {check_point(point, index)}")
    if item["extractor"] == "human":
        return
    if status == "stated":
        expect(bool(item["evidence"]), where, "a stated claim needs evidence")
        if field in CLASSIFIED:
            expect("basis" in item, where, "a stated classification needs a cue span (basis)")
        value = item["value"]
        if isinstance(value, str) and "basis" not in item and item["evidence"] and item["evidence"][0].get("type") == "document":
            expect(verify.value_in_quote(value, " ".join(p["quote"] for p in item["evidence"])), where,
                   f"stated value '{value[:40]}' does not appear in its quote")
        if "basis" in item:
            point = item["evidence"][0]
            expect(item["basis"]["cue"] in point["quote"] or item["basis"]["cue"].casefold() in point["quote"].casefold(), where,
                   "classification cue is not inside the quote")
    elif status == "inferred":
        if field in CLASSIFIED and item.get("rule") == "model_classification":
            expect(item["extractor"] == "model", where, "a model classification must be marked extractor=model")
        expect(bool(item.get("rule")) and bool(item.get("inferred_from")), where, "an inferred claim needs a rule and its sources")
    elif status == "missing":
        expect(bool(item.get("note")), where, "a missing claim needs a note saying what was searched")
