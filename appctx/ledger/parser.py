"""Lossless blocks and units with exact offsets. Ported from the v4 parser, with the fixes listed in DECISIONS.md.

Contract
- artifact_id = first 20 hex characters of SHA-256(file bytes). Nothing here depends on the filename.
- block id = {artifact_id}:b{position}; unit id = {artifact_id}:b{position}:{key}, key = s{n} or r{row}c{col}.
- unit offsets index the block's original_text, end exclusive: block.original_text[start:end] == unit.text.
"""
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import json
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from . import identifiers, yamlread

PARSER_VERSION = "1.0"
MAX_UPLOAD = 25 * 1024 * 1024
ACCEPTED = {".docx": "document", ".pdf": "document", ".md": "document", ".txt": "document",
            ".mmd": "diagram", ".drawio": "diagram", ".xml": "diagram",
            ".yaml": "document", ".yml": "document", ".json": "document",
            ".png": "image", ".jpg": "image", ".svg": "image"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ZIP_MEMBERS, ZIP_EXPANDED, ZIP_MEMBER, ZIP_RATIO = 2000, 200 * 1024 * 1024, 60 * 1024 * 1024, 200
ABBREVIATIONS = {"e.g.", "i.e.", "etc.", "mr.", "mrs.", "ms.", "dr.", "prof.", "vs.", "no.", "fig.", "sec.",
                 "dept.", "approx.", "inc.", "u.s.", "u.k.", "cf."}
LIST_ITEM = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s)")
KEY_VALUE = re.compile(r"^\s*\**[A-Z][\w /&()-]{0,40}\**:\s")
TABLE_DIVIDER = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")


def artifact_id(data):
    return sha256(data).hexdigest()[:20]


def role_of(filename):
    suffix = PurePosixPath(filename.lower()).suffix
    if suffix not in ACCEPTED:
        raise ValueError(f"Unsupported file type '{suffix or filename}'. Accepted: " + ", ".join(sorted(ACCEPTED)))
    return ACCEPTED[suffix]


def sentence_spans(text):
    """Sentence offsets. Decimal points, abbreviations and authored IDs do not end a sentence."""
    start = 0
    for match in re.finditer(r"[.!?]+(?=\s|$)", text):
        end = match.end()
        prefix = text[start:end].strip()
        last = prefix.split()[-1].lower() if prefix else ""
        bare = prefix.rstrip(".")
        if match[0] == "." and (last in ABBREVIATIONS or identifiers.PATTERN.fullmatch(bare.split()[-1] if bare else "")
                                or re.fullmatch(r"\d+", bare)):
            continue
        if match[0] == "." and end < len(text) and identifiers.lead_in(prefix):
            continue                      # "XX-01 (Essential). The ..." : the lead-in belongs to the sentence it introduces
        if prefix:
            yield start + len(text[start:end]) - len(text[start:end].lstrip()), end
        start = end
    rest = text[start:]
    if rest.strip():
        yield start + len(rest) - len(rest.lstrip()), len(text.rstrip())


class Ledger:
    def __init__(self, data, filename, fmt):
        self.aid = artifact_id(data)
        self.artifact = {"artifact_id": self.aid, "filename": filename, "format": fmt, "sha256": sha256(data).hexdigest(),
                         "size": len(data), "parser_version": PARSER_VERSION, "role": role_of(filename),
                         "unread_pages": [], "regions_not_read": [], "counts": {}}
        self.blocks, self.units, self.diagrams, self.headings = [], [], [], []

    def not_read(self, kind, count, note):
        if count:
            self.artifact["regions_not_read"].append({"kind": kind, "count": count, "note": note})

    def count(self, key, value=1):
        if value:
            self.artifact["counts"][key] = self.artifact["counts"].get(key, 0) + value

    def block(self, kind, text, origin="body", split=True, **metadata):
        position = len(self.blocks)
        block = {"id": f"{self.aid}:b{position}", "position": position, "kind": kind, "original_text": text,
                 "heading_path": list(self.headings), "origin": origin, "metadata": metadata}
        self.blocks.append(block)
        if split and kind not in ("table", "code", "diagram_source"):
            unit_kind = {"heading": "heading", "list_item": "list_item"}.get(kind, "sentence")
            spans = [(0, len(text.rstrip()))] if kind == "heading" else list(sentence_spans(text))
            for index, (start, end) in enumerate(spans):
                if start < end:
                    self.unit(block, f"s{index}", unit_kind, start, end)
        return block

    def unit(self, block, key, kind, start, end, **extra):
        text = block["original_text"][start:end]
        unit = {"id": f"{block['id']}:{key}", "block_id": block["id"], "kind": kind, "start": start, "end": end,
                "text": text, "origin": extra.pop("origin", block["origin"]), **extra}
        self.units.append(unit)
        return unit

    def heading(self, text, label, level, **metadata):
        self.headings[:] = self.headings[:max(0, level - 1)] + [label.strip()]
        return self.block("heading", text, level=level, **metadata)

    def table(self, text, cells, header_rows, **metadata):
        """cells: (row, column, start, end). Header cell text is copied onto each body cell for display."""
        block = self.block("table", text, header_rows=list(header_rows), **metadata)
        headers = {column: text[start:end] for row, column, start, end in cells if row in header_rows}
        self.count("tables_found")
        for row, column, start, end in cells:
            if start < end:
                extra = {"row": row, "column": column, "origin": "table_cell"}
                if row not in header_rows and headers.get(column):
                    extra["header"] = headers[column].strip()
                self.unit(block, f"r{row}c{column}", "cell", start, end, **extra)
        return block

    def result(self):
        return {"artifact": self.artifact, "blocks": self.blocks, "units": self.units, "supplied_diagrams": self.diagrams}


