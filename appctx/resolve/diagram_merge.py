"""Supplied diagrams: labels become evidence, connectors become stated relationships, mismatches become conflicts."""
import re

from ..core import ids
from ..diagrams.parse import parse, to_mermaid
from ..extract import verify
from ..extract.relations import LEXICON
from .conflicts import attributes_of

GRAPH_TYPES = ("component", "data_store", "integration", "ai_component", "actor", "api")
UNLABELLED = "(unlabelled connector)"
ORDER = ("calls", "writes_to", "retrieves_from", "reads_from", "sends_data_to", "authenticates_with", "hosted_in",
         "invokes_tool", "approves", "depends_on", "uses_model")


def relation_of(label):
    """The relation a connector label states, by the same wording lexicon the text pass uses; else connects_to."""
    if not label:
        return "connects_to"
    for relation in ORDER:
        if re.search(rf"\b(?:{LEXICON[relation]})\b", label, re.I):
            return relation
    return "connects_to"


SEPARATORS = re.compile(r"\s+[-–—|/]\s+|\s*[;·•\n]\s*|,\s+")


def label_parts(label):
    return [part.strip() for part in SEPARATORS.split(label or "") if part.strip()]


def connector_relation(edge, source, target):
    """The label's verb first; an actor's arrow is a plain connection; an unlabelled arrow into a store never means 'calls';
    only then the picture legend's meaning for the line style."""
    said = relation_of(" ".join(p for p in label_parts(edge.get("label")) if not attributes_of(p)) or None)
    if source["type"] == "actor" and said == "connects_to" and edge.get("relation") == "event_or_approval":
        return "approves"
    if source["type"] == "actor" and said in ("connects_to", "calls"):
        return "connects_to"
    if said != "connects_to":
        return said
    legend = edge.get("relation")
    if legend == "event_or_approval":
        legend = "approves" if source["type"] == "actor" else "sends_data_to"
    if legend and not (target["type"] == "data_store" and legend in ("calls", "invokes_tool")):
        return legend
    return "connects_to"


def label_attributes(label):
    """{'protocol': text, 'authentication': text} for the parts of a connector label the attribute taxonomy knows."""
    found = {}
    for part in label_parts(label):
        named = attributes_of(part)
        for field in ("authentication", "protocol"):
            if field in named and field not in found and not (field == "protocol" and "authentication" in named):
                found[field] = part
    return found


def point(aid, element_id, label, picture=None):
    if picture is not None:       # read from a picture: the picture and the element the model named in it
        return {"type": "image", "artifact_id": aid, "picture": picture, "element": element_id, "label": label}
    return {"type": "diagram", "artifact_id": aid, "element_id": element_id, "label": label}


def find_entity(entities, label):
    key = ids.normalise(label)
    for entity in entities.values():
        if entity["type"] in GRAPH_TYPES and key and key in {ids.normalise(entity["name"])} | {ids.normalise(a) for a in entity["aliases"]}:
            return entity
    return None


