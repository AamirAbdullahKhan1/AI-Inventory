"""Authored identifiers such as FR-01, AI-004 or INT-01 (ported from the v4 helper)."""
import re

PATTERN = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-\d{1,5}(?:[-.]\d{1,4})?\b")
LEADING = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?\**\s*([A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-\d{1,5}(?:[-.]\d{1,4})?)\b")


def find(text):
    return PATTERN.findall(str(text))


def leading(text):
    """The authored ID a line starts with, if any."""
    match = LEADING.match(text)
    return match[1] if match else None


# "XX-01 (Essential)." / "XX-01 - Short title." / "[XX-01]." introduce the statement that follows; on their own they say nothing.
LEAD_IN = re.compile(r"^\s*(?:(?:[-*+•]|\d+[.)])\s+)?\**\s*\[?\s*[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-\d{1,5}(?:[-.]\d{1,4})?\s*\]?\**"
                     r"(?:\s*[(\[][^()\[\]]{1,40}[)\]])?(?:\s*[:\-–—]\s*(?P<title>[^.:;!?()]{1,60}))?\s*[.:]?\**$")
_STATEMENT = re.compile(r"\b(?:shall|must|should|may|might|can|will|cannot|is|are|was|were)\b", re.I)


def lead_in(text):
    """True when the text is only an identifier with an optional label or short title."""
    match = LEAD_IN.match(text)
    if not match:
        return False
    title = match["title"] or ""
    return len(title.split()) <= 7 and not _STATEMENT.search(title)


_ID = r"[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-\d{1,5}(?:[-.]\d{1,4})?"
_STATUS = r"(?i:withdrawn|deleted|removed|cancell?ed|deferred|de-?scoped|superseded|not in scope|out of scope)"
# "... statement. [XX-01]", "... statement. (XX-01)", "... statement - XX-01", "... statement [XX-01]"; a status word may sit between.
TRAILING = re.compile(rf"(?:(?:(?<=[.!?;:])|^)\s*(?:(?P<status>{_STATUS})\b[.:]?\s*)?(?:\[\s*(?P<a>{_ID})\s*\]|\(\s*(?P<b>{_ID})\s*\)|[-–—]\s*(?P<c>{_ID}))\s*\.?"
                      rf"|(?<=[a-z0-9%])\s+\[\s*(?P<d>{_ID})\s*\])\s*$")
_ONLY_STATUS = re.compile(rf"^\s*{_STATUS}\s*\.?\s*$")


def trailing(units, unit):
    """The ID written after a statement, in its own unit or the ones that follow it in the same block.
    units: id -> unit. Returns (id, status word or None, the statement without the tag, ids of the units used) or None."""
    text = unit["text"].strip()
    if _ONLY_STATUS.match(text):
        return None
    found = TRAILING.search(text)
    if found:
        body = text[:found.start()].strip()
        return (found["a"] or found["b"] or found["c"] or found["d"], found["status"], body, [unit["id"]]) if body else None
    prefix, _, last = unit["id"].rpartition(":")
    if unit.get("row") is not None or not re.fullmatch(r"s\d+", last):
        return None
    used, tail = [unit["id"]], ""
    for step in range(1, 3):
        nxt = units.get(f"{prefix}:s{int(last[1:]) + step}")
        if nxt is None:
            return None
        used.append(nxt["id"])
        tail = f"{tail} {nxt['text'].strip()}".strip()
        if _ONLY_STATUS.match(nxt["text"]):
            continue
        found = TRAILING.match(tail)
        return (found["a"] or found["b"] or found["c"], found["status"], text, used) if found else None
    return None
