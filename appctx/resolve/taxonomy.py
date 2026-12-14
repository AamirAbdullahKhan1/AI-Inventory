"""Closed taxonomy and the threat-modelling fields (plan A4 and A5), all by rule from config/taxonomy.json.

- category: components, data stores and integrations get one taxonomy category (inferred, rule `taxonomy_words`), or a
  `missing` claim ("unknown"), which is a review item.
- exposure: public, admin or internal, from a word in a sentence that names the component or AI component (inferred).
- entry_points: the interfaces and outside parties that reach a component, from the relationship graph (inferred).
- classification: for data entities without a stated one, from words in the name, its facts or a sentence naming it (inferred).
- authentication and authorisation: on integrations and APIs, a mechanism word in a sentence that names the interface
  (stated, the word is the value and lies inside the quote).
- data_carried: on each relationship, the data entities its own evidence names, each with the unit and the words.
Nothing here asks the model, and nothing is guessed: no matching word means the field stays not stated.
"""
import json
import re
from pathlib import Path

from ..core import ids
from ..extract import verify

CONFIG = Path(__file__).resolve().parents[2] / "config" / "taxonomy.json"
CATEGORY_LISTS = {"component": "component_categories", "data_store": "data_store_categories",
                  "integration": "integration_categories"}
EXPOSURE_TYPES = ("component", "ai_component")
INTERFACE_TYPES = ("integration", "api")
TEXT_ORIGINS = ("body", "table_cell", "text_box", "image_ocr")


def config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def word(term):
    return re.compile(r"(?<![\w-])" + re.escape(term).replace(r"\ ", r"\s+") + r"(?![\w-])", re.I)


def find_word(terms, text):
    """The first term found in the text, as written there (so a stated value lies inside its quote)."""
    for term in terms:
        found = word(term).search(text or "")
        if found:
            return found.group(0)
    return None


def category_of(kind, entity, cfg):
    stated = [c for f in ("technology", "purpose", "protocol", "contents") for c in entity["claims"].get(f, [])
              if c["status"] == "stated" and isinstance(c.get("value"), str)]
    sources = [(entity["name"], [p.get("unit_id") for c in entity["claims"].get("name", []) for p in c["evidence"]])]
    sources += [(c["value"], [p.get("unit_id") for p in c["evidence"]]) for c in stated]
    for text, units in sources:                   # the name decides first, then the stated facts
        for category in cfg[CATEGORY_LISTS[kind]]:
            if find_word(category["words"], text):
                return category, [u for u in units if u]
    return None, []


def naming_units(index, entity, excluded):
    for unit in index.units.values():
        if unit["id"] in excluded or unit["origin"] not in TEXT_ORIGINS:
            continue
        if any(verify.locate_name(unit, label) for label in [entity["name"]] + list(entity.get("aliases") or [])):
            yield unit


def has_value(entity, field):
    return any(c["status"] in ("stated", "inferred") for c in entity["claims"].get(field, []))


def apply(entities, relationships, index, excluded=frozenset()):
    """Mutates entities and relationships. Returns notes for the run log."""
    cfg, notes = config(), []
    for entity in entities.values():
        kind = entity["type"]
        if kind in CATEGORY_LISTS and not has_value(entity, "category"):
            category, units = category_of(kind, entity, cfg)
            if category:
                ids.add_claim(entity, "category", ids.claim(category["id"], "inferred", extractor="rule", rule="taxonomy_words",
                                                            inferred_from=units or [entity["id"]],
                                                            note=f"{category['label']}: a taxonomy word in its name or stated facts"))
            else:
                ids.add_claim(entity, "category", ids.missing("unknown: no taxonomy word in its name or stated facts"))
        if kind in EXPOSURE_TYPES and not has_value(entity, "exposure") and faces_users(entity, cfg):
            exposure(entity, index, excluded, cfg)
        if kind == "data_entity" and not has_value(entity, "classification"):
            classification(entity, index, excluded, cfg)
        if kind in INTERFACE_TYPES:
            for field in ("authentication", "authorisation"):
                if not has_value(entity, field) and mechanism(entity, field, index, excluded, cfg[field]):
                    notes.append(f"{field} of '{entity['name']}' read by rule")
    exposure_through_front_ends(entities)
    entry_points(entities, relationships)
    data_carried(entities, relationships, index)
    return notes


def exposure_through_front_ends(entities):
    """An AI component whose stated user exposure names a front end takes that front end's exposure."""
    fronts = [e for e in entities.values() if e["type"] == "component" and has_value(e, "exposure")]
    for entity in entities.values():
        if entity["type"] != "ai_component" or has_value(entity, "exposure"):
            continue
        for claim in entity["claims"].get("user_exposure", []):
            if claim["status"] != "stated" or not isinstance(claim.get("value"), str):
                continue
            named = [f for f in fronts if any(n.casefold() in claim["value"].casefold() for n in [f["name"]] + list(f.get("aliases") or []))]
            levels = [next(c["value"] for c in f["claims"]["exposure"] if c["status"] in ("stated", "inferred")) for f in named]
            for level in ("public", "admin", "internal"):
                if level in levels:
                    ids.add_claim(entity, "exposure", ids.claim(level, "inferred", extractor="rule", rule="exposure_through_front_end",
                                                                inferred_from=[p.get("unit_id") for p in claim["evidence"] if p.get("unit_id")] or [entity["id"]],
                                                                note="its stated user exposure names a front end with this exposure"))
                    break
            if has_value(entity, "exposure"):
                break