def merge_diagrams(application, ledgers, entities, relationships, names):
    """Mutates entities and relationships (dict by id). Returns (diagram records, conflicts)."""
    records, conflicts = [], []
    for ledger in ledgers:
        aid = ledger["artifact"]["artifact_id"]
        for number, supplied in enumerate(ledger.get("supplied_diagrams", [])):
            parsed = parse(supplied)
            if not parsed["nodes"]:
                continue
            picture = supplied.get("picture") if supplied["format"] == "picture" else None
            superseded = supplied.get("authority") == "superseded"      # history: attach to what exists, add nothing
            low = superseded or supplied.get("authority") == "low"
            by_key, element_map, nodes, edges = {}, {}, [], []
            for node in parsed["nodes"]:
                evidence = point(aid, node["id"], node["label"], picture)
                entity = find_entity(entities, node["label"])
                if entity is None and superseded:
                    continue
                if entity is None:
                    kind = node.get("shape_type") or "component"
                    entity = ids.new_entity(application, kind, node["label"])
                    if node.get("shape_type"):
                        ids.add_claim(entity, "type", ids.claim(
                            kind, "inferred", evidence=[], extractor="parser", rule="diagram_shape",
                            inferred_from=[f"{aid}:{node['id']}"],
                            note=f"drawn as a {kind.replace('_', ' ')} shape ({node['shape'][:40]}); no document text names this element"))
                    entity["source"] = "picture_only" if picture is not None else "diagram_only"
                    entity["sources"] = [aid]
                    entities[entity["id"]] = entity
                if aid not in entity["sources"]:
                    entity["sources"].append(aid)
                ids.add_claim(entity, "name", ids.stated(node["label"], evidence, "model" if picture is not None else "parser"))
                by_key[node["key"]] = entity
                element_map[node["id"]] = {"kind": "node", "entity": entity["id"], "evidence": [evidence]}
                nodes.append({"id": node["id"], "entity": entity["id"], "label": node["label"], "type": entity["type"],
                              "status": "stated", "review": "unreviewed"})
            for edge in parsed["edges"]:
                source, target = by_key.get(edge["from"]), by_key.get(edge["to"])
                if source is None or target is None:
                    continue
                relation = connector_relation(edge, source, target)
                evidence = point(aid, edge["id"], edge["label"] or UNLABELLED, picture)
                key = ids.stable_id("r", source["id"], relation, target["id"])
                existing, folded = relationships.get(key), False
                if existing is None and relation in ("connects_to", "calls"):
                    # the text already relates this pair: a vaguer arrow is more evidence for that, not a second relation
                    stated = [r for r in relationships.values() if r.get("source") != "diagram" and r["status"] == "stated"
                              and (r["from"], r["to"]) == (source["id"], target["id"])]
                    stated = stated or ([r for r in relationships.values() if r.get("source") != "diagram" and r["status"] == "stated"
                                         and (r["to"], r["from"]) == (source["id"], target["id"])] if relation == "connects_to" else [])
                    if stated:
                        existing, key, relation, folded = stated[0], stated[0]["id"], stated[0]["relation"], True
                for field, value in label_attributes(edge["label"]).items():
                    end = target if target["type"] == "integration" else source if source["type"] == "integration" else None
                    if end is not None:
                        ids.add_claim(end, field, ids.stated(value, evidence, "model" if picture is not None else "parser"))
                if existing is None and picture is not None:
                    # pictures rank below text; a draft, superseded or whiteboard picture cannot state a connection
                    relationships[key] = existing = {
                        "id": key, "from": source["id"], "to": target["id"], "relation": relation,
                        "status": "unverified" if low else "stated", "modality": "stated", "evidence": [], "extractor": "model",
                        "rule": "picture_connector", "review": ids.review(), "sources": [aid], "source": "diagram",
                        "check": {"outcome": "unverified" if low else "pass", "reasons": [
                            "connector in a picture of low authority (draft, superseded, whiteboard or poor quality)" if low
                            else "connector in a picture, read by the model"]}}
                elif existing is None:
                    relationships[key] = existing = {
                        "id": key, "from": source["id"], "to": target["id"], "relation": relation, "status": "stated",
                        "modality": "stated", "evidence": [], "extractor": "parser", "rule": "diagram_connector",
                        "check": {"outcome": "pass", "reasons": ["connector in a supplied diagram"]}, "review": ids.review(),
                        "sources": [aid], "source": "diagram"}
                existing["evidence"].append(evidence)
                if aid not in existing["sources"]:
                    existing["sources"].append(aid)
                if relation != "connects_to" and not folded:       # a plain arrow says nothing about direction of the verb
                    for other in list(relationships.values()):
                        if other["id"] == key or other["status"] != "stated" or other.get("source") == "diagram":
                            continue
                        if {other["from"], other["to"]} != {source["id"], target["id"]} or other["relation"] == "connects_to":
                            continue
                        if other["relation"] == relation and other["from"] != source["id"]:    # the same relation, opposite direction
                            conflicts.append({
                                "id": ids.stable_id("c", key, other["id"]), "kind": "doc_vs_diagram", "entity": source["id"],
                                "entity_name": source["name"], "field": f"connection to {target['name']}", "owner": None,
                                "review": ids.review(),
                                "sides": [{"value": f"diagram: {source['name']} {relation} {target['name']}", "artifact_id": aid,
                                           "file": ledger["artifact"]["filename"], "unit_id": edge["id"], "quote": edge["label"],
                                           "evidence": [evidence]},
                                          {"value": f"text: {names.get(other['from'], '?')} {other['relation']} {names.get(other['to'], '?')}",
                                           "artifact_id": other["evidence"][0].get("artifact_id"), "file": None,
                                           "unit_id": other["evidence"][0].get("unit_id"), "quote": other["evidence"][0].get("quote"),
                                           "evidence": other["evidence"][:1]}]})
                eid = f"{edge['id']}"
                element_map[eid] = {"kind": "edge", "relationship": key, "evidence": [evidence]}
                prefix = f"n:p{picture}:" if picture is not None else "n:"
                edges.append({"id": eid, "relationship": key, "from": f"{prefix}{edge['from']}", "to": f"{prefix}{edge['to']}",
                              "label": edge["label"] or "connects", "status": existing["status"], "modality": "stated",
                              "style": "dashed" if existing["status"] != "stated" else "solid"})
            text = supplied["text"] if supplied["format"] == "mermaid" else to_mermaid(parsed)
            where = f"picture {picture + 1} of {ledger['artifact']['filename']}" if picture is not None else ledger["artifact"]["filename"]
            records.append({"id": ids.stable_id("d", aid, number), "source": "supplied", "format": "mermaid", "title":
                            f"Supplied diagram ({where})", "caption": ("Read from a picture by the model; pictures rank below text."
                                                                       if picture is not None else "Parsed from a diagram supplied with the documents."),
                            "artifact_id": aid, "text": text, "nodes": nodes, "edges": edges, "element_map": element_map,
                            "filters": sorted({n["type"] for n in nodes})})
    return records, conflicts


