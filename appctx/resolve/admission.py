"""Admission rules and taxonomy, applied after all documents are merged and before conflicts and gaps.

- Requirement: needs an authored ID, a modal word found by rule, or a priority cell. A line under a goals, objectives, success or
  background heading without an ID becomes a `summary_fact`. A labelled rule ("Rule 1:", "BR-01", "LR-1:") becomes a business rule.
- Data entity: a named kind of record with at least one stated property; a name whose head word is generic never qualifies.
- Feature: only from a feature, epic or capability table or list, or under a capability heading.
- Actor: a team named only as an owner is an owner, not an actor.
- Integration: a name also listed as a component is the component.
- connects_to: only from a diagram connector.
- One name, one type: entities of different types with the same name (or alias) become one, by precedence; a `type_conflict`
  review item records the decision.
- Aliases: glossary lines ("ABBR = Full Name", a two-column glossary row) and "called X in older documents" record an alias;
  an entity named by the alias joins the full-name entity.
Nothing here names a term from any test pack.
"""
import re

from ..core import ids
from ..core.vocab import FIELDS
from ..extract import cues, passes, roles, verify
from ..extract.tables import priority_of

GOAL_HEADING = re.compile(r"\b(?:goals?|objectives?|success (?:measures?|criteria|metrics)|kpis?|background|vision|benefits?|"
                          r"problem statement|outcomes?|business case|aims?|why\b)", re.I)
RULE_HEADING = re.compile(r"\brules?\b|\bpolic(?:y|ies)\b", re.I)
RULE_LABEL = re.compile(r"^\W*(?:(?:business\s+)?rule\s*\d+[a-z]?|[A-Z]{0,3}R-?\d+)\s*[:.)\-–]\s*", re.I)
USER_STORY = re.compile(r"^\W*as an?\s+[^,]{2,60},\s*I\s+(?:want|need|would like)\b", re.I)
FEATURE_WORDS = re.compile(r"\b(?:features?|epics?|capabilit(?:y|ies))\b", re.I)
GENERIC_HEAD = {"data", "information", "info", "details", "detail", "content", "contents", "item", "items", "thing", "things",
                "record", "records", "file", "files", "document", "documents", "stuff"}
DATA_PROPERTIES = ("attributes", "classification", "retention", "stores")
TEAM_WORDS = re.compile(r"\b(?:team|office|board|department|committee|group|function|unit|squad|guild|council)\b", re.I)
GLOSSARY = re.compile(r"^\W*(?P<short>[A-Z][A-Z0-9&]{1,7})\s*(?:=|:|–|—|\bmeans\b|\bstands for\b)\s*(?P<full>[A-Z][\w&/'’ -]{2,80}?)\s*\.?\s*$")
FORMERLY = re.compile(r"\b(?:called|named|known as|referred to as)\s+(?:the\s+)?[\"“']?(?P<alias>[A-Z][\w&-]*(?:\s+[A-Z][\w&-]*){0,5})[\"”']?"
                      r"\s+in\s+(?:older|earlier|previous|old)\s+(?:documents?|versions?|releases?)|"
                      r"\b(?:formerly|previously)\s+(?:called\s+|named\s+|known as\s+)?(?:the\s+)?[\"“']?(?P<alias2>[A-Z][\w&-]*(?:\s+[A-Z][\w&-]*){0,5})[\"”']?")
TYPE_PRECEDENCE = ("ai_component", "integration", "data_store", "component", "api", "actor", "data_entity", "workflow", "feature")
NAMED_TYPES = tuple(FIELDS)


class Context:
    def __init__(self, application, entities, relationships, suggestions, index):
        self.application, self.entities, self.relationships, self.suggestions, self.index = \
            application, entities, relationships, suggestions, index
        self.rejected, self.notes = [], []
        self.moved = {}               # dropped entity id -> the entity id it joined (None when rejected)
        self.unattached = []          # stated values of rejected proposals that no kept entity could take

    def unit_of(self, entity, field="name"):
        for claim in entity["claims"].get(field, []) or entity["claims"].get("text", []):
            for point in claim["evidence"]:
                if point.get("unit_id") in self.index.units:
                    return self.index.units[point["unit_id"]]
        return None

    def headings(self, unit):
        return self.index.blocks[unit["block_id"]].get("heading_path") or [] if unit else []

    def reject(self, entity, reason):
        unit = self.unit_of(entity)
        self.rejected.append({"artifact_id": self.index.artifact_of(unit["id"]) if unit else (entity["sources"] or [None])[0],
                              "proposal": {"type": entity["type"], "name": entity["name"]}, "reason": reason,
                              "source_unit": unit["id"] if unit else None})
        self.keep_values(entity, reason)
        self.drop(entity)

    def keep_values(self, entity, reason):
        """A rejected proposal's stated values are never dropped silently: they join the closest kept entity (same name or
        alias, or a name that contains it) when that entity can hold the field, otherwise they stay as unattached facts that
        conflict detection still compares."""
        if entity["type"] in ("requirement", "business_rule", "feature", "workflow"):
            return        # their fields are readings of their own sentence, which stays listed with the rejected proposal
        values = {f: [c for c in claims if c["status"] in ("stated", "inferred") and c["evidence"]]
                  for f, claims in entity["claims"].items() if f not in ("name", "text", "authored_id", "type")}
        values = {f: claims for f, claims in values.items() if claims}
        if not values:
            return
        target = self.closest(entity)
        rest = {}
        for field, claims in values.items():
            if target is not None and field in FIELDS.get(target["type"], ()):
                for claim in claims:
                    ids.add_claim(target, field, dict(claim, note=f"from the rejected proposal '{entity['name']}' ({reason})"))
            else:
                rest[field] = claims
        if target is not None and len(rest) < len(values):
            self.notes.append(f"values of rejected '{entity['name']}' kept on {target['type']} '{target['name']}'")
        if rest:
            self.unattached.append({"id": ids.stable_id("u", entity["id"]), "type": entity["type"], "name": entity["name"],
                                    "reason": reason, "claims": rest})

    def closest(self, entity):
        key = ids.normalise(entity["name"])
        words = set(key.split()) - GENERIC_HEAD
        found = []
        for other in self.entities.values():
            if other is entity or other["type"] not in NAMED_TYPES or other["type"] in ("requirement", "business_rule"):
                continue
            names = {ids.normalise(other["name"])} | {ids.normalise(a) for a in other["aliases"]}
            if key in names:
                return other
            if words and any(words <= set(n.split()) for n in names):
                found.append(other)
        same = [o for o in found if o["type"] == entity["type"]]
        return (same or found)[0] if len(same or found) == 1 else None

    def drop(self, entity, into=None):
        """Remove an entity; relationships move to `into` (or are dropped with it)."""
        self.entities.pop(entity["id"], None)
        self.moved[entity["id"]] = into["id"] if into else None
        for old, new in list(self.moved.items()):
            if new == entity["id"]:
                self.moved[old] = into["id"] if into else None
        for key, rel in list(self.relationships.items()):
            if entity["id"] not in (rel["from"], rel["to"]):
                continue
            del self.relationships[key]
            if into is None:
                continue
            rel = dict(rel, **{end: into["id"] for end in ("from", "to") if rel[end] == entity["id"]})
            if rel["from"] == rel["to"]:
                continue
            rel["id"] = ids.stable_id("r", rel["from"], rel["relation"], rel["to"])
            kept = self.relationships.setdefault(rel["id"], rel)
            if kept is not rel:
                kept["evidence"] = kept["evidence"] + [p for p in rel["evidence"] if p not in kept["evidence"]]
                kept["sources"] = sorted(set(kept["sources"]) | set(rel["sources"]))
                if kept["status"] != "stated" and rel["status"] == "stated":
                    kept.update(status="stated", check=rel["check"])
        self.suggestions[:] = [s for s in self.suggestions if entity["id"] not in s["entities"]]

    def absorb(self, winner, loser, reason):
        allowed = set(FIELDS.get(winner["type"], ())) | {"name", "authored_id", "type"}
        for field, claims in loser["claims"].items():
            if field in allowed:
                for claim in claims:
                    ids.add_claim(winner, field, claim)
        winner["aliases"] = sorted((set(winner["aliases"]) | set(loser["aliases"]) |
                                    ({loser["name"]} if ids.normalise(loser["name"]) != ids.normalise(winner["name"]) else set()))
                                   - {winner["name"]})
        winner["sources"] = sorted(set(winner["sources"]) | set(loser["sources"]))
        winner["authored_id"] = winner.get("authored_id") or loser.get("authored_id")
        winner["merge"] = {"reason": reason, "matched_key": ids.normalise(loser["name"])}
        self.drop(loser, into=winner)