def faces_users(entity, cfg):
    """Exposure is read only for parts people or callers reach directly: front ends, admin UIs, gateways and AI components.
    A back-end service named in a sentence about customers is not thereby public."""
    if entity["type"] == "ai_component":
        return True
    found = next((c["value"] for c in entity["claims"].get("category", []) if c["status"] == "inferred"), None)
    layers = {c["id"]: c.get("layer") for c in cfg["component_categories"]}
    return layers.get(found) in ("presentation", "edge")


def exposure(entity, index, excluded, cfg):
    order = ("public", "admin", "internal")
    words = {level: list(cfg["exposure"][level]) for level in order}
    if entity["type"] != "ai_component":
        words["public"] += cfg["exposure"]["public_people"]
    best = None
    for unit in naming_units(index, entity, excluded):
        for rank, level in enumerate(order):
            if best is not None and rank >= best[0]:
                break
            if find_word(words[level], unit["text"]):
                best = (rank, level, unit["id"])
                break
    if best:
        ids.add_claim(entity, "exposure", ids.claim(best[1], "inferred", extractor="rule", rule="exposure_words",
                                                    inferred_from=[best[2]],
                                                    note="an exposure word in a sentence that names it"))


def classification(entity, index, excluded, cfg):
    texts = [(entity["name"], [p.get("unit_id") for c in entity["claims"].get("name", []) for p in c["evidence"]])]
    texts += [(str(c["value"]), [p.get("unit_id") for p in c["evidence"]]) for c in entity["claims"].get("attributes", [])
              if c["status"] == "stated"]
    texts += [(u["text"], [u["id"]]) for u in naming_units(index, entity, excluded)]
    for level, terms in cfg["classification"].items():
        if level.startswith("_"):
            continue
        for text, units in texts:
            found = find_word(terms, text)
            if found and [u for u in units if u]:
                ids.add_claim(entity, "classification", ids.claim(level, "inferred", extractor="rule", rule="classification_words",
                                                                  inferred_from=[u for u in units if u],
                                                                  note=f"'{found}' in its name, facts or a sentence naming it"))
                return


def outside_names(entity, unit):
    """The unit's text with the entity's own name blanked, so a mechanism word inside the name (an identity provider
    called "... ID") is not read as how the interface authenticates."""
    text = unit["text"]
    for label in [entity["name"]] + list(entity.get("aliases") or []):
        for found in word(label).finditer(text):
            text = text[:found.start()] + " " * (found.end() - found.start()) + text[found.end():]
    return text


def mechanism(entity, field, index, excluded, terms):
    for unit in naming_units(index, entity, excluded):
        masked = outside_names(entity, unit)
        found = next((m for t in terms for m in [word(t).search(masked)] if m), None)
        found = unit["text"][found.start():found.end()] if found else None
        if found:
            evidence = verify.unit_evidence(index, unit, found)
            if evidence:
                claim = ids.stated(found, evidence, "rule")
                claim["note"] = f"a {field} word in a sentence that names this interface"
                ids.add_claim(entity, field, claim)
                return True
    return False


def entry_points(entities, relationships):
    """APIs, outside systems and actors with a relationship into a component, and the APIs it exposes."""
    inward = {}
    for rel in relationships.values():
        source, target = entities.get(rel["from"]), entities.get(rel["to"])
        if source is None or target is None or rel["status"] == "rejected":
            continue
        units = [p.get("unit_id") or p.get("element_id") for p in rel["evidence"]]
        if target["type"] in EXPOSURE_TYPES and source["type"] in ("api", "integration", "actor"):
            inward.setdefault(target["id"], []).append((source["name"], units))
        if source["type"] in EXPOSURE_TYPES and target["type"] == "api":
            inward.setdefault(source["id"], []).append((target["name"], units))
    for entity_id, found in inward.items():
        entity = entities[entity_id]
        if has_value(entity, "entry_points"):
            continue
        names = sorted({name for name, _ in found})
        units = sorted({u for _, us in found for u in us if u})
        ids.add_claim(entity, "entry_points", ids.claim(names, "inferred", extractor="rule", rule="entry_points_from_relationships",
                                                        inferred_from=units or [entity_id],
                                                        note="interfaces and outside parties with a relationship into it"))


def data_carried(entities, relationships, index):
    data = [e for e in entities.values() if e["type"] == "data_entity"]
    for rel in relationships.values():
        carried = []
        for point in rel["evidence"]:
            unit = index.units.get(point.get("unit_id"))
            if unit is None:
                continue
            for entity in data:
                for label in [entity["name"]] + list(entity.get("aliases") or []):
                    span = verify.locate_name(unit, label)
                    if span and not any(c["data_entity"] == entity["id"] for c in carried):
                        start, end = span[0] - unit["start"], span[1] - unit["start"]
                        carried.append({"data_entity": entity["id"], "unit_id": unit["id"], "quote": unit["text"][start:end]})
        rel["data_carried"] = carried
