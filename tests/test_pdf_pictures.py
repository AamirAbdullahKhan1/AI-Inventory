from appctx.ledger import pictures

JPEG = bytes.fromhex("ffd8ffc0000b080190025801011100ffd9")          # header only: 600 x 400


def pdf(draws):
    """A PDF whose pages share one resource dictionary naming one image; `draws` says which pages paint it."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /XObject << /Im1 4 0 R >> >>",
               b"<< /Type /XObject /Subtype /Image /Width 600 /Height 400 /ColorSpace /DeviceGray /BitsPerComponent 8 "
               b"/Filter /DCTDecode /Length %d >>\nstream\n%s\nendstream" % (len(JPEG), JPEG)]
    kids = []
    for painted in draws:
        stream = "q 300 0 0 200 50 400 cm /Im1 Do Q" if painted else "q Q"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources 3 0 R /Contents {len(objects)} 0 R >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body if isinstance(body, bytes) else body.encode())
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)


def test_a_picture_listed_on_two_pages_but_drawn_on_one_is_one_record():
    records, _ = pictures.pdf(pdf([True, False]), None)
    assert [(r["page"], r["width"]) for r in records] == [(1, 600)]
    records, _ = pictures.pdf(pdf([False, True]), None)
    assert [r["page"] for r in records] == [2]


def test_the_same_picture_drawn_on_both_pages_is_read_once():
    records, blobs = pictures.pdf(pdf([True, True]), None)
    assert len(records) == 1 and len(blobs) == 1