def section_roles(ctx):
    """An entity whose every passage lies in sections whose role does not admit its type (revision history, sign-off, RACI,
    options considered, out of scope, cost, risk register, logical data model, sequence descriptions, user stories) is not
    admitted. Diagram or picture evidence, or one passage elsewhere, keeps it."""
    for entity in [e for e in ctx.entities.values() if e["type"] in NAMED_TYPES + ("requirement", "business_rule", "summary_fact")]:
        points = [p for claims in entity["claims"].values() for c in claims for p in c["evidence"]]
        if not points or any(p.get("type") != "document" for p in points):
            continue
        found = set()
        for point in points:
            unit = ctx.index.units.get(point.get("unit_id"))
            block = ctx.index.blocks.get(unit["block_id"]) if unit else None
            role = block["metadata"].get("role", "content") if block else "content"
            if roles.admits(role, entity["type"]):
                break
            found.add((role, block["metadata"].get("role_reason", "")))
        else:
            role, reason = sorted(found)[0]
            ctx.reject(entity, f"named only in {role.replace('_', ' ')} sections ({reason}), which do not admit a {entity['type']}")


def new_entity(ctx, entity_type, name, source, text_claim, display=None):
    entity = ids.new_entity(ctx.application, entity_type, name, display_name=display)
    entity["sources"] = list(source["sources"])
    ids.add_claim(entity, "text", text_claim)
    ctx.entities[entity["id"]] = entity
    return entity


def requirement_prefixes():
    return sorted((p for p in roles.config()[1]["prefixes"] if p != "F"), key=len, reverse=True)


def requirement_label(text):
    """'NFR-01: the service must ...' - an ID with a requirement prefix and a modal word is a requirement, in a bullet, a
    paragraph or text read from a picture."""
    match = re.match(r"^\W*(?P<id>(?:" + "|".join(requirement_prefixes()) + r")-?\d+[a-z]?)\s*[:.)\-–]\s*(?P<body>.{8,})$", text.strip(), re.S)
    return match if match and cues.modality(match["body"]) else None


def identified_statement(ctx, ledger, unit):
    """In a requirements document, a statement under its own ID with a modal word or a priority label is a requirement:
    the rules settle it, whatever the model proposed. Returns the statement, or None."""
    if ledger["artifact"].get("doc_type") not in REQUIREMENT_TYPES or unit["id"] not in ctx.index.units:
        return None
    text = unit["text"].strip()
    authored = passes.lead_id(unit)
    body, tagged = passes.statement(ctx.index, unit)
    if tagged and (ledger["artifact"].get("doc_type") in REQUIREMENT_TYPES or
                   any(re.search(r"requirement", h, re.I) for h in ctx.headings(unit))):
        role = ctx.index.blocks[unit["block_id"]]["metadata"].get("role", "content")
        defined = cues.conventions(u["text"] for u in ledger["units"])
        return body if cues.modality(body, defined) and roles.admits(role, "requirement") and len(body) >= 12 else None
    if not authored or RULE_LABEL.match(re.sub(r"^\W+", "", text)):
        return None
    if not roles.admits(ctx.index.blocks[unit["block_id"]]["metadata"].get("role", "content"), "requirement"):
        return None
    body = text.split(authored, 1)[-1]
    label = cues.inline_label(text)
    if not (cues.modality(body) or (label and priority_of(label[0]))) or len(body) < 12:
        return None
    return body


def rule_label(text):
    """'Rule 1:' or 'BR-01:', but never a requirement's ID ('NFR-01:' also ends in R)."""
    return None if requirement_label(text or "") else RULE_LABEL.match(text or "")


