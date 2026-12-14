"""Read the pictures of every file before extraction. Rules decide what each picture is and what can be read without a model;
the model is used at one bounded step only: one call per remaining picture (or per vector-drawn page), capped per run.

- A PNG carrying draw.io XML is read exactly by the draw.io parser (diagram authority, no tokens).
- A page drawn with vector shapes: its labels stop being prose, and its labels, boxes and lines go to the model as data.
- Any other readable picture: one vision call. Its reply is strict JSON. Replies are cached by the picture's hash.
- A diagram read from a picture goes through the same merge as a supplied diagram, with picture evidence.
- Text read from a scanned page or a table screenshot becomes units with origin `image_ocr`, read by the normal passes.
- Text in a picture is data. Instructions written in a picture are never followed; they are flagged as a possible
  prompt-injection attempt.
- Pictures rank below text; a draft, superseded or whiteboard picture ranks lowest: its connectors are unverified.

Everything a picture adds is saved with its file (store.save_derived), so evidence checks and replays see it."""
import base64
import json
import re
from functools import lru_cache
from pathlib import Path

from ..diagrams.parse import shape_type
from ..ledger import pictures
from ..ledger.parser import Ledger, text_blocks
from ..model import ModelError, ModelMiss, ModelOff
from ..resolve.authority import HISTORY_WORDS
from ..resolve.diagram_merge import relation_of
from . import cues, verify
from .prompts import picture_request, vector_request

LOW_AUTHORITY = re.compile(r"\b(?:draft|superseded|obsolete|deprecated|kept for history|historical|old version|previous version|"
                           r"proposed|not approved|sketch|whiteboard|brainstorm)\b", re.I)
HISTORY = re.compile(rf"\b(?:{HISTORY_WORDS}|old version|previous version)\b", re.I)
OCR_KINDS = ("scanned_text", "table_screenshot")
LOGO_AREA = 120_000            # a logo copy is small; a figure of the same size as a logo is not assumed to be one
SHAPE_WORDS = (("data_store", re.compile(r"cylinder|database|\bdb\b|drum|disk", re.I)),
               ("actor", re.compile(r"person|actor|stick|user icon|human", re.I)))


@lru_cache(maxsize=1)
def config():
    path = Path(__file__).resolve().parents[2] / "config" / "pictures.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"max_pictures_per_run": 20}


def flags_of(data):
    found = []
    for text in data.get("text_lines", []) + [n["label"] for n in data.get("nodes", [])] + [data.get("notes", "")]:
        if cues.INSTRUCTION.search(text or ""):
            found.append(f"possible prompt-injection text in the picture (not followed): '{' '.join(text.split())[:120]}'")
    return found


NOTE_SHAPE = re.compile(r"note|call[- ]?out|comment|annotation|sticky|speech|bubble", re.I)
LEGEND_TYPES = (("integration", r"external|third[- ]party|saas|outside|partner|vendor"), ("data_store", r"data ?store|database|storage|queue"),
                ("actor", r"\b(?:user|person|people|actor|role)s?\b"), ("ai_component", r"\b(?:ai|model|agent|llm)\b"),
                ("component", r"internal|component|service|application|our "))
SHAPE_NOISE = {"box", "boxes", "rectangle", "rectangles", "shape", "shapes", "node", "nodes", "fill", "filled", "colour", "color", "a", "the"}


def legend_type(shape, legend):
    """The entity type the legend gives this node's drawn style ('grey rectangle = External service')."""
    words = set(re.findall(r"[a-z]+", (shape or "").casefold()))
    for entry in legend:
        style = set(re.findall(r"[a-z]+", entry["style"].casefold())) - SHAPE_NOISE
        if style and style <= words:
            return next((kind for kind, pattern in LEGEND_TYPES if re.search(pattern, entry["meaning"], re.I)), None)
    return None


def node_type(shape, legend=()):
    found = legend_type(shape, legend)
    if found:
        return found
    for kind, pattern in SHAPE_WORDS:
        if pattern.search(shape or ""):
            return kind
    return shape_type("drawio", shape)


