from appctx.core import ids
from appctx.extract import verify
import importlib
conflicts = importlib.import_module("appctx.resolve.conflicts")
from helpers import doc_and_index

ONE = "# Interfaces\n\nThe Rate Exchange interface uses SOAP over HTTPS. Rate Exchange authenticates with an API key.\n"
TWO = "# Security\n\nRate Exchange calls are protected with mutual TLS.\n"


def claim(index, ledger, quote):
    unit = next(u for u in ledger["units"] if quote in u["text"])
    return ids.stated(quote, verify.unit_evidence(index, unit, quote), "model")


def test_values_are_compared_only_within_their_attribute():
    _, index, ledgers = doc_and_index(ONE, TWO)
    entity = ids.new_entity("Demo", "integration", "Rate Exchange")
    ids.add_claim(entity, "protocol", claim(index, ledgers[0], "SOAP over HTTPS"))
    ids.add_claim(entity, "protocol", claim(index, ledgers[1], "mutual TLS"))         # misfiled by the reader
    ids.add_claim(entity, "authentication", claim(index, ledgers[0], "API key"))
    rows = conflicts.conflicts({entity["id"]: entity}, index)
    assert [(r["field"], sorted(s["value"] for s in r["sides"])) for r in rows] == [("authentication", ["API key", "mutual TLS"])]


def test_a_more_specific_value_is_not_a_conflict():
    _, index, ledgers = doc_and_index("# A\n\nRate Exchange uses OAuth 2.0.\n", "# B\n\nRate Exchange uses OAuth 2.0 client credentials.\n")
    entity = ids.new_entity("Demo", "integration", "Rate Exchange")
    ids.add_claim(entity, "authentication", claim(index, ledgers[0], "OAuth 2.0"))
    ids.add_claim(entity, "authentication", claim(index, ledgers[1], "OAuth 2.0 client credentials"))
    assert conflicts.conflicts({entity["id"]: entity}, index) == []
