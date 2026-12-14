"""Passes 1 and 2. The model proposes; code verifies every proposal and builds all evidence."""
import re

from ..core import ids
from ..core.vocab import AI_FIELDS, FIELDS
from ..ledger import identifiers
from ..ledger.identifiers import PATTERN as ID_PATTERN
from ..model import ModelMiss, Truncated
from . import cues, roles, verify
from .prompts import expand_facts, expand_inventory, facts_request, inventory_request
from .sections import split

INJECTION = re.compile(r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|the above|earlier)?\s*instructions?\b|"
                       r"\bsystem prompt\b.*\bignore\b|\bas an ai\b", re.I)
ENUM_FIELDS = {"autonomy": cues.autonomy}


class Doc:
    """Everything extracted from one document, before cross-document resolution."""
    def __init__(self, application, ledger):
        self.application, self.ledger = application, ledger
        self.aid = ledger["artifact"]["artifact_id"]
        self.entities = {}            # id -> entity
        self.rejected = []
        self.failed_sections = []
        self.refs = {}                # "E1" -> entity id
        self.requirements = []        # entity ids in document order
        self.rule_fields = {}         # (table block id, row) -> fields the table reader set from that row
        self.rule_tables = set()      # table blocks read completely by rules
        self.skip_inventory = set()   # unit ids the inventory pass need not see (table cells read by rules)
        self.skip_facts = set()       # unit ids the facts pass need not see

    def reject(self, proposal, reason, unit=None):
        self.rejected.append({"artifact_id": self.aid, "proposal": proposal, "reason": reason,
                              "source_unit": unit["id"] if unit else None})

    def entity_list(self):
        return [(ref, self.entities[eid]) for ref, eid in self.refs.items()]


def run_sections(gateway, sections, build, handle, doc, expand=lambda data: data):
    """Send one request per section. A cut-off reply splits the section; other failures mark it unread."""
    pending = list(sections)
    while pending:
        results = gateway.run_many([build(s) for s in pending])
        retry = []
        for section, (_, outcome) in zip(pending, results):
            if isinstance(outcome, Truncated):
                halves = split(section)
                if halves:
                    retry.extend(halves)
                    continue
            if isinstance(outcome, ModelMiss) and not gateway.tolerated_miss(outcome):
                raise outcome        # a fake miss is an error; a replay miss is a region not analysed; never a reason to go live
            if isinstance(outcome, Exception):
                doc.failed_sections.append({"section": section.index, "reason": str(outcome),
                                            "units": [u["id"] for u in section.units]})
                continue
            handle(section, expand(outcome.data))
        pending = retry


def row_units(index, unit):
    if unit.get("row") is None:
        return []
    return [u for u in index.units.values() if u["block_id"] == unit["block_id"] and u.get("row") == unit["row"]]


def authored_evidence(index, unit, authored_id):
    """An authored id must be written in the same unit or, for tables, in the same row."""
    for candidate in [unit] + row_units(index, unit):
        found = verify.locate(candidate, authored_id)
        if found:
            return verify.evidence(index, candidate, *found)
    return None


def inventory(gateway, doc, index, sections):
    run_sections(gateway, sections, inventory_request, inventory_handler(doc, index), doc, expand_inventory)
    assign_refs(doc)
    return doc


def inventory_handler(doc, index):
    def handle(section, data):
        for item in data["entities"]:
            unit = section.resolve(item["unit"])
            if unit is None:
                doc.reject(item, "cited unit does not exist in the section")
                continue
            if INJECTION.search(unit["text"]) and not verify.locate_name(unit, item["name"]):
                doc.reject(item, "unit contains instruction-like text and the name is not in it", unit)
                continue
            written, acronym = item["name"].strip(), None
            trailing = TRAILING_ACRONYM.match(written)
            if trailing:                                  # "Full Name (ABC)": the name is Full Name, ABC is an alias
                written, acronym = trailing["full"].strip(), trailing["short"]
            span = verify.locate_name(unit, written)
            if span is None:
                doc.reject(item, "name does not appear in the cited unit", unit)
                continue
            entity = ids.new_entity(doc.application, item["type"], written)
            evidence = verify.evidence(index, unit, *span)
            entity["name"] = index.blocks[unit["block_id"]]["original_text"][span[0]:span[1]]
            found = doc.entities.get(entity["id"])
            if found is None:
                found = doc.entities[entity["id"]] = entity
                found["sources"] = [doc.aid]
                ids.add_claim(found, "name", ids.stated(found["name"], evidence, "model", subject_link="model"))
                found["_name_unit"] = unit["id"]
            found.setdefault("_name_unit", unit["id"])       # also for an entity a table already created (a feature row)
            if acronym and acronym not in found["aliases"]:
                found["aliases"] = sorted(set(found["aliases"]) | {acronym})
            if item.get("authored_id"):
                proof = authored_evidence(index, unit, item["authored_id"])
                if proof is None:
                    doc.reject(item, "authored id is not written in the cited unit or its table row", unit)
                elif not found.get("authored_id"):
                    found["authored_id"] = item["authored_id"]
                    ids.add_claim(found, "authored_id", ids.stated(item["authored_id"], proof, "model"))
    return handle