def labelled_requirements(ctx, ledgers, excluded=frozenset()):
    have = {c["value"] for e in ctx.entities.values() if e["type"] == "requirement" for c in e["claims"].get("text", [])}
    for ledger in ledgers:
        if ledger["artifact"].get("role") != "document" and not any(u.get("origin") == "image_ocr" for u in ledger["units"]):
            continue
        doc = passes.Doc(ctx.application, ledger)
        for unit in ledger["units"]:
            if unit.get("row") is not None or unit["origin"] not in ("body", "text_box", "image_ocr") or unit["id"] not in ctx.index.units or unit["id"] in excluded:
                continue
            labelled = requirement_label(unit["text"])
            body = labelled["body"] if labelled else identified_statement(ctx, ledger, unit)
            if not body:
                continue
            for rule in [e for e in ctx.entities.values() if e["type"] == "business_rule"
                         and any(body[-60:] in str(c["value"]) for c in e["claims"].get("text", []))]:
                ctx.drop(rule)          # proposed as a rule: it is the requirement
            if passes.statement(ctx.index, unit)[0] not in have:
                passes.add_requirement(doc, ctx.index, {"quote": "", "label": None}, unit, "requirement")
        for entity_id, entity in doc.entities.items():
            ctx.entities.setdefault(entity_id, entity)


QUOTED = re.compile(r"^\W*(?:[\"“]|you\s)", re.I)          # "You may ..." is addressed to a model
PURPOSE = re.compile(r"\bso that\b", re.I)


def requirements(ctx):
    for entity in [e for e in ctx.entities.values() if e["type"] == "requirement"]:
        text_claim = (entity["claims"].get("text") or [None])[0]
        unit = ctx.unit_of(entity, "text")
        if text_claim is None or unit is None:
            continue
        text = text_claim["value"]
        headings = " / ".join(ctx.headings(unit))
        if RECORDED_DECISION.search(text) or DECIDED.search(" ".join(text.split())):
            ctx.reject(entity, "a decision that was taken or a closed issue, not a requirement")
            continue
        if not entity.get("authored_id") and QUOTED.match(unit["text"]):
            ctx.reject(entity, "words quoted from a prompt are content, not a requirement")
            continue
        if cues.conventions([text]) or (not entity.get("authored_id") and not USER_STORY.match(text)
                                        and not cues.modality(PURPOSE.split(text)[0]) and cues.modality(text)):
            ctx.reject(entity, "a fact or a definition of words, not a requirement")
            continue
        label = rule_label(text)
        authored = entity.get("authored_id") or ""
        if label or (RULE_HEADING.search(headings) and re.match(r"[A-Z]{0,3}R-?\d", authored)):
            body = text[label.end():] if label else text
            rule = new_entity(ctx, "business_rule", entity.get("authored_id") or " ".join(text.split()), entity, text_claim,
                              display=None if entity.get("authored_id") else " ".join(text.split())[:60])
            rule["authored_id"] = entity.get("authored_id")
            parts = cues.business_rule(body)
            if parts:
                for field, value in zip(("condition", "outcome"), parts):
                    ev = verify.unit_evidence(ctx.index, unit, value)
                    if ev:
                        ids.add_claim(rule, field, ids.stated(value, ev, "rule"))
            if "condition" not in rule["claims"]:
                ids.add_claim(rule, "condition", ids.missing(f"{unit['id']} is a labelled rule without if/when wording to split"))
            ctx.notes.append(f"requirement '{entity['name'][:40]}' is a labelled business rule")
            ctx.drop(entity)
            continue
        if GOAL_HEADING.search(headings) and not entity.get("authored_id"):
            new_entity(ctx, "summary_fact", " ".join(text.split()), entity, text_claim, display=" ".join(text.split())[:60])
            ctx.drop(entity)
            continue
        modal = any(c["status"] == "stated" for c in entity["claims"].get("modality", []))
        if not (entity.get("authored_id") or modal or USER_STORY.match(text)):
            ctx.reject(entity, "not a requirement: no authored ID, modal word or priority")
            continue
        subject = None if entity.get("authored_id") or USER_STORY.match(text) else named_subject(ctx, text)
        if subject:
            ctx.reject(entity, f"a design statement about '{subject}' without a requirement ID; read as that entity's fields")


SUBJECT_TYPES = ("component", "ai_component", "integration", "data_store", "api")


def named_subject(ctx, text):
    """The application or a named system part when the sentence opens with its name ("The X must ...", "X will never ...")."""
    opening = ids.normalise(re.sub(r"^\W*(?:the|an?)\s+", "", text, flags=re.I))
    names = [ctx.application] + [n for e in ctx.entities.values() if e["type"] in SUBJECT_TYPES
                                 for n in [e["name"]] + list(e.get("aliases") or [])]
    for name in sorted(names, key=len, reverse=True):
        key = ids.normalise(name)
        if key and (opening == key or opening.startswith(key + " ")):
            return name
    return None


AI_NAME = re.compile(r"\b(?:prompts?|llms?|embeddings?|guardrails?|evaluators?|agents?)\b", re.I)


HEADER_WORDS = {"entry", "value", "detail", "details", "field", "item", "description", "attribute", "property"}


def table_headers(ctx):
    """A column title ('Entry', 'Value') is never a thing."""
    for entity in [e for e in ctx.entities.values() if e["type"] in NAMED_TYPES]:
        if ids.normalise(entity["name"]) in HEADER_WORDS:
            ctx.reject(entity, "a column title, not a name")


GROUP_LABELS = {"ai components", "components", "data stores", "stores", "services", "systems", "external systems", "external services",
                "integrations", "applications", "channels", "users", "actors", "databases", "models", "agents", "tools", "ai services",
                "ai systems", "ai", "platform services", "third parties"}


def group_labels(ctx):
    """A box or heading naming a category ('Data stores') groups things; it is not one of them."""
    for entity in [e for e in ctx.entities.values() if e["type"] in ("component", "ai_component", "integration", "data_store", "api", "data_entity")]:
        if ids.normalise(entity["name"]) in {ids.normalise(label) for label in GROUP_LABELS}:
            ctx.reject(entity, "a group label, not a named thing")


def marked_out(name, sentence):
    """The sentence says this thing is being replaced, removed or was not chosen."""
    n = re.escape(name)
    return bool(re.search(rf"\b{n}\b[^.;]{{0,60}}?\b(?:is|are|will be|was|were|gets?)\s+(?:being\s+)?"
                          rf"(?:switched off|turned off|shut down|decommissioned|retired|replaced|withdrawn|removed)\b|"
                          rf"\b{n}\b[^.;]{{0,80}}?\bnot (?:selected|chosen|adopted|part of (?:the|this) (?:new )?(?:solution|system|programme|scope))\b|"
                          rf"\breplaces\s+(?:the\s+)?{n}\b|\b(?:instead of|in place of)\s+(?:the\s+)?{n}\b.{{0,80}}?\bnot (?:selected|chosen)\b", sentence, re.I))


