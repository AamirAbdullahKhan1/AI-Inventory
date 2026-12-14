"""Source authority: documents are peers, but a document or section that says it is draft, superseded or
not yet effective is excluded from the merged context and listed instead."""
from datetime import date
import re

from ..extract import cues, verify
from ..ledger import identifiers

INCLUDED = {"approved", "final", "baselined", "current", "released", "accepted", "signed off", "active"}
EXCLUDED = {"proposed", "draft", "superseded", "unapproved", "obsolete", "deprecated", "withdrawn", "retired", "rejected", "not yet effective",
            "kept for history", "historical", "archived", "no longer applies", "no longer used", "no longer in use", "out of date"}
HISTORY_WORDS = "superseded|withdrawn|retired|obsolete|deprecated|kept for history|historical|archived|no longer applies|no longer used"
STATUS_WORD = "|".join(sorted(INCLUDED | EXCLUDED, key=len, reverse=True))
STATUS_INLINE = re.compile(r"\b(?:document\s+|doc\s+)?status\s*[:\-–—]\s*(?P<s>[A-Za-z]+(?: [A-Za-z]+){0,3})", re.I)
HEADING_STATUS = re.compile(rf"\((?P<s>(?:not\s+(?:yet\s+)?approved|{STATUS_WORD}|proposed)[^)]{{0,40}})\)\s*$", re.I)
LEAD_IN = re.compile(rf"^\W*(?P<s>proposed(?:,\s*not (?:yet )?approved)?|not (?:yet )?approved|{STATUS_WORD})\s*:\s+\S", re.I)
DOC_STATUS = re.compile(rf"^\W*(?:document\s+)?status\W*[:\-]?\s*(?P<s>{STATUS_WORD}|[A-Za-z ]{{3,30}})\W*$", re.I)
SECTION_NOTE = re.compile(rf"\bthis\s+(?P<scope>section|document|page)\s+(?:is|has been|was)\s+(?:now\s+)?(?:marked\s+as\s+)?(?P<s>{STATUS_WORD})\b", re.I)
HEADING_EDGE = re.compile(rf"^\W*(?:[A-Z]?\d+(?:\.\d+)*\.?\s+)?\[?(?P<s>{HISTORY_WORDS})\]?\s*[:\-–—]\s*\S|"
                          rf"\s[\-–—:]\s*\[?(?P<t>{HISTORY_WORDS})\]?\s*$|\[(?P<u>{HISTORY_WORDS})\]", re.I)
HISTORY_NOTE = re.compile(r"\b(?:kept|retained|included|left|shown)\s+(?:here\s+)?(?:only\s+)?(?:for\s+(?:history|historical reference|"
                          r"the record|reference only)|as (?:a )?historical (?:record|reference))\b|"
                          rf"\b(?:this|the following|these)\b[^.]{{0,40}}\b(?:is|are|was|were|has been|have been)\s+(?:now\s+)?"
                          rf"(?P<s>{HISTORY_WORDS})\b", re.I)
NOT_CHOSEN = re.compile(r"\b(?:was|were|has been|have been|is|are)\s+(?:\w+\s+){0,2}?(?:discussed|considered|proposed|evaluated|"
                        r"suggested|raised|looked at|reviewed)\b[^.;]{0,50}?\b(?:(?:but|and)\s+)?(?:was\s+|were\s+)?(?:not approved|rejected|"
                        r"not (?:chosen|selected|adopted|pursued|taken forward)|ruled out|dropped|turned down)\b", re.I)
# Text addressed to whoever fills in a template, not about the system.
TEMPLATE_GUIDANCE = re.compile(r"^\W*(?:guidance|note|instructions?) (?:for|to) (?:the )?authors?\s*:|^\s*\[\s*(?:example|sample|insert|placeholder|describe)\b[^\]]*\]?\s*$|"
                               r"^\s*\[\s*(?:example|sample) [^\]]{3,}\]", re.I)
