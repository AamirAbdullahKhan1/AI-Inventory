"""Rebuild fixtures/parcelpoint-brd.docx from the standard library only (deterministic bytes).

Run from the repository root:  python fixtures/make_brd_docx.py
The DOCX contains one tracked insertion, one tracked deletion, one block content control, one comment,
a header and a footer, so every parser fix is exercised.
"""
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def run(text):
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def para(*parts, style=None, num=False):
    props = ""
    if style or num:
        props = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
                ("<w:numPr><w:ilvl w:val=\"0\"/><w:numId w:val=\"1\"/></w:numPr>" if num else "") + "</w:pPr>"
    return f"<w:p>{props}{''.join(p if p.startswith('<') else run(p) for p in parts)}</w:p>"


def inserted(text):
    return f'<w:ins w:id="1" w:author="R. Patel" w:date="2026-11-02T09:00:00Z">{run(text)}</w:ins>'


def deleted(text):
    return (f'<w:del w:id="2" w:author="R. Patel" w:date="2026-11-02T09:00:00Z"><w:r><w:delText xml:space="preserve">'
            f'{escape(text)}</w:delText></w:r></w:del>')


def table(rows):
    out = "<w:tbl>"
    for index, row in enumerate(rows):
        out += "<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if index == 0 else "")
        out += "".join(f"<w:tc>{para(cell)}</w:tc>" for cell in row) + "</w:tr>"
    return out + "</w:tbl>"


def control(inner):
    return f'<w:sdt><w:sdtPr><w:alias w:val="Owner statement"/></w:sdtPr><w:sdtContent>{inner}</w:sdtContent></w:sdt>'


def comment_anchor(text, cid="0"):
    return (f'<w:commentRangeStart w:id="{cid}"/>{run(text)}<w:commentRangeEnd w:id="{cid}"/>'
            f'<w:r><w:commentReference w:id="{cid}"/></w:r>')


BODY = [
    para("ParcelPoint Business Requirements", style="Title"),
    table([["Field", "Value"], ["Document", "BRD-PP-001"], ["Status", "Approved"], ["Version", "2.0"]]),
    para("1. Purpose", style="Heading1"),
    para("ParcelPoint is an online parcel delivery service for small businesses", inserted(" and private customers"),
         ". Deliveries are next-day", deleted(" or same-day"), " only."),
    para("2. Users", style="Heading1"),
    table([["Role", "Responsibilities"],
           ["Customer", "Books, pays for and tracks parcels."],
           ["Support Agent", "Answers escalated questions and approves policy answers."],
           ["Operations Manager", "Reviews delivery performance."]]),
    para("3. User stories", style="Heading1"),
    para("As a customer, I want to book a parcel collection online so that I do not need to visit a depot.", num=True),
    para("As a customer, I want to track my parcel so that I know when it will arrive.", num=True),
    para("As a support agent, I want to see the conversation history so that I can help customers quickly.", num=True),
    para("4. AI assistance", style="Heading1"),
    para("The Shipping Assistant gives customers advice only; it never books or cancels shipments itself."),
    control(para("Store Operations owns the Shipping Assistant.")),
    para("The Shipping Assistant may use booking references and delivery addresses, but not payment card data."),
    para("Any refund the Shipping Assistant suggests must be approved by a Support Agent."),
    para(comment_anchor("Chat transcripts from the Shipping Assistant are retained for 30 days.")),
    para("5. Legacy receipts", style="Heading1"),
    para("This section is superseded by the HLD."),
    para("The Booking Portal sends payment receipts by SMS through the Notification Service."),
]

DOCUMENT = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{"".join(BODY)}</w:body></w:document>'
STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}>'
          '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>')
COMMENTS = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments {NS}>'
            '<w:comment w:id="0" w:author="L. Moreau"><w:p><w:r><w:t>Confirm the retention period with Legal.</w:t></w:r></w:p>'
            '</w:comment></w:comments>')
HEADER = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {NS}><w:p><w:r><w:t>ParcelPoint - Confidential</w:t></w:r></w:p></w:hdr>'
FOOTER = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {NS}><w:p><w:r><w:t>Business Requirements v2.0</w:t></w:r></w:p></w:ftr>'
TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="xml" ContentType="application/xml"/>'
         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
         '</Types>')
RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')

PARTS = [("[Content_Types].xml", TYPES), ("_rels/.rels", RELS), ("word/document.xml", DOCUMENT), ("word/styles.xml", STYLES),
         ("word/comments.xml", COMMENTS), ("word/header1.xml", HEADER), ("word/footer1.xml", FOOTER)]


def main():
    target = Path(__file__).with_name("parcelpoint-brd.docx")
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        for name, text in PARTS:
            info = ZipInfo(name, date_time=(2026, 11, 2, 9, 0, 0))  # Fixed time: identical bytes on every run.
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, text.encode("utf-8"))
    print("wrote", target)


if __name__ == "__main__":
    main()
