from datetime import date

from appctx.resolve import authority
from helpers import doc_and_index

TEXT = """# Design

## 1. Current flow

The Intake Form sends claims to the Case Store.

## 2. Old flow - kept for history

### 2.1 Steps

The Intake Form emailed claims to the Fax Bridge.

## 3. Archive

This section is kept for history only.

The Paper Desk printed every claim.

## 4. [Superseded] Batch export

The Night Batch copied claims to the Old Warehouse.
"""


def test_history_and_superseded_sections_and_their_subsections_are_listed_not_merged():
    (_,), index, (ledger,) = doc_and_index(TEXT)
    records, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    gone = {u["text"] for u in ledger["units"] if u["id"] in excluded}
    assert "The Intake Form emailed claims to the Fax Bridge." in gone          # a subsection of a history section
    assert "The Paper Desk printed every claim." in gone
    assert "The Night Batch copied claims to the Old Warehouse." in gone
    assert "The Intake Form sends claims to the Case Store." not in gone
    assert {r["status"] for r in records if r["effect"] == "excluded"} >= {"kept for history", "Superseded"}


TABLE = """# Requirements

| ID | Requirement | Priority | Status |
|---|---|---|---|
| FR-1 | The portal must accept uploads. | Must | Approved |
| FR-2 | The portal must print labels. | Should | Approved |
| FR-3 | The portal must fax receipts. | Must | Withdrawn |
| FR-4 | The portal must offer a kiosk mode. | Won't | Approved |
"""


def test_every_row_of_a_status_column_is_read_and_wont_rows_are_not_in_the_release():
    (_,), index, (ledger,) = doc_and_index(TABLE)
    records, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    gone = {u["text"] for u in ledger["units"] if u["id"] in excluded}
    assert "The portal must fax receipts." in gone and "The portal must offer a kiosk mode." in gone
    assert "The portal must accept uploads." not in gone and "The portal must print labels." not in gone


def test_an_option_discussed_and_not_approved_is_listed_not_merged():
    (_,), index, (ledger,) = doc_and_index("# Notes\n\nA hosted Kiosk Relay was discussed and not approved.\n\n"
                                           "The Portal sends receipts to the Mail Relay.\n")
    _, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    gone = {u["text"] for u in ledger["units"] if u["id"] in excluded}
    assert gone == {"A hosted Kiosk Relay was discussed and not approved."}


def test_a_section_headed_or_noted_as_draft_is_listed_not_merged():
    text = ("# Design\n\n## 6. Live flow\n\nThe Portal calls the Ledger.\n\n## 7. Draft - not approved\n\n"
            "The Portal will call the Night Vault.\n\n## 8. Ideas\n\nThis section is a draft and has not been approved.\n\n"
            "The Portal will email the Day Vault.\n")
    (_,), index, (ledger,) = doc_and_index(text)
    _, excluded = authority.analyse(index, ledger, date(2026, 1, 1))
    gone = {u["text"] for u in ledger["units"] if u["id"] in excluded}
    assert "The Portal will call the Night Vault." in gone and "The Portal will email the Day Vault." in gone
    assert "The Portal calls the Ledger." not in gone