def out_of_scope(ctx):
    """A system or AI component the text only replaces, retires or rejects is listed as excluded, unless other text makes it
    part of the system."""
    for entity in [e for e in ctx.entities.values() if e["type"] in ("integration", "ai_component", "component", "data_store")]:
        mentions = [u for u in ctx.index.units.values() if verify.locate_name(u, entity["name"])]
        marked = [u for u in mentions if marked_out(entity["name"], " ".join(u["text"].split()))]
        if not marked:
            continue
        used = any(entity["id"] in (r["from"], r["to"]) and any(e.get("unit_id") in ctx.index.units and e.get("unit_id") not in {u["id"] for u in marked}
                   for e in r["evidence"]) for r in ctx.relationships.values())
        if not used:
            ctx.reject(entity, f"out of scope: '{' '.join(marked[0]['text'].split())[:120]}'")


def headings_only(ctx, entity):
    """Every passage that names it is a heading: no prose, table row or diagram."""
    points = [p for claims in entity["claims"].values() for c in claims for p in c["evidence"]]
    if not points or any(p.get("type") != "document" for p in points):
        return False
    units = [ctx.index.units.get(p.get("unit_id")) for p in points]
    return all(u is not None and u.get("kind") == "heading" for u in units)


def feature_modules(ctx):
    """A 'component' with a feature's name that only requirement documents mention is that feature's module of the
    requirements, not a part of the system's design."""
    features = {ids.normalise(e["name"]) for e in ctx.entities.values() if e["type"] == "feature"}
    for entity in [e for e in ctx.entities.values() if e["type"] == "component" and ids.normalise(e["name"]) in features]:
        points = [p for claims in entity["claims"].values() for c in claims for p in c["evidence"]]
        if not points or any(p.get("type") != "document" or p.get("unit_id") not in ctx.index.units for p in points):
            continue
        types = {ctx.index.artifacts.get(ctx.index.artifact_of(p["unit_id"]), {}).get("doc_type") for p in points}
        if types <= REQUIREMENT_TYPES and not any(entity["id"] in (r["from"], r["to"]) for r in ctx.relationships.values()):
            ctx.reject(entity, "a feature of the same name, mentioned only in requirement documents")


def module_headings(ctx):
    """In a document organised by module, a module heading is not a component: components come from the inventory or the
    architecture, when the documents have one."""
    components = [e for e in ctx.entities.values() if e["type"] == "component"]
    if all(headings_only(ctx, e) for e in components):
        return                       # no inventory or architecture to compare with
    for entity in components:
        if headings_only(ctx, entity) and not any(entity["id"] in (r["from"], r["to"]) for r in ctx.relationships.values()):
            ctx.reject(entity, "only a section heading names it; it is not in the component inventory or architecture")


def own_name(ctx):
    """An entity named exactly as the application is the application itself, not one of its parts."""
    key = ids.normalise(ctx.application)
    for entity in [e for e in ctx.entities.values() if e["type"] in NAMED_TYPES]:
        if ids.normalise(entity["name"]) == key:
            ctx.reject(entity, "the application itself, not a part of it")


def ai_named(ctx):
    """A store or component named as an AI part (a prompt library, an embedding service) is an AI component, unless a
    table types it."""
    for entity in [e for e in ctx.entities.values() if e["type"] in ("data_store", "component")]:
        if table_typed(entity) or not AI_NAME.search(entity["name"]):
            continue
        target = ids.new_entity(ctx.application, "ai_component", entity["name"], authored_id=entity.get("authored_id"))
        winner = ctx.entities.setdefault(target["id"], target)
        ctx.absorb(winner, entity, f"named as an AI part; was typed {entity['type']}")
        ctx.notes.append(f"'{entity['name']}' retyped from {entity['type']} to ai_component (AI word in its name)")


DESIGN_TYPES = {"HLD", "LLD", "ADR", "DATA_MODEL", "DEPLOYMENT", "API_SPEC", "AGENT_SPEC", "MODEL_CARD"}


REQUIREMENT_TYPES = {"BRD", "PRD", "FRD", "NFR", "SECURITY_REQ", "DATA_POLICY"}


NUMBERED_STEP = re.compile(r"^\s*\d+[.)]\s")
STEP_HEADING = re.compile(r"\b(?:process|flow|steps|sequence|workflow|journey)\b", re.I)
RECORDED_DECISION = re.compile(r"\bdecision\s*:", re.I)


def unlabelled_rules(ctx):
    """When the documents label their business rules (Rule 1:, BR-01), an unlabelled if/when sentence is a condition on
    something else (an AI component's behaviour, a workflow step), not another business rule."""
    rules = [e for e in ctx.entities.values() if e["type"] == "business_rule"]
    def labelled(rule):
        return bool(rule.get("authored_id") or rule_label(rule["name"]) or rule_label(rule.get("display_name")))
    labelled_in = {source for r in rules if labelled(r) for source in r["sources"]}       # judged per document
    design = {aid for aid, artifact in ctx.index.artifacts.items() if artifact.get("doc_type") in DESIGN_TYPES}
    for rule in rules:
        unit = ctx.unit_of(rule, "text")
        step = unit is not None and NUMBERED_STEP.match(ctx.index.blocks[unit["block_id"]]["original_text"]) \
            and (ctx.index.blocks[unit["block_id"]]["metadata"].get("role") in ("sequence", "process") or STEP_HEADING.search(" / ".join(ctx.headings(unit))))
        if not labelled(rule) and step:
            ctx.reject(rule, "an if/when sentence inside a numbered process step is a step of that process")
        elif not labelled(rule) and set(rule["sources"]) & labelled_in:
            ctx.reject(rule, "an unlabelled if/when sentence in a document that labels its business rules")
        elif not labelled(rule) and rule["sources"] and set(rule["sources"]) <= design:
            ctx.reject(rule, "an if/when sentence in a design document describes behaviour, not a business rule")


RULE_LINE = re.compile(r"^\W*(?:business\s+)?rule\s*\d+[a-z]?\s*[:.)\-–]\s*(?P<body>.{8,})$", re.I | re.S)
LABELLED = re.compile(r"^\W*(?P<id>[A-Z]{1,3}R?-\d+[a-z]?)\s*[:.)\-–]\s*(?P<body>.{8,})$", re.S)


