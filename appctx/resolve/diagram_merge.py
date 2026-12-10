"""Supplied diagrams: labels become evidence, connectors become stated relationships, mismatches become conflicts."""
import re

from ..core import ids
from ..diagrams.parse import parse, to_mermaid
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
            low = supplied.get("authority") == "low"
            by_key, element_map, nodes, edges = {}, {}, [], []
            for node in parsed["nodes"]:
                evidence = point(aid, node["id"], node["label"], picture)
                entity = find_entity(entities, node["label"])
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
