"""Parse supplied diagrams (Mermaid flowchart/graph, draw.io XML) into nodes and connectors with stable element ids."""
import base64
import html
import re
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zlib

OPENERS = r"\(\[|\[\(|\(\(|\[\[|\{\{|\[|\(|\{|>"
NODE = re.compile(rf'(?P<id>[A-Za-z_][\w]*)(?:(?P<open>{OPENERS})(?P<label>"[^"]*"|[^\]\)\}}]*?)(?P<close>\]\)|\)\]|\)\)|\]\]|\}}\}}|\]|\)|\}}))?')
ARROW_TEXT = re.compile(r"\s*--\s+(?P<label>[^->|][^>]*?)\s+-->\s*")
ARROW = re.compile(r"\s*(?P<arrow><?(?:-{2,}>|-{2,}|-\.+->|-\.+-|={2,}>|={2,}))(?:\|(?P<label>[^|]*)\|)?\s*")
SKIP = re.compile(r"^\s*(?:flowchart|graph|subgraph|end\b|classDef|class\b|style\b|linkStyle|click\b|%%|direction\b)", re.I)
MAX_BYTES = 2_000_000


MERMAID_SHAPES = {"[(": "data_store", "((": "actor"}


def shape_type(format_name, shape):
    """Entity type suggested by a node's drawn shape, or None. Rule 'diagram_shape': cylinder = data store, stick figure = actor,
    process box = integration. Only used when no document text names the element."""
    if not shape:
        return None
    if format_name == "mermaid":
        return MERMAID_SHAPES.get(shape)
    style = shape.lower()
    if "shape=cylinder" in style:
        return "data_store"
    if "umlactor" in style or "shape=actor" in style:
        return "actor"
    if "shape=process" in style:
        return "integration"
    return None


def clean(label):
    label = html.unescape(re.sub(r"<[^>]+>", " ", label or ""))
    return " ".join(label.strip().strip('"').split())


def parse_mermaid(text):
    nodes, edges, counts = {}, [], {}
    for raw in re.split(r"[;\n]", text[:MAX_BYTES]):
        line = raw.strip()
        if not line or SKIP.match(line):
            continue
        pos, previous = 0, None
        while pos < len(line):
            match = NODE.match(line, pos)
            if not match:
                break
            label = clean(match["label"]) if match["label"] is not None else None
            node = nodes.setdefault(match["id"], {"id": f"n:{match['id']}", "key": match["id"], "label": None, "shape": None})
            if label:
                node["label"], node["shape"] = label, match["open"]
            pos = match.end()
            if previous is not None:
                pair = (previous[0], match["id"])
                counts[pair] = counts.get(pair, 0) + 1
                edges.append({"id": f"e:{pair[0]}>{pair[1]}:{counts[pair] - 1}", "from": pair[0], "to": pair[1], "label": previous[1]})
            arrow = ARROW_TEXT.match(line, pos)
            label_text = None
            if arrow:
                label_text = clean(arrow["label"])
            else:
                arrow = ARROW.match(line, pos)
                if arrow and arrow["label"] is not None:
                    label_text = clean(arrow["label"])
            if not arrow:
                break
            previous = (match["id"], label_text)
            pos = arrow.end()
    for node in nodes.values():
        node["label"] = node["label"] or node["key"]
        node["shape_type"] = shape_type("mermaid", node["shape"])
    return {"nodes": list(nodes.values()), "edges": edges}


def drawio_xml(text):
    """The graph XML of a draw.io file, whether stored plain, URL-encoded, or base64 + raw deflate."""
    root = ET.fromstring(text[:MAX_BYTES * 5])
    inner = root.find(".//mxGraphModel")
    if inner is not None:
        return inner
    diagram = root.find(".//diagram") if root.tag != "diagram" else root
    if diagram is None or not (diagram.text or "").strip():
        return root if root.tag == "mxGraphModel" else None
    payload = diagram.text.strip()
    data = base64.b64decode(payload)
    expanded = zlib.decompressobj(-15).decompress(data, MAX_BYTES * 5)
    return ET.fromstring(unquote(expanded.decode("utf-8")))


def parse_drawio(text):
    model = drawio_xml(text)
    nodes, edges, by_id = [], [], {}
    if model is None:
        return {"nodes": [], "edges": []}
    for cell in model.iter("mxCell"):
        cid, label = cell.get("id"), clean(cell.get("value"))
        style = (cell.get("style") or "").lower()
        if re.search(r"shape=(?:note|callout)|^note\b|;note;|mxgraph\.[\w.]*(?:note|callout|comment)", style):
            continue       # a note or callout is commentary, not a part of the system
        if cell.get("vertex") == "1" and label:
            node = {"id": f"n:{cid}", "key": cid, "label": label, "shape": cell.get("style")}
            node["shape_type"] = shape_type("drawio", node["shape"])
            nodes.append(node)
            by_id[cid] = node
    counts = {}
    for cell in model.iter("mxCell"):
        if cell.get("edge") == "1" and cell.get("source") in by_id and cell.get("target") in by_id:
            pair = (cell.get("source"), cell.get("target"))
            counts[pair] = counts.get(pair, 0) + 1
            edges.append({"id": f"e:{pair[0]}>{pair[1]}:{counts[pair] - 1}", "from": pair[0], "to": pair[1], "label": clean(cell.get("value")) or None})
    return {"nodes": nodes, "edges": edges}


def parse(diagram):
    """diagram: a ledger `supplied_diagrams` item. Returns {"nodes", "edges"}; never raises on bad input."""
    try:
        if diagram["format"] == "mermaid":
            return parse_mermaid(diagram["text"])
        if diagram["format"] == "drawio":
            return parse_drawio(diagram["text"])
        if diagram["format"] == "picture":         # read from a picture by the model: already nodes and edges
            return diagram["parsed"]
    except (ET.ParseError, ValueError, zlib.error, UnicodeDecodeError):
        pass
    return {"nodes": [], "edges": []}


def to_mermaid(parsed):
    """Mermaid text for a parsed diagram that did not come as Mermaid (labels escaped, built in code)."""
    from .generate import escape
    lines = ["flowchart LR"]
    for node in parsed["nodes"]:
        lines.append(f'  {node["id"].replace(":", "_")}["{escape(node["label"])}"]')
    for edge in parsed["edges"]:
        label = f'|"{escape(edge["label"])}"|' if edge.get("label") else ""
        lines.append(f'  n_{edge["from"]} -->{label} n_{edge["to"]}')
    return "\n".join(lines)
