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
