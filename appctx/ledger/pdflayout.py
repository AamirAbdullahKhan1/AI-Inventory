"""PDF page -> blocks, from text positions and fonts (pypdf visitor). Headings, paragraphs, list items and simple tables.

Nothing here knows any particular document: structure comes from font size, boldness, vertical spacing and column alignment.
Block text is synthesised from the page text (lines joined by newlines, table cells joined by ' | '), so offsets are exact for it.
"""
from collections import Counter
from statistics import median
import re

MARKER = re.compile(r"^(?:[-•*·]|\d{1,3}[.)])\s+\S")
NUMBERED = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+\S")
COLUMN_GAP = 1.6        # a horizontal gap of this many font sizes starts a new column
ROW_TOLERANCE = 2.0


def collect(page):
    """Text runs with position, size and boldness."""
    runs = []

    def visitor(text, cm, tm, font_dict, font_size):
        if text and text.strip():
            cm = cm or [1, 0, 0, 1, 0, 0]
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            font = str((font_dict or {}).get("/BaseFont", ""))
            runs.append({"x": x, "y": y, "size": float(font_size or 10), "bold": "bold" in font.lower() or "black" in font.lower(), "text": text})
    page.extract_text(visitor_text=visitor)
    return runs


def lines_of(runs):
    """Group runs into lines by y, then merge close runs in a line into columns."""
    runs = sorted(runs, key=lambda r: (-r["y"], r["x"]))
    rows = []
    for run in runs:
        if rows and abs(rows[-1][0]["y"] - run["y"]) <= ROW_TOLERANCE:
            rows[-1].append(run)
        else:
            rows.append([run])
    lines = []
    for row in rows:
        row.sort(key=lambda r: r["x"])
        cells = []
        for run in row:
            if cells:
                prev = cells[-1]
                gap = run["x"] - (prev["x"] + prev["width"])
                if gap < COLUMN_GAP * prev["size"]:
                    joiner = "" if prev["text"].endswith(" ") or run["text"].startswith(" ") else " "
                    prev["text"] += joiner + run["text"]
                    prev["width"] = run["x"] + len(run["text"]) * run["size"] * 0.5 - prev["x"]
                    prev["bold"] = prev["bold"] and run["bold"]
                    prev["parts"].append((run["x"], run["text"]))
                    continue
            cells.append({"x": run["x"], "size": run["size"], "bold": run["bold"], "text": run["text"],
                          "width": len(run["text"]) * run["size"] * 0.5, "parts": [(run["x"], run["text"])]})
        for cell in cells:
            cell["text"] = " ".join(cell["text"].split())
        lines.append({"y": row[0]["y"], "cells": [c for c in cells if c["text"]], "size": max(r["size"] for r in row),
                      "bold": all(r["bold"] for r in row)})
    return [l for l in lines if l["cells"]]


def document_base(pages):
    """The body font size of the whole document: the size with the most characters, middle-sized pages ignored if tiny."""
    counts = Counter()
    for page in pages:
        for run in collect(page):
            counts[round(run["size"], 1)] += len(run["text"].strip())
    return counts.most_common(1)[0][0] if counts else 10.0


def split_page(lines, height, common):
    """(header lines, body lines, footer lines). Small text at the page edges is running header or footer."""
    head, foot, body = [], [], []
    for line in lines:
        edge = line["y"] > height - 0.08 * height or line["y"] < 0.08 * height
        if edge and line["size"] < common * 0.95:
            (head if line["y"] > height / 2 else foot).append(line)
        else:
            body.append(line)
    sizes = Counter()
    for line in body:
        sizes[round(line["size"], 1)] += sum(len(c["text"]) for c in line["cells"])
    return head, body, foot, (sizes.most_common(1)[0][0] if sizes else common)


def heading_sizes(body, base):
    return sorted({round(l["size"], 1) for l in body if l["size"] >= base * 1.15 or (l["bold"] and l["size"] >= base * 0.95)}, reverse=True)


def is_heading(line, base):
    if len(line["cells"]) != 1:
        return False
    text = line["cells"][0]["text"]
    if len(text) > 130 or MARKER.match(text) and not NUMBERED.match(text):
        return False
    big = line["size"] >= base * 1.15
    bold = line["bold"] and line["size"] >= base * 0.95 and not text.endswith((".", ",", ";"))
    return big or bold or (NUMBERED.match(text) and line["bold"])


def heading_level(line, sizes):
    text = line["cells"][0]["text"]
    level = sizes.index(round(line["size"], 1)) + 1 if round(line["size"], 1) in sizes else len(sizes) + 1
    match = NUMBERED.match(text)
    if match:
        label = text.split()[0].rstrip(".)")
        level = max(level, 1 + label.count(".") + (1 if sizes and level == 1 and label.count(".") == 0 and len(sizes) > 1 else 0))
    return level


def columns_of(rows):
    xs = sorted(c["x"] for row in rows for c in row["cells"])
    cols = []
    for x in xs:
        if not cols or x - cols[-1][-1] > 3:
            cols.append([x])
        else:
            cols[-1].append(x)
    return [min(c) for c in cols]


def column_index(columns, x):
    chosen = 0
    for index, start in enumerate(columns):
        if x >= start - 3:
            chosen = index
    return chosen


