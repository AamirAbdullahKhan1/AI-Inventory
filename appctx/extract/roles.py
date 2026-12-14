"""The role of every section and table, by rules (config/section_roles.json).

A section's role comes from the deepest heading of its path that matches a role; a table whose header row matches a role
takes that role whatever its heading. A document-control table at the front of a document is document control. Sections that
are not system content (document control, contents, glossary, RACI) are not sent to the model; for the others, `admit` says
which entity types may rest only on evidence from that role. No model call is made: a section no rule recognises is `content`,
read as before."""
import json
import re
from functools import lru_cache
from pathlib import Path

NUMBERING = re.compile(r"^\W*(?:#+\s*)?(?:(?:appendix|annex|section|part)\s+[A-Z0-9]+\b\W*|[A-Z]?\d+(?:\.\d+)*[a-z]?\W+|[A-Z]\W+)?", re.I)


@lru_cache(maxsize=1)
def config():
    path = Path(__file__).resolve().parents[2] / "config" / "section_roles.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    roles = {}
    for name, spec in data["roles"].items():
        heads = re.compile(r"^(?:" + "|".join(spec["headings"]) + r")\b(?:\s*[:(\-–—].*)?$", re.I)
        tables = [[re.compile(r"^(?:" + cell + r")$", re.I) for cell in pattern] for pattern in spec.get("table_headers", [])]
        roles[name] = {"headings": heads, "tables": tables, "send": spec.get("send", True), "admit": spec.get("admit")}
    return roles, data["id_kinds"]


NOT_TAKEN = re.compile(r"\(\s*not (?:selected|chosen|adopted|pursued)\s*\)?\s*$", re.I)


def heading_role(text):
    title = NUMBERING.sub("", " ".join(str(text).lstrip("#").split())).strip(" .:")
    if NOT_TAKEN.search(title):
        return "options", title
    for name, spec in config()[0].items():
        if spec["headings"].match(title):
            return name, title
    return None, title


def table_role(header_cells):
    cells = [" ".join(c.split()).strip(" .:*").casefold() for c in header_cells if c and c.strip()]
    for name, spec in config()[0].items():
        for pattern in spec["tables"]:
            if all(any(p.match(c) for c in cells) for p in pattern):
                return name
    return None


# Row labels of a document-control table, whatever its header says ('Item | Detail').
CONTROL_ONLY = re.compile(r"^(?:document (?:number|no\.?|id|reference|ref)|version|revision|issued?|issue date|date issued|prepared by|"
                          r"approved by|reviewed by|author(?:ed by)?)$", re.I)
CONTROL_SHARED = re.compile(r"^(?:status|classification|owner|document owner|date)$", re.I)


def control_rows(units):
    """True when two or more row labels are those of a document-control table, one of them used by nothing else."""
    columns = {u.get("column") or 0 for u in units}
    if len(columns) != 2:
        return False
    labels = [" ".join(u["text"].split()).strip(" .:*") for u in units if (u.get("column") or 0) == min(columns)]
    only = sum(1 for t in labels if CONTROL_ONLY.match(t))
    return only >= 1 and only + sum(1 for t in labels if CONTROL_SHARED.match(t)) >= 2 and only + sum(
        1 for t in labels if CONTROL_SHARED.match(t)) >= len(labels) - 2


def classify(ledger):
    """Sets block['metadata']['role'] and ['role_reason'] on every block. Returns the sections list for coverage:
    [{heading, role, reason, units}]."""
    units_by_block = {}
    for unit in ledger["units"]:
        units_by_block.setdefault(unit["block_id"], []).append(unit)
    cache, sections = {}, {}
    for block in ledger["blocks"]:
        path = tuple(block.get("heading_path") or [])
        if path not in cache:
            role, reason = None, "no heading names a role: read as content"
            for depth in range(len(path), 0, -1):
                found, title = heading_role(path[depth - 1])
                if found:
                    role, reason = found, f"heading '{title}'"
                    break
            cache[path] = (role or "content", reason)
        role, reason = cache[path]
        if block.get("kind") == "table":
            header = block["metadata"].get("header_rows") or [0]
            cells = [u.get("header") or u["text"] for u in units_by_block.get(block["id"], []) if u.get("row") in header]
            found = table_role(cells) or ("meta_table" if control_rows(units_by_block.get(block["id"], [])) else None)
            if found:
                role, reason = found, f"table header ({', '.join(c for c in cells[:4])})"
        block["metadata"]["role"], block["metadata"]["role_reason"] = role, reason
        heading = " > ".join(path) or "(no heading)"
        entry = sections.setdefault((heading, role), {"heading": heading, "role": role, "reason": reason, "units": 0})
        entry["units"] += len(units_by_block.get(block["id"], []))
    return [s for s in sections.values() if s["units"]]


def unsent(ledger):
    """Unit ids in sections the model need not read (not system content)."""
    roles = config()[0]
    blocks = {b["id"]: b for b in ledger["blocks"]}
    return {u["id"] for u in ledger["units"]
            if not roles.get(blocks[u["block_id"]]["metadata"].get("role"), {"send": True})["send"]}


def admits(role, entity_type):
    spec = config()[0].get(role)
    return spec is None or spec["admit"] is None or entity_type in spec["admit"]


ID_PREFIX = re.compile(r"^([A-Z]+)[-_ ]?\d")


def kind_from_id(authored_id, doc_type):
    """(kind, reason) from a requirement ID's prefix, else from its document's type, else None."""
    kinds = config()[1]
    match = ID_PREFIX.match(authored_id or "")
    if match and match[1] in kinds["prefixes"]:
        return kinds["prefixes"][match[1]], f"requirement ID prefix '{match[1]}-'"
    if doc_type in kinds["doc_types"]:
        return kinds["doc_types"][doc_type], f"a requirement of a {doc_type} document"
    return None
