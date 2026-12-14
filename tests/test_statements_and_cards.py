from datetime import date

from appctx.extract import cues, passes, tables, verify
from appctx.resolve import authority
from helpers import doc_and_index, ledger

FORMS = ("RQ-KSK-01 (Essential). Drivers shall sign in.", "RQ-KSK-02 - Ticket printing. The kiosk must print a ticket.",
         "[RQ-KSK-03]. The kiosk should dim at night.", "RQ-KSK-04: The kiosk may play a tone.",
         "- RQ-KSK-05 [High]. Drivers must see the bay number.")


def test_an_id_lead_in_stays_with_the_statement_it_introduces():
    for text in FORMS:
        units = ledger("# Needs\n\n" + text + "\n")["units"]
        assert len([u for u in units if u["kind"] != "heading"]) == 1, text
    units = ledger("# Needs\n\nRQ-KSK-09 (Essential). The kiosk must log out. It should also clear the screen.\n")["units"]
    assert [u["text"] for u in units if u["kind"] != "heading"] == ["RQ-KSK-09 (Essential). The kiosk must log out.",
                                                                    "It should also clear the screen."]


def test_a_priority_label_decides_modality_and_a_withdrawn_label_lists_the_statement():
    (doc,), index, (parsed,) = doc_and_index("# Needs\n\nRQ-KSK-01 (Desirable). The kiosk must dim.\n\n"
                                             "RQ-KSK-02 (Withdrawn). Drivers shall tip the attendant. It applies to vans.\n\n"
                                             "RQ-KSK-03 Status: Withdrawn. Drivers shall queue.\n\nRQ-KSK-04. Drivers shall park.\n")
    unit = next(u for u in parsed["units"] if "RQ-KSK-01" in u["text"])
    entity = passes.add_requirement(doc, index, {"quote": "", "label": None}, unit, "requirement")
    assert entity["authored_id"] == "RQ-KSK-01" and entity["claims"]["modality"][0]["value"] == "should"
    _, excluded = authority.analyse(index, parsed, date(2026, 1, 1))
    gone = " ".join(u["text"] for u in parsed["units"] if u["id"] in excluded)
    assert "tip the attendant" in gone and "applies to vans" in gone and "queue" in gone and "park" not in gone
    assert not cues.not_in_force("Essential") and cues.not_in_force("Out of scope")


def test_a_field_entry_table_under_a_name_gives_that_things_fields_and_no_header_entity():
    (doc,), index, _ = doc_and_index("# Register\n\n## AI register\n\n### Dock Scheduler Agent\n\n| Field | Entry |\n|---|---|\n"
                                     "| Purpose | Books loading bays |\n| Business owner | Yard Team |\n"
                                     "| Human oversight | A supervisor approves changes |\n| Data it may use | Bay timetable |\n"
                                     "| Runs on | To be confirmed |\n")
    tables.read(doc, index)
    (entity,) = doc.entities.values()
    assert entity["type"] == "ai_component" and entity["name"] == "Dock Scheduler Agent"
    values = {f: c[0]["value"] for f, c in entity["claims"].items() if f != "name"}
    assert values["owner"] == "Yard Team" and values["permitted_data"] == "Bay timetable"
    assert entity["claims"]["hosting_or_region"][0]["status"] == "missing"


def test_an_identified_statement_in_a_requirements_document_needs_no_model():
    from appctx.resolve.admission import Context, labelled_requirements
    _, index, (brd,) = doc_and_index("# Needs\n\nXQ-DRV-01 (Essential). Drivers shall sign in.\n\nXQ-DRV-02. Depot history.\n")
    brd["artifact"]["doc_type"] = "BRD"
    ctx = Context("Demo", {}, {}, [], index)
    labelled_requirements(ctx, [brd])
    assert [e["authored_id"] for e in ctx.entities.values()] == ["XQ-DRV-01"]


def test_document_control_rows_and_data_columns_are_recognised_without_familiar_headers():
    from appctx.extract import roles
    _, index, (parsed,) = doc_and_index("# Paper\n\n| Item | Detail |\n|---|---|\n| Document number | ZQ-1 |\n| Version | 2 |\n| Status | Approved |\n")
    roles.classify(parsed)
    assert [b["metadata"]["role"] for b in parsed["blocks"] if b["kind"] == "table"] == ["meta_table"]
    (doc,), index, _ = doc_and_index("# Paper\n\n| Data | Classification | Retention |\n|---|---|---|\n| Bay bookings | Internal | 2 years |\n"
                                 "| Driver badges | Restricted | 1 year |\n")
    tables.read(doc, index)
    assert sorted((e["type"], e["name"]) for e in doc.entities.values()) == [("data_entity", "Bay bookings"), ("data_entity", "Driver badges")]


def test_a_share_with_a_bound_is_the_metric_and_retention_is_data():
    found = cues.metric("At least 70% of visits should be logged within 1 hour of arrival.")[0]
    assert (found["operator"], found["value"], found["unit"]) == (">=", "70", "%")
    assert cues.requirement_kind("Audit logs shall be kept for 18 months.")[0] == "data"


def test_given_when_then_rows_are_acceptance_criteria():
    (doc,), index, _ = doc_and_index("# Tests\n\n| ID | Given | When | Then |\n|---|---|---|---|\n| AC-K-1 | a driver | they sign in | the bay shows |\n"
                                     "| | | | |\n| AC-K-2 | a clerk | they log out | the screen clears |\n")
    tables.read(doc, index)
    assert [e["name"] for e in doc.entities.values()] == ["AC-K-1", "AC-K-2"]