DRAFT_HEADING = re.compile(r"^\W*(?:[A-Z]?\d+(?:\.\d+)*\.?\s+)?(?:draft|proposed)\s*[\-–—:,]\s*not (?:yet )?approved\b|"
                           r"\s[\-–—:]\s*(?:draft|proposed|not (?:yet )?approved)\s*$", re.I)
DRAFT_NOTE = re.compile(r"\bthis\s+(?P<scope>section|document|page)\s+(?:is\s+(?:still\s+)?(?:a\s+|only\s+a\s+)?(?:draft|proposal)|"
                        r"has not (?:yet )?been (?:approved|agreed)|is not (?:yet )?(?:approved|agreed))\b", re.I)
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


WONT = re.compile(r"^\W*(?:(?:won'?t|will not|wont)(?:\s+have)?\b|out of scope\b|not in (?:this )?(?:release|scope)\b|deferred\b|de-?scoped\b)", re.I)
LATER = re.compile(r"\b(?:not in (?:this|the current) release|future (?:idea|release|phase|consideration)|later (?:release|phase)|"
                   r"next release)\b|^\W*(?:future|later)\W*$", re.I)
STATUS_HEADER = re.compile(r"^(?:(?:document|doc|requirement|req\.?|item|row)\s+)?status$", re.I)
PRIORITY_HEADER = re.compile(r"^(?:moscow(?:\s+priority)?|priority(?:\s*\(moscow\))?)$", re.I)