# Said of the direct connection itself, whatever verb the arrow is drawn with.
DIRECT = re.compile(r"\b(?:never|does not|do not|must not|cannot|can't|shall not|may not)\b[^.;]{0,60}?\bdirectly\b|"
                    r"\bno direct (?:access|connection|link)\b|\b(?:does not|do not|never|must not|cannot) access(?:es)?\b|"
                    r"\b(?:has|have|gets?|is given) no (?:direct )?access to\b", re.I)
ONLY_VIA = re.compile(r"\bonly (?:through|via|by way of)\b", re.I)
LIMIT = re.compile(r"\b(?:only|solely|read[- ]only|never|not|no longer|cannot|can't|must not|shall not|may not|does not|do not|is not "
                   r"allowed to|has no (?:direct )?(?:write|read)?\s*access|without (?:write|direct) access|no direct)\b", re.I)
READS, WRITES = {"reads_from", "retrieves_from"}, {"writes_to", "sends_data_to"}
NEGATIVE = re.compile(r"\b(?:never|not|no longer|cannot|can't|must not|shall not|may not|does not|do not|is not allowed to|has no|"
                      r"without|no direct)\b", re.I)


def text_limits(relationships, entities, index, records):
    """A diagram connector that a document's text contradicts ('X never writes to Y') or limits ('X only reads from Y') is not
    stated by the diagram: it becomes unverified and a doc_vs_diagram conflict asks which is right. Returns the conflicts."""
    out = []
    units = [u for u in index.units.values() if u.get("origin") in ("body", "table_cell", "text_box", "image_ocr")]
    for key, rel in relationships.items():
        if rel.get("source") != "diagram":        # an unverified connector (whiteboard, draft) is compared too
            continue
        source, target = entities.get(rel["from"]), entities.get(rel["to"])
        if source is None or target is None:
            continue
        for unit in units:
            spans = []
            for entity in (source, target):
                found = [verify.locate_name(unit, n) for n in [entity["name"]] + list(entity.get("aliases") or [])]
                found = [f for f in found if f]
                spans.append(min(found) if found else None)
            if None in spans:
                continue
            low, high = min(s[0] for s in spans) - unit["start"], max(s[1] for s in spans) - unit["start"]
            masked = list(unit["text"])
            for start, end in spans:              # the names themselves are not verbs ('Store' in 'Note Store')
                masked[start - unit["start"]:end - unit["start"]] = " " * (end - start)
            window = "".join(masked)[max(0, low - 30):high + 30]
            text_of_unit = "".join(masked)
            direct = next((m for m in DIRECT.finditer(text_of_unit) if low - 10 <= m.end() and m.start() <= high + 10), None)
            through = ONLY_VIA.search(text_of_unit)
            if through and not direct and spans[0][0] < spans[1][0] and spans[1][1] - unit["start"] <= through.start():
                direct = through          # "A reaches B only through C": not the arrow straight from A to B
            if direct and spans[0][0] <= spans[1][0]:
                _deny(out, records, key, rel, source, target, unit, index,
                      f"the text says {source['name']} has no direct connection to {target['name']}")
                break
            limit = LIMIT.search(window)
            if not limit:
                continue
            verbs = [(name, m) for name, pattern in LEXICON.items() for m in [re.search(rf"\b(?:{pattern})\b", window, re.I)] if m]
            if not verbs:
                continue
            verbs = [(n, m) for n, pattern in LEXICON.items() for m in re.finditer(rf"\b(?:{pattern})\b", window, re.I)]
            denied = [(n, m) for n, m in verbs if NEGATIVE.search(window[max(0, m.start() - 25):m.end()])]
            said, verb = min(denied or verbs, key=lambda v: v[1].start())
            negative = bool(denied)
            if negative:
                # who is denied: the nearest of the two names before the verb. A denial of the reverse arrow is not this one.
                at = max(0, low - 30) + verb.start() + unit["start"]
                # the subject of the sentence with the denial is the first name in it ("A ... from B; it never writes to it")
                sentence = unit["start"] + unit["text"].rfind(". ", 0, max(0, at - unit["start"])) + 1
                before = [(span[0], entity) for span, entity in zip(spans, (source, target)) if span[0] < at]
                here = [b for b in before if b[0] >= sentence] or before
                if here and min(here, key=lambda b: b[0])[1] is target and not re.search(r"\bby\b", window[verb.end():], re.I):
                    continue
                if rel["relation"] not in (said, "connects_to") and not (said == "calls" and rel["relation"] in ("sends_data_to", "invokes_tool")):
                    continue          # the text denies a different relation than the one drawn
                why = f"the text says {source['name']} does not {verb[0]} {target['name']}"
            else:
                drawn = rel["relation"]
                if not (drawn in WRITES and said in READS or drawn in READS and said in WRITES):
                    continue          # 'only' with the same family of relation (or a plain connector) refines, not contradicts
                why = f"the text limits it: '{' '.join(window.split())[:100]}'"
            _deny(out, records, key, rel, source, target, unit, index, why)
            break
    for key in [k for k, r in relationships.items() if r.pop("contradicted", False)]:
        del relationships[key]          # the disagreement is the finding; the arrow is not also admitted as a relationship
    return out


