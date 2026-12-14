from appctx.extract import cues, passes, tables
from appctx.ledger import identifiers
from appctx.resolve import admission
from helpers import doc_and_index


def test_an_id_written_after_the_statement_belongs_to_it():
    _, index, _ = doc_and_index("# Needs\n\n- Riders can keep a stub. It will show the fare. [ZK-RD-01]\n\n"
                                "- The gate will buzz. Withdrawn. [ZK-RD-02]\n")
    units = index.units
    found = {t[0]: t for t in (identifiers.trailing(units, u) for u in units.values()) if t}
    assert found["ZK-RD-01"][2] == "It will show the fare." and found["ZK-RD-02"][1] == "Withdrawn"
    assert not any(identifiers.trailing(units, u) for u in units.values() if "keep a stub" in u["text"])


def test_a_documents_own_words_set_the_strength():
    defined = cues.conventions(["In this paper, must and will mean the need is mandatory, and can means it is optional."])
    assert defined == {"must": "must", "will": "must", "can": "may"}
    assert cues.modality("The gate will buzz.", defined)[0] == "must" and cues.modality("The gate will buzz.") is None
    assert cues.polarity("The gate will buzz.", defined)[0] == "affirmative"


def test_bounds_after_the_value_and_criteria_in_a_cell():
    assert cues.bounded_by({"operator": "=", "value": "2", "unit": "hours"}, "RTO 2 hours or less") == {"operator": "<=", "value": "2", "unit": "h"}
    docs, index, ledgers = doc_and_index("# Stories\n\n| ID | Story | Checks |\n|---|---|---|\n| ZS-1 | As a rider I want a stub. | "
                                         "AC-91.1 Given a fare, when I pay, then a stub prints. |\n| ZS-2 | As a rider I want a map. | - |\n")
    doc = passes.Doc("Demo", ledgers[0])
    tables.cell_criteria(doc, index)
    (entity,) = doc.entities.values()
    assert entity["authored_id"] == "AC-91.1" and entity["claims"]["verifies"][0]["value"] == "ZS-1"


def test_words_quoted_from_a_prompt_are_not_requirements():
    assert admission.QUOTED.match("You may give change up to the limit.") and admission.QUOTED.match('"You must be polite."')
    assert not admission.QUOTED.match("Youth riders must pay.")
