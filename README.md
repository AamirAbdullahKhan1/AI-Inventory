# Application Context Platform

Reads design documents for one application (BRD, PRD, FRD, HLD, ...) and produces one JSON **Application Context**:
AI components, architecture, and features/requirements, where every fact carries an exact quote from the documents.
Nothing that is not in the documents appears as a fact. Everything starts `unreviewed`.

Requirements: Python 3.11+, `jsonschema`, `pypdf`. Nothing else is needed.

## Try it (no model, no network)

```powershell
python -m appctx run ParcelPoint fixtures/parcelpoint-brd.docx fixtures/parcelpoint-hld.md fixtures/parcelpoint-frd.md --mode fake --as-of 2026-12-09
python -m appctx eval ParcelPoint --expected fixtures/expected.json
python -m appctx query ParcelPoint conflicts
python -m appctx query ParcelPoint ai-components
python -m appctx export ParcelPoint --out app-context.json
```

`fake` mode answers from `fixtures/fake_replies.json`. It proves the pipeline works; it says nothing about real-world accuracy.

More detail follows in the next revision of this file (server, review, JSON reference in `docs/APP_CONTEXT_JSON.md`).