def labelled_rules(ctx, ledgers):
    """'Rule 1: ...' anywhere, or 'BR-01: ...' under a rules heading, is a business rule even if no proposal named it."""
    have = {verify.squash(c["value"]) for e in ctx.entities.values() if e["type"] == "business_rule"
            for c in e["claims"].get("text", [])}
    for ledger in ledgers:
        prose = ledger["artifact"].get("doc_type") in REQUIREMENT_TYPES and \
            not any(RULE_LINE.match(u["text"].strip()) or (LABELLED.match(u["text"].strip()) and not requirement_label(u["text"]))
                    for u in ledger["units"])
        for unit in ledger["units"]:
            if unit.get("row") is not None or unit.get("origin") not in (None, "body", "text_box", "list_item", "image_ocr"):
                continue
            text = unit["text"].strip()
            match = RULE_LINE.match(text)
            if not match and prose and not requirement_label(text) and unit["id"] in ctx.index.units:
                parts = cues.business_rule(text)          # "If / When ..., <consequence>" in a requirements document
                role = ctx.index.blocks[unit["block_id"]]["metadata"].get("role", "content")
                # not quoted speech, a numbered process step, or a remark in an interview or process section
                stated_rule = role in ("content", "requirements") and not re.match(r"^\W*(?:\d+[.)]\s|[\"'“‘])", unit["text"])
                if parts and stated_rule and verify.squash(text) not in have:
                    rule = ids.new_entity(ctx.application, "business_rule", " ".join(text.split()), display_name=" ".join(text.split())[:60])
                    if rule["id"] not in ctx.entities:
                        rule["sources"] = [ledger["artifact"]["artifact_id"]]
                        ids.add_claim(rule, "text", ids.stated(text, verify.unit_evidence(ctx.index, unit), "parser"))
                        for field, value in zip(("condition", "outcome"), parts):
                            ev = verify.unit_evidence(ctx.index, unit, value)
                            if ev:
                                ids.add_claim(rule, field, ids.stated(value, ev, "rule"))
                        ctx.entities[rule["id"]] = rule
                        have.add(verify.squash(text))
                    continue
            labelled = LABELLED.match(text) if not match and RULE_HEADING.search(" / ".join(ctx.headings(unit))) \
                and not requirement_label(text) else None
            if not (match or labelled) or verify.squash(text) in have:
                continue
            authored = labelled["id"] if labelled else None
            ev = verify.unit_evidence(ctx.index, unit)
            rule = ids.new_entity(ctx.application, "business_rule", authored or " ".join(text.split()), authored_id=authored,
                                  display_name=None if authored else " ".join(text.split())[:60])
            if rule["id"] in ctx.entities:
                continue
            rule["sources"] = [ledger["artifact"]["artifact_id"]]
            ids.add_claim(rule, "text", ids.stated(text, ev, "parser"))
            parts = cues.business_rule((match or labelled)["body"])
            for field, value in zip(("condition", "outcome"), parts or ()):
                found = verify.unit_evidence(ctx.index, unit, value)
                if found:
                    ids.add_claim(rule, field, ids.stated(value, found, "rule"))
            if "condition" not in rule["claims"]:
                ids.add_claim(rule, "condition", ids.missing(f"{unit['id']} is a labelled rule without if/when wording to split"))
            ctx.entities[rule["id"]] = rule
            have.add(verify.squash(text))


def data_entities(ctx):
    for entity in [e for e in ctx.entities.values() if e["type"] == "data_entity"]:
        words = ids.normalise(entity["name"]).split()
        if not words or words[-1] in GENERIC_HEAD or (len(words) == 1 and words[0] in GENERIC_HEAD):
            named = ctx.unit_of(entity)
            if len(words) > 1 and words[0] not in GENERIC_HEAD and named is not None and named.get("row") is not None \
                    and " ".join((named.get("header") or "").split()).casefold() in ("data", "data type", "data category", "record type"):
                continue
            ctx.reject(entity, "data entity has a generic name")
        elif not any(c["status"] in ("stated", "inferred") for f in DATA_PROPERTIES for c in entity["claims"].get(f, [])):
            ctx.reject(entity, "data entity has no stated property (fields, classification, retention or store)")


# An explicit status, never the word in passing: "Decided: files", a status cell "Closed", "(resolved)". "Still to be decided" is open.
DECIDED = re.compile(r"(?<!to be )(?<!not )(?<!not yet )\b(?:decided|resolved)\s*:|^\W*(?:closed|resolved|decided)\W*$|"
                     r"[(\[]\s*(?:closed|resolved|decided)\s*[)\]]|[.;]\s*(?:closed|resolved)\W*$", re.I)


def closed_issues(ctx):
    """An issue the documents mark as decided, resolved or closed (in its text or its row) is not an open decision."""
    for entity in [e for e in ctx.entities.values() if e["type"] == "open_decision"]:
        units = [ctx.index.units[p["unit_id"]] for cs in entity["claims"].values() for c in cs for p in c["evidence"]
                 if p.get("unit_id") in ctx.index.units]
        texts = [u["text"] if u.get("row") is not None else ctx.index.blocks[u["block_id"]]["original_text"] for u in units]
        for unit in units:
            if unit.get("row") is not None:
                texts += [u["text"].strip() for u in ctx.index.units.values()
                          if u["block_id"] == unit["block_id"] and u.get("row") == unit["row"] and len(u["text"].split()) <= 3]
        if any(DECIDED.search(" ".join(t.split())) for t in texts):
            ctx.reject(entity, "the documents mark this issue as decided or closed")


SIGNS_IN = re.compile(r"\b(?:signs?\s+(?:its\s+|the\s+)?(?:users?|staff|customers?|members?|people)\s+in\s+(?:with|through|using|via)|"
                      r"authenticates?\s+(?:its\s+|the\s+)?(?:users?|staff|customers?|members?)\s+(?:with|through|using|via|against)|"
                      r"signs?\s+in\s+(?:through|with|using|via))\b", re.I)


