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
