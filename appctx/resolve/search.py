"""Search every document before a required field becomes a gap.

A field is often stated far from where its thing was found: in another document, under another heading, in other words.
Before a required field of an AI component or an integration is declared missing, every unit of every document that names
the thing (or one of its aliases) is searched for the field's words (config/field_search.json). A single, unambiguous match
is settled by rule; otherwise the few best passages go to one small model call per thing, and its answer is kept only if
the quote is in the passage and the value is in the quote. What is still missing says which documents were searched, and
whether nothing was found ("the documents don't say") or something was found that did not verify ("the engine isn't sure")."""
import json
import re
from functools import lru_cache
from pathlib import Path

from ..core import ids
from ..core.vocab import AI_REQUIRED, INTEGRATION_REQUIRED
from ..extract import cues, verify
from ..extract.prompts import field_search_request
from ..model import ModelError
from .conflicts import attribute_words

PASSAGES_PER_FIELD = 4
OWNER = re.compile(r"\b(?:owned by|maintained by|operated by|run by)\s+(?:the\s+)?(?P<v>[A-Z][\w&-]*(?:\s+[A-Z][\w&-]*){0,4})"
                   r"|\b(?:owner|accountable owner|business owner)\s*(?:is|:|-|–)\s*(?:the\s+)?(?P<w>[A-Z][\w&-]*(?:\s+[A-Z][\w&-]*){0,4})")


@lru_cache(maxsize=1)
def config():
    raw = json.loads((Path(__file__).resolve().parents[2] / "config" / "field_search.json").read_text(encoding="utf-8"))
    out = {}
    for field, entry in raw.items():
        if field.startswith("_"):
            continue
        parts = [re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) + r"(?![\w-])" for w in entry["words"]]
        out[field] = (entry["means"], re.compile(r"(?<![\w-])(?:" + "|".join(parts) + ")", re.I))
    return out


def required(entity):
    return AI_REQUIRED if entity["type"] == "ai_component" else INTEGRATION_REQUIRED if entity["type"] == "integration" else ()


def has_value(entity, field):
    return any(c["status"] != "missing" and not cues.is_placeholder(c["value"]) for c in entity["claims"].get(field, []))


def mentions(entity, ledgers, excluded):
    """Every unit of every document that names the thing or an alias, in document order."""
    names = [entity["name"]] + [a for a in entity["aliases"] if len(a) >= 2]
    out = []
    for ledger in ledgers:
        rows = {(u["block_id"], u["row"]) for u in ledger["units"]           # a table row that names it speaks about it
                if u.get("row") is not None and u.get("text") and any(verify.locate_name(u, name) for name in names)}
        for unit in ledger["units"]:
            if unit["id"] in excluded or not unit.get("text"):
                continue
            if (unit["block_id"], unit.get("row")) in rows or any(verify.locate_name(unit, name) for name in names):
                out.append((ledger["artifact"]["filename"], unit))
    return out


def by_rule(index, field, matches):
    """One passage, one value: settled without the model. Returns a stated claim or None."""
    values = {}
    for _, unit in matches:
        if field == "owner":
            for found in OWNER.finditer(unit["text"]):
                group = "v" if found["v"] else "w"
                values.setdefault(ids.normalise(found[group]), []).append((unit, found.start(group), found.end(group)))
        elif field in ("protocol", "authentication"):
            for canon, pattern in attribute_words()[field]:
                for found in pattern.finditer(unit["text"]):
                    values.setdefault(canon, []).append((unit, found.start(), found.end()))
    if field == "authentication" and len(values) > 1:
        # 'OAuth 2.0 client credentials' also names 'OAuth 2.0': keep the specific value, its span covering both words
        for general in [k for k in values if any(o != k and o.startswith(k) for o in values)]:
            specific = next(o for o in values if o != general and o.startswith(general))
            (gu, gs, ge), (su, ss, se) = values[general][0], values[specific][0]
            if gu is su and (0 <= ss - ge <= 2 or 0 <= gs - se <= 2):
                values[specific][0] = (su, min(gs, ss), max(ge, se))
            del values[general]
    places = {(u["id"]) for hits in values.values() for u, _, _ in hits}
    if len(values) != 1 or len(places) != 1:
        return None
    unit, start, end = next(iter(values.values()))[0]
    point = verify.evidence(index, unit, unit["start"] + start, unit["start"] + end)
    return ids.stated(point["quote"], point, "rule", note="found by the search of every document that names it")


