"""Every picture of a file, found by rules (no model): where it is, its alt text and caption, its size and hash, and
whether it is decoration. Computed from the stored bytes, so files uploaded before this existed are covered too.

A picture record:
  {"index", "source": "docx_body" | "docx_header" | "docx_footer" | "pdf_page" | "upload" | "markdown_link",
   "after_unit" (the unit it follows, or None), "page", "alt", "caption", "width", "height", "sha256", "format",
   "kind_hint": "scanned_page" | "vector_diagram" | None, "skip": None or why it is not read,
   "drawio": the draw.io XML carried inside a PNG, or None}

The bytes are returned separately (`load`), never stored in the record."""
from hashlib import sha256
from io import BytesIO
import re
import struct
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zipfile
import zlib

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
V = "{urn:schemas-microsoft-com:vml}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
EMU_PER_PX = 9525
SMALL_PX = 48                 # narrower or shorter than this: an icon, bullet or logo
SMALL_AREA = 64 * 64
CAPTION = re.compile(r"^\s*(?:figure|fig\.|diagram|picture|image|exhibit)\s*\d*[.:\-–—]?\s", re.I)
MD_IMAGE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<path><[^>]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\)")
FORMATS = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpeg", b"GIF8": "gif", b"BM": "bmp", b"\x01\x00\x00\x00": "emf",
           b"\xd7\xcd\xc6\x9a": "wmf", b"<svg": "svg", b"<?xm": "svg"}
READABLE = ("png", "jpeg", "gif")


def image_format(data):
    for magic, name in FORMATS.items():
        if data[:len(magic)] == magic:
            return name
    return "unknown"


