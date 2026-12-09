"""Source authority: documents are peers, but a document or section that says it is draft, superseded or
not yet effective is excluded from the merged context and listed instead."""
from datetime import date
import re

from ..extract import verify

INCLUDED = {"approved", "final", "baselined", "current", "released", "accepted", "signed off", "active"}
EXCLUDED = {"draft", "superseded", "unapproved", "obsolete", "deprecated", "withdrawn", "retired", "rejected", "not yet effective"}
STATUS_WORD = "|".join(sorted(INCLUDED | EXCLUDED, key=len, reverse=True))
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


def effect_of(status):
    status = status.lower().strip()
    if status in INCLUDED:
        return "included"
    if status in EXCLUDED:
        return "excluded"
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
        if unit["origin"] == "table_cell" and text.lower() in ("status", "document status") and number + 1 < len(units) \
                and units[number + 1].get("row") == unit.get("row") and units[number + 1]["block_id"] == unit["block_id"]:
            status, scope, source = " ".join(units[number + 1]["text"].split()), "document", units[number + 1]
        elif unit["origin"] in ("body", "header", "footer") and (m := DOC_STATUS.match(text)) and len(text) < 60:
            status, scope, source = m["s"], "document", unit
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
        if effect == "excluded":
            for other in units:
                if scope == "document" or blocks[other["block_id"]]["heading_path"][-1:] == section:
                    excluded.add(other["id"])
    if not doc_status_seen:
        records.append({"artifact_id": aid, "filename": artifact["filename"], "scope": "document", "section": None,
                        "status": "not stated", "effect": "unknown", "evidence": None})
    return records, excluded