def sign_ins(ctx, excluded=frozenset()):
    """"X signs users in with IdP" is X authenticating with it, not the person who uses X."""
    def first(unit, types, after=None):
        found = []
        for e in ctx.entities.values():
            if e["type"] not in types:
                continue
            for name in [e["name"]] + list(e.get("aliases") or []):
                span = verify.locate_name(unit, name)
                if span and (after is None or span[0] >= after):
                    found.append((span[0], e))
        return min(found, key=lambda f: f[0])[1] if found else None
    for unit in list(ctx.index.units.values()):
        if unit["id"] in excluded or unit.get("row") is not None:
            continue
        match = SIGNS_IN.search(unit["text"])
        if not match:
            continue
        source, target = first(unit, ("component",)), first(unit, ("integration",), unit["start"] + match.end())
        if source is None or target is None:
            continue
        span = verify.locate_name(unit, source["name"])
        if span and span[0] > unit["start"] + match.start():
            continue
        for key, rel in list(ctx.relationships.items()):
            actor = ctx.entities.get(rel["from"])
            if rel["to"] == target["id"] and rel["relation"] == "authenticates_with" and actor and actor["type"] == "actor":
                del ctx.relationships[key]
        key = ids.stable_id("r", source["id"], "authenticates_with", target["id"])
        if key not in ctx.relationships:
            ctx.relationships[key] = {
                "id": key, "from": source["id"], "to": target["id"], "relation": "authenticates_with", "status": "stated",
                "modality": "stated", "evidence": [verify.unit_evidence(ctx.index, unit)], "extractor": "rule",
                "rule": "sign_in_sentence", "check": {"outcome": "pass", "reasons": ["the sentence says who signs users in"]},
                "review": ids.review(), "sources": [ctx.index.artifact_of(unit["id"])]}


HOSTING_HEADERS = ("region", "runs on", "hosted in", "hosted on", "hosting", "deployed to", "location")
PART_HEADERS = ("part", "component", "components", "system", "service", "services", "element", "name", "what")


def deployment_tables(ctx, excluded=frozenset()):
    """A table of parts and where they run states the hosting of every AI component named in a row ('A, B')."""
    rows = {}
    for unit in ctx.index.units.values():
        if unit.get("row") is not None and unit.get("header") and unit["id"] not in excluded:
            rows.setdefault((unit["block_id"], unit["row"]), []).append(unit)
    for cells in rows.values():
        heads = {" ".join(u["header"].split()).strip(" .:").casefold(): u for u in cells}
        where = next((heads[h] for h in HOSTING_HEADERS if h in heads), None)
        part = next((heads[h] for h in PART_HEADERS if h in heads), None)
        if where is None or part is None or where is part or cues.is_placeholder(where["text"]):
            continue
        for entity in ctx.entities.values():
            if entity["type"] != "ai_component" or not any(verify.locate_name(part, n) for n in [entity["name"]] + list(entity.get("aliases") or [])):
                continue
            value = " ".join(where["text"].split())
            if not any(c["status"] == "stated" and c["value"] == value for c in entity["claims"].get("hosting_or_region", [])):
                entity["claims"].setdefault("hosting_or_region", [])
                entity["claims"]["hosting_or_region"] = [c for c in entity["claims"]["hosting_or_region"] if c["status"] != "missing"]
                ids.add_claim(entity, "hosting_or_region", ids.stated(value, verify.unit_evidence(ctx.index, where), "rule",
                                                                      note="from the deployment table"))


def undecided_authentication(ctx):
    """A table that says the authentication is still to be confirmed is not answered by the name of a sign-on protocol."""
    for entity in [e for e in ctx.entities.values() if e["type"] == "integration"]:
        claims = entity["claims"].get("authentication", [])
        undecided = [c for c in claims if c["status"] == "missing" and any(p.get("unit_id") in ctx.index.units and
                     ctx.index.units[p["unit_id"]].get("row") is not None for p in c["evidence"])]
        if undecided and all(c["status"] == "missing" or str(c["value"]).casefold() in ("openid connect", "oidc", "saml") for c in claims):
            entity["claims"]["authentication"] = undecided


def features(ctx):
    listed = [e for e in ctx.entities.values() if e["type"] == "feature" and re.fullmatch(r"(?:F|E|FEAT|EPIC)-?\d{1,3}", e.get("authored_id") or "", re.I)]
    for entity in [e for e in ctx.entities.values() if e["type"] == "feature"]:
        unit = ctx.unit_of(entity)
        points = [ctx.index.units.get(p.get("unit_id")) for cs in entity["claims"].values() for c in cs for p in c["evidence"]]
        in_table = any(u is not None and u.get("row") is not None for u in points)
        if entity in listed and in_table:
            continue          # a row of the feature table, wherever else it is mentioned first (a module heading, a sentence)
        if listed and entity not in listed and not in_table:
            ctx.reject(entity, "the documents list their features with IDs in a table; a heading or passing mention is not one")
            continue
        if unit is not None and unit.get("kind") == "heading" and not FEATURE_WORDS.search(unit["text"]):
            ctx.reject(entity, "a heading on its own does not make a feature")
            continue
        if unit is None:
            ctx.reject(entity, "feature is a grouping, not named in a feature, epic or capability list")
            continue
        block = ctx.index.blocks[unit["block_id"]]
        context = " / ".join(ctx.headings(unit))
        if block.get("kind") == "table":
            header = block["metadata"].get("header_rows") or [0]
            context += " / " + " ".join(u["text"] for u in ctx.index.units.values()
                                        if u["block_id"] == block["id"] and u.get("row") in header)
        if not FEATURE_WORDS.search(context):
            ctx.reject(entity, "feature is not named in a feature, epic or capability table, list or heading")


GENERIC_ACTOR = {"user", "staff", "team", "people", "person", "employee", "everyone", "anyone"}
ACTS = re.compile(r"\b(?:uses?|reviews?|approves?|submits?|views?|creates?|enters?|uploads?|receives?|checks?|decides?|manages?|"
                  r"searches|opens?|asks?|signs? in|logs? in|confirms?|edits?|books?|tracks?|reports?|monitors?|configures?|"
                  r"maintains?|updates?)\b", re.I)
USERS_HEADING = re.compile(r"\b(?:users?|personas?|actors?|who uses|user (?:groups|roles|types)|people(?: involved)?|who is involved)\b", re.I)


