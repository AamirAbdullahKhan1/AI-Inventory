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
