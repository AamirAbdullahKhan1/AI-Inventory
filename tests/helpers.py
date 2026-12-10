"""Synthetic documents for tests. No name here comes from a test pack."""
from appctx.extract import verify
from appctx.extract.passes import Doc
from appctx.ledger.parser import parse


def ledger(text, filename="design.md"):
    return parse(text.encode("utf-8"), filename)


def doc_and_index(*texts, application="Demo"):
    ledgers = [ledger(t, f"doc{n}.md") for n, t in enumerate(texts)]
    return [Doc(application, l) for l in ledgers], verify.Index(ledgers), ledgers