def interacts(ctx, entity):
    """It has a connector, is the subject of a requirement or user story, or is listed in a users or personas section or table."""
    if any(entity["id"] in (r["from"], r["to"]) for r in ctx.relationships.values()):
        return True
    names = [n for n in [entity["name"]] + list(entity["aliases"]) if n]
    subject = re.compile(r"(?:\bas an?\s+|\bthe\s+|^\W*|\ban?\s+|\beach\s+|\bevery\s+|\bonly\s+(?:the\s+|an?\s+)?)(?:" +
                         "|".join(re.escape(n) for n in names) + r")s?\b\s*(?:,\s*i\s+(?:want|need)|(?:can|may|must|shall|should|will|sees?|uses?|"
                         r"reviews?|approves?|submits?|views?|creates?|enters?|uploads?|receives?|checks?|decides?|manages?|"
                         r"searches|opens?|asks?|signs? in|logs? in|confirms?|edits?|picks?|chooses?|maintains?|updates?|monitors?)\b)", re.I)
    used_by = re.compile(r"\b(?:used|accessed|operated) by\b[^.;]{0,80}?\b(?:" + "|".join(re.escape(n) for n in names) + r")s?\b", re.I)
    by = re.compile(r"\b(?:by|to|for)\s+(?:the\s+|an?\s+)?(?:" + "|".join(re.escape(n) for n in names) + r")s?\b", re.I)
    for claims in entity["claims"].values():
        for claim in claims:
            for point in claim["evidence"]:
                if point.get("type") != "document":
                    return True              # drawn in a diagram
                unit = ctx.index.units.get(point.get("unit_id"))
                if unit and USERS_HEADING.search(" / ".join(ctx.headings(unit))):
                    return True
                if unit and unit.get("row") is not None:          # a table row that also says what they do with the system
                    row = " ".join(u["text"] for u in ctx.index.units.values()
                                   if u["block_id"] == unit["block_id"] and u.get("row") == unit["row"] and u["id"] != unit["id"])
                    if ACTS.search(row) or re.search(r"\bstakeholders?\b", " / ".join(ctx.headings(unit)), re.I):
                        return True
    for unit in ctx.index.units.values():
        text = unit["text"]
        if subject.search(text) or used_by.search(text) or (by.search(text) and cues.modality(text)):
            return True
    return False


ROLE_HEADERS = {"user", "users", "actor", "actors", "role", "roles", "persona", "personas", "who"}


def group_only(ctx, entity):
    """'Store staff': a qualified generic group that no users list, diagram or interaction sentence introduces."""
    words = ids.normalise(entity["name"]).split()
    if len(words) < 2 or words[-1].rstrip("s") not in GENERIC_ACTOR:
        return False
    for claims in entity["claims"].values():
        for claim in claims:
            for point in claim["evidence"]:
                unit = ctx.index.units.get(point.get("unit_id"))
                if point.get("type") != "document" or unit is None:
                    return False
                if " ".join((unit.get("header") or "").split()).casefold() in ROLE_HEADERS:
                    return False
                if not re.search(r"\b(?:must|shall|should)\b|sign-?in", unit["text"], re.I):
                    return False
    return True


def actors(ctx):
    owners = {ids.normalise(c["value"]) for e in ctx.entities.values() for c in e["claims"].get("owner", [])
              if c["status"] == "stated" and isinstance(c["value"], str)}
    for entity in [e for e in ctx.entities.values() if e["type"] == "actor"]:
        if ids.normalise(entity["name"]) in owners and TEAM_WORDS.search(entity["name"]):
            ctx.reject(entity, "a team named as an owner is an owner, not an actor")
        elif ids.normalise(entity["name"]).rstrip("s") in GENERIC_ACTOR:
            ctx.reject(entity, "a generic word for people, not a role that uses the system")
        elif group_only(ctx, entity):
            ctx.reject(entity, "a general group of people, named only in passing, not a listed user")
        elif not interacts(ctx, entity):
            ctx.reject(entity, "named, but not shown using the system (no connector, requirement, user story or users list)")


def connects_to(ctx):
    for key, rel in list(ctx.relationships.items()):
        if rel["relation"] == "connects_to" and not any(p.get("type") in ("diagram", "image") for p in rel["evidence"]):
            ctx.relationships.pop(key)
            ctx.rejected.append({"artifact_id": (rel["sources"] or [None])[0], "proposal": {"from_id": rel["from"], "relation": rel["relation"],
                                 "to_id": rel["to"]}, "reason": "connects_to comes only from a diagram connector",
                                 "source_unit": rel["evidence"][0].get("unit_id") if rel["evidence"] else None})


TOOL_KINDS = {"mcp_server", "tool"}


def relation_meaning(ctx):
    """Relation names follow the target: calling an AI tool or MCP server is invokes_tool; retrieval (retrieves_from) is from a
    store or index, so retrieving from any other system is reads_from."""
    def kinds(entity):
        return {c["value"] for c in entity["claims"].get("kind", []) if c.get("value")}
    for key, rel in list(ctx.relationships.items()):
        target = ctx.entities.get(rel["to"])
        if target is None:
            continue
        relation = rel["relation"]
        if relation == "calls" and target["type"] == "ai_component" and kinds(target) & TOOL_KINDS:
            relation = "invokes_tool"
        elif relation == "retrieves_from" and target["type"] not in ("data_store", "ai_component"):
            relation = "reads_from"
        if relation == rel["relation"]:
            continue
        del ctx.relationships[key]
        rel = dict(rel, relation=relation, id=ids.stable_id("r", rel["from"], relation, rel["to"]))
        kept = ctx.relationships.setdefault(rel["id"], rel)
        if kept is not rel:
            kept["evidence"] = kept["evidence"] + [p for p in rel["evidence"] if p not in kept["evidence"]]
            kept["sources"] = sorted(set(kept["sources"]) | set(rel["sources"]))
        ctx.notes.append(f"relationship relabelled {relation} by its target's type")


RETAIN = re.compile(r"\b(?:retained|kept|stored|deleted|purged|archived|removed)\b[^.;]*?\b\d+(?:\.\d+)?\s*(?:days?|weeks?|months?|years?)\b[^.;]*",
                    re.I)


def retention_sentences(ctx, excluded):
    """A sentence that opens with a known data entity or store and states how long it is kept is a retention claim for it,
    whichever document says it (a document's facts pass only sees the entities that document names)."""
    holders = [e for e in ctx.entities.values() if e["type"] in ("data_entity", "data_store")]
    for unit in ctx.index.units.values():
        if unit["id"] in excluded or unit["origin"] not in ("body", "table_cell", "text_box", "image_ocr"):
            continue
        found = RETAIN.search(unit["text"])
        if not found:
            continue
        opening = ids.normalise(re.sub(r"^\W*(?:the|all|any)\s+", "", unit["text"], flags=re.I))
        for entity in holders:
            keys = {ids.normalise(n) for n in [entity["name"]] + list(entity.get("aliases") or [])}
            keys |= {k[:-1] for k in keys if k.endswith("s")} | {k + "s" for k in keys}
            if not any(k and (opening == k or opening.startswith(k + " ")) for k in keys):
                continue
            cited = {p.get("unit_id") for c in entity["claims"].get("retention", []) for p in c.get("evidence") or []}
            if unit["id"] in cited:
                break
            value = found.group(0).strip()
            evidence = verify.unit_evidence(ctx.index, unit, value)
            if evidence:
                claim = ids.stated(value, evidence, "rule")
                claim["note"] = "retention sentence about this entity"
                ids.add_claim(entity, "retention", claim)
                ctx.notes.append(f"retention of '{entity['name']}' read from {unit['id']}")
            break