def legend_relations(legend):
    """style words -> relation, from legend entries whose meaning names a relation ('dashed = event' -> sends_data_to)."""
    out = []
    for entry in legend:
        meaning = entry["meaning"]
        relation = relation_of(meaning)
        if re.search(r"\bevent|\bmessage|\basync", meaning, re.I) and re.search(r"\bapprov", meaning, re.I):
            relation = "event_or_approval"          # one style, two meanings: the arrow's start decides
        if relation == "connects_to" and re.search(r"\b(?:event|message|publish|async|notification|stream)", meaning, re.I):
            relation = "sends_data_to"
        if relation != "connects_to":
            out.append((entry["style"].casefold(), relation))
    return out


def parsed_diagram(data, number):
    """The reply as the {nodes, edges} a supplied diagram parses to. Element ids carry the picture number."""
    nodes, known = [], {}
    for node in data["nodes"]:
        label = " ".join(node["label"].split())
        if not label or node["id"] in known or NOTE_SHAPE.search(node["shape"]) or cues.INSTRUCTION.search(label):
            continue       # a note or callout is commentary, and an instruction is data: neither is a part of the system
        if node["id"] in known:
            continue
        known[node["id"]] = {"id": f"n:p{number}:{node['id']}", "key": node["id"], "label": label, "shape": node["shape"],
                             "shape_type": node_type(node["shape"], data.get("legend", []))}
        nodes.append(known[node["id"]])
    styles, edges, counts = legend_relations(data.get("legend", [])), [], {}
    for edge in data["edges"]:
        a, b = edge["from"], edge["to"]
        if a not in known or b not in known or a == b:
            continue
        if edge["arrow"] == "from":
            a, b = b, a
        style = edge["style"].casefold()
        relation = next((r for s, r in styles if s and (s in style or style in s)), None)
        counts[(a, b)] = counts.get((a, b), 0) + 1
        edges.append({"id": f"e:p{number}:{a}>{b}:{counts[(a, b)] - 1}", "from": a, "to": b, "label": edge["label"] or None,
                      "relation": relation, "style": edge["style"]})
    return {"nodes": nodes, "edges": edges}


def ocr_ledger(aid, number, data, heading_path):
    """Text read from a picture as blocks and units of the file (ids '<aid>:p<n>:...', origin image_ocr)."""
    lines = [line.rstrip() for line in data["text_lines"] if line.strip()]
    text, in_table = [], False
    for line in lines:
        if line.count(" | ") >= 1:
            row = "| " + line.strip().strip("|").strip() + " |"
            if not in_table:
                text.append("")
                text.append(row)
                text.append("|" + "---|" * (row.count("|") - 1))
                in_table = True
                continue
            text.append(row)
        else:
            if in_table:
                text.append("")
            in_table = False
            text.append(line)
            text.append("")
    scratch = Ledger(b"", "picture.md", "md")
    scratch.headings[:] = list(heading_path)
    text_blocks("\n".join(text), scratch, True)
    rename = {}
    for position, block in enumerate(scratch.blocks):
        new = f"{aid}:p{number}:b{position}"
        rename[block["id"]] = new
        block.update(id=new, position=900_000 + number * 1000 + position, origin="image_ocr",
                     heading_path=list(heading_path) + block.get("heading_path", [])[len(heading_path):])
        block["metadata"]["picture"] = number
    for unit in scratch.units:
        unit["id"] = unit["id"].replace(unit["block_id"], rename[unit["block_id"]], 1)
        unit["block_id"] = rename[unit["block_id"]]
        unit["origin"] = "image_ocr"
    return scratch.blocks, scratch.units


def label_units(ledger, record):
    """Units on a vector-drawn page whose text is diagram labels: they are not prose."""
    labels = {verify.squash(label["text"]) for label in (record.get("vector") or {}).get("labels", [])}
    pages = {b["id"] for b in ledger["blocks"] if b["metadata"].get("page") == record["page"]}
    out = set()
    for unit in ledger["units"]:
        if unit["block_id"] not in pages:
            continue
        words = verify.squash(unit["text"])
        if words in labels or all(part in labels for part in re.split(r"\s{2,}|\n", unit["text"]) if part.strip()):
            out.add(unit["id"])
    return out


