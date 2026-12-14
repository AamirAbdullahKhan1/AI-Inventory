from appctx.extract import batching, passes, sections
from helpers import doc_and_index


def test_a_shared_call_hands_each_reply_to_the_document_it_cites():
    docs, index, ledgers = doc_and_index("# A\n\nThe Gate Terminal prints stubs.\n", "# B\n\nThe Fare Vault holds fares.\n")
    members = [passes.Doc("Demo", ledger) for ledger in ledgers]
    pairs = [(doc, part) for doc in members for part in sections.build_sections(doc.ledger)]
    assert len(batching.packs(pairs)) == 1 and len(batching.packs(pairs, limit=10)) == 2
    whole = batching.joined(0, pairs)
    cited = {name: next(ref for ref, u in whole.unit_map.items() if name in u["text"]) for name in ("Gate Terminal", "Fare Vault")}
    got = {}
    batching.route(whole, pairs, [{"name": n, "unit": r} for n, r in cited.items()],
                   lambda doc, rows: got.setdefault(doc.aid, []).extend(row["name"] for row in rows))
    assert got == {members[0].aid: ["Gate Terminal"], members[1].aid: ["Fare Vault"]}


def test_an_ai_component_only_mentioned_here_is_left_to_the_document_that_names_it():
    from appctx.core import ids
    from appctx.extract import passes
    from helpers import doc_and_index
    docs, index, _ = doc_and_index("The helper answers questions.")
    shell = ids.new_entity(docs[0].application, "ai_component", "Claims helper")
    docs[0].entities[shell["id"]] = shell
    passes.finish(docs[0], index)
    assert "kind" not in shell["claims"]
