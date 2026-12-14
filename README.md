# Application Context Platform -

Give it the design documents of one application (BRD, PRD, FRD, NFR, HLD, LLD, with or without diagrams). It produces one JSON
**Application Context** that other tools can query:

- **AI components**: LLMs, prompts, RAG pipelines, embedding models, vector databases, agents, MCP servers, tools, guardrails, evaluators,
  with purpose, permitted data and actions, human oversight, owner, and what is undecided.
- **Architecture**: components, actors, data stores, integrations and their relationships, as a diagram.
- **Functional content**: features and requirements with must/should/may, positive or negative wording, acceptance criteria,
  business rules and measurable non-functional targets.

The rule that shapes everything: **nothing that is not in the documents appears as a fact.** A `stated` fact carries the exact quote
(file, block, unit, offsets). Derived facts are `inferred` and name their rule and sources. Expected but absent facts are `missing`
and say what was searched. Everything is `unreviewed` until a person decides.

## Requirements

Python 3.11 or newer, plus `jsonschema` and `pypdf`:

```powershell
python -m pip install jsonschema pypdf
```

If `pypdf` is missing, PDF files are reported as not parsed. Nothing else is installed or needed.

## Reproduce the demo (no model, no network)

From a fresh clone, in the repository folder:

```powershell
python -m appctx run ParcelPoint fixtures/parcelpoint-brd.docx fixtures/parcelpoint-hld.md fixtures/parcelpoint-frd.md --mode fake --as-of 2026-12-09
python -m appctx eval ParcelPoint --expected fixtures/expected.json
python -m appctx query ParcelPoint conflicts
python -m appctx query ParcelPoint ai-components
python -m appctx export ParcelPoint --out app-context.json
```

Expected: status `needs_review`, self-check 0 failures, 3 conflicts and 2 gaps found, the Tracking Service / Label Service pair
(both labelled C-07) kept apart, all seven deliberately bad proposals rejected or marked unverified, and the superseded "SMS receipts"
section excluded. The state is stored in `data/appctx.sqlite` (git-ignored); use `--data-dir` to put it elsewhere.

Try a revision: `python -m appctx run ParcelPoint fixtures/revisions/parcelpoint-hld.md --mode fake --as-of 2026-12-09`. The same logical
file (same name stem) becomes revision 2, the run reports which entities changed, and review decisions whose quotes did not change survive.

## Use the web page

```powershell
python -m appctx serve
```

Open http://127.0.0.1:8765/ (the server accepts local requests only). The page is a four-step wizard:
1. Name the application and choose its phase: design, development or post-development.
2. See the documents that phase needs (required and recommended). Missing ones warn, never block.
3. Upload. Each file's type is detected from its content, with the reasons; correct it in the drop-down or press Confirm.
4. Check the coverage preview for the ten output sections, pick a mode and process.
Tabs: Summary, AI components, Features and requirements, Architecture (click an element to see its quotes, filter by status),
Conflicts and gaps, Rejected, Sources (click "Show in source" on any quote), JSON (search, copy, download).
Every item has Confirm / Reject (and Edit for claims); each needs your name and a reason. "Delete application" removes its runs, reviews
and cached model answers.

## Live model, packs and limits (M4)
Settings live in `azure.env` (never printed, logged or committed). Live runs need the consent box in the page or `--live-consent` on the command line.
```
python -m appctx pack <app> <folder> --mode replay|live --expected <key.json>   # every file in <folder>\documents, then eval
python -m appctx usage                                                           # live tokens used this session (cap 20,000,000 input)
```
Per-run limits default to 400 calls / 3,000,000 input / 400,000 output tokens, with ceilings 1,000 / 8,000,000 / 1,000,000 (`APPCTX_MAX_CALLS`, `APPCTX_MAX_INPUT_TOKENS`, `APPCTX_MAX_OUTPUT_TOKENS`); the page and `--max-*` flags may lower them, never raise them. Optional `APPCTX_PRICE_INPUT_PER_1M` and `APPCTX_PRICE_OUTPUT_PER_1M` turn on cost estimates. Every live response is cached, so `--mode replay` repeats a run with no calls.

## Phases from the command line
```
python -m appctx phase <app>                                   # checklist, detected types with reasons, coverage preview
python -m appctx phase <app> --set development                 # store the phase
python -m appctx phase <app> --type spec.docx=BRD+FRD --by Ana # correct a type (first is the main type, the rest are also covered)
python -m appctx run <app> --phase post_development            # or pack ... --phase ...
```
Document types and what each phase requires are in `config/phases.json`.

## Modes

| mode | what it does |
|---|---|
| `fake` | Scripted replies from `fixtures/fake_replies.json`. Proves the pipeline. Never touches the network. |
| `replay` | Answers only from the local cache. A miss is an error; it never falls back to a live call. |
| `live` | Calls the configured Azure OpenAI deployment. Needs `--live-consent` (or the checkbox) and settings in the environment or a git-ignored `azure.env`: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, optional `AZURE_OPENAI_REASONING_EFFORT`. Limits: 200 calls and 2,000,000 input tokens per run (`--max-calls`, `--max-input-tokens`). |
| `off` | No model. Files are parsed and diagrams read; the prose is not analysed and the run says so. |

The cache stores responses only (use `--store-prompts` to keep prompts too). Keys are never printed or logged.

## How it checks itself

- **selfcheck** runs after every run (and on demand: `python -m appctx selfcheck ParcelPoint`): schema validation, every quote equals the
  source text at its offsets, stated text appears in its quote, classifications have a cue or are marked inferred, inferred claims name
  rule and sources, missing claims have a note, all ids exist, solid edges are stated, every diagram element is mapped. Any failure marks the run `failed`.
- **eval** compares a run with a hand-written answer key (`fixtures/expected.json`) and prints precision, recall, misses and extras.

## Layout

```
appctx/ledger     parse DOCX/PDF/MD/TXT/diagrams into blocks and units with exact offsets
appctx/model      providers (live, replay, fake, off), cache, budget
appctx/extract    sections, prompts, classification cues, verifier, the three passes, features
appctx/resolve    merge across documents, conflicts, gaps, source authority, supplied diagrams
appctx/diagrams   Mermaid and draw.io parsing, diagram generation
appctx/store      SQLite storage (WAL)
appctx/core       pipeline, export, selfcheck, eval, query, review
appctx/server     local web server and the single-page UI (Mermaid is vendored in static/vendor)
schemas/          app_context.schema.json
fixtures/         three synthetic documents, answer key, scripted replies
docs/             APP_CONTEXT_JSON.md (the format), DECISIONS.md (status and decisions)
```

## Known limits

- The fixtures, the answer key and the scripted replies were written together with the extractor. Demo results prove the pipeline,
  not real-world accuracy; a live run is the first honest measure.
- Images and OCR are not read; images are stored as "uploaded, not parsed". PDF tables are basic. XLSX and PPTX are not supported.
- Only the latest revision of each logical file feeds the context.
