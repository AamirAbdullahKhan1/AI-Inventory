"""Generate Mermaid diagrams from entities and relationships. Built in code, never by the model.

Two kinds of generated diagram:
  * architecture: layered (Users, Channels, Application services, AI layer, Data stores, External systems).
  * ai_view: one per AI component (model, data, tools, guardrails, human approval, users). Only stated or inferred facts are drawn;
    a `missing` fact is never drawn.

Type-to-layer rule (recorded in each diagram's `layer_rule`): actor -> Users; data_store -> Data stores; integration -> External systems;
ai_component -> AI layer; api -> Application services; component -> Channels when its name or its stated purpose/technology reads like
a front end (portal, app, mobile, web, UI, front end, workbench, dashboard, console, website) or an actor is connected to it,
otherwise Application services.
"""
import re
import textwrap

from ..core.ids import stable_id
from ..extract import cues

CAPTION = "Generated from the uploaded documents. Unreviewed."
NODE_TYPES = ("component", "data_store", "integration", "ai_component", "actor", "api")
SECTION = {"component": "components", "data_store": "data_stores", "integration": "integrations", "ai_component": "ai_components",
           "actor": "actors", "api": "apis"}
SHAPES = {"component": ("[", "]"), "ai_component": ("{{", "}}"), "data_store": ("[(", ")]"),
          "integration": ("[[", "]]"), "actor": ("((", "))"), "api": (">", "]")}
LAYERS = ("Users", "Channels", "Application services", "AI layer", "Data stores", "External systems")
LAYER_RULE = ("actor: Users; data_store: Data stores; integration: External systems; ai_component: AI layer; api: Application services; "
              "component: Channels if its name or stated purpose/technology reads like a front end or an actor is connected to it, else Application services")
FRONT_END = re.compile(r"\b(?:portal|web ?app|website|mobile|front[- ]?end|user interface|ui|app|workbench|dashboard|console|widget)\b", re.I)
WEAK = {"planned", "recommended", "optional"}
FILTER_OVER = 40
ESCAPES = {"&": "#amp;", '"': "#quot;", "<": "#lt;", ">": "#gt;", "|": "#124;", "`": "#96;", "[": "#91;", "]": "#93;",
           "(": "#40;", ")": "#41;", "{": "#123;", "}": "#125;", "\\": "#92;", ";": "#59;", "%": "#37;", "#": "#35;"}
LEGEND = [
    {"kind": "shape", "label": "Application component", "sample": "component"},
    {"kind": "shape", "label": "AI component", "sample": "ai_component"},
    {"kind": "shape", "label": "Data store", "sample": "data_store"},
    {"kind": "shape", "label": "External system", "sample": "integration"},
    {"kind": "shape", "label": "Actor (person or role)", "sample": "actor"},
    {"kind": "line", "label": "Solid line: stated plainly", "sample": "solid"},
    {"kind": "line", "label": "Dashed line: unverified, inferred, or only recommended/optional", "sample": "dashed"},
    {"kind": "colour", "label": "Grey border: unreviewed", "sample": "unreviewed"},
    {"kind": "colour", "label": "Green border: accepted", "sample": "accepted"},
    {"kind": "colour", "label": "Blue border: edited", "sample": "edited"},
    {"kind": "colour", "label": "Red border: rejected", "sample": "rejected"},
    {"kind": "colour", "label": "Dotted border: only in a supplied diagram, not in the text", "sample": "diagram_only"},
]
CLASSES = ("classDef unreviewed stroke:#718096,stroke-width:2px;", "classDef accepted stroke:#2f855a,stroke-width:3px;",
           "classDef edited stroke:#2b6cb0,stroke-width:3px;", "classDef rejected stroke:#c53030,stroke-width:3px;",
           "classDef diagram_only stroke:#2b6cb0,stroke-dasharray:3 3;", "classDef ai fill:#efe7ff;", "classDef store fill:#e6f4ea;",
           "classDef note fill:#fffbea,stroke:#b7791f;")


def escape(text):
    """Make any label safe inside a quoted Mermaid string. '#' goes first so entity codes are not escaped twice."""
    text = " ".join(str(text).split())
    return "".join(ESCAPES.get(ch, ch) if ch != "#" else "#35;" for ch in text)