def search(gateway, entities, index, ledgers, excluded=frozenset(), log=lambda m: None):
    """Mutates entities. Returns the number of fields filled."""
    fields = config()
    documents = [l for l in ledgers if l["artifact"].get("role") == "document"
                 or any(u.get("origin") == "image_ocr" for u in l["units"])]      # text read from a picture upload counts
    wanted, filled = [], 0
    for entity in sorted(entities.values(), key=lambda e: e["id"]):
        missing = [f for f in required(entity) if not has_value(entity, f) and f in fields]
        if not missing:
            continue
        units = mentions(entity, documents, excluded)
        files = sorted({f for f, _ in units})
        asked = []
        for field in missing:
            means, words = fields[field]
            matches = [(f, u) for f, u in units if words.search(u["text"])]
            settled = by_rule(index, field, matches) if matches else None
            if settled:
                ids.add_claim(entity, field, settled)
                filled += 1
                continue
            if matches:
                asked.append((field, means, matches[:PASSAGES_PER_FIELD]))
            else:
                mark(entity, field, files, len(units), "none")
        if asked:
            wanted.append((entity, asked, files, len(units)))
    if not wanted:
        return filled
    requests, refs = [], []
    for number, (entity, asked, _, _) in enumerate(wanted):
        passages, by_ref = [], {}
        for _, _, matches in asked:
            for file, unit in matches:
                if unit["id"] not in {u["id"] for u in by_ref.values()}:
                    ref = f"u{len(by_ref) + 1}"
                    by_ref[ref] = unit
                    passages.append((ref, file, unit["text"]))
        requests.append(field_search_request(number, entity["name"], entity["type"], [(f, m) for f, m, _ in asked], passages))
        refs.append(by_ref)
    try:
        outcomes = gateway.run_many(requests)
    except ModelError as error:
        outcomes = [(r, error) for r in requests]
    for (entity, asked, files, count), by_ref, (_, outcome) in zip(wanted, refs, outcomes):
        allowed = {f for f, _, _ in asked}
        for field in allowed:
            mark(entity, field, files, count, "unchecked" if isinstance(outcome, Exception) else "unverified")
        if isinstance(outcome, Exception):
            continue                                     # replay without an answer, model off: the gap stays as marked
        for item in outcome.data["f"]:
            unit, field = by_ref.get(item["u"]), item["k"]
            if unit is None or field not in allowed or has_value(entity, field):
                continue
            point = verify.unit_evidence(index, unit, None if item["q"] == "*" else item["q"])
            value = point["quote"] if point and item["v"] == "=" else item["v"]
            if point is None or not verify.value_in_quote(value, point["quote"]):
                log(f"search: {entity['name']}.{field}: the answer did not verify against its passage")
                continue
            entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] != "missing"]
            ids.add_claim(entity, field, ids.stated(value, point, "model", note="found by the search of every document that names it"))
            filled += 1
    return filled


NOT_SURE = "the engine isn't sure"
NOT_STATED = "the documents don't say"


def mark(entity, field, files, count, found):
    """The missing claim says where the search looked and what it found."""
    where = ", ".join(files) if files else "no document"
    searched = f"searched {count} units naming it or an alias in {where}"
    if found == "unverified":
        note = f"{NOT_SURE}: passages naming it use words for '{field}' but none stated it verifiably ({searched})"
    elif found == "unchecked":
        note = f"{NOT_SURE}: passages naming it use words for '{field}'; they were not checked in this run ({searched})"
    else:
        note = f"{NOT_STATED}: {searched} for '{field}' and its synonyms"
    entity["claims"][field] = [c for c in entity["claims"].get(field, []) if c["status"] != "missing"] + [ids.missing(note)]