def _deny(out, records, key, rel, source, target, unit, index, why):
    """The connector becomes unverified and the disagreement is raised."""
    rel.update(status="unverified", contradicted=True, check={"outcome": "unverified", "reasons": [
        f"diagram connector contradicted or limited by the text ({why})"]})
    evidence = verify.unit_evidence(index, unit)
    diagram_point = next((p for p in rel["evidence"] if p.get("type") in ("diagram", "image")), rel["evidence"][0])
    out.append({"id": ids.stable_id("c", key, unit["id"]), "kind": "doc_vs_diagram", "entity": source["id"],
                "entity_name": source["name"], "field": f"connection to {target['name']}", "owner": None,
                "review": ids.review(),
                "sides": [{"value": f"diagram: {source['name']} {rel['relation']} {target['name']}",
                           "artifact_id": diagram_point.get("artifact_id"), "file": None,
                           "unit_id": diagram_point.get("element_id") or diagram_point.get("element"),
                           "quote": diagram_point.get("label"), "evidence": [diagram_point]},
                          {"value": f"text: {' '.join(unit['text'].split())[:160]}", "artifact_id": evidence["artifact_id"],
                           "file": None, "unit_id": unit["id"], "quote": evidence["quote"], "evidence": [evidence]}]})
    for record in records:
        for edge in record["edges"]:
            if edge["relationship"] == key:
                edge.update(status="unverified", style="dashed")
