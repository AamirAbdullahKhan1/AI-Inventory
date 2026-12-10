"""One glossary for the whole application, built by rules from every document before entities are resolved.

A line of the glossary pairs a term with what it means: an abbreviation and its full name ("Order Routing Service (ORS)",
"ORS (Order Routing Service)", a Term/Meaning table, "ORS = Order Routing Service"), or a name and an older or other name
("Route Desk (formerly Dispatch Board)", "also known as"). Every line carries the exact words it came from. Resolution uses it
so that an abbreviation, or an old name, used alone is the same entity as the full or current name."""
import re

from ..core import ids
from ..extract import verify
from ..extract.tables import config as table_config, norm

SHORT = r"[A-Z][A-Za-z0-9&]{0,2}[A-Z0-9&][A-Za-z0-9&]{0,5}"       # ORS, EDI, B2B, IdP, SaaS (two to eight characters, two capitals)
STOP = {"of", "and", "for", "the", "to", "in", "on", "a", "an", "&", "-", "/"}
WORD = r"[A-Z0-9][\w&'’./-]*"
FULL_THEN_SHORT = re.compile(rf"(?P<full>(?:{WORD}|of|and|for|the|to|in|on|&)(?:[ -]+(?:{WORD}|of|and|for|the|to|in|on|&)){{0,9}})"
                             rf"\s*\(\s*(?P<short>{SHORT})s?\s*\)")
SHORT_THEN_FULL = re.compile(rf"(?<![\w-])(?P<short>{SHORT})\s*\(\s*(?P<full>[A-Z][^()]{{3,80}}?)\s*\)")
DEFINITION = re.compile(rf"^\W*(?P<short>{SHORT})\s*(?:=|:|–|—|\bmeans\b|\bstands for\b)\s*(?P<full>[A-Z][\w&/'’ -]{{2,80}}?)\s*\.?\s*$")
NAME = r"[A-Z][\w&-]*(?:\s+(?:of|and|for|the|&)?\s*[A-Z][\w&-]*){0,5}"
OTHER_NAME = re.compile(rf"(?P<name>{NAME})\s*(?:,|\(|–|—|-)?\s*(?P<how>formerly|previously|also known as|a\.?k\.?a\.?)\s+"
                        rf"(?:called\s+|named\s+|known as\s+)?(?:the\s+)?[\"“']?(?P<alias>{NAME})[\"”']?")


def initials(words):
    return "".join(w[0] for w in words if w.casefold() not in STOP).upper()


def letters(short):
    return re.sub(r"[^A-Za-z0-9]", "", short).upper()


def full_for(short, words):
    """The shortest run of trailing words whose initials spell the abbreviation, or None. 'the Order Routing Service' -> ORS."""
    target = letters(short)
    for size in range(2, min(len(words), 12) + 1):
        tail = words[-size:]
        if tail[0].casefold() in STOP:
            continue
        # a word may give more than one letter of the abbreviation ("FreightLink Gateway" -> FLG)
        humps = "".join(re.sub(r"[^A-Z0-9]", "", w) if re.search(r"[a-z][A-Z]", w) else w[0].upper()
                        for w in tail if w.casefold() not in STOP)
        if target in (initials(tail), humps):
            return tail
    return None


def entry(index, unit, kind, term, meaning, start, end):
    term, meaning = term.strip(" .,;:"), meaning.strip(" .,;:")
    if not term or not meaning or ids.normalise(term) == ids.normalise(meaning):
        return None
    return {"id": ids.stable_id("t", kind, ids.normalise(term), ids.normalise(meaning)), "kind": kind, "term": term,
            "meaning": meaning, "evidence": [verify.evidence(index, unit, unit["start"] + start, unit["start"] + end)]}


def from_prose(index, unit):
    text, out = unit["text"], []
    for match in FULL_THEN_SHORT.finditer(text):
        words = match["full"].split()
        tail = full_for(match["short"], words)
        if tail:
            full = " ".join(tail)
            begin = match.start("full") + match["full"].rfind(full) if full in match["full"] else match.start("full")
            out.append(entry(index, unit, "abbreviation", match["short"], full, begin, match.end()))
    for match in SHORT_THEN_FULL.finditer(text):
        words = match["full"].split()
        if full_for(match["short"], words) == words:
            out.append(entry(index, unit, "abbreviation", match["short"], match["full"], match.start(), match.end()))
    match = DEFINITION.match(text)
    if match and unit.get("row") is None:
        out.append(entry(index, unit, "abbreviation", match["short"], match["full"], match.start("short"), match.end("full")))
    for match in OTHER_NAME.finditer(text):
        kind = "former_name" if match["how"].lower() in ("formerly", "previously") else "other_name"
        name = re.sub(r"^(?:The|A|An)\s+", "", match["name"])          # sentence-initial article, not part of the name
        out.append(entry(index, unit, kind, match["alias"], name, match.start(), match.end()))
    return out


def from_tables(index, ledger):
    """A table whose header names a term column and a meaning column (any other columns are ignored)."""
    headers = table_config().get("glossary_headers", {})
    terms, meanings = {norm(h) for h in headers.get("term", [])}, {norm(h) for h in headers.get("meaning", [])}
    cells, header_row = {}, {}
    for unit in ledger["units"]:
        if unit.get("row") is not None:
            cells.setdefault(unit["block_id"], {}).setdefault((unit["row"], unit.get("column") or 0), []).append(unit)
    blocks = {b["id"]: b for b in ledger["blocks"]}
    out = []
    for block_id, grid in cells.items():
        rows = sorted({r for r, _ in grid})
        head = (blocks[block_id]["metadata"].get("header_rows") or [rows[0]])[0]
        labels = {c: norm(" ".join(u["text"] for u in units)) for (r, c), units in grid.items() if r == head}
        term_col = next((c for c, l in sorted(labels.items()) if l in terms), None)
        meaning_col = next((c for c, l in sorted(labels.items()) if l in meanings and c != term_col), None)
        if term_col is None or meaning_col is None:
            continue
        for row in rows:
            if row == head or (row, term_col) not in grid or (row, meaning_col) not in grid:
                continue
            term_unit, meaning_units = grid[(row, term_col)][0], grid[(row, meaning_col)]
            meaning = " ".join(u["text"] for u in meaning_units).strip()
            term = term_unit["text"].strip()
            if not term or not meaning or len(term) > 60:
                continue
            made = entry(index, term_unit, "abbreviation" if re.fullmatch(SHORT, term) else "definition", term,
                         meaning.split(".")[0] if re.fullmatch(SHORT, term) else meaning, 0, len(term_unit["text"]))
            if made:
                made["evidence"].append(verify.evidence(index, meaning_units[0], meaning_units[0]["start"], meaning_units[-1]["end"]))
                out.append(made)
    return out


def build(ledgers, index):
    """Every glossary line of every document, the same line from several documents merged (its evidence kept from each)."""
    lines = {}
    for ledger in ledgers:
        found = from_tables(index, ledger)
        for unit in ledger["units"]:
            if unit.get("row") is None or unit.get("column") is not None:
                found += from_prose(index, unit)
        for line in found:
            if line is None:
                continue
            kept = lines.setdefault(line["id"], line)
            if kept is not line:
                kept["evidence"] += [e for e in line["evidence"] if e not in kept["evidence"]]
    return sorted(lines.values(), key=lambda l: (l["term"].casefold(), l["kind"]))


def names(glossary):
    """term -> the name it stands for (abbreviations and older names only; a definition explains, it does not rename)."""
    return [(line["term"], line["meaning"], line) for line in glossary if line["kind"] in ("abbreviation", "former_name", "other_name")]