def assign_refs(doc):
    """E1, E2 ... for the entities the fields pass may attach facts to, in document order."""
    doc.refs = {}
    named = [e for e in doc.entities.values() if e.get("_name_unit")]
    for number, entity in enumerate(sorted(named, key=lambda e: e["_name_unit"]), 1):
        doc.refs[f"E{number}"] = entity["id"]


def ruled(doc, unit, field):
    """True when the table reader already set this field from the unit's table row."""
    if unit.get("row") is None:
        return False
    return field in doc.rule_fields.get((unit["block_id"], unit["row"]), ())


def names_in(unit, entity):
    labels = [entity["name"]] + entity["aliases"]
    return any(verify.locate_name(unit, label) for label in labels)


def subject_for(doc, index, unit, entity):
    """Is the unit about this entity? named | adjacent (pronoun, previous unit names exactly one entity) | model."""
    if names_in(unit, entity):
        return "named"
    if unit.get("row") is not None and any(names_in(other, entity) for other in row_units(index, unit)):
        return "row"
    block_units = [u for u in doc.ledger["units"] if u["block_id"] == unit["block_id"]]
    place = block_units.index(unit)
    if place > 0 and re.match(r"\W*(?:it|this|they|these|the latter)\b", unit["text"], re.I):
        previous = block_units[place - 1]
        named = [e for e in doc.entities.values() if e["type"] not in ("feature", "workflow", "actor") and names_in(previous, e)]
        if len(named) == 1 and named[0]["id"] == entity["id"]:
            return "adjacent"
    return "model"


def add_field(doc, index, entity, field, unit, quote, value, link):
    if ruled(doc, unit, field):
        return                         # read from the table by rules; the model's copy adds nothing
    evidence = verify.unit_evidence(index, unit, quote)
    if evidence is None:
        doc.reject({"entity": entity["name"], "field": field, "quote": quote}, "quote does not appear in the cited unit", unit)
        return
    note = "subject attributed by the model; review" if link == "model" else None
    if field in ENUM_FIELDS:
        cue = ENUM_FIELDS[field](evidence["quote"])
        if cue:
            ids.add_claim(entity, field, ids.stated(cue[0], evidence, "rule", note=note, subject_link=link,
                                                    basis={"cue": cue[1], "start": cue[2], "end": cue[3]}))
        else:
            ids.add_claim(entity, field, ids.claim(value, "inferred", evidence=[evidence], extractor="model",
                                                   rule="model_classification", inferred_from=[evidence["unit_id"]],
                                                   note=note, subject_link=link))
        return
    if value is None or not verify.value_in_quote(value, evidence["quote"]):
        doc.reject({"entity": entity["name"], "field": field, "value": value}, "value is not contained in its quote", unit)
        return
    if cues.is_placeholder(value):
        ids.add_claim(entity, "undecided" if entity["type"] == "ai_component" else field,
                      ids.stated(value, evidence, "model", note="placeholder, not decided", subject_link=link))
        return
    ids.add_claim(entity, field, ids.stated(value, evidence, "model", note=note, subject_link=link))


TRAILING_ACRONYM = re.compile(r"^(?P<full>.+?)\s*\((?P<short>[A-Z][A-Za-z0-9]{1,8})\)$")


def lead_id(unit):
    match = ID_PATTERN.match(re.sub(r"^\s*(?:(?:[-*•]|\d+[.)])\s+)?[\[*]*\s*", "", unit["text"]).strip())
    return match[0] if match else None


def row_id(index, unit):
    """An identifier in the first column of the table row a cell belongs to (a requirements table: ID | Requirement | ...)."""
    if unit.get("row") is None or unit.get("column") in (None, 0):
        return None
    block = index.blocks[unit["block_id"]]
    if unit["row"] in block["metadata"].get("header_rows", []):
        return None
    for other in row_units(index, unit):
        if other.get("column") == 0:
            return lead_id(other) if len(other["text"].strip()) <= 24 else None
    return None


