"""Code builds all evidence. The model supplies unit references and quotes; code finds them and computes offsets."""
from hashlib import sha256
import re

MIN_VALUE = 3


class Index:
    """Blocks and units of one or more ledgers, by id."""
    def __init__(self, ledgers):
        self.blocks, self.units, self.artifacts, self.diagram_labels = {}, {}, {}, {}
        for ledger in ledgers:
            from ..diagrams.parse import parse as parse_diagram
            for supplied in ledger.get("supplied_diagrams", []):
                parsed = parse_diagram(supplied)
                aid = ledger["artifact"]["artifact_id"]
                self.diagram_labels.update({(aid, n["id"]): n["label"] for n in parsed["nodes"]})
                self.diagram_labels.update({(aid, e["id"]): e["label"] or "(unlabelled connector)" for e in parsed["edges"]})
            self.artifacts[ledger["artifact"]["artifact_id"]] = ledger["artifact"]
            self.blocks.update({b["id"]: b for b in ledger["blocks"]})
            self.units.update({u["id"]: u for u in ledger["units"]})

    def artifact_of(self, unit_id):
        return unit_id.split(":", 1)[0]


def squash(text):
    return " ".join(str(text).split()).casefold()


def locate(unit, quote):
    """Offsets (in the block's original_text) of quote inside the unit. Whitespace may differ, nothing else may."""
    quote = quote.strip()
    if not quote:
        return None
    found = _locate(unit, quote)
    if found is None:
        # The prompt shows a table cell as "{Header} text" and a comment as "(comment) text"; a model that copies the label along
        # with the text still quoted a real span. Drop the label and require the rest to appear exactly.
        stripped = LABEL.sub("", quote, count=1).strip()
        if stripped and stripped != quote:
            found = _locate(unit, stripped)
    return found


LABEL = re.compile(r"^(?:\{[^{}\n]{1,60}\}|\((?:comment|header|footer|footnote)\))\s*")


def _locate(unit, quote):
    at = unit["text"].find(quote)
    if at >= 0:
        return unit["start"] + at, unit["start"] + at + len(quote)
    pattern = r"\s+".join(re.escape(part) for part in quote.split())
    match = re.search(pattern, unit["text"])
    return (unit["start"] + match.start(), unit["start"] + match.end()) if match else None


def locate_name(unit, name):
    """A name must be a verbatim span of the unit (case may differ). Returns (start, end) or None."""
    name = name.strip()
    if len(name) < 2:
        return None
    if name.isupper() and " " not in name and len(name) <= 8:      # an acronym: whole word, exact case ("CO" is not inside "Coordinates")
        match = re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", unit["text"])
        return (unit["start"] + match.start(), unit["start"] + match.end()) if match else None
    at = unit["text"].find(name)
    if at < 0:
        match = re.search(r"\s+".join(re.escape(part) for part in name.split()), unit["text"], re.I)
        if not match:
            return None
        at, length = match.start(), match.end() - match.start()
    else:
        length = len(name)
    return unit["start"] + at, unit["start"] + at + length


def evidence(index, unit, start, end):
    block = index.blocks[unit["block_id"]]
    return {"type": "document", "artifact_id": index.artifact_of(unit["id"]), "unit_id": unit["id"],
            "block_id": block["id"], "start": start, "end": end, "quote": block["original_text"][start:end]}


def unit_evidence(index, unit, quote=None):
    """Evidence for a quote inside the unit, or for the whole unit when quote is None. None if the quote is absent."""
    if quote is None:
        return evidence(index, unit, unit["start"], unit["end"])
    found = locate(unit, quote)
    return evidence(index, unit, *found) if found else None


def value_in_quote(value, quote):
    """A stated free-text value must appear in its quote after whitespace and case normalisation."""
    clean = squash(value)
    return clean in squash(quote) and (len(clean) >= MIN_VALUE or clean == squash(quote))


def check_evidence(index, point):
    """Exact check used by selfcheck and the verifier: original_text[start:end] == quote, offsets in range."""
    block = index.blocks.get(point.get("block_id"))
    unit = index.units.get(point.get("unit_id"))
    if block is None or unit is None:
        return "unknown block or unit"
    if unit["block_id"] != block["id"]:
        return "unit does not belong to the block"
    text = block["original_text"]
    start, end = point.get("start"), point.get("end")
    if not (isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text)):
        return "offsets out of range"
    if text[start:end] != point.get("quote"):
        return "quote does not match the source text at the recorded offsets"
    if not (unit["start"] <= start and end <= unit["end"]):
        return "quote lies outside its unit"
    return None


def fingerprint(points):
    """Identifies what was quoted, not where: ids and offsets may move between revisions, the words may not."""
    packed = "|".join(sorted(squash(p.get("quote") if p.get("quote") is not None else p.get("label", "")) for p in points))
    return sha256(packed.encode("utf-8")).hexdigest()[:16]