def continues(header, line):
    """True when a line looks like the next row of a table with this header: several cells, the first and at least one other
    starting where header columns start."""
    starts = [c["x"] for c in header["cells"]]
    xs = [x for c in line["cells"] for x, _ in c.get("parts") or [(c["x"], c["text"])]]
    return len(xs) >= 2 and abs(xs[0] - starts[0]) <= 2 and sum(1 for x in xs[1:] if any(abs(x - s) <= 2 for s in starts[1:])) >= 1


def build_table(lines, start):
    """Consecutive multi-column lines (plus wrapped continuation lines) form a table. Returns (rows, next index)."""
    rows, i = [], start
    while i < len(lines):
        line = lines[i]
        # Nothing in the first column, close under a row: the wrapped text of that row's cells, however many columns wrap.
        wrapped = bool(rows) and line["cells"][0]["x"] > rows[0]["cells"][0]["x"] + 5 \
            and rows[-1].get("last_y", rows[-1]["y"]) - line["y"] < 1.75 * line["size"]
        if wrapped:
            rows[-1].setdefault("extra", []).extend(line["cells"])
            rows[-1]["last_y"] = line["y"]
        elif len(line["cells"]) >= 2:
            rows.append({"cells": list(line["cells"]), "bold": line["bold"], "y": line["y"]})
        elif rows and line["cells"][0]["x"] > rows[0]["cells"][0]["x"] + 5 and rows[-1].get("last_y", rows[-1]["y"]) - line["y"] < 20:
            rows[-1].setdefault("extra", []).append(line["cells"][0])      # a wrapped cell continues the row above
            rows[-1]["last_y"] = line["y"]
        else:
            break
        i += 1
    return rows, i


def split_at_columns(cell, starts):
    """Text widths are estimated, so a long cell can swallow its neighbour. A run that starts exactly where a header column
    starts is that column's text: split there."""
    pieces = []
    for x, text in cell.get("parts") or []:
        if not pieces or any(abs(x - s) <= 2 and s > pieces[-1]["x"] + 2 for s in starts):
            pieces.append({"x": x, "texts": [text]})
        else:
            pieces[-1]["texts"].append(text)
    if len(pieces) < 2:
        return [cell]
    return [{"x": p["x"], "text": " ".join(" ".join(p["texts"]).split())} for p in pieces]


def table_text(rows):
    """(text, cells, header_rows) with exact offsets into the synthesised text."""
    columns = columns_of([{"cells": r["cells"]} for r in rows])
    text, cells, offset = "", [], 0
    for row_number, row in enumerate(rows):
        values = [""] * len(columns)
        starts = [c["x"] for c in rows[0]["cells"]]
        for cell in [piece for merged in row["cells"] + row.get("extra", []) for piece in split_at_columns(merged, starts)]:
            index = column_index(columns, cell["x"])
            values[index] = (values[index] + " " + cell["text"]).strip()
        parts = []
        for column, value in enumerate(values):
            start = offset + sum(len(p) + 3 for p in parts)
            cells.append((row_number, column, start, start + len(value)))
            parts.append(value)
        line = " | ".join(parts)
        text += line + "\n"
        offset += len(line) + 1
    return text.rstrip("\n"), cells, ([0] if rows and rows[0]["bold"] else [])


def page_to_blocks(page, number, ledger, height, common):
    """Adds blocks to the ledger. Returns False if the page had no usable text runs."""
    runs = collect(page)
    if not runs:
        return False
    head, body, foot, base = split_page(lines_of(runs), height, common)
    for line in head:
        ledger.block("paragraph", " ".join(c["text"] for c in line["cells"]), origin="header", page=number)
    sizes = heading_sizes(body, base)
    pitch = base * 1.2        # a gap of more than ~1.45 x this starts a new paragraph (wrapped lines sit about 1.4 x the size apart)
    # A table that ran to the foot of the previous page goes on here: its first line starts in the same columns, with no header.
    carried = getattr(ledger, "carried_header", None)
    ledger.carried_header = None
    if carried and body and continues(carried, body[0]):
        body = [{**carried, "y": body[0]["y"] + 1000}] + body
    i = 0
    while i < len(body):
        line = body[i]
        text = " ".join(c["text"] for c in line["cells"])
        if len(line["cells"]) >= 2:
            rows, nxt = build_table(body, i)
            if len(rows) >= 2:
                block_text, cells, headers = table_text(rows)
                ledger.table(block_text, cells, headers, page=number)
                if headers and nxt == len(body):
                    ledger.carried_header = {"cells": rows[0]["cells"], "bold": True, "size": line["size"]}
                i = nxt
                continue
        if is_heading(line, base):
            ledger.heading(text, text, heading_level(line, sizes), page=number)
            i += 1
            continue
        marker = MARKER.match(text) is not None
        kind = "list_item" if marker else "paragraph"
        lines = [text]
        x0 = line["cells"][0]["x"]
        j = i + 1
        while j < len(body):
            nxt_line = body[j]
            nxt_text = " ".join(c["text"] for c in nxt_line["cells"])
            gap = body[j - 1]["y"] - nxt_line["y"]
            if len(nxt_line["cells"]) >= 2 or is_heading(nxt_line, base) or MARKER.match(nxt_text) or gap > pitch * 1.45:
                break
            if marker and nxt_line["cells"][0]["x"] < x0 - 1:
                break
            if not marker and abs(nxt_line["cells"][0]["x"] - x0) > 14:
                break
            lines.append(nxt_text)
            j += 1
        ledger.block(kind, "\n".join(lines), page=number)
        i = j
    for line in foot:
        ledger.block("paragraph", " ".join(c["text"] for c in line["cells"]), origin="footer", page=number)
    return True