# ---- DOCX ------------------------------------------------------------------------------------------------------
REVISIONS = {"ins", "del", "moveFrom", "moveTo", "pPrChange", "rPrChange", "tblPrChange", "trPrChange", "tcPrChange",
             "sectPrChange", "cellIns", "cellDel", "cellMerge", "numberingChange", "tblGridChange"}
ACCEPTED_REVISIONS = {"ins", "moveTo"}      # The body reads as if tracked changes were accepted.
REMOVED = REVISIONS - ACCEPTED_REVISIONS
PARTS = ((re.compile(r"word/header\d*\.xml"), "header"), (re.compile(r"word/footer\d*\.xml"), "footer"),
         (re.compile(r"word/footnotes\.xml"), "footnote"), (re.compile(r"word/endnotes\.xml"), "footnote"),
         (re.compile(r"word/comments\.xml"), "comment"))


def safe_zip(data):
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile as error:
        raise ValueError("The file is not a readable DOCX (zip) archive.") from error
    infos = archive.infolist()
    if len(infos) > ZIP_MEMBERS or len(infos) != len({item.filename for item in infos}):
        raise ValueError("DOCX archive has too many or duplicate members.")
    if sum(item.file_size for item in infos) > ZIP_EXPANDED:
        raise ValueError("DOCX archive expands beyond the size limit.")
    for item in infos:
        name = item.filename.replace("\\", "/")
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in PurePosixPath(name).parts:
            raise ValueError("DOCX archive contains an unsafe path.")
        if item.file_size > ZIP_MEMBER or item.file_size > ZIP_RATIO * max(1, item.compress_size):
            raise ValueError("DOCX archive member exceeds the size or compression-ratio limit.")
        if "vbaproject" in name.casefold():
            raise ValueError("Macro-enabled Word documents are not supported.")
    return archive


def xml_part(archive, name):
    raw = archive.read(name)
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("DOCX parts with DTDs or entities are refused.")
    return ET.fromstring(raw)


def on(node):
    return node is not None and node.get(W + "val", "true").lower() not in {"0", "false", "off"}


def hidden(run, styles, paragraph_style):
    props = run.find(W + "rPr")
    direct = [] if props is None else [props.find(W + "vanish"), props.find(W + "webHidden")]
    if any(flag is not None for flag in direct):
        return any(on(flag) for flag in direct)
    style = run.find(W + "rPr/" + W + "rStyle")
    for style_id in (style.get(W + "val") if style is not None else None, paragraph_style):
        current, seen = style_id, set()
        while current in styles and current not in seen:
            seen.add(current)
            flags = [styles[current].find(W + "rPr/" + W + "vanish"), styles[current].find(W + "rPr/" + W + "webHidden")]
            if any(flag is not None for flag in flags):
                if any(on(flag) for flag in flags):
                    return True
                break
            parent = styles[current].find(W + "basedOn")
            current = parent.get(W + "val") if parent is not None else None
    return False


def word_text(node, styles, counts=None):
    """Visible text with tracked changes accepted. Text boxes are read separately as their own blocks."""
    def collect(el, paragraph_style):
        local = el.tag.removeprefix(W)
        if local in REMOVED or local == "txbxContent":
            return ""
        if local == "p":
            style = el.find(W + "pPr/" + W + "pStyle")
            paragraph_style = style.get(W + "val") if style is not None else None
        if local == "r" and hidden(el, styles, paragraph_style):
            if counts is not None:
                counts["hidden"] = counts.get("hidden", 0) + 1
            return ""
        if local == "t":
            return el.text or ""
        if local in {"tab", "br", "cr"}:
            return "\t" if local == "tab" else "\n"
        return "".join(collect(child, paragraph_style) for child in el)
    return collect(node, None)