def table_typed(entity):
    return any("inventory table" in (c.get("note") or "") for c in entity["claims"].get("name", []))


def one_type(ctx):
    """Same name (or alias) under different types: keep one. Precedence: a type stated by an inventory table, a type a diagram
    shape states, the type found in more documents, then TYPE_PRECEDENCE."""
    groups = {}
    for entity in ctx.entities.values():
        if entity["type"] in NAMED_TYPES and entity["type"] not in ("feature", "workflow"):
            groups.setdefault(ids.normalise(entity["name"]), []).append(entity)
    for key, group in groups.items():
        types = {e["type"] for e in group}
        if len(types) < 2:
            continue
        # an inventory table states the type; when two tables disagree, the more specific register (AI before data store
        # before component) wins, since a systems list also names the AI parts it runs
        ranked = sorted(group, key=lambda e: (not table_typed(e), TYPE_PRECEDENCE.index(e["type"]) if table_typed(e) and e["type"] in TYPE_PRECEDENCE else 99,
                                              not e["claims"].get("type"), -len(e["sources"]),
                                              TYPE_PRECEDENCE.index(e["type"]) if e["type"] in TYPE_PRECEDENCE else 99))
        winner = ranked[0]
        if winner["type"] == "integration" and any(e["type"] == "component" and (table_typed(e) or not table_typed(winner)) for e in group):
            winner = next(e for e in ranked if e["type"] == "component")      # listed as a component: inside the boundary
        losers = [e for e in group if e is not winner]
        why = ("an inventory table lists it as " + winner["type"]) if table_typed(winner) else \
              (f"it is listed as a component" if winner["type"] == "component" else f"precedence chose {winner['type']}")
        for loser in losers:
            ctx.absorb(winner, loser, f"one name, one type: also found as {loser['type']}")
        ctx.suggestions.append({"kind": "type_conflict", "entities": [winner["id"]],
                                "reason": f"'{winner['name']}' was found as {', '.join(sorted(types))}; kept as {winner['type']} because {why}"})


def aliases(ctx, ledgers, glossary_lines=()):
    by_name = {}
    for entity in ctx.entities.values():
        if entity["type"] in NAMED_TYPES:
            by_name.setdefault(ids.normalise(entity["name"]), entity)
    for entity in ctx.entities.values():
        if entity["type"] in NAMED_TYPES:
            for alias in entity["aliases"]:
                by_name.setdefault(ids.normalise(alias), entity)
    pairs = []
    for ledger in ledgers:
        rows = {}
        for unit in ledger["units"]:
            if unit.get("row") is not None:
                rows.setdefault((unit["block_id"], unit["row"]), {})[unit.get("column") or 0] = unit
                continue
            match = GLOSSARY.match(unit["text"])
            if match:
                pairs.append((match["short"], match["full"], unit))
            for found in FORMERLY.finditer(unit["text"]):
                alias = found["alias"] or found["alias2"]
                before = unit["text"][:found.start()]
                subject = [e for e in by_name.values() if verify.locate_name({**unit, "text": before}, e["name"])]
                if len(subject) == 1 and alias:
                    pairs.append((alias.strip(), subject[0]["name"], unit))
        for cells in rows.values():
            if len(cells) == 2 and 0 in cells and 1 in cells:
                short, full = cells[0]["text"].strip(), cells[1]["text"].strip()
                if re.fullmatch(r"[A-Z][A-Z0-9&]{1,7}", short) and re.match(r"[A-Z]", full) and len(full.split()) >= 2:
                    pairs.append((short, full.rstrip("."), cells[0]))
    from .glossary import names
    for short, full, line in names(glossary_lines):         # the application's glossary, built from every document
        unit = {"id": line["evidence"][0]["unit_id"]}
        pairs.append((short, full, unit))
    for short, full, unit in pairs:
        target = by_name.get(ids.normalise(full))
        other = by_name.get(ids.normalise(short))
        if target is None and other is not None and other["id"] in ctx.entities and len(full.split()) >= 2:
            # only the abbreviation (or old name) was proposed: it keeps its name and learns the full one, so a later
            # mention of the full name in another document is the same entity
            if ids.normalise(full) not in map(ids.normalise, other["aliases"]):
                other["aliases"] = sorted(set(other["aliases"]) | {full})
            continue
        if target is None or target["id"] not in ctx.entities:
            continue
        if short not in target["aliases"] and ids.normalise(short) != ids.normalise(target["name"]):
            target["aliases"] = sorted(set(target["aliases"]) | {short})
        other = by_name.get(ids.normalise(short))
        if other is not None and other is not target and other["id"] in ctx.entities:
            ctx.absorb(target, other, f"alias defined in {unit['id']}")


def apply(application, entities, relationships, suggestions, index, ledgers, excluded=frozenset(), glossary_lines=()):
    """Mutates entities, relationships and suggestions. Returns (rejected rows, notes, moved ids)."""
    ctx = Context(application, entities, relationships, suggestions, index)
    aliases(ctx, ledgers, glossary_lines)
    section_roles(ctx)
    one_type(ctx)
    own_name(ctx)
    ai_named(ctx)
    labelled_requirements(ctx, ledgers, excluded)
    requirements(ctx)
    labelled_rules(ctx, ledgers)
    unlabelled_rules(ctx)
    data_entities(ctx)
    features(ctx)
    closed_issues(ctx)
    table_headers(ctx)
    group_labels(ctx)
    out_of_scope(ctx)
    module_headings(ctx)
    feature_modules(ctx)
    actors(ctx)
    sign_ins(ctx, excluded)
    deployment_tables(ctx, excluded)
    undecided_authentication(ctx)
    connects_to(ctx)
    relation_meaning(ctx)
    retention_sentences(ctx, excluded)
    return ctx.rejected, ctx.notes, ctx.moved, ctx.unattached
