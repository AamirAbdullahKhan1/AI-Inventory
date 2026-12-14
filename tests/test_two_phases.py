from appctx.core import phases


def test_two_phases_and_the_old_names_map_onto_them():
    config = phases.load_config()
    assert list(config["phases"]) == list(phases.PHASES) == ["pre_development", "post_development"]
    assert phases.canonical("design") == "pre_development" and phases.canonical("development") == "post_development"
    result = phases.phase_check("design", [{"filename": "a.docx", "doc_type": "PRD", "also_covers": []}])
    assert result["phase"] == "pre_development" and [r["present"] for r in result["required"]] == [True, False]