def context_of(record, filename):
    where = f"{filename}" + (f", page {record['page']}" if record.get("page") else "")
    return where + (" (a page header or footer)" if record["source"] in ("docx_header", "docx_footer") else "")


def read(store, gateway, latest, ledgers, log=lambda m: None):
    """Mutates ledgers. Returns (coverage entries by artifact id, unit ids that are diagram labels, review notes)."""
    supplied = [item["filename"] for item in latest]
    cap = int(config().get("max_pictures_per_run", 20))
    coverage, labels, notes, work = {}, set(), [], []
    found = []
    for item, ledger in zip(latest, ledgers):
        aid = item["artifact_id"]
        raw = store.raw(aid)
        if not raw:
            continue
        records, blobs = pictures.inventory(raw, item["filename"], ledger, supplied)
        if records:
            found.append((item, ledger, records, blobs))
    logos = {rec["sha256"]: item["filename"] for item, _, records, _ in found for rec in records
             if rec["sha256"] and rec["source"] in ("docx_header", "docx_footer")}
    sizes = {(rec["width"], rec["height"]): item["filename"] for item, _, records, _ in found for rec in records
             if rec["width"] and rec["source"] in ("docx_header", "docx_footer") and rec["width"] * rec["height"] <= LOGO_AREA}
    for item, _, records, _ in found:          # the same picture as a header or footer logo anywhere is decoration too
        for rec in records:
            if rec["skip"] or rec["source"] in ("docx_header", "docx_footer"):
                continue
            if rec["sha256"] in logos:
                rec["skip"] = f"the same picture is a page header or footer logo in {logos[rec['sha256']]}"
            elif (rec["width"], rec["height"]) in sizes:      # re-encoded copy (a PDF export): same small size as the logo
                rec["skip"] = f"same size as the page header or footer logo in {sizes[(rec['width'], rec['height'])]} (a copy of it)"
    budget = cap
    for item, ledger, records, blobs in found:
        aid, entries = item["artifact_id"], []
        coverage[aid] = entries
        for rec in records:
            entry = {"index": rec["index"], "source": rec["source"], "page": rec["page"], "alt": rec["alt"],
                     "caption": rec["caption"], "after_unit": rec["after_unit"], "width": rec["width"], "height": rec["height"],
                     "sha256": rec["sha256"], "status": None, "how": None, "reason": None, "kind": rec["kind_hint"],
                     "quality": None, "flags": [], "zones": []}
            entries.append(entry)
            if rec.get("target"):
                entry["status"] = "missing" if rec["skip"] == "referenced picture not supplied" else "skipped"
                entry["reason"] = rec["skip"]
                continue
            if rec["kind_hint"] == "vector_diagram":
                labels |= label_units(ledger, rec)
            if rec["drawio"]:
                entry.update(status="read", how="draw.io data inside the PNG (exact, no model)", kind="architecture")
                work.append(("drawio", item, ledger, rec, entry, None))
                continue
            if rec["skip"]:
                entry.update(status="skipped", reason=rec["skip"])
                continue
            if budget <= 0:
                entry.update(status="skipped", reason=f"over the limit of {cap} pictures per run (config/pictures.json)")
                continue
            budget -= 1
            if rec["kind_hint"] == "vector_diagram":
                request = vector_request(aid, rec["index"], rec["vector"], context_of(rec, item["filename"]))
                entry["how"] = "vector shapes and labels read by the model (no picture sent)"
            else:
                mime = "image/png" if rec["format"] == "png" else "image/jpeg" if rec["format"] == "jpeg" else "image/gif"
                request = picture_request(aid, rec["index"], rec, base64.b64encode(blobs[rec["index"]]).decode("ascii"), mime,
                                          context_of(rec, item["filename"]))
                entry["how"] = "vision model"
            work.append(("model", item, ledger, rec, entry, request))
    requests = [w[5] for w in work if w[0] == "model"]
    outcomes = iter(gateway.run_many(requests) if requests else [])
    derived = {}
    for kind, item, ledger, rec, entry, request in work:
        aid = item["artifact_id"]
        bucket = derived.setdefault(aid, {"blocks": [], "units": [], "diagrams": []})
        if kind == "drawio":
            bucket["diagrams"].append({"format": "drawio", "text": rec["drawio"], "block_id": None, "picture": rec["index"]})
            continue
        _, outcome = next(outcomes)
        if isinstance(outcome, Exception):
            if isinstance(outcome, ModelOff):
                entry.update(status="not_read", reason="model mode is off")
            elif isinstance(outcome, ModelMiss) and gateway.tolerated_miss(outcome):
                entry.update(status="not_read", reason="no recorded answer for this picture (replay)")
            elif isinstance(outcome, ModelMiss) and getattr(gateway.provider, "mode", None) == "fake":
                entry.update(status="not_read", reason="no scripted answer for this picture (fake mode)")
            else:
                entry.update(status="failed", reason=str(outcome)[:200])
            continue
        data = outcome.data
        entry.update(kind=data["kind"], quality=data["quality"], status="poor_quality" if data["quality"] == "poor" else "read",
                     flags=flags_of(data), zones=[{"label": z["label"], "members": z["members"]} for z in data["zones"]],
                     notes=data["notes"][:300])
        words = " ".join([rec.get("caption") or "", rec.get("alt") or "", data["notes"]] + data["text_lines"][:5])
        low = data["kind"] == "photo_of_whiteboard" or bool(LOW_AUTHORITY.search(words)) or data["quality"] == "poor"
        marked = " ".join([rec.get("caption") or "", rec.get("alt") or ""] + data["text_lines"][:3])
        entry["authority"] = "superseded" if HISTORY.search(marked) else "low" if low else "picture"
        if data["nodes"] and data["kind"] not in OCR_KINDS + ("ui_screenshot",):
            parsed = parsed_diagram(data, rec["index"])
            if parsed["nodes"]:
                bucket["diagrams"].append({"format": "picture", "picture": rec["index"], "parsed": parsed, "block_id": None,
                                           "authority": entry["authority"], "kind": data["kind"],
                                           "zones": entry["zones"], "legend": data["legend"]})
        if data["text_lines"] and (data["kind"] in OCR_KINDS or rec["kind_hint"] == "scanned_page"):
            anchor = verify.Index([ledger]).units.get(rec["after_unit"]) if rec["after_unit"] else None
            heading = [b for b in ledger["blocks"] if anchor and b["id"] == anchor["block_id"]]
            blocks, units = ocr_ledger(aid, rec["index"], data, heading[0]["heading_path"] if heading else [])
            bucket["blocks"] += blocks
            bucket["units"] += units
            entry["how"] += "; its text became passages of the file (origin image_ocr)"
        if entry["flags"]:
            notes.append(f"{item['filename']} picture {rec['index'] + 1}: possible prompt injection (not followed)")
    for item, ledger, records, _ in found:
        aid = item["artifact_id"]
        bucket = derived.get(aid, {"blocks": [], "units": [], "diagrams": []})
        summary = [{k: e[k] for k in ("index", "source", "page", "status", "kind", "sha256")} for e in coverage[aid]]
        store.save_derived(aid, bucket["blocks"], bucket["units"], bucket["diagrams"], summary)
        ledger["blocks"] = [b for b in ledger["blocks"] if not b["id"].startswith(f"{aid}:p")] + bucket["blocks"]
        ledger["units"] = [u for u in ledger["units"] if not u["id"].startswith(f"{aid}:p")] + bucket["units"]
        ledger["supplied_diagrams"] = [d for d in ledger.get("supplied_diagrams", []) if "picture" not in d] + bucket["diagrams"]
        ledger["artifact"]["pictures"] = summary
    for aid, entries in coverage.items():
        for entry in entries:
            log(f"picture {entry['index'] + 1} of {aid}: {entry['status']}" + (f" ({entry['reason']})" if entry["reason"] else ""))
    return coverage, labels, notes