def wrapped(text, width=16):
    """Escaped label with line breaks, so a long edge label is not clipped."""
    lines = textwrap.wrap(" ".join(str(text).split()), width=width, break_long_words=False) or [""]
    return "<br/>".join(escape(line) for line in lines)


def name_evidence(entity):
    return [p for c in entity["claims"].get("name", []) for p in c["evidence"]]


def claim_value(entity, field):
    """(value, evidence) of the first stated-or-inferred, non-placeholder claim that has a quote; else None. `missing` is never used."""
    for claim in entity["claims"].get(field, []):
        if claim["status"] in ("stated", "inferred") and claim["evidence"] and claim["value"] is not None \
                and not cues.is_placeholder(claim["value"]):
            return str(claim["value"]), claim["evidence"], claim["status"]
    return None


def layer_of(entity, actor_linked):
    kind = entity["type"]
    if kind == "actor":
        return "Users"
    if kind == "data_store":
        return "Data stores"
    if kind == "integration":
        return "External systems"
    if kind == "ai_component":
        return "AI layer"
    if kind == "api":
        return "Application services"
    text = " ".join([entity["name"]] + [str(c["value"]) for f in ("purpose", "technology") for c in entity["claims"].get(f, [])
                                         if c["status"] != "missing" and c["value"]])
    return "Channels" if FRONT_END.search(text) or entity["id"] in actor_linked else "Application services"


def style_of(rel):
    solid = rel["status"] == "stated" and rel["modality"] not in WEAK and rel["check"]["outcome"] != "unverified"
    label = rel["relation"].replace("_", " ") + ("" if rel["status"] == "stated" else " ?")
    return solid, label


def node_line(node_id, entity, label):
    left, right = SHAPES[entity["type"]]
    return f'{node_id}{left}"{wrapped(label, 22)}"{right}'


def node_classes(nodes, entity_by_id):
    lines = []
    for node in nodes:
        entity = entity_by_id.get(node["entity"])
        classes = [node["review"] if node["review"] in ("unreviewed", "accepted", "edited", "rejected") else "unreviewed"]
        if entity is not None and entity.get("source") == "diagram_only":
            classes.append("diagram_only")
        if node["type"] == "ai_component":
            classes.append("ai")
        if node["type"] == "data_store":
            classes.append("store")
        lines.append(f"  class {node['id']} {','.join(classes)};")
    return lines


def architecture(doc, show_rejected=False, statuses=None, layers=None):
    entities = [e for t in NODE_TYPES for e in doc[SECTION[t]] if show_rejected or e["review"]["state"] != "rejected"]
    if not entities:
        return None
    relationships = [r for r in doc["relationships"] if (statuses is None or r["status"] in statuses)
                     and (show_rejected or r["review"]["state"] != "rejected")]
    actors = {e["id"] for e in entities if e["type"] == "actor"}
    actor_linked = {r["to"] for r in relationships if r["from"] in actors} | {r["from"] for r in relationships if r["to"] in actors}
    by_layer = {name: [] for name in LAYERS}
    for entity in entities:
        by_layer[layer_of(entity, actor_linked)].append(entity)
    chosen = [name for name in LAYERS if layers is None or name in layers]
    ids, nodes, edges, element_map, lines = {}, [], [], {}, ["flowchart TB"]
    number = 0
    for name in chosen:
        members = by_layer[name]
        if not members:
            continue
        lines.append(f'  subgraph L{LAYERS.index(name)}["{escape(name)}"]')
        lines.append("    direction LR")
        for entity in members:
            number += 1
            node_id = f"n{number}"
            ids[entity["id"]] = node_id
            label = entity["display_name"] or entity["name"]
            nodes.append({"id": node_id, "entity": entity["id"], "label": label, "type": entity["type"], "layer": name,
                          "status": "stated", "review": entity["review"]["state"]})
            element_map[node_id] = {"kind": "node", "entity": entity["id"], "evidence": name_evidence(entity)}
            lines.append("    " + node_line(node_id, entity, label))
        lines.append("  end")
    solid_edges, dashed_edges, count = [], [], 0
    for rel in relationships:
        if rel["from"] not in ids or rel["to"] not in ids:
            continue
        solid, label = style_of(rel)
        edge_id = f"e{count + 1}"
        edges.append({"id": edge_id, "relationship": rel["id"], "from": ids[rel["from"]], "to": ids[rel["to"]], "label": label,
                      "status": rel["status"], "modality": rel["modality"], "style": "solid" if solid else "dashed"})
        element_map[edge_id] = {"kind": "edge", "relationship": rel["id"], "evidence": rel["evidence"]}
        lines.append(f'  {ids[rel["from"]]} {"-->" if solid else "-.->"}|"{wrapped(label)}"| {ids[rel["to"]]}')
        (solid_edges if solid else dashed_edges).append(count)
        count += 1
    entity_by_id = {e["id"]: e for e in entities}
    lines.extend(CLASSES)
    lines.extend(node_classes(nodes, entity_by_id))
    if dashed_edges:
        lines.append("  linkStyle " + ",".join(map(str, dashed_edges)) + " stroke:#b7791f,stroke-dasharray:5 4;")
    title = "Architecture"
    return {"id": stable_id("d", title, *[n["entity"] for n in nodes], *chosen), "source": "generated", "format": "mermaid", "kind": "architecture",
            "title": title, "caption": CAPTION, "artifact_id": None, "text": "\n".join(lines), "nodes": nodes, "edges": edges,
            "element_map": element_map, "filters": sorted({n["type"] for n in nodes}), "layers": [n for n in LAYERS if by_layer[n]],
            "layer_rule": LAYER_RULE, "legend": LEGEND}


