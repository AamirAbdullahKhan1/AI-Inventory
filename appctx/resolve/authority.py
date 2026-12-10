"""Source authority: documents are peers, but a document or section that says it is draft, superseded or
not yet effective is excluded from the merged context and listed instead."""
from datetime import date
import re

from ..extract import verify

INCLUDED = {"approved", "final", "baselined", "current", "released", "accepted", "signed off", "active"}
EXCLUDED = {"proposed", "draft", "superseded", "unapproved", "obsolete", "deprecated", "withdrawn", "retired", "rejected", "not yet effective"}
STATUS_WORD = "|".join(sorted(INCLUDED | EXCLUDED, key=len, reverse=True))
STATUS_INLINE = re.compile(r"\b(?:document\s+|doc\s+)?status\s*[:\-–—]\s*(?P<s>[A-Za-z]+(?: [A-Za-z]+){0,3})", re.I)
HEADING_STATUS = re.compile(rf"\((?P<s>(?:not\s+(?:yet\s+)?approved|{STATUS_WORD}|proposed)[^)]{{0,40}})\)\s*$", re.I)
LEAD_IN = re.compile(rf"^\W*(?P<s>proposed(?:,\s*not (?:yet )?approved)?|not (?:yet )?approved|{STATUS_WORD})\s*:\s+\S", re.I)
DOC_STATUS = re.compile(rf"^\W*(?:document\s+)?status\W*[:\-]?\s*(?P<s>{STATUS_WORD}|[A-Za-z ]{{3,30}})\W*$", re.I)
SECTION_NOTE = re.compile(rf"\bthis\s+(?P<scope>section|document|page)\s+(?:is|has been|was)\s+(?:now\s+)?(?:marked\s+as\s+)?(?P<s>{STATUS_WORD})\b", re.I)
EFFECTIVE = re.compile(r"\b(?:effective|applies|takes effect)\s+(?:from|on|as of)\s+(?P<d>\d{4}-\d{2}-\d{2})", re.I)
MONTHS = {m: i for i, m in enumerate("january february march april may june july august september october november december".split(), 1)}


def parse_date(text):
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    try:
        if match:
            return date(int(match[1]), int(match[2]), int(match[3]))
        match = re.search(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\b", text)
        if match and match[2].lower() in MONTHS:
            return date(int(match[3]), MONTHS[match[2].lower()], int(match[1]))
    except ValueError:
        return None
    return None


LIST_OF_VALUES = re.compile(r"\s[/|]\s|/|,\s*\w+\s*(?:,|\bor\b)|\bor\b", re.I)
FRONT_TABLES = 3            # a document-control table is one of the first tables, before the body of the document


def front_matter(block, ledger):
    """The block lies before the body: among the first few tables and within the first fifth of the document's blocks."""
    blocks = ledger["blocks"]
    position = next((n for n, b in enumerate(blocks) if b["id"] == block["id"]), len(blocks))
    tables_before = sum(1 for b in blocks[:position] if b["kind"] == "table")
    return tables_before < FRONT_TABLES and position <= max(10, len(blocks) // 5)


def effect_of(status):
    """Included / excluded by the leading words of the status ('Approved for build' is approved; 'Draft v0.3' is a draft)."""
    status = " ".join(status.lower().replace(",", " ").split())
    for words, result in ((("not approved", "not yet approved", "not yet effective"), "excluded"), (EXCLUDED, "excluded"), (INCLUDED, "included")):
        if any(status == w or status.startswith(w + " ") for w in words):
            return result
    return "unknown"


def analyse(index, ledger, as_of):
    """Returns (records, excluded_unit_ids). Each record names its scope, status, effect and evidence."""
    artifact = ledger["artifact"]
    aid = artifact["artifact_id"]
    units, blocks = ledger["units"], {b["id"]: b for b in ledger["blocks"]}
    records, excluded, doc_status_seen = [], set(), False
    for number, unit in enumerate(units):
        text = " ".join(unit["text"].split())
        status, scope = None, None
        block = blocks[unit["block_id"]]
        if unit["origin"] == "table_cell" and text.lower() in ("status", "document status", "doc status"):
            in_header = unit.get("row") in block["metadata"].get("header_rows", [])
            target = next((u for u in units if u["block_id"] == unit["block_id"] and
                           ((in_header and u.get("column") == unit.get("column") and u.get("row") == unit.get("row") + 1) or
                            (not in_header and u.get("row") == unit.get("row") and u.get("column") == unit.get("column") + 1))), None)
            value = " ".join(target["text"].split()) if target is not None else ""
            rows = {u.get("row") for u in units if u["block_id"] == unit["block_id"]} - set(block["metadata"].get("header_rows", []))
            if target is None or LIST_OF_VALUES.search(value):
                pass          # "Draft / Sent / Paid": the values a field can take, not the status of anything
            elif in_header and len(rows) > 1:
                # a status column (revision history, a requirement or field table): each row has its own status
                status, scope, source = value, "row", target
            else:
                status, scope, source = value, ("document" if front_matter(block, ledger) else "section"), target
        elif unit["origin"] in ("body", "header", "footer") and len(text) < 140 and (m := STATUS_INLINE.search(text)):
            status, scope, source = m["s"], "document", unit
        elif unit["kind"] == "heading" and (m := HEADING_STATUS.search(text)):
            status, scope, source = m["s"], "section", unit
        elif (m := LEAD_IN.match(text)):
            status, scope, source = m["s"], "statement", unit
        elif (m := SECTION_NOTE.search(text)):
            status, scope, source = m["s"], ("document" if m["scope"].lower() == "document" else "section"), unit
        if status is None:
            continue
        effect = effect_of(status)
        effective_date = EFFECTIVE.search(text)
        if effective_date and (when := parse_date(effective_date["d"])) and when > as_of:
            effect, status = "excluded", f"not yet effective ({when.isoformat()})"
        section = blocks[source["block_id"]]["heading_path"][-1:] if scope == "section" else []
        records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": scope, "section": section[0] if section else None,
                        "status": status, "effect": effect, "evidence": verify.unit_evidence(index, source)})
        if scope == "document":
            doc_status_seen = True
        if scope == "row" and effect != "excluded":
            records.pop()             # an included or unknown row status changes nothing; only an excluded row is listed
            continue
        if effect == "excluded" and scope == "row":
            excluded.update(u["id"] for u in units if u["block_id"] == source["block_id"] and u.get("row") == source.get("row"))
        elif effect == "excluded" and scope == "statement":
            excluded.add(source["id"])
        elif effect == "excluded":
            for other in units:
                if scope == "document" or blocks[other["block_id"]]["heading_path"][-1:] == section:
                    excluded.add(other["id"])
    if not doc_status_seen:
        records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "document", "section": None,
                        "status": "not stated", "effect": "unknown", "evidence": None})
    return records, excluded
