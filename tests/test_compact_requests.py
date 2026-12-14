from appctx.extract import prompts, sections
from helpers import ledger


def test_compact_requests_drop_settled_statements_and_unnamed_entities_only_when_switched_on(monkeypatch):
    parsed = ledger("# Needs\n\nZK-01. Riders must sign in.\n\nZK-02. Riders must pay at Gate Terminal.\n\nThe Gate Terminal prints stubs.\n")
    parsed["artifact"]["doc_type"] = "FRD"
    (section,) = sections.build_sections(parsed)
    entities = [("E1", {"type": "component", "name": "Gate Terminal"}), ("E2", {"type": "component", "name": "Fare Vault"})]
    monkeypatch.delenv("APPCTX_COMPACT", raising=False)
    full = prompts.facts_request(section, entities)
    monkeypatch.setenv("APPCTX_COMPACT", "1")
    short = prompts.facts_request(section, entities)
    assert "Riders must sign in" in full.user and "Fare Vault" in full.user
    assert "Riders must sign in" not in short.user and "Fare Vault" not in short.user
    assert "pay at Gate Terminal" in short.user and "prints stubs" in short.user
    assert full.fake_context["compact_chars"] == len(short.user)