def plain_text(node):
    return "".join((leaf.text or "") if leaf.tag in (W + "t", W + "delText") else "\n" if leaf.tag in (W + "br", W + "cr")
                   else "\t" if leaf.tag == W + "tab" else "" for leaf in node.iter())


def tracked(paragraph):
    changes = []
    for node in paragraph.iter():
        local = node.tag.removeprefix(W)
        if local in ("ins", "del", "moveTo", "moveFrom"):
            text = plain_text(node)
            if text:
                changes.append({"type": {"ins": "insertion", "moveTo": "insertion", "del": "deletion",
                                         "moveFrom": "deletion"}[local], "text": text,
                                "author": node.get(W + "author"), "date": node.get(W + "date")})
    return changes


def body_elements(container):
    """Paragraphs and tables in reading order, unwrapping block-level content controls."""
    for element in container:
        if element.tag == W + "sdt":
            content = element.find(W + "sdtContent")
            if content is not None:
                yield from body_elements(content)
        elif element.tag in (W + "p", W + "tbl"):
            yield element


def unwrap(container, tag):
    """Children with this tag, including those wrapped in row- or cell-level content controls."""
    for element in container:
        if element.tag == tag:
            yield element
        elif element.tag == W + "sdt" and (content := element.find(W + "sdtContent")) is not None:
            yield from unwrap(content, tag)


def docx(data, ledger):
    archive = safe_zip(data)
    with archive:
        names = archive.namelist()
        if "word/document.xml" not in names:
            raise ValueError("DOCX has no word/document.xml.")
        document = xml_part(archive, "word/document.xml")
        styles = {}
        if "word/styles.xml" in names:
            styles = {item.get(W + "styleId"): item for item in xml_part(archive, "word/styles.xml").findall(W + "style")}
        extra = [(name, kind, xml_part(archive, name)) for name in sorted(names)
                 for pattern, kind in PARTS if pattern.fullmatch(name)]
    body = document.find(W + "body")
    if body is None:
        raise ValueError("DOCX body was not found.")
    counts = {}
    ledger.count("tracked_insertions_included", sum(1 for _ in body.iter(W + "ins")) + sum(1 for _ in body.iter(W + "moveTo")))
    ledger.count("tracked_deletions_excluded", sum(1 for _ in body.iter(W + "del")) + sum(1 for _ in body.iter(W + "moveFrom")))
    ledger.count("content_controls_read", sum(1 for _ in body.iter(W + "sdt")))
    images = sum(1 for drawing in body.iter(W + "drawing") if not any(True for _ in drawing.iter(W + "txbxContent")))
    ledger.not_read("image", images + sum(1 for _ in body.iter(W + "pict")
                                          if not any(True for _ in _.iter(W + "txbxContent"))), "images are not read")
    ledger.not_read("embedded_object", sum(1 for _ in body.iter(W + "object")), "embedded objects are not read")
    for element in body_elements(body):
        if element.tag == W + "p":
            paragraph(element, ledger, styles, counts)
        else:
            word_table(element, ledger, styles, counts)
    ledger.not_read("hidden_text", counts.get("hidden", 0), "hidden text runs are excluded")
    for part, kind, xml in extra:
        items = [item for item in xml if item.tag in (W + "comment", W + "footnote", W + "endnote")] or [xml]
        for item in items:
            if item.get(W + "type") in ("separator", "continuationSeparator"):
                continue
            text = "\n".join(t for t in (word_text(p, styles) for p in item.iter(W + "p")) if t.strip())
            if text.strip():
                ledger.block(kind, text, origin=kind, part=part, author=item.get(W + "author"),
                             comment_id=item.get(W + "id") if kind == "comment" else None)


def paragraph(element, ledger, styles, counts):
    text = word_text(element, styles, counts)
    style_node = element.find(W + "pPr/" + W + "pStyle")
    style = style_node.get(W + "val", "") if style_node is not None else ""
    head = re.fullmatch(r"heading\s*(\d+)|title", style, re.I)
    meta = {}
    if changes := tracked(element):
        meta["tracked_changes"] = changes
    if text.strip():
        if head:
            ledger.heading(text, text, int(head[1] or 1), **meta)
        else:
            kind = "list_item" if element.find(W + "pPr/" + W + "numPr") is not None else "paragraph"
            ledger.block(kind, text, **meta)
    # Text boxes are body-adjacent: read after the paragraph that anchors them, flagged by origin.
    for box in element.iter(W + "txbxContent"):
        ledger.count("text_boxes_read")
        for inner in box.iter(W + "p"):
            inner_text = word_text(inner, styles, counts)
            if inner_text.strip():
                ledger.block("paragraph", inner_text, origin="text_box")


