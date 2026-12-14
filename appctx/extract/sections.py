"""Split a document into sections of about 6,000 input tokens, at unit boundaries only."""
from dataclasses import dataclass, field

TOKEN_BUDGET = 6000
CHARS_PER_TOKEN = 4
SENDABLE = {"body", "text_box", "table_cell", "footnote", "comment", "header", "footer",
            "image_ocr"}      # text read from a scanned page or a table screenshot


@dataclass
class Section:
    index: int
    artifact_id: str
    title: str
    entries: list = field(default_factory=list)      # (unit, heading_path_or_None, label)
    units: list = field(default_factory=list)
    text: str = ""
    unit_map: dict = field(default_factory=dict)     # "u1" -> unit

    def resolve(self, ref):
        """The unit a model reply cites. Tolerates 'u3', 'U3', '[u3]', '3' and surrounding punctuation; nothing else."""
        text = str(ref or "").strip().strip("[]()<>.,:;").strip().lower()
        if text.isdigit():
            text = "u" + text
        return self.unit_map.get(text)

    def render(self):
        self.units = [e[0] for e in self.entries]
        self.unit_map, lines = {}, []
        for number, (unit, heading, label) in enumerate(self.entries, 1):
            ref = f"u{number}"
            if heading is not None:
                lines.append("# " + (" > ".join(heading) if heading else "(no heading)"))
            lines.append(f"[{ref}] {label}{' '.join(unit['text'].split())}")
            self.unit_map[ref] = unit
        self.text = "\n".join(lines)
        return self


def split(section):
    """Halve a section whose model reply was cut off. Indexes stay unique: parent*1000 + 1 or 2."""
    half = len(section.entries) // 2
    if half == 0:
        return []
    out = []
    for k, part in enumerate((section.entries[:half], section.entries[half:]), 1):
        first = part[0]
        part = [(first[0], first[1] if first[1] is not None else (), first[2])] + part[1:]
        out.append(Section(section.index * 1000 + k, section.artifact_id, section.title, part).render())
    return out


def label_of(unit):
    if unit["origin"] in ("comment", "header", "footer", "footnote"):
        return f"({unit['origin']}) "
    if unit.get("header"):
        return "{" + unit["header"] + "} "
    return ""


def build_sections(ledger, budget_tokens=TOKEN_BUDGET, skip=frozenset()):
    """Sections carry the document title and heading path as context. A unit is never split."""
    artifact = ledger["artifact"]
    blocks = {b["id"]: b for b in ledger["blocks"]}
    title = next((b["original_text"].lstrip("# ").strip() for b in ledger["blocks"] if b["kind"] == "heading"),
                 artifact["filename"])
    limit = budget_tokens * CHARS_PER_TOKEN
    sections, entries, size, last_path = [], [], 0, None

    def close():
        nonlocal entries, size, last_path
        if entries:
            sections.append(Section(len(sections), artifact["artifact_id"], title, entries).render())
        entries, size, last_path = [], 0, None

    for unit in ledger["units"]:
        if unit["origin"] not in SENDABLE or unit["id"] in skip:
            continue
        cost = len(unit["text"]) + 24
        if entries and size + cost > limit:
            close()
        path = tuple(blocks[unit["block_id"]]["heading_path"])
        heading = None
        if path != last_path and unit["origin"] in ("body", "table_cell", "text_box", "image_ocr"):
            heading, last_path = path, path
        entries.append((unit, heading, label_of(unit)))
        size += cost
    close()
    return sections
