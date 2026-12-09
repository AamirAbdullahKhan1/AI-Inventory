"""Generate a Mermaid diagram from entities and relationships. Built in code, never by the model."""
from ..core.ids import stable_id

CAPTION = "Generated from the uploaded documents. Unreviewed."
NODE_TYPES = ("component", "data_store", "integration", "ai_component", "actor", "api")
SECTION = {"component": "components", "data_store": "data_stores", "integration": "integrations", "ai_component": "ai_components",
           "actor": "actors", "api": "apis"}
SHAPES = {"component": ("[", "]"), "ai_component": ("{{", "}}"), "data_store": ("[(", ")]"),
          "integration": ("[[", "]]"), "actor": ("((", "))"), "api": (">", "]")}
WEAK = {"planned", "recommended", "optional"}
MAX_NODES = 60
ESCAPES = {"&": "#amp;", '"': "#quot;", "<": "#lt;", ">": "#gt;", "|": "#124;", "`": "#96;", "[": "#91;", "]": "#93;",
           "(": "#40;", ")": "#41;", "{": "#123;", "}": "#125;", "\\": "#92;", ";": "#59;", "%": "#37;", "#": "#35;"}


def escape(text):
    """Make any label safe inside a quoted Mermaid string. '#' goes first so entity codes are not escaped twice."""
    text = " ".join(str(text).split())
    out = []
    for ch in text:
        out.append(ESCAPES.get(ch, ch) if ch != "#" else "#35;")
    return "".join(out)


def build(entities, relationships, title, show_rejected=False):
    ids = {}
    nodes, edges, element_map, lines = [], [], {}, ["flowchart LR"]
    for number, entity in enumerate(entities, 1):
        node_id = f"n{number}"
        ids[entity["id"]] = node_id
        evidence = [p for c in entity["claims"].get("name", []) for p in c["evidence"]]
        label = entity["display_name"] or entity["name"]
        nodes.append({"id": node_id, "entity": entity["id"], "label": label, "type": entity["type"],
                      "status": "stated", "review": entity["review"]["state"]})
        element_map[node_id] = {"kind": "node", "entity": entity["id"], "evidence": evidence}
        left, right = SHAPES[entity["type"]]
        lines.append(f'  {node_id}{left}"{escape(label)}"{right}')
    for number, rel in enumerate(relationships, 1):
        if rel["from"] not in ids or rel["to"] not in ids:
            continue
        if rel["review"]["state"] == "rejected" and not show_rejected:
            continue
        edge_id = f"e{number}"
        solid = rel["status"] == "stated" and rel["modality"] not in WEAK
        label = rel["relation"].replace("_", " ") + ("" if rel["status"] == "stated" else " ?")
        edges.append({"id": edge_id, "relationship": rel["id"], "from": ids[rel["from"]], "to": ids[rel["to"]], "label": label,
                      "status": rel["status"], "modality": rel["modality"], "style": "solid" if solid else "dashed"})
        element_map[edge_id] = {"kind": "edge", "relationship": rel["id"], "evidence": rel["evidence"]}
        arrow = "-->" if solid else "-.->"
        lines.append(f'  {ids[rel["from"]]} {arrow}|"{escape(label)}"| {ids[rel["to"]]}')
    lines.append("  classDef ai fill:#efe7ff,stroke:#6b46c1;")
    lines.append("  classDef store fill:#e6f4ea,stroke:#2f855a;")
    lines.append("  class " + ",".join(n["id"] for n in nodes if n["type"] == "ai_component") + " ai;") if any(n["type"] == "ai_component" for n in nodes) else None
    lines.append("  class " + ",".join(n["id"] for n in nodes if n["type"] == "data_store") + " store;") if any(n["type"] == "data_store" for n in nodes) else None
    return {"id": stable_id("d", title, *[n["entity"] for n in nodes]), "source": "generated", "format": "mermaid", "title": title,
            "caption": CAPTION, "artifact_id": None, "text": "\n".join(lines), "nodes": nodes, "edges": edges,
            "element_map": element_map, "filters": sorted({n["type"] for n in nodes})}


def generate(doc, show_rejected=False, statuses=None):
    """One diagram, or one per entity type when there would be more than MAX_NODES nodes."""
    entities = [e for t in NODE_TYPES for e in doc[SECTION[t]] if show_rejected or e["review"]["state"] != "rejected"]
    if not entities:
        return []
    relationships = [r for r in doc["relationships"] if statuses is None or r["status"] in statuses]
    if len(entities) <= MAX_NODES:
        return [build(entities, relationships, "Architecture", show_rejected)]
    out = []
    for t in NODE_TYPES:
        subset = [e for e in entities if e["type"] == t]
        if subset:
            out.append(build(subset, relationships, f"Architecture: {t.replace('_', ' ')} (filtered)", show_rejected))
    return out