def ai_view(doc, ai, relationships, entity_by_id, show_rejected=False):
    """One diagram around one AI component. Every node is a stated or inferred fact with a quote."""
    ids, nodes, edges, element_map, lines = {}, [], [], {}, ["flowchart LR"]

    def add_entity(entity, role):
        if entity["id"] in ids:
            return ids[entity["id"]]
        node_id = f"n{len(nodes) + 1}"
        ids[entity["id"]] = node_id
        label = entity["display_name"] or entity["name"]
        nodes.append({"id": node_id, "entity": entity["id"], "label": label, "type": entity["type"], "layer": role,
                      "status": "stated", "review": entity["review"]["state"]})
        element_map[node_id] = {"kind": "node", "entity": entity["id"], "evidence": name_evidence(entity)}
        lines.append("  " + node_line(node_id, entity, label))
        return node_id

    def add_fact(field, prefix, role, edge_label, source_id, reverse=False):
        found = claim_value(ai, field)
        if not found:
            return
        value, evidence, status = found
        node_id = f"n{len(nodes) + 1}"
        text = f"{prefix}: {value}"
        nodes.append({"id": node_id, "entity": ai["id"], "claim": field, "label": text[:90], "type": "claim", "layer": role,
                      "status": status, "review": "unreviewed"})
        element_map[node_id] = {"kind": "node", "entity": ai["id"], "claim": field, "evidence": evidence}
        lines.append(f'  {node_id}["{wrapped(text[:90], 24)}"]')
        edge_id = f"e{len(edges) + 1}"
        solid = status == "stated"
        a, b = (node_id, source_id) if reverse else (source_id, node_id)
        edges.append({"id": edge_id, "relationship": None, "from": a, "to": b, "label": edge_label, "status": status, "modality": None,
                      "style": "solid" if solid else "dashed"})
        element_map[edge_id] = {"kind": "edge", "claim": field, "entity": ai["id"], "evidence": evidence}
        lines.append(f'  {a} {"-->" if solid else "-.->"}|"{wrapped(edge_label)}"| {b}')
        notes.append(node_id)

    notes = []
    centre = add_entity(ai, "AI component")
    add_fact("model_or_provider", "Model", "Model and provider", "runs on", centre)
    add_fact("data_sources", "Data", "Data sources", "reads", centre, reverse=True)
    add_fact("human_approval", "Human approval", "Human approval", "needs approval from", centre, reverse=False)
    add_fact("safeguards", "Safeguards", "Guardrails", "guarded by", centre)
    for rel in relationships:
        if ai["id"] not in (rel["from"], rel["to"]):
            continue
        other_id = rel["to"] if rel["from"] == ai["id"] else rel["from"]
        other = entity_by_id.get(other_id)
        if other is None or other["type"] not in NODE_TYPES:
            continue
        node = add_entity(other, {"data_store": "Data sources", "actor": "Users", "ai_component": "Tools, MCP and guardrails"}.get(other["type"], "Other"))
        solid, label = style_of(rel)
        edge_id = f"e{len(edges) + 1}"
        a, b = (ids[rel["from"]], ids[rel["to"]])
        edges.append({"id": edge_id, "relationship": rel["id"], "from": a, "to": b, "label": label, "status": rel["status"],
                      "modality": rel["modality"], "style": "solid" if solid else "dashed"})
        element_map[edge_id] = {"kind": "edge", "relationship": rel["id"], "evidence": rel["evidence"]}
        lines.append(f'  {a} {"-->" if solid else "-.->"}|"{wrapped(label)}"| {b}')
    if len(nodes) < 2:
        return None
    lines.extend(CLASSES)
    lines.extend(node_classes([n for n in nodes if n["type"] != "claim"], entity_by_id))
    if notes:
        lines.append("  class " + ",".join(notes) + " note;")
    dashed = [i for i, e in enumerate(edges) if e["style"] == "dashed"]
    if dashed:
        lines.append("  linkStyle " + ",".join(map(str, dashed)) + " stroke:#b7791f,stroke-dasharray:5 4;")
    title = f"AI view: {ai['display_name'] or ai['name']}"
    return {"id": stable_id("d", title, ai["id"]), "source": "generated", "format": "mermaid", "kind": "ai_view", "title": title,
            "caption": CAPTION + " Shows only stated or inferred facts; anything not stated is left out, not drawn.", "artifact_id": None,
            "text": "\n".join(lines), "nodes": nodes, "edges": edges, "element_map": element_map, "filters": sorted({n["type"] for n in nodes}),
            "subject": ai["id"], "legend": LEGEND}


