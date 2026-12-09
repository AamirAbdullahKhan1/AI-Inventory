"""Cross-document entity resolution. Conservative: nothing merges on an authored label alone."""
import re

from ..core import ids
from ..core.vocab import GENERIC_NAMES

ACRONYM = re.compile(r"\b(?P<full>[A-Z][A-Za-z0-9]*(?:\s+[A-Z][A-Za-z0-9]*)+)\s+\((?P<short>[A-Z][A-Z0-9]{1,8})\)")


def tokens(entity):
    return set(ids.normalise(entity["name"]).split())


def merge(application, docs):
    """Returns (entities by id, suggestions). Every claim from every source is kept."""
    merged, suggestions = {}, []
    for doc in docs:
        for entity in doc.entities.values():
            norm = ids.normalise(entity["name"])
            key = entity["id"]
            if norm in GENERIC_NAMES:
                key = ids.stable_id("e", application, entity["type"], norm, doc.aid)   # never merged on a generic name alone
                entity["note"] = "generic name; kept separate per document"
            target = merged.get(key)
            if target and target.get("authored_id") and entity.get("authored_id") and \
                    target["authored_id"] != entity["authored_id"] and entity["type"] not in ("requirement", "acceptance_criterion"):
                key = ids.stable_id("e", application, entity["type"], norm, entity["authored_id"])
                suggestions.append({"kind": "authored_id_conflict", "entities": [target["id"], key], "reason":
                                    f"same name '{entity['name']}' with different authored ids "
                                    f"{target['authored_id']} and {entity['authored_id']}; kept apart"})
                target = merged.get(key)
            if target is None:
                copy = {k: v for k, v in entity.items() if k != "claims"}
                copy["id"], copy["claims"], copy["sources"] = key, {}, list(entity["sources"])
                copy["merge"] = None
                merged[key] = target = copy
            else:
                if doc.aid not in target["sources"]:
                    target["sources"].append(doc.aid)
                target["merge"] = {"reason": "same type and normalised name", "matched_key": ids.normalise(entity["name"])}
                if not target.get("authored_id") and entity.get("authored_id"):
                    target["authored_id"] = entity["authored_id"]
            for field, claims in entity["claims"].items():
                for item in claims:
                    ids.add_claim(target, field, item)
    absorb_acronyms(application, docs, merged)
    suggestions += suggest(merged)
    for entity in merged.values():
        tidy_missing(entity)
        entity.pop("_name_unit", None)
    return merged, suggestions


def absorb_acronyms(application, docs, merged):
    """An acronym defined in a document, 'Full Name (ABC)', becomes an alias and may merge entities."""
    for doc in docs:
        for unit in doc.ledger["units"]:
            for match in ACRONYM.finditer(unit["text"]):
                full, short = ids.normalise(match["full"]), ids.normalise(match["short"])
                for kind in {e["type"] for e in merged.values()}:
                    long_entity = merged.get(ids.entity_id(application, kind, match["full"]))
                    short_entity = merged.get(ids.entity_id(application, kind, match["short"]))
                    if long_entity and not short_entity and match["short"] not in long_entity["aliases"]:
                        long_entity["aliases"] = sorted(set(long_entity["aliases"]) | {match["short"]})     # defined in a document: a name for it
                    if long_entity and short_entity and long_entity is not short_entity:
                        for field, claims in short_entity["claims"].items():
                            for item in claims:
                                ids.add_claim(long_entity, field, item)
                        long_entity["aliases"] = sorted(set(long_entity["aliases"]) | {short_entity["name"]})
                        long_entity["merge"] = {"reason": "acronym defined in documents", "matched_key": f"{full} ({short})"}
                        long_entity["sources"] = sorted(set(long_entity["sources"]) | set(short_entity["sources"]))
                        del merged[short_entity["id"]]


def suggest(merged):
    out, items = [], list(merged.values())
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["type"] in ("requirement", "acceptance_criterion", "business_rule", "open_decision", "ai_absence"):
                continue
            na, nb = ids.normalise(a["name"]), ids.normalise(b["name"])
            if a["type"] != b["type"] and na == nb and na not in GENERIC_NAMES:
                out.append({"kind": "category_merge", "entities": [a["id"], b["id"]],
                            "reason": f"'{a['name']}' appears as {a['type']} and as {b['type']}"})
            elif a["type"] == b["type"] and a.get("authored_id") and a.get("authored_id") == b.get("authored_id") and na != nb:
                out.append({"kind": "possibly_same", "entities": [a["id"], b["id"]],
                            "reason": f"both carry the authored id {a['authored_id']} but are named "
                                      f"'{a['name']}' and '{b['name']}'"})
            elif a["type"] == b["type"] and na != nb and na and nb and (set(na.split()) < set(nb.split()) or set(nb.split()) < set(na.split())) \
                    and na not in GENERIC_NAMES and nb not in GENERIC_NAMES and len(set(na.split()) & set(nb.split())) >= 2:
                out.append({"kind": "possibly_same", "entities": [a["id"], b["id"]],
                            "reason": f"'{a['name']}' and '{b['name']}' share words; not merged automatically"})
    return out


def tidy_missing(entity):
    """A field with any stated or inferred claim drops its `missing` placeholders."""
    for field, claims in list(entity["claims"].items()):
        real = [c for c in claims if c["status"] != "missing"]
        entity["claims"][field] = real if real else claims[:1]
