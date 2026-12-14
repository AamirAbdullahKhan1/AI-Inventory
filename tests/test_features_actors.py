from appctx.core import ids
from appctx.extract import tables, verify
from appctx.resolve.admission import Context, actors, features
from helpers import doc_and_index

TEXT = """# Product

## Feature table

| ID | Feature |
|---|---|
| F1 | Route planning |
| F2 | Driver alerts |

## 4. Depot module

The Depot Clerk creates the daily run sheet.

The Harbour Trust funds the project.
"""


def named(index, ledger, etype, name, phrase):
    unit = next(u for u in ledger["units"] if phrase in u["text"])
    entity = ids.new_entity("Demo", etype, name)
    ids.add_claim(entity, "name", ids.stated(name, verify.unit_evidence(index, unit, name), "model"))
    return entity


def test_features_come_from_the_feature_table_not_module_headings():
    (doc,), index, (ledger,) = doc_and_index(TEXT)
    tables.read(doc, index)
    listed = [e for e in doc.entities.values() if e["type"] == "feature"]
    assert sorted(e["name"] for e in listed) == ["Driver alerts", "Route planning"]
    module = named(index, ledger, "feature", "Depot module", "Depot module")
    entities = {e["id"]: e for e in listed + [module]}
    features(Context("Demo", entities, {}, [], index))
    assert module["id"] not in entities and len(entities) == 2


def test_an_actor_is_admitted_only_when_it_interacts_with_the_system():
    _, index, (ledger,) = doc_and_index(TEXT)
    clerk = named(index, ledger, "actor", "Depot Clerk", "Depot Clerk")
    funder = named(index, ledger, "actor", "Harbour Trust", "Harbour Trust")
    staff = named(index, ledger, "actor", "Clerk", "Depot Clerk")
    staff["name"] = "staff"
    entities = {e["id"]: e for e in (clerk, funder, staff)}
    actors(Context("Demo", entities, {}, [], index))
    assert [e["name"] for e in entities.values()] == ["Depot Clerk"]


def test_a_decided_or_closed_issue_is_not_an_open_decision():
    from appctx.resolve.admission import closed_issues
    _, index, (ledger,) = doc_and_index("# Issues\n\nWhich print service to use. Decided: the in-house one.\n\n"
                                        "Whether kiosks need a card reader is still to be decided.\n")
    done = named(index, ledger, "open_decision", "Which print service", "Which print service")
    open_ = named(index, ledger, "open_decision", "Whether kiosks", "Whether kiosks")
    entities = {e["id"]: e for e in (done, open_)}
    closed_issues(Context("Demo", entities, {}, [], index))
    assert list(entities) == [open_["id"]]


def test_open_issue_table_rows_that_are_not_closed_are_open_decisions():
    (doc,), index, _ = doc_and_index("# Plan\n\n## 9. Open issues\n\n| ID | Issue | Status |\n|---|---|---|\n"
                                     "| Q-1 | Who runs the depot printer | Open |\n| Q-2 | Which kiosk to buy | Closed |\n")
    tables.read(doc, index)
    assert [e["claims"]["text"][0]["value"] for e in doc.entities.values()] == ["Who runs the depot printer"]


def test_a_listed_feature_stays_when_its_first_mention_is_a_module_heading():
    (doc,), index, (ledger,) = doc_and_index("# Product\n\n## Kiosk module\n\n## Feature table\n\n| ID | Feature |\n|---|---|\n"
                                             "| F1 | Kiosk module |\n| F2 | Driver alerts |\n")
    tables.read(doc, index)
    entity = next(e for e in doc.entities.values() if e.get("authored_id") == "F1")
    heading = next(u for u in ledger["units"] if u["kind"] == "heading" and "Kiosk" in u["text"])
    entity["claims"]["name"].insert(0, ids.stated("Kiosk module", verify.unit_evidence(index, heading, "Kiosk module"), "model"))
    entities = {entity["id"]: entity}
    features(Context("Demo", entities, {}, [], index))
    assert entities


def test_a_role_that_uses_or_maintains_something_is_an_actor():
    _, index, (ledger,) = doc_and_index("# Product\n\nThe run board is used by dispatchers and Route Planners.\n\n"
                                        "Fleet Auditors maintain the tariff list.\n")
    planner = named(index, ledger, "actor", "Route Planner", "Route Planners")
    auditor = named(index, ledger, "actor", "Fleet Auditor", "Fleet Auditors")
    entities = {e["id"]: e for e in (planner, auditor)}
    actors(Context("Demo", entities, {}, [], index))
    assert len(entities) == 2
