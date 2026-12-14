"""The data flow diagram for security review and AI red teaming, built in code from stated and inferred facts.
External entities (actors, external systems, models), processes (components, AI components) and data stores; flows with
data, protocol and authentication; trust boundaries from the stated zones. What is not known is listed, never filled in."""
from xml.sax.saxutils import quoteattr

from ..core.ids import stable_id
from ..extract import cues
from .generate import escape

CAPTION = "Data flow diagram built from the uploaded documents. Unreviewed."
KINDS = {"actors": "external", "integrations": "external", "components": "process", "ai_components": "process", "data_stores": "store"}
NOT_A_FLOW = ("hosted_in", "depends_on")
CALLS = ("calls", "sends_data_to", "authenticates_with", "invokes_tool")     # the target is the one being called
FROM_TARGET = ("reads_from", "retrieves_from")            # the data moves towards the one that reads
OUTSIDE, UNKNOWN = "Outside the application", "Zone not stated"


def known(entity, field):
    for claim in entity["claims"].get(field, []):
        if claim["status"] in ("stated", "inferred") and claim["value"] is not None and not cues.is_placeholder(claim["value"]):
            return str(claim["value"]), claim["status"]
    return None


def build(doc):
    nodes, entities = {}, {}
    for section, kind in KINDS.items():
        for entity in doc.get(section, []):
            zone = known(entity, "trust_zone")
            outside = section in ("actors", "integrations") and not zone
            entities[entity["id"]] = entity
            nodes[entity["id"]] = {"id": entity["id"], "name": entity["name"], "kind": kind, "ai": section == "ai_components",
                                   "zone": zone[0] if zone else OUTSIDE if outside else None,
                                   "zone_basis": zone[1] if zone else "external by its type" if outside else "not stated",
                                   "exposure": (known(entity, "exposure") or (None,))[0]}
    served = {}
    by_name = {n["name"]: i for i, n in nodes.items()}
    for api in doc.get("apis", []):
        owner = known(api, "served_by")
        if owner and owner[0] in by_name:
            served[api["id"]] = by_name[owner[0]]
            entities[api["id"]] = api
    data_names = [e["name"] for e in doc.get("data_entities", [])]
    flows, linked = {}, {}

    def flow(source, target, what, kind, relation, status, evidence, called=None):
        key = (source, target, kind)
        found = flows.get(key)
        if found is None:
            found = flows[key] = {"id": stable_id("f", source, target, kind), "from": source, "to": target, "kind": kind,
                                  "relations": [], "data": [], "protocol": None, "authentication": None, "status": status,
                                  "evidence": []}
        if called:
            found["_called"] = called
        found["relations"] = sorted(set(found["relations"]) | {relation})
        found["data"] = sorted(set(found["data"]) | set(what))
        found["evidence"] += [p for p in evidence if p not in found["evidence"]]
        if status == "stated":
            found["status"] = "stated"

    for rel in doc.get("relationships", []):
        source, target = served.get(rel["from"], rel["from"]), served.get(rel["to"], rel["to"])
        if rel["status"] not in ("stated", "inferred") or rel["relation"] in NOT_A_FLOW or source not in nodes or target not in nodes:
            continue
        called = target if rel["relation"] in CALLS else None
        if rel["relation"] in FROM_TARGET:
            source, target = target, source
        ai = nodes[source]["ai"], nodes[target]["ai"]
        kind = ("tool" if rel["relation"] == "invokes_tool" else "model" if rel["relation"] == "uses_model" else
                "retrieval" if rel["relation"] in FROM_TARGET and ai[1] else "prompt" if ai[1] else
                "ai_output" if ai[0] else "data")
        for field in ("protocol", "authentication"):
            if rel.get(f"x_{field}"):
                linked.setdefault((source, target, kind), {})[field] = rel[f"x_{field}"]
        said = " ".join(str(p.get("quote") or p.get("label") or "") for p in rel["evidence"]).casefold()
        flow(source, target, [n for n in data_names if n.casefold() in said], kind, rel["relation"], rel["status"], rel["evidence"], called)

    for entity in doc.get("ai_components", []):          # the model an AI component calls, when it is named
        model = known(entity, "model_or_provider")
        if model and not any(f["kind"] == "model" and f["from"] == entity["id"] for f in flows.values()):
            key = stable_id("m", model[0].casefold())
            nodes.setdefault(key, {"id": key, "name": model[0], "kind": "external", "ai": True, "zone": None,
                                   "zone_basis": "not stated", "exposure": None})
            flow(entity["id"], key, [], "model", "uses_model", model[1], entity["claims"]["model_or_provider"][0]["evidence"])

    for item in flows.values():
        # an external system's own interface, or the endpoints of the service being called: never a store's connection
        called = item.pop("_called", None)
        ends = [entities.get(i) for i in (item["from"], item["to"]) if i in nodes and nodes[i]["kind"] == "external" and i in entities]
        for field in ("protocol", "authentication"):
            values = [known(e, field) for e in ends if e]
            values += [known(a, field) for a in doc.get("apis", []) if called and served.get(a["id"]) == called]
            values = sorted({v[0] for v in values if v})
            own = linked.get((item["from"], item["to"], item["kind"]), {}).get(field)
            item[field] = own or (", ".join(values) if values else None)
        zones = [nodes[item["from"]]["zone"], nodes[item["to"]]["zone"]]
        item["crosses_boundary"] = None if None in zones else zones[0] != zones[1]

    gaps = []

    def gap(subject, what):
        gaps.append({"id": stable_id("dg", subject, what), "subject": subject, "missing": what})

    touched = {i for f in flows.values() for i in (f["from"], f["to"])}
    for node in nodes.values():
        if node["zone"] is None:
            gap(node["name"], "trust zone")
        if node["id"] not in touched:
            gap(node["name"], "any data flow to or from it")
        elif node["ai"] and node["kind"] == "process":
            into = [f for f in flows.values() if f["to"] == node["id"] and f["kind"] == "prompt"]
            if not into:
                gap(node["name"], "what is sent to it (its prompt flow)")
            if not any(f["from"] == node["id"] and f["kind"] == "model" for f in flows.values()):
                gap(node["name"], "the model it uses")
    for item in flows.values():
        label = f"{nodes[item['from']]['name']} -> {nodes[item['to']]['name']}"
        for field, words in (("protocol", "protocol"), ("authentication", "authentication")):
            if item[field] is None and item["kind"] != "model":
                gap(label, words)
        if not item["data"]:
            gap(label, "which data it carries")
    boundaries = {}
    for node in nodes.values():
        boundaries.setdefault(node["zone"] or UNKNOWN, []).append(node["id"])
    result = {"caption": CAPTION, "nodes": sorted(nodes.values(), key=lambda n: (n["kind"], n["name"].casefold())),
              "flows": sorted(flows.values(), key=lambda f: f["id"]),
              "boundaries": [{"zone": z, "nodes": sorted(m)} for z, m in sorted(boundaries.items())], "gaps": gaps}
    result["mermaid"] = mermaid(result)
    result["drawio"] = drawio(result)
    return result


