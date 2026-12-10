import importlib

from appctx.core import ids
from appctx.extract import verify
from appctx.resolve import admission
from helpers import doc_and_index

conflicts = importlib.import_module("appctx.resolve.conflicts")
ONE = "# Data\n\nShipment data is kept for 7 years.\n"
TWO = "# Retention\n\nShipment data is retained for 10 years.\n"


def test_values_of_a_rejected_entity_still_meet_in_a_conflict():
    _, index, ledgers = doc_and_index(ONE, TWO)
    entity = ids.new_entity("Demo", "data_entity", "Shipment data")
    for ledger, quote in ((ledgers[0], "7 years"), (ledgers[1], "10 years")):
        unit = next(u for u in ledger["units"] if quote in u["text"])
        ids.add_claim(entity, "retention", ids.stated(quote, verify.unit_evidence(index, unit, quote), "model"))
    entities = {entity["id"]: entity}
    rejected, _, _, unattached = admission.apply("Demo", entities, {}, [], index, ledgers)
    assert entities == {} and rejected[0]["reason"] == "data entity has a generic name"
    assert [u["name"] for u in unattached] == ["Shipment data"]
    loose = {u["id"]: dict(u, aliases=[]) for u in unattached}
    rows = conflicts.conflicts(loose, index)
    assert [(r["field"], sorted(s["value"] for s in r["sides"])) for r in rows] == [("retention", ["10 years", "7 years"])]


def test_values_of_a_rejected_entity_join_the_kept_entity_with_its_name():
    _, index, ledgers = doc_and_index(ONE + "\nThe Shipment Store holds shipment records.\n", TWO)
    store = ids.new_entity("Demo", "data_store", "Shipment Store")
    entity = ids.new_entity("Demo", "data_entity", "Shipment data")
    unit = next(u for u in ledgers[0]["units"] if "7 years" in u["text"])
    ids.add_claim(entity, "retention", ids.stated("7 years", verify.unit_evidence(index, unit, "7 years"), "model"))
    entities = {store["id"]: store, entity["id"]: entity}
    _, _, _, unattached = admission.apply("Demo", entities, {}, [], index, ledgers)
    assert unattached == [] and store["claims"]["retention"][0]["value"] == "7 years"
