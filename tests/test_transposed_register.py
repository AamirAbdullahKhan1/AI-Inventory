from appctx.extract import tables
from helpers import doc_and_index

REGISTER = """# Model register

| Field | Route Helper | Fare Checker | Desk Copilot |
|---|---|---|---|
| Type | Agent | Tool | LLM |
| Owner | Ops Platform | Ops Platform | Service Desk |
| Purpose | plans routes | checks fares | answers staff questions |
| Human approval | Dispatcher approves every plan | Not required | Not required |
"""


def test_register_with_names_in_header_row_is_read_by_column():
    (doc,), index, _ = doc_and_index(REGISTER)
    assert tables.read(doc, index) == 1
    by_name = {e["name"]: e for e in doc.entities.values()}
    assert set(by_name) == {"Route Helper", "Fare Checker", "Desk Copilot"}
    assert all(e["type"] == "ai_component" for e in by_name.values())
    kinds = {n: e["claims"]["kind"][0]["value"] for n, e in by_name.items()}
    assert kinds == {"Route Helper": "agent", "Fare Checker": "tool", "Desk Copilot": "llm"}
    assert by_name["Desk Copilot"]["claims"]["owner"][0]["value"] == "Service Desk"


def test_a_table_continued_on_the_next_page_takes_the_previous_header():
    from appctx.extract import tables
    from helpers import doc_and_index
    text = ("# Security\n\n| ID | Requirement | Priority |\n|---|---|---|\n| SEC-1 | Staff must sign in with MFA. | Must |\n\n"
            "Page 2\n\n| SEC-2 | Secrets must be kept in a vault. | Must |\n|---|---|---|\n| SEC-3 | Builds should be scanned. | Should |\n")
    (doc,), index, _ = doc_and_index(text)
    tables.read(doc, index)
    found = {e["authored_id"] for e in doc.entities.values() if e["type"] == "requirement"}
    assert found == {"SEC-1", "SEC-2", "SEC-3"}