def statement(index, unit):
    """(the statement without list marker or ID tag, the ID written after it or None)"""
    tag = identifiers.trailing(index.units, unit)
    text = tag[2] if tag else unit["text"].strip()
    return re.sub(r"^\s*[-*+•]\s+", "", text), tag[0] if tag else None


def row_priority(index, unit):
    """The priority cell of the row a table statement sits in: (modality, the cell) or None."""
    if unit.get("row") is None:
        return None
    from .tables import config, norm, priority_of
    headers = config()["requirement_field_headers"]["modality"]
    for other in row_units(index, unit):
        if norm(other.get("header") or "") in headers:
            value = priority_of(other["text"])
            if value:
                return value, other
    return None


def add_requirement(doc, index, item, unit, kind):
    evidence = verify.unit_evidence(index, unit)
    text, tagged = statement(index, unit)
    if item["quote"].strip() and verify.locate(unit, item["quote"]) is None:
        doc.reject(item, "quote does not appear in the cited unit", unit)
        return None
    authored = lead_id(unit) or tagged or row_id(index, unit)
    name = authored or " ".join(text.split())
    entity = ids.new_entity(doc.application, "requirement", name, authored_id=authored,
                            display_name=None if authored else (name[:60] + ("..." if len(name) > 60 else "")))
    if entity["id"] in doc.entities:
        found = doc.entities[entity["id"]]
        if "kind" not in found["claims"]:            # a table row without a category column: the model's label, as before
            ids.add_claim(found, "kind", ids.claim(item.get("label") or "functional", "inferred", evidence=[evidence],
                                                   rule="model_classification", inferred_from=[evidence["unit_id"]]))
        return found
    entity["sources"] = [doc.aid]
    ids.add_claim(entity, "text", ids.stated(text, evidence, "parser"))
    label = cues.inline_label(text)
    from .tables import priority_of
    priority = priority_of(label[0]) if label else None
    if priority:          # a priority written in front of the statement decides, as a priority cell does in a table
        found = verify.unit_evidence(index, unit, label[0])
        ids.add_claim(entity, "modality", ids.stated(priority, found, "rule", basis={"cue": label[0], "start": 0, "end": len(label[0])},
                                                     note="from the priority label in front of the statement"))
    column = row_priority(index, unit)
    if column and (authored or re.match(r"as an? ", text, re.I)) and not priority and not cues.modality(text, defined := cues.conventions(u["text"] for u in doc.ledger["units"])):
        priority = column[0]              # a user story has no modal word: its row's priority says how strong it is
        ids.add_claim(entity, "modality", ids.stated(priority, verify.unit_evidence(index, column[1]), "rule",
                                                     basis={"cue": column[1]["text"].strip(), "start": 0, "end": len(column[1]["text"].strip())},
                                                     note="from the priority column of the row"))
    defined = cues.conventions(u["text"] for u in doc.ledger["units"])
    for field, fn, model_value in (("modality", cues.modality, item.get("modality")),
                                   ("polarity", cues.polarity, item.get("polarity"))):
        cue = fn(text, defined)
        if field == "modality" and priority:
            continue
        if field == "polarity" and not cue and column:
            ids.add_claim(entity, field, ids.claim("affirmative", "inferred", evidence=[evidence], rule="prioritised_and_not_negated",
                                                   inferred_from=[evidence["unit_id"]]))
            continue
        if cue:
            ids.add_claim(entity, field, ids.stated(cue[0], verify.unit_evidence(index, unit, cue[1]), "rule",
                                                    basis={"cue": cue[1], "start": cue[2], "end": cue[3]}))
        elif model_value:
            ids.add_claim(entity, field, ids.claim(model_value, "inferred", evidence=[evidence], rule="model_classification",
                                                   inferred_from=[evidence["unit_id"]]))
        else:
            ids.add_claim(entity, field, ids.claim(None, "missing", extractor="rule", rule="no_modal_cue",
                                                   note=f"no modal word (must, should, may) found in {unit['id']}"))
    cue = cues.requirement_kind(text)
    label = item.get("label") or "functional"
    if cues.metric(text):
        label = "non_functional"
    by_id = roles.kind_from_id(authored, doc.ledger["artifact"].get("doc_type"))
    if by_id and by_id[0] == "non_functional" and (cue and cue[0] != "non_functional" or label in ("security", "data", "compliance")):
        by_id = None          # 'non-functional' is the family; a security, data or compliance topic names the kind within it
    if by_id:          # the ID scheme, then the document's type, decide before the sentence's topic
        ids.add_claim(entity, "kind", ids.claim(by_id[0], "inferred", evidence=[evidence], rule="requirement_id_scheme",
                                                inferred_from=[evidence["unit_id"]], note=by_id[1]))
    elif cue:
        ids.add_claim(entity, "kind", ids.stated(cue[0], verify.unit_evidence(index, unit, cue[1]), "rule",
                                                 basis={"cue": cue[1], "start": cue[2], "end": cue[3]}))
    else:
        ids.add_claim(entity, "kind", ids.claim(label, "inferred", evidence=[evidence], rule="model_classification",
                                                inferred_from=[evidence["unit_id"]]))
    metric = cues.metric(text)
    if metric:
        found = verify.unit_evidence(index, unit, text[metric[1]:metric[2]])
        ids.add_claim(entity, "metric", ids.stated(metric[0], found, "rule"))
    doc.entities[entity["id"]] = entity
    doc.requirements.append(entity["id"])
    return entity


