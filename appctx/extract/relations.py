"""Pass 3: relationships. The model proposes {from, to, relation, unit}; code decides what the wording supports."""
import re

from ..core import ids
from ..core.vocab import DIAGRAM_RELATION, RELATIONS
from ..model import ModelMiss
from . import verify
from .passes import INJECTION, names_in
from .prompts import expand_relationships, relationships_request

NEGATION = re.compile(r"\b(?:not|never|no|cannot|can't|must not|shall not|does not|do not|without|prohibited|forbidden)\b", re.I)
LEXICON = {
    "calls": r"call(?:s|ed|ing)?|invok(?:e|es|ed|ing)|requests?|connects? to|talks? to",
    "sends_data_to": r"sends?|sent|push(?:es|ed)?|publish(?:es|ed)?|forwards?|forwarded|delivers?|emits?|posts?",
    "reads_from": r"reads?|fetch(?:es|ed)?|retriev(?:e|es|ed)|loads?|pulls?|queries|looks? up|gets?",
    "writes_to": r"writes?|wrote|stores?|stored|saves?|saved|persists?|records?|inserts?",
    "authenticates_with": r"authenticat(?:e|es|ed|ion)|signs? in|logs? in",
    "hosted_in": r"hosted (?:in|on)|runs? (?:in|on)|deployed (?:in|on|to)",
    "uses_model": r"uses?|is powered by|runs? on|is built on",
    "retrieves_from": r"retriev(?:e|es|ed)|search(?:es|ed)?|looks? up|queries|reads?",
    "invokes_tool": r"invok(?:e|es|ed)|calls?|uses?",
    "approves": r"approv(?:e|es|ed|al)|signs? off|authori[sz](?:e|es|ed)",
    "depends_on": r"depends? on|requires?|relies on",
}
PASSIVE = re.compile(r"\b(?:is|are|was|were|be|been)\s+(?:\w+ly\s+)?\w+\s+by\b", re.I)
MODAL = (("required", r"\b(?:must|shall)\b"), ("planned", r"\bwill\b"), ("recommended", r"\bshould\b"), ("optional", r"\bmay\b"))


def modality_of(text):
    for value, pattern in MODAL:
        if re.search(pattern, text, re.I):
            return value
    return "stated"


def first_span(unit, entity):
    spans = [verify.locate_name(unit, label) for label in [entity["name"]] + entity["aliases"]]
    spans = [s for s in spans if s]
    return min(spans) if spans else None


def check(unit, source, target, relation):
    """Returns ('pass'|'unverified'|'rejected', reasons[], modality)."""
    text = unit["text"]
    if INJECTION.search(text):
        return "rejected", ["unit contains instruction-like text"], None
    a, b = first_span(unit, source), first_span(unit, target)
    if a is None or b is None:
        return "rejected", ["the unit does not mention both entities"], None
    low = min(a[0], b[0]) - unit["start"]
    high = max(a[1], b[1]) - unit["start"]
    if NEGATION.search(text[max(0, low - 40):high + 40]):
        return "rejected", ["the sentence negates the relationship"], modality_of(text)
    modality = modality_of(text)
    verb = re.search(rf"\b(?:{LEXICON.get(relation, '$^')})\b", text, re.I)
    if verb is None:
        return "unverified", ["relation not confirmed by wording"], modality
    passive = bool(PASSIVE.search(text))
    in_order = a[0] < b[0]
    if (not passive and not in_order) or (passive and in_order):
        return "unverified", ["direction does not match the wording; not flipped"], modality
    return "pass", [], modality


def candidates(doc, index, entities):
    """Units that mention at least two known entities, ignoring structural units."""
    out = []
    for unit in doc.ledger["units"]:
        if unit["origin"] not in ("body", "text_box", "image_ocr"):
            continue
        hits = [e for _, e in entities if names_in(unit, e)]
        if len(hits) >= 2:
            out.append(unit)
    return out


def relationships(gateway, docs, index, entities, shared=False, batch=40):
    """entities: [(ref, entity)] for the whole application. shared: documents' sentences share calls.
    Returns (relationships, {artifact id: unreviewed count})."""
    by_ref = dict(entities)
    mentioned = [(r, e) for r, e in entities if e["type"] not in ("feature", "workflow", "requirement", "actor")]
    per_doc = [[(doc, unit) for unit in candidates(doc, index, mentioned)] for doc in docs]
    pools = [[pair for pairs in per_doc for pair in pairs]] if shared else per_doc
    found, not_reviewed = {}, {doc.aid: 0 for doc in docs}
    requests, groups = [], []
    for pool in pools:
        for number, start in enumerate(range(0, len(pool), batch)):
            group = pool[start:start + batch]
            refs = [(f"u{i + 1}", unit) for i, (_, unit) in enumerate(group)]
            title = "several documents" if shared else group[0][0].ledger["artifact"]["filename"]
            requests.append(relationships_request("*" if shared else group[0][0].aid, number, title, entities, refs))
            groups.append({f"u{i + 1}": pair for i, pair in enumerate(group)})
    for (request, outcome), refs in zip(gateway.run_many(requests), groups):
        if isinstance(outcome, ModelMiss) and not gateway.tolerated_miss(outcome):
            raise outcome
        if isinstance(outcome, Exception):
            for doc in {d.aid: d for d, _ in refs.values()}.values():
                units = [u["id"] for d, u in refs.values() if d is doc]
                doc.failed_sections.append({"section": f"relationships-{request.index}", "reason": str(outcome), "units": units})
                not_reviewed[doc.aid] += len(units)
            continue
        for item in expand_relationships(outcome.data)["relationships"]:
            doc, unit = refs.get(item["unit"], (docs[0], None))
            source, target = by_ref.get(item["from_id"]), by_ref.get(item["to_id"])
            named = dict(item, from_name=source["name"] if source else None, to_name=target["name"] if target else None)
            if unit is None or source is None or target is None:
                doc.reject(named, "unknown entity or unit reference", unit)
                continue
            if item["relation"] not in RELATIONS:
                doc.reject(named, "unknown relation", unit)
                continue
            outcome_kind, reasons, modality = check(unit, source, target, item["relation"])
            if outcome_kind == "rejected":
                doc.reject(named, "; ".join(reasons), unit)
                continue
            key = ids.stable_id("r", source["id"], item["relation"], target["id"])
            evidence = verify.unit_evidence(index, unit)
            if key in found:
                found[key]["evidence"].append(evidence)
                continue
            status = "stated" if outcome_kind == "pass" else "unverified"
            found[key] = {"id": key, "from": source["id"], "to": target["id"], "relation": item["relation"], "status": status,
                          "modality": modality, "evidence": [evidence], "extractor": "model", "check":
                          {"outcome": outcome_kind, "reasons": reasons}, "review": ids.review(), "sources": [doc.aid]}
    return list(found.values()), not_reviewed