def word_table(table, ledger, styles, counts):
    pieces, cells, headers, nested, offset = [], [], [], [], 0
    for row, tr in enumerate(unwrap(table, W + "tr")):
        if row:
            pieces.append("\n")
            offset += 1
        if tr.find(W + "trPr/" + W + "tblHeader") is not None:
            headers.append(row)
        column = 0
        for physical, tc in enumerate(unwrap(tr, W + "tc")):
            if physical:
                pieces.append("\t")
                offset += 1
            parts = list(body_elements(tc))
            nested.extend(part for part in parts if part.tag == W + "tbl")
            value = "\n".join(word_text(p, styles, counts) for p in parts if p.tag == W + "p")
            span = tc.find(W + "tcPr/" + W + "gridSpan")
            width = int(span.get(W + "val", "1")) if span is not None else 1
            pieces.append(value)
            cells.append((row, column, offset, offset + len(value)))
            offset += len(value)
            column += max(1, min(width, 1000))
    parent = ledger.table("".join(pieces), cells, headers or [0])
    for inner in nested:
        ledger.count("nested_tables_read")
        child = word_table(inner, ledger, styles, counts)
        child["metadata"]["nested_in"] = parent["id"]
    return parent


# ---- Markdown and text -----------------------------------------------------------------------------------------
def markdown_cells(line, offset):
    dividers = [match.start() for match in re.finditer(r"(?<!\\)\|", line)]
    edges = [-1, *dividers, len(line)]
    cells = []
    for a, b in zip(edges, edges[1:]):
        value = line[a + 1:b]
        if not value.strip() and (a == -1 or b == len(line)):
            continue
        left = a + 1 + len(value) - len(value.lstrip())
        right = b - (len(value) - len(value.rstrip()))
        cells.append((offset + left, offset + max(left, right)))
    return cells


def ends_paragraph(line, markdown):
    """A blank line, heading, list marker, table row, field line or authored-ID line starts something new."""
    if not line.strip():
        return True
    if markdown and (re.match(r"^\s{0,3}#{1,6}\s", line) or line.lstrip().startswith(("|", "```", "~~~", ">"))):
        return True
    return bool(LIST_ITEM.match(line) or KEY_VALUE.match(line) or identifiers.leading(line))


def text_blocks(text, ledger, markdown):
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip("\r\n")
        i += 1
        if not line.strip():
            continue
        fence = re.match(r"^\s*(```|~~~)\s*([\w-]*)", line) if markdown else None
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line) if markdown else None
        if fence:
            body, closed = "", False
            while i < len(lines):
                if lines[i].strip().startswith(fence[1]):
                    i += 1
                    closed = True
                    break
                body += lines[i]
                i += 1
            if fence[2].lower() == "mermaid":
                block = ledger.block("diagram_source", body, split=False, language="mermaid")
                ledger.diagrams.append({"format": "mermaid", "text": body, "block_id": block["id"]})
            else:
                ledger.block("code", body, split=False, language=fence[2] or None)
                ledger.not_read("code_block", 1, "fenced code blocks are not analysed")
            if not closed:
                ledger.artifact.setdefault("notes", []).append("A fenced block was not closed; it runs to the end.")
        elif heading:
            ledger.heading(line, heading[2], len(heading[1]))
        elif markdown and "|" in line and i < len(lines) and TABLE_DIVIDER.match(lines[i].rstrip("\r\n")):
            original = raw + lines[i]
            i += 1
            cells = [(0, column, a, b) for column, (a, b) in enumerate(markdown_cells(line, 0))]
            row = 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                cells.extend((row, column, a, b) for column, (a, b) in
                             enumerate(markdown_cells(lines[i].rstrip("\r\n"), len(original))))
                original += lines[i]
                row += 1
                i += 1
            ledger.table(original.rstrip("\r\n"), cells, [0])
        else:
            kind = "list_item" if LIST_ITEM.match(line) else "paragraph"
            block_text = raw
            while i < len(lines):
                nxt = lines[i].rstrip("\r\n")
                if ends_paragraph(nxt, markdown) and not (kind == "list_item" and nxt[:1] in (" ", "\t") and nxt.strip()
                                                         and not LIST_ITEM.match(nxt)):
                    break
                block_text += lines[i]
                i += 1
            ledger.block(kind, block_text.rstrip("\r\n"))


