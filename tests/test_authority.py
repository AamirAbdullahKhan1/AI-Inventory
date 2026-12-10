from datetime import date

from appctx.resolve import authority
from helpers import doc_and_index

DOC = """# Parcel Desk Functional Spec

| Item | Value |
|---|---|
| Status | Approved |

## Revision history

| Version | Status | Note |
|---|---|---|
| 0.1 | Draft | first cut |
| 1.0 | Approved | signed |

## Invoice fields

| Field | Status | Meaning |
|---|---|---|
| state | Draft / Sent / Paid | where the invoice is |
| total | Draft | amount due |

## Requirements

The system must send a receipt.
"""


def test_only_the_front_control_table_states_the_document_status():
    _, index, (ledger,) = doc_and_index(DOC)
    records, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    documents = [r for r in records if r["scope"] == "document"]
    assert [(r["status"], r["effect"]) for r in documents] == [("Approved", "included")]
    body = next(u for u in ledger["units"] if "must send a receipt" in u["text"])
    assert body["id"] not in excluded
    # a draft row excludes that row only
    draft_rows = {u["id"] for u in ledger["units"] if u.get("row") is not None and "first cut" in u["text"]}
    assert draft_rows <= excluded
    assert not any("Draft / Sent" in r["status"] for r in records)