def generate(doc, show_rejected=False, statuses=None, layers=None):
    """The layered architecture diagram, then one AI view per AI component."""
    out = []
    main = architecture(doc, show_rejected, statuses, layers)
    if main:
        out.append(main)
    entity_by_id = {e["id"]: e for t in NODE_TYPES for e in doc[SECTION[t]]}
    relationships = [r for r in doc["relationships"] if (statuses is None or r["status"] in statuses)
                     and (show_rejected or r["review"]["state"] != "rejected")]
    for ai in doc["ai_components"]:
        if not show_rejected and ai["review"]["state"] == "rejected":
            continue
        view = ai_view(doc, ai, relationships, entity_by_id, show_rejected)
        if view:
            out.append(view)
    return out


# ---- draw.io export ----------------------------------------------------------------------------------------------------
def to_drawio(diagram):
    """Uncompressed draw.io XML for a generated or supplied diagram, laid out in rows by layer (or one row per role)."""
    from xml.sax.saxutils import quoteattr
    rows = {}
    for node in diagram["nodes"]:
        rows.setdefault(node.get("layer") or "Elements", []).append(node)
    order = [n for n in LAYERS if n in rows] + [n for n in rows if n not in LAYERS]
    cells, position = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>'], {}
    for y, name in enumerate(order):
        for x, node in enumerate(rows[name]):
            position[node["id"]] = (40 + x * 190, 40 + y * 110)
    styles = {"data_store": "shape=cylinder3;whiteSpace=wrap;html=1;", "actor": "shape=umlActor;verticalLabelPosition=bottom;html=1;",
              "integration": "shape=process;whiteSpace=wrap;html=1;", "ai_component": "rounded=1;whiteSpace=wrap;html=1;fillColor=#e1d5e7;strokeColor=#9673a6;",
              "claim": "rounded=0;whiteSpace=wrap;html=1;fillColor=#fff2cc;strokeColor=#d6b656;"}
    for node in diagram["nodes"]:
        x, y = position[node["id"]]
        style = styles.get(node["type"], "rounded=1;whiteSpace=wrap;html=1;")
        cells.append(f'<mxCell id="{node["id"]}" value={quoteattr(node["label"])} style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="160" height="60" as="geometry"/></mxCell>')
    for edge in diagram["edges"]:
        dash = "dashed=1;" if edge.get("style") == "dashed" else ""
        cells.append(f'<mxCell id="{edge["id"]}" value={quoteattr(edge.get("label") or "")} style="endArrow=classic;html=1;{dash}" edge="1" '
                     f'parent="1" source="{edge["from"]}" target="{edge["to"]}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<mxfile><diagram name=' + quoteattr(diagram["title"]) +
            '><mxGraphModel><root>' + "".join(cells) + '</root></mxGraphModel></diagram></mxfile>\n')
