"""Features: heading/table-named features are stated; groupings are inferred (deterministic first, then one model call)."""
import re

from ..core import ids
from ..model import ModelMiss
from .prompts import expand_grouping, grouping_request


def label(entity):
    return entity["authored_id"] or entity["name"]


def first_unit(entity):
    for claims in entity["claims"].values():
        for item in claims:
            if item["evidence"] and "unit_id" in item["evidence"][0]:
                return item["evidence"][0]["unit_id"]
    return None


def group_features(gateway, application, entities, index):
    """Mutates entities: adds `members` claims to features and composed features for model groupings."""
    requirements = [e for e in entities.values() if e["type"] == "requirement"]
    features = [e for e in entities.values() if e["type"] == "feature"]
    grouped = set()
    for feature in features:
        key = ids.normalise(feature["name"])
        members = []
        for req in requirements:
            unit_id = first_unit(req)
            unit = index.units.get(unit_id)
            if unit is None:
                continue
            heading = index.blocks[unit["block_id"]]["heading_path"][-1:]
            if heading and key and key in ids.normalise(heading[0]):
                members.append(req)
        if members:
            grouped.update(m["id"] for m in members)
            ids.add_claim(feature, "members", ids.claim([label(m) for m in members], "inferred", extractor="rule",
                                                       rule="requirements_under_heading",
                                                       inferred_from=[first_unit(m) for m in members]))
    rest = [r for r in requirements if r["id"] not in grouped]
    if len(rest) < 2:
        return
    refs = {f"R{i}": r for i, r in enumerate(rest, 1)}
    def sent(requirement):
        # a list item is sent with its marker, as the document writes it (the stored text leaves the marker out)
        value, unit = requirement["claims"]["text"][0]["value"], index.units.get(first_unit(requirement))
        raw = unit["text"].strip() if unit else ""
        return raw if re.match(r"[-*+•]\s", raw) and raw.endswith(value) else value
    request = grouping_request([(ref, sent(r)) for ref, r in refs.items()])
    _, outcome = gateway.run_many([request])[0]
    if isinstance(outcome, ModelMiss) and not gateway.tolerated_miss(outcome):
        raise outcome
    if isinstance(outcome, Exception):
        return
    used = set()
    for group in expand_grouping(outcome.data)["groups"]:
        members = [refs[m] for m in group["members"] if m in refs and m not in used]
        if len(members) < 2 or not group["name"].strip():
            continue
        used.update(m for m in group["members"] if m in refs)
        name = group["name"].strip()
        entity = ids.new_entity(application, "feature", name, display_name=name, name_origin="composed")
        if entity["id"] in entities:
            continue
        entity["sources"] = sorted({s for m in members for s in m["sources"]})
        ids.add_claim(entity, "members", ids.claim([label(m) for m in members], "inferred", extractor="model",
                                                  rule="model_grouping", inferred_from=[first_unit(m) for m in members]))
        entities[entity["id"]] = entity