def fields(gateway, doc, index, sections):
    run_sections(gateway, sections, lambda s: facts_request(s, doc.entity_list()), fields_handler(doc, index, {"id": None}),
                 doc, expand_facts)
    return finish(doc, index)


def finish(doc, index):
    finish_ai_components(doc, index)
    classify_ai(doc, index)
    return doc


def fields_handler(doc, index, last_requirement):
    def handle(section, data):
        entities = {ref: doc.entities[eid] for ref, eid in doc.refs.items()}
        for item in data["items"]:
            unit = section.resolve(item["unit"])
            if unit is None:
                doc.reject(item, "cited unit does not exist in the section")
                continue
            if INJECTION.search(unit["text"]):
                doc.reject(item, "unit contains instruction-like text", unit)
                continue
            if item.get("quote") == "*":
                item["quote"] = unit["text"].strip()
            if item.get("value") == "=":
                item["value"] = item["quote"]
            kind = item["item"]
            if kind == "field":
                entity = entities.get(item["entity"] or "")
                if entity is None:
                    doc.reject(item, "unknown entity reference", unit)
                elif item["field"] not in FIELDS.get(entity["type"], ()):
                    doc.reject(item, f"field '{item['field']}' is not defined for {entity['type']}", unit)
                else:
                    add_field(doc, index, entity, item["field"], unit, item["quote"], item["value"],
                              subject_for(doc, index, unit, entity))
            elif kind == "requirement":
                added = add_requirement(doc, index, item, unit, item.get("label"))
                if added is not None:
                    last_requirement["id"] = added["id"]
                    subject = next((e for e in doc.entities.values() if e["type"] in ("component", "ai_component", "integration")
                                    and names_in(unit, e)), None)
                    link = "named"
                    if subject is None:
                        block_units = [u for u in doc.ledger["units"] if u["block_id"] == unit["block_id"]]
                        place = block_units.index(unit)
                        if place and re.match(r"\W*(?:it|this|they)\b", unit["text"], re.I):
                            named = [e for e in doc.entities.values() if e["type"] in ("component", "ai_component")
                                     and names_in(block_units[place - 1], e)]
                            if len(named) == 1:
                                subject, link = named[0], "adjacent"
                    if subject is not None and "applies_to" not in added["claims"]:
                        ev = verify.unit_evidence(index, unit)
                        if link == "named":
                            ids.add_claim(added, "applies_to", ids.stated(subject["name"], ev, "rule", subject_link="named"))
                        else:
                            ids.add_claim(added, "applies_to", ids.claim(subject["name"], "inferred", evidence=[ev], extractor="rule",
                                                                         rule="pronoun_refers_to_previous_unit",
                                                                         inferred_from=[ev["unit_id"]], subject_link="adjacent"))
            elif kind == "business_rule":
                authored = lead_id(unit) or row_id(index, unit)
                body = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", unit["text"]).strip()
                if authored and body.startswith(authored):
                    body = body[len(authored):].lstrip(" :.-")
                parts = cues.business_rule(body)
                numbered_rule = authored is not None and re.match(r"BR(?![A-Za-z])", authored, re.I) is not None   # the document itself calls it a rule
                if parts is None and not numbered_rule:
                    doc.reject(item, "sentence is not an if/when rule", unit)
                    continue
                ev = verify.unit_evidence(index, unit)
                name = authored or " ".join(unit["text"].split())
                entity = ids.new_entity(doc.application, "business_rule", name, authored_id=authored, display_name=None if authored else name[:60])
                if entity["id"] not in doc.entities:
                    entity["sources"] = [doc.aid]
                    ids.add_claim(entity, "text", ids.stated(unit["text"].strip(), ev, "parser"))
                    if parts:
                        ids.add_claim(entity, "condition", ids.stated(parts[0], verify.unit_evidence(index, unit, parts[0]), "rule"))
                        ids.add_claim(entity, "outcome", ids.stated(parts[1], verify.unit_evidence(index, unit, parts[1]), "rule"))
                    else:
                        ids.add_claim(entity, "condition", ids.missing(f"{unit['id']} is a numbered rule but has no if/when wording to split"))
                    doc.entities[entity["id"]] = entity
            elif kind == "acceptance_criterion":
                authored = lead_id(unit)
                ev = verify.unit_evidence(index, unit)
                name = authored or " ".join(unit["text"].split())
                entity = ids.new_entity(doc.application, "acceptance_criterion", name, authored_id=authored)
                if entity["id"] not in doc.entities:
                    entity["sources"] = [doc.aid]
                    ids.add_claim(entity, "text", ids.stated(unit["text"].strip(), ev, "parser"))
                    if last_requirement["id"]:
                        parent = doc.entities[last_requirement["id"]]
                        ids.add_claim(entity, "verifies", ids.claim(parent["authored_id"] or parent["name"], "inferred",
                                                                    evidence=[ev], extractor="rule",
                                                                    rule="nearest_preceding_requirement",
                                                                    inferred_from=[parent["claims"]["text"][0]["evidence"][0]["unit_id"]]))
                    else:
                        ids.add_claim(entity, "verifies", ids.missing(f"no requirement precedes {unit['id']}"))
                    doc.entities[entity["id"]] = entity
            elif kind == "open_decision":
                ev = verify.unit_evidence(index, unit)
                name = " ".join(unit["text"].split())
                entity = ids.new_entity(doc.application, "open_decision", name, display_name=name[:60])
                if entity["id"] not in doc.entities:
                    entity["sources"] = [doc.aid]
                    ids.add_claim(entity, "text", ids.stated(unit["text"].strip(), ev, "parser"))
                    owner = item.get("value")
                    if owner and verify.value_in_quote(owner, unit["text"]):
                        ids.add_claim(entity, "owner", ids.stated(owner, verify.unit_evidence(index, unit, owner), "model"))
                    else:
                        ids.add_claim(entity, "owner", ids.missing(f"no owner named in {unit['id']}"))
                    doc.entities[entity["id"]] = entity
            elif kind == "ai_absence":
                if not re.search(r"\b(?:not|no|never|without|none)\b", unit["text"], re.I):
                    doc.reject(item, "no negation in the cited unit", unit)
                    continue
                ev = verify.unit_evidence(index, unit)
                name = " ".join(unit["text"].split())
                entity = ids.new_entity(doc.application, "ai_absence", name, display_name=name[:60])
                if entity["id"] not in doc.entities:
                    entity["sources"] = [doc.aid]
                    ids.add_claim(entity, "text", ids.stated(unit["text"].strip(), ev, "parser"))
                    doc.entities[entity["id"]] = entity
            elif kind == "workflow_step":
                entity = entities.get(item["entity"] or "")
                if entity is None or entity["type"] != "workflow":
                    doc.reject(item, "unknown workflow reference", unit)
                    continue
                label = item.get("label") or "step"
                number = lead_step(unit["text"])
                ids.add_claim(entity, "step" if label != "exception" else "exception",
                              ids.stated(" ".join(unit["text"].split()), verify.unit_evidence(index, unit), "parser",
                                         note=f"order {number}" if number else None))
    return handle