def flow_label(item):
    parts = [", ".join(item["data"]) or item["kind"].replace("_", " "), item["protocol"], item["authentication"]]
    return " | ".join(p for p in parts if p) + (" [crosses boundary]" if item["crosses_boundary"] else "")


def mermaid(result):
    ref = {n["id"]: f"N{i}" for i, n in enumerate(result["nodes"], 1)}
    by = {n["id"]: n for n in result["nodes"]}
    shape = {"external": ('["', '"]'), "process": ('(("', '"))'), "store": ('[("', '")]')}
    lines = ["flowchart LR"]
    for number, boundary in enumerate(result["boundaries"], 1):
        lines.append(f'  subgraph Z{number}["{escape(boundary["zone"])}"]')
        for node_id in boundary["nodes"]:
            start, end = shape[by[node_id]["kind"]]
            lines.append(f"    {ref[node_id]}{start}{escape(by[node_id]['name'])}{end}")
        lines.append("  end")
    for item in result["flows"]:
        arrow = "==>" if item["crosses_boundary"] else "-->" if item["status"] == "stated" else "-.->"
        lines.append(f'  {ref[item["from"]]} {arrow}|"{escape(flow_label(item))}"| {ref[item["to"]]}')
    return "\n".join(lines)


def drawio(result):
    by = {n["id"]: n for n in result["nodes"]}
    style = {"external": "rounded=0;html=0;", "process": "ellipse;html=0;", "store": "shape=cylinder3;html=0;"}
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for column, boundary in enumerate(result["boundaries"]):
        zone = f"z{column}"
        height = 60 + 100 * len(boundary["nodes"])
        cells.append(f'<mxCell id="{zone}" value={quoteattr(boundary["zone"])} style="swimlane;dashed=1;html=0;" vertex="1" parent="1">'
                     f'<mxGeometry x="{column * 320}" y="0" width="240" height="{height}" as="geometry"/></mxCell>')
        for row, node_id in enumerate(boundary["nodes"]):
            node = by[node_id]
            cells.append(f'<mxCell id={quoteattr(node_id)} value={quoteattr(node["name"])} style="{style[node["kind"]]}" vertex="1" '
                         f'parent="{zone}"><mxGeometry x="40" y="{50 + row * 100}" width="160" height="70" as="geometry"/></mxCell>')
    for item in result["flows"]:
        look = "html=0;" + ("strokeColor=#c53030;strokeWidth=2;" if item["crosses_boundary"] else "")
        cells.append(f'<mxCell id={quoteattr(item["id"])} value={quoteattr(flow_label(item))} style="{look}" edge="1" parent="1" '
                     f'source={quoteattr(item["from"])} target={quoteattr(item["to"])}><mxGeometry relative="1" as="geometry"/></mxCell>')
    return ('<mxfile><diagram name="Data flow"><mxGraphModel><root>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>")
