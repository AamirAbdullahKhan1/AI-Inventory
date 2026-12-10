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