def status_columns(units, blocks):
    """(block id, column, 'status'|'priority') for header cells naming a status or MoSCoW priority column."""
    out = []
    for unit in units:
        if unit["origin"] not in ("table_cell", "image_ocr") or unit.get("row") is None:
            continue
        block = blocks[unit["block_id"]]
        if unit.get("row") not in block["metadata"].get("header_rows", [0]):
            continue
        text = " ".join(unit["text"].split()).strip(" :*")
        if STATUS_HEADER.match(text):
            out.append((block["id"], unit.get("column"), "status"))
        elif PRIORITY_HEADER.match(text):
            out.append((block["id"], unit.get("column"), "priority"))
    return out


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
    for block_id, column, kind in status_columns(units, blocks):
        # every row of a status (or MoSCoW priority) column has its own status: only an excluded row is listed
        rows = [u for u in units if u["block_id"] == block_id and u.get("column") == column
                and u.get("row") not in blocks[block_id]["metadata"].get("header_rows", [0])]
        if len(rows) < 2:
            continue
        for cell in rows:
            value = " ".join(cell["text"].split())
            if not value or LIST_OF_VALUES.search(value):
                continue
            effect = "excluded" if (kind == "priority" and (WONT.match(value) or LATER.search(value))) else effect_of(value) if kind == "status" else None
            if effect != "excluded":
                continue
            records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "row", "section": None,
                            "status": value if kind == "status" else f"{value} (MoSCoW: not in this release)",
                            "effect": "excluded", "evidence": verify.unit_evidence(index, cell)})
            excluded.update(u["id"] for u in units if u["block_id"] == block_id and u.get("row") == cell.get("row"))
    for number, unit in enumerate(units):
        text = " ".join(unit["text"].split())
        status, scope = None, None
        block = blocks[unit["block_id"]]
        if unit.get("row") is None and TEMPLATE_GUIDANCE.search(text):
            records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "statement", "section": None,
                            "status": "template guidance", "effect": "excluded", "evidence": verify.unit_evidence(index, unit)})
            excluded.update(u["id"] for u in units if u["block_id"] == unit["block_id"])
            continue
        tag = identifiers.trailing(index.units, unit) if unit.get("row") is None and unit["id"] in index.units else None
        if tag and tag[1]:          # "... statement. Withdrawn. [XX-01]"
            records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "statement", "section": None,
                            "status": tag[1].lower(), "effect": "excluded", "evidence": verify.unit_evidence(index, unit)})
            excluded.update(tag[3])
            continue
        label = cues.inline_label(text) if unit.get("row") is None and unit["kind"] != "heading" else None
        if label and cues.not_in_force(label[0]):
            # the label heads one statement: the rest of its paragraph, up to the next identifier, goes with it
            records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "statement", "section": None,
                            "status": label[0].lower(), "effect": "excluded", "evidence": verify.unit_evidence(index, unit)})
            excluded.add(unit["id"])
            for other in units[number + 1:]:
                if other["block_id"] != unit["block_id"] or identifiers.leading(other["text"]):
                    break
                excluded.add(other["id"])
            continue
        if unit.get("row") is not None and unit["origin"] in ("table_cell", "image_ocr") and text.lower() in ("status", "document status", "doc status"):
            in_header = unit.get("row") in block["metadata"].get("header_rows", [])
            target = next((u for u in units if u["block_id"] == unit["block_id"] and
                           ((in_header and u.get("column") == unit.get("column") and u.get("row") == unit.get("row") + 1) or
                            (not in_header and u.get("row") == unit.get("row") and u.get("column") == unit.get("column") + 1))), None)
            value = " ".join(target["text"].split()) if target is not None else ""
            rows = {u.get("row") for u in units if u["block_id"] == unit["block_id"]} - set(block["metadata"].get("header_rows", []))
            if target is None or LIST_OF_VALUES.search(value):
                pass          # "Draft / Sent / Paid": the values a field can take, not the status of anything
            elif in_header and len(rows) > 1:
                pass          # a status column: every row was read above
            else:
                status, scope, source = value, ("document" if front_matter(block, ledger) else "section"), target
        elif unit["origin"] in ("body", "header", "footer", "image_ocr") and len(text) < 140 and (m := STATUS_INLINE.search(text)):
            status, scope, source = m["s"], "document", unit
        elif unit["kind"] == "heading" and (m := HEADING_STATUS.search(text)):
            status, scope, source = m["s"], "section", unit
        elif unit["kind"] == "heading" and DRAFT_HEADING.search(text):
            status, scope, source = "not approved", "section", unit
        elif unit["origin"] in ("body", "image_ocr") and (m := DRAFT_NOTE.search(text)):
            status, scope, source = "draft", ("document" if m["scope"].lower() == "document" else "section"), unit
        elif unit["kind"] == "heading" and (m := HEADING_EDGE.search(text)):
            status, scope, source = (m["s"] or m["t"] or m["u"]), "section", unit
        elif (m := LEAD_IN.match(text)):
            status, scope, source = m["s"], "statement", unit
        elif (m := SECTION_NOTE.search(text)):
            status, scope, source = m["s"], ("document" if m["scope"].lower() == "document" else "section"), unit
        elif unit["origin"] in ("body", "table_cell", "image_ocr") and NOT_CHOSEN.search(text):
            status, scope, source = "rejected (discussed and not approved)", "statement", unit
        elif unit["origin"] in ("body", "image_ocr") and (m := HISTORY_NOTE.search(text)):
            # "kept for history" / "the following was superseded": the rest of this section is history, listed not merged
            status, scope, source = (m["s"] or "kept for history"), "section", unit
        if status is None:
            continue
        effect = effect_of(status)
        effective_date = EFFECTIVE.search(text)
        if effective_date and (when := parse_date(effective_date["d"])) and when > as_of:
            effect, status = "excluded", f"not yet effective ({when.isoformat()})"
        path = list(blocks[source["block_id"]]["heading_path"]) if scope == "section" else []
        section = path[-1:]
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
            for other in units:      # a section's status covers its subsections too
                if scope == "document" or (path and list(blocks[other["block_id"]]["heading_path"][:len(path)]) == path):
                    excluded.add(other["id"])
    if not doc_status_seen:
        records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "document", "section": None,
                        "status": "not stated", "effect": "unknown", "evidence": None})
    return records, excluded