# ---- PDF -------------------------------------------------------------------------------------------------------
def pdf(data, ledger):
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise ValueError("PDF input is disabled: the pypdf package is not installed.") from error
    reader = PdfReader(BytesIO(data))
    ledger.artifact["page_count"] = len(reader.pages)
    try:
        from .pdflayout import document_base
        base = document_base(reader.pages)
    except Exception:
        base = 10.0
    for number, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except (ValueError, KeyError, TypeError):
            text = ""
        if len(text.strip()) < 20:
            ledger.artifact["unread_pages"].append({"page": number, "note": "almost no text layer (probably scanned); OCR is not enabled"})
            continue
        before = len(ledger.blocks), len(ledger.units), list(ledger.headings)
        try:
            from .pdflayout import page_to_blocks
            if page_to_blocks(page, number, ledger, float(page.mediabox.height), base):
                continue
        except Exception:        # layout analysis is best effort: fall back to plain text chunks for this page
            pass
        del ledger.blocks[before[0]:], ledger.units[before[1]:]
        ledger.headings[:] = before[2]
        for chunk in re.split(r"\n\s*\n", text):
            if chunk.strip():
                pdf_chunk(chunk.strip("\n"), ledger, number)


def pdf_chunk(chunk, ledger, page):
    lines = chunk.split("\n")
    columns = [re.split(r"\t| {2,}", line.strip()) for line in lines]
    if len(lines) >= 2 and all(len(row) >= 2 for row in columns) and len({len(row) for row in columns}) == 1:
        cells, offset = [], 0
        for row, line in enumerate(lines):
            for column, match in enumerate(re.finditer(r"\S+(?: \S+)*", line)):
                cells.append((row, column, offset + match.start(), offset + match.end()))
            offset += len(line) + 1
        ledger.table(chunk, cells, [0], page=page)
    elif re.match(r"^\d+(?:\.\d+)*\s+\S", chunk) and len(chunk) < 120 and "\n" not in chunk:
        ledger.heading(chunk, chunk, chunk.split()[0].count(".") + 1, page=page)
    else:
        ledger.block("list_item" if LIST_ITEM.match(chunk) else "paragraph", chunk, page=page)


# ---- Diagram and image files -----------------------------------------------------------------------------------
def specification(text, ledger):
    """API specifications, infrastructure files and software bills of materials are kept line by line and read by rule;
    any other YAML or JSON is read as text."""
    from ..extract import infra
    role = None
    try:
        if text.lstrip().startswith(("{", "[")) and max(map(len, text.split("\n"))) > 400:
            text = json.dumps(json.loads(text), indent=1, ensure_ascii=False)      # one long line: facts need a line each
        trees = yamlread.documents(text)
        if len(trees) == 1 and yamlread.is_api_spec(trees[0]):
            role = "api_spec"
        else:
            kind = infra.detect(trees)
            role = "sbom" if kind in ("cyclonedx", "spdx") else "iac" if kind else None
    except ValueError as error:
        ledger.not_read("specification", 1, f"not readable as YAML or JSON: {error}")
    if not role:
        text_blocks(text, ledger, False)
        return
    ledger.artifact["role"] = role
    for number, line in enumerate(text.expandtabs(2).split("\n"), 1):
        if line.strip():
            block = ledger.block("paragraph", line.rstrip(), split=False, line=number)
            ledger.unit(block, "s0", "sentence", 0, len(block["original_text"]))


def parse(data, filename):
    """Parse uploaded bytes. Never resolves external relationships, never executes anything."""
    if len(data) > MAX_UPLOAD:
        raise ValueError("Files are limited to 25 MiB.")
    if not data:
        raise ValueError("The file is empty.")
    suffix = PurePosixPath(filename.lower()).suffix
    role = role_of(filename)
    ledger = Ledger(data, filename, suffix.lstrip("."))
    if suffix == ".docx":
        docx(data, ledger)
    elif suffix in (".md", ".txt"):
        text_blocks(data.decode("utf-8-sig"), ledger, suffix == ".md")
    elif suffix in (".yaml", ".yml", ".json"):
        specification(data.decode("utf-8-sig"), ledger)
    elif suffix == ".pdf":
        pdf(data, ledger)
    elif suffix == ".mmd":
        ledger.diagrams.append({"format": "mermaid", "text": data.decode("utf-8-sig"), "block_id": None})
    elif suffix in (".drawio", ".xml"):
        ledger.diagrams.append({"format": "drawio", "text": data.decode("utf-8-sig"), "block_id": None})
    elif role == "image":
        ledger.not_read("image", 1, "uploaded, not parsed: image diagrams are not read in v1")
    return ledger.result()