def lead_step(text):
    match = re.match(r"\s*(\d+)[.)]", text)
    return int(match[1]) if match else None


def classify_ai(doc, index):
    for entity in doc.entities.values():
        if entity["type"] != "ai_component" or "kind" in entity["claims"]:
            continue
        if "_name_unit" not in entity:          # named in another document of a batch: that document classifies it
            continue
        unit = index.units[entity["_name_unit"]]
        cue = cues.ai_kind(unit["text"])
        if cue:
            ids.add_claim(entity, "kind", ids.stated(cue[0], verify.unit_evidence(index, unit, cue[1]), "rule",
                                                     basis={"cue": cue[1], "start": cue[2], "end": cue[3]}))
        else:
            ids.add_claim(entity, "kind", ids.missing(f"no AI-kind word found in {unit['id']}"))


def finish_ai_components(doc, index):
    """Every AI field that is not stated becomes an explicit `missing` claim saying what was searched."""
    searched = len([u for u in doc.ledger["units"] if u["origin"] in ("body", "table_cell", "text_box", "image_ocr")])
    for entity in doc.entities.values():
        if entity["type"] != "ai_component":
            continue
        for field in AI_FIELDS:
            if not entity["claims"].get(field):
                entity["claims"][field] = [ids.missing(
                    f"searched {searched} body units of {doc.ledger['artifact']['filename']} for '{field}'; none stated")]