def png_size(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    return None


def jpeg_size(data):
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker, length = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return width, height
        i += 2 + length
    return None


def pixel_size(data):
    return png_size(data) or jpeg_size(data)


def png_text_chunks(data):
    """tEXt, zTXt and iTXt chunks of a PNG as {keyword: text}."""
    out, i = {}, 8
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return out
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        kind, body = data[i + 4:i + 8], data[i + 8:i + 8 + length]
        i += 12 + length
        try:
            if kind == b"tEXt":
                key, _, value = body.partition(b"\x00")
                out[key.decode("latin-1")] = value.decode("latin-1")
            elif kind == b"zTXt":
                key, _, rest = body.partition(b"\x00")
                out[key.decode("latin-1")] = zlib.decompress(rest[1:], bufsize=1 << 20).decode("latin-1")
            elif kind == b"iTXt":
                key, _, rest = body.partition(b"\x00")
                compressed, rest = rest[0], rest[2:]
                _, _, rest = rest.partition(b"\x00")          # language tag
                _, _, text = rest.partition(b"\x00")          # translated keyword
                out[key.decode("latin-1")] = (zlib.decompress(text) if compressed else text).decode("utf-8")
        except (zlib.error, UnicodeDecodeError, IndexError):
            continue
        if kind == b"IEND":
            break
    return out


def drawio_in_png(data):
    """The draw.io XML a PNG exported 'with the diagram included' carries in an `mxfile` text chunk, or None."""
    text = png_text_chunks(data).get("mxfile")
    if not text:
        return None
    text = unquote(text) if text.lstrip().startswith("%3C") else text
    return text if "<mxfile" in text or "<mxGraphModel" in text else None


def record(index, data, source, **fields):
    width_height = pixel_size(data)
    rec = {"index": index, "source": source, "after_unit": None, "page": None, "alt": None, "caption": None,
           "width": width_height[0] if width_height else None, "height": width_height[1] if width_height else None,
           "sha256": sha256(data).hexdigest() if data else None, "format": image_format(data) if data else None,
           "kind_hint": None, "skip": None, "drawio": drawio_in_png(data) if data else None}
    rec.update(fields)
    return rec


def decoration(rec):
    """Why a picture is decoration (or cannot be read), or None."""
    if rec["source"] in ("docx_header", "docx_footer"):
        return "in a page header or footer (logo or decoration)"
    w, h = rec.get("width"), rec.get("height")
    if w and h and (w < SMALL_PX or h < SMALL_PX or w * h < SMALL_AREA):
        return f"very small ({w}x{h} px): an icon or logo"
    if rec["format"] and rec["format"] not in READABLE and not rec.get("drawio"):
        return f"{rec['format'].upper()} pictures are not read"
    return None


# ---- DOCX ---------------------------------------------------------------------------------------------------------
def paragraph_text(p):
    return "".join(t.text or "" for t in p.iter(W + "t")).strip()


def docx(data, ledger):
    """(records, bytes by index). Body pictures in document order, then header and footer pictures."""
    records, blobs = [], {}
    with zipfile.ZipFile(BytesIO(data)) as archive:
        names = set(archive.namelist())

        def rels(part):
            path = re.sub(r"([^/]+)$", r"_rels/\1.rels", part)
            if path not in names:
                return {}
            root = ET.fromstring(archive.read(path))
            folder = part.rsplit("/", 1)[0]
            return {r.get("Id"): (r.get("Target"), r.get("TargetMode")) for r in root.iter(PKG + "Relationship")}

        def media(part, rid, links):
            target, mode = links.get(rid, (None, None))
            if not target or mode == "External":
                return None
            path = target.lstrip("/") if target.startswith("/") else re.sub(r"[^/]+/\.\./", "", "word/" + target)
            return archive.read(path) if path in names else None

        def pictures_of(part, source):
            root = ET.fromstring(archive.read(part))
            links = rels(part)
            found, last_text, pending = [], None, []
            for p in root.iter(W + "p"):
                text = paragraph_text(p)
                style = p.find(W + "pPr/" + W + "pStyle")
                if text and pending:
                    is_caption = CAPTION.match(text) or (style is not None and "caption" in style.get(W + "val", "").lower())
                    for rec in pending:
                        if is_caption:
                            rec["caption"] = text
                    pending = []
                for drawing in list(p.iter(W + "drawing")) + list(p.iter(W + "pict")):
                    if any(True for _ in drawing.iter(W + "txbxContent")):
                        continue
                    blip = next(drawing.iter(A + "blip"), None)
                    rid = blip.get(R + "embed") if blip is not None else None
                    if rid is None:
                        image = next(drawing.iter(V + "imagedata"), None)
                        rid = image.get(R + "id") if image is not None else None
                    blob = media(part, rid, links) if rid else None
                    doc_pr = next(drawing.iter(WP + "docPr"), None)
                    extent = next(drawing.iter(WP + "extent"), None)
                    alt = " ".join(x for x in ((doc_pr.get("descr") if doc_pr is not None else None),
                                               (doc_pr.get("title") if doc_pr is not None else None)) if x) or None
                    rec = record(0, blob or b"", source, alt=alt, anchor_text=last_text if source == "docx_body" else None)
                    if not rec["width"] and extent is not None:
                        rec["width"], rec["height"] = int(extent.get("cx", 0)) // EMU_PER_PX, int(extent.get("cy", 0)) // EMU_PER_PX
                    if blob is None:
                        rec["skip"] = "the picture is linked, not embedded"
                    found.append((rec, blob))
                    pending.append(rec)
                if text:
                    last_text = text
            return found
        found = pictures_of("word/document.xml", "docx_body")
        for name in sorted(names):
            for pattern, source in ((r"word/header\d*\.xml", "docx_header"), (r"word/footer\d*\.xml", "docx_footer")):
                if re.fullmatch(pattern, name):
                    found += pictures_of(name, source)
    for index, (rec, blob) in enumerate(found):
        rec["index"] = index
        rec["skip"] = rec["skip"] or decoration(rec)
        if blob:
            blobs[index] = blob
        records.append(rec)
    anchor(records, ledger)
    return records, blobs


def anchor(records, ledger):
    """Point each body picture at the last unit of the paragraph it follows."""
    if ledger is None:
        return
    cursor = 0
    blocks = {b["id"]: b for b in ledger["blocks"]}
    units = ledger["units"]
    for rec in records:
        text = rec.pop("anchor_text", None)
        if not text:
            continue
        for position in range(cursor, len(units)):
            block = blocks.get(units[position]["block_id"])
            if block and " ".join(block["original_text"].split()) == " ".join(text.split()):
                last = position
                while last + 1 < len(units) and units[last + 1]["block_id"] == units[position]["block_id"]:
                    last += 1
                rec["after_unit"] = units[last]["id"]
                cursor = last
                break


# ---- PDF ----------------------------------------------------------------------------------------------------------
def pdf(data, ledger):
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    found, blobs, per_hash = [], {}, {}
    for number, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except (ValueError, KeyError, TypeError):
            text = ""
        page_area = float(page.mediabox.width) * float(page.mediabox.height)
        images = []
        try:
            xobjects = page["/Resources"].get_object().get("/XObject") or {}
            xobjects = xobjects.get_object()
        except (KeyError, AttributeError, TypeError):
            xobjects = {}
        drawn = drawn_names(page)
        for name in list(xobjects):
            if drawn is not None and str(name).lstrip("/") not in drawn:
                continue          # listed in resources shared by several pages, but not painted on this one
            obj = xobjects[name].get_object()
            if obj.get("/Subtype") != "/Image":
                continue
            raw = pdf_image_bytes(page, name, obj)
            width, height = int(obj.get("/Width", 0)), int(obj.get("/Height", 0))
            images.append((name, raw, width, height))
        for name, raw, width, height in images:
            rec = record(0, raw or b"", "pdf_page", page=number)
            rec["width"], rec["height"] = rec["width"] or width, rec["height"] or height
            if not raw:
                rec["skip"] = "the picture's encoding cannot be read without an imaging library"
            if len(text.strip()) < 20 and len(images) == 1:
                rec["kind_hint"] = "scanned_page"
            if not rec["sha256"] or rec["sha256"] not in per_hash:      # the same picture again is read once
                found.append((rec, raw))
            if rec["sha256"]:
                per_hash.setdefault(rec["sha256"], set()).add(number)
        vector = vector_diagram(page, text)
        if vector and not images:
            rec = record(0, b"", "pdf_page", page=number, kind_hint="vector_diagram", vector=vector)
            rec["format"] = "vector"
            found.append((rec, None))
    pages = max(1, len(reader.pages))
    records = []
    for index, (rec, raw) in enumerate(found):
        rec["index"] = index
        repeats = len(per_hash.get(rec["sha256"], ())) if rec["sha256"] else 0
        if pages >= 3 and repeats * 2 > pages:
            rec["skip"] = f"repeats on {repeats} of {pages} pages (logo or decoration)"
        if rec["kind_hint"] != "vector_diagram":
            rec["skip"] = rec["skip"] or decoration(rec)
        if raw:
            blobs[index] = raw
        records.append(rec)
    return records, blobs


def drawn_names(page):
    """The XObject names the page's content stream paints with `Do`; None when the stream cannot be read."""
    try:
        content = page.get_contents()
        stream = content.get_data() if content is not None else b""
    except Exception:
        return None
    return {m.decode("latin-1") for m in re.findall(rb"/([^\s/\[\]<>()]+)\s+Do(?![A-Za-z])", stream)}


def pdf_image_bytes(page, name, obj):
    """The picture as PNG or JPEG bytes. JPEG streams are used as they are; other encodings need Pillow (optional)."""
    filters = obj.get("/Filter")
    filters = [str(f) for f in filters] if isinstance(filters, list) else [str(filters)] if filters else []
    if filters and filters[-1] == "/DCTDecode":
        return obj._data if hasattr(obj, "_data") else obj.get_data()
    try:
        for image in page.images:              # pypdf converts with Pillow when it is installed
            if image.name.split(".")[0] == str(name).lstrip("/"):
                out = BytesIO()
                image.image.save(out, format="PNG")
                return out.getvalue()
    except Exception:
        return None
    return None


OPS = re.compile(rb"(?<![A-Za-z])(re|l|c|m|S|s|BT)(?![A-Za-z])")


def vector_diagram(page, text):
    """A page drawn with rectangles and lines whose text is mostly short labels: a diagram, not prose. Returns the labels
    with positions and the rectangles (and dashed rectangles), or None."""
    try:
        content = page.get_contents()
        stream = content.get_data() if content is not None else b""
    except Exception:
        return None
    counts = {}
    for match in OPS.finditer(stream):
        counts[match[1]] = counts.get(match[1], 0) + 1
    rects, lines = counts.get(b"re", 0), counts.get(b"l", 0) + counts.get(b"c", 0)
    if rects < 3 or rects + lines < 6:
        return None
    labels = []

    def visit(fragment, cm, tm, font, size):
        fragment = " ".join(fragment.split())
        if fragment:
            labels.append({"text": fragment, "x": round(tm[4], 1), "y": round(tm[5], 1)})
    try:
        page.extract_text(visitor_text=visit)
    except Exception:
        return None
    if not labels:
        return None
    short = sum(1 for label in labels if len(label["text"].split()) <= 6)
    if short * 10 < len(labels) * 7:            # mostly prose with a few boxes (a table or a framed note)
        return None
    boxes = [{"x": float(m[1]), "y": float(m[2]), "w": float(m[3]), "h": float(m[4]), "dashed": dashed_before(stream, m.start())}
             for m in re.finditer(rb"(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+re", stream)][:200]
    segments = [{"x1": float(m[1]), "y1": float(m[2]), "x2": float(m[3]), "y2": float(m[4])}
                for m in re.finditer(rb"(-?[\d.]+)\s+(-?[\d.]+)\s+m\s+(-?[\d.]+)\s+(-?[\d.]+)\s+l", stream)][:300]
    return {"labels": labels[:300], "boxes": boxes, "lines": segments}


def dashed_before(stream, at):
    """True when the last dash setting before this point is a non-empty dash array ('[3 2] 0 d')."""
    found = None
    for match in re.finditer(rb"\[([^\]]*)\]\s*-?[\d.]+\s+d(?![A-Za-z])", stream[:at]):
        found = match
    return bool(found and found[1].strip())


# ---- uploads and Markdown links -------------------------------------------------------------------------------------
def upload(data):
    rec = record(0, data, "upload")
    rec["skip"] = decoration(rec) if not rec["drawio"] else None
    return [rec], {0: data}


def markdown(text, ledger, supplied):
    """`![alt](file)` links. A linked file that was not uploaded is listed as referenced but not supplied."""
    records = []
    units = ledger["units"] if ledger else []
    for match in MD_IMAGE.finditer(text):
        path = match["path"].strip("<>")
        name = unquote(path.rsplit("/", 1)[-1])
        rec = record(len(records), b"", "markdown_link", alt=match["alt"] or None)
        rec["format"] = None
        rec["target"] = name
        rec["skip"] = None if name.casefold() in supplied else "referenced picture not supplied"
        if name.casefold() in supplied:
            rec["skip"] = f"read as the uploaded file {name}"
        before = text[:match.start()]
        line = before.count("\n")
        rec["after_unit"] = next((u["id"] for u in reversed(units) if u.get("line", 0) <= line), None) if units else None
        records.append(rec)
    return records, {}


def inventory(raw, filename, ledger=None, supplied=frozenset()):
    """(records, bytes by index) for any file; never raises (a file that cannot be opened has no pictures)."""
    lower = filename.lower()
    try:
        if lower.endswith(".docx"):
            return docx(raw, ledger)
        if lower.endswith(".pdf"):
            return pdf(raw, ledger)
        if lower.endswith((".png", ".jpg", ".jpeg", ".gif")):
            return upload(raw)
        if lower.endswith(".md"):
            return markdown(raw.decode("utf-8-sig", "replace"), ledger, {s.casefold() for s in supplied})
    except Exception:
        return [], {}
    return [], {}
