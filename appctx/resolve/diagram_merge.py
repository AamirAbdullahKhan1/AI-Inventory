"""Supplied diagrams: labels become evidence, connectors become stated relationships, mismatches become conflicts."""
import re

from ..core import ids
from ..diagrams.parse import parse, to_mermaid
from ..extract import verify
from ..extract.relations import LEXICON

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
                relation = edge.get("relation") or relation_of(edge["label"])      # a picture's legend names the relation
                evidence = point(aid, edge["id"], edge["label"] or UNLABELLED, picture)
                key = ids.stable_id("r", source["id"], relation, target["id"])
                existing = relationships.get(key)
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
                if relation != "connects_to":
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


LIMIT = re.compile(r"\b(?:only|solely|read[- ]only|never|not|no longer|cannot|can't|must not|shall not|does not|do not|is not "
                   r"allowed to|has no (?:write|read) access)\b", re.I)
READS, WRITES = {"reads_from", "retrieves_from"}, {"writes_to", "sends_data_to"}
NEGATIVE = re.compile(r"\b(?:never|not|no longer|cannot|can't|must not|shall not|does not|do not|is not allowed to|has no)\b", re.I)


def text_limits(relationships, entities, index, records):
    """A diagram connector that a document's text contradicts ('X never writes to Y') or limits ('X only reads from Y') is not
    stated by the diagram: it becomes unverified and a doc_vs_diagram conflict asks which is right. Returns the conflicts."""
    out = []
    units = [u for u in index.units.values() if u.get("origin") in ("body", "table_cell", "text_box", "image_ocr")]
    for key, rel in relationships.items():
        if rel.get("source") != "diagram" or rel["status"] != "stated":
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
            limit = LIMIT.search(window)
            if not limit:
                continue
            verbs = [(name, m) for name, pattern in LEXICON.items() for m in [re.search(rf"\b(?:{pattern})\b", window, re.I)] if m]
            if not verbs:
                continue
            said, verb = min(verbs, key=lambda v: v[1].start())
            negative = bool(NEGATIVE.search(window[max(0, verb.start() - 25):verb.end()]))
            if negative:
                if rel["relation"] not in (said, "connects_to") and not (said == "calls" and rel["relation"] in ("sends_data_to", "invokes_tool")):
                    continue          # the text denies a different relation than the one drawn
                why = f"the text says {source['name']} does not {verb[0]} {target['name']}"
            else:
                drawn = rel["relation"]
                if not (drawn in WRITES and said in READS or drawn in READS and said in WRITES):
                    continue          # 'only' with the same family of relation (or a plain connector) refines, not contradicts
                why = f"the text limits it: '{' '.join(window.split())[:100]}'"
            rel.update(status="unverified", check={"outcome": "unverified", "reasons": [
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
            break
    return out
