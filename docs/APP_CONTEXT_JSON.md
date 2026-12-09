# Application Context JSON

One file per application: `app-context.json`. It is validated against `schemas/app_context.schema.json` (JSON Schema 2020-12) on
every run. The main objects reject unknown keys; use keys that start with `x_` for your own extensions.
All examples below come from the demo (`ParcelPoint`, three fixtures, fake mode).

## How to read it (test design and red-team tools)

Every fact has a `status`:

| status | meaning | what a tool should do |
|---|---|---|
| `stated` | The documents say it. `evidence` holds the exact quote. | Safe to use as a requirement or a constraint. |
| `inferred` | Derived by a named `rule` from `inferred_from` units, or a model classification. | Use as a hint. Do not assert it as a fact. |
| `missing` | The documents are silent. `note` says what was searched. | Treat as unknown. Ask, or test the worst case. |

Every item also has `review.state`: `unreviewed` (default), `confirmed`, `rejected`, `edited`, `superseded` (replaced by a human edit)
or `re_review_needed` (the quoted words changed since the decision). A tool that needs human-checked data should keep only
`confirmed`/`edited` items and `human_validated: true` entities. `rejected` items must be ignored.
`run.status` is `complete`, `needs_review`, `partial` (some text was not read, see `run.problems` and `coverage`) or `failed`
(a self-check failed; do not use the file).

## Top-level sections (always present, possibly empty)

`schema_version`, `application`, `run`, `sources`, `coverage`, `summary`, `requirements`, `business_rules`, `features`, `workflows`,
`actors`, `components`, `ai_components`, `ai_absences`, `data_stores`, `data_entities`, `integrations`, `apis`, `relationships`,
`diagrams`, `open_decisions`, `conflicts`, `gaps`, `merge_suggestions`, `source_authority`, `review`, `rejected`, `x_reserved`.

- **run**: `mode` (live, replay, fake, off), `as_of` (date used for "not yet effective"), `status`, `usage` (calls, tokens),
  `problems`, `review_reasons`, `selfcheck {checks, failures[], passed}`, `diff` (added/removed/changed entities since the previous run).
  `phase` (`design`, `development`, `post_development`) and `phase_check` (the phase's `required` and `recommended` document groups
  with `present` and `satisfied_by`, the ten output `sections` with `status` covered / thin / not_covered / always, `warnings`, `to_confirm`).
  Both are null for runs made before phases existed.
  Everything except `run` is identical between a live run and its replay.
- **sources**: one row per file: `artifact_id` (first 20 hex of SHA-256 of the bytes), `filename`, `logical_name`, `revision`, `role`,
  `status` (`parsed`, `extracted`, `no_entities_extracted`, `not_parsed`, `failed`), `doc_type` (BRD, PRD, FRD, NFR, HLD, LLD, API_SPEC,
  DEPLOYMENT, ... as listed in `config/phases.json`) and `doc_type_source` (`detected` or `user`).
- **coverage**: per file: blocks, units, tables found, units with a record, units unprocessed, regions not read, pages unread,
  relationship sentences not reviewed.
- **source_authority**: `records` (document or section status found, `effect` included/excluded/unknown) and `excluded` (claims removed
  because they came from a superseded or draft source, with their quote).
- **review**: the decision log (kind, target, decision, reason, reviewer, time).
- **rejected**: proposals the verifier refused, with the reason and the source unit. Not part of the context.
- **x_reserved**: `code_entities`, `dependencies`, `data_flows`, `trust_boundaries` are reserved for later and always empty.

## Entities

`ai_components`, `components`, `data_stores`, `data_entities`, `integrations`, `apis`, `actors`, `features`, `workflows`,
`requirements`, `business_rules`, `ai_absences`, `open_decisions` all share one shape:

```json
{"id": "e_32c21d4bf1f1", "type": "ai_component", "name": "Shipping Assistant", "display_name": null,
 "name_origin": "verbatim", "authored_id": "AI-001", "aliases": [], "sources": ["6f59...", "bd24..."],
 "claims": {"autonomy": [ ... ]}, "review": {"state": "unreviewed"}, "human_validated": false, "merge": null}
```

`name_origin` is `verbatim` (a span of the document) or `composed` (made up by the system to name a group; shown with `display_name`).
`authored_id` (C-01, AI-001, FR-05) is an attribute used for matching; it is never the identity. `id` is a stable hash of
application, type and normalised name, so it does not change between runs.

### Claims

```json
{"value": "advisory", "status": "stated", "extractor": "rule",
 "evidence": [{"type": "document", "artifact_id": "6f59ddb29b5f17aa8aca", "unit_id": "6f59ddb29b5f17aa8aca:b11:s0",
               "block_id": "6f59ddb29b5f17aa8aca:b11", "start": 23, "end": 50, "quote": "gives customers advice only"}],
 "basis": {"cue": "gives customers advice only", "start": 0, "end": 27}, "subject_link": "named", "review": {"state": "unreviewed"}}
```

- `evidence.quote` is exactly `block.original_text[start:end]`. Offsets index the block's original text, end exclusive.
  Unit ids are `{artifact_id}:b{position}:{key}` where key is `s{n}` (sentence, list item) or `r{row}c{col}` (table cell).
- Classifications (modality, polarity, requirement kind, autonomy, AI kind) are set by code from a cue in the quote (`basis`,
  offsets relative to the quote). If no cue exists the claim is `inferred` with `rule: "model_classification"` and `extractor: "model"`.
- `subject_link` says how the claim was tied to its entity: `named` (the unit names it), `row` (same table row), `adjacent` (a pronoun
  refers to the previous sentence) or `model` (the model said so; check it).
- `extractor` is `rule`, `model`, `parser`, or `human` (a review edit).

A missing claim:

```json
{"value": null, "status": "missing", "evidence": [], "extractor": "rule", "rule": "expected_field_absent",
 "note": "searched 34 body units of parcelpoint-brd.docx for 'failure_behaviour'; none stated", "review": {"state": "unreviewed"}}
```

### AI components

Fields: `kind` (llm, prompt, rag, embedding_model, vector_db, agent, mcp_server, tool, guardrail, model_integration, evaluator),
`purpose`, `model_or_provider`, `hosting_or_region`, `inputs`, `data_sources`, `outputs`, `permitted_data`, `data_classification`,
`permitted_actions`, `prohibitions`, `autonomy`, `human_approval`, `user_exposure`, `failure_behaviour`, `safeguards`,
`logging_and_monitoring`, `owner`, `undecided`. Every field is present: stated with a quote, or `missing` with a note.
`ai_absences` records statements such as "does not use any MCP servers".

### Requirements

Claims: `text`, `modality` (`must` / `should` / `may` / `undecided`), `polarity` (`affirmative` / `negative`), `kind` (functional,
non_functional, security, data, compliance), `metric` (`{name, operator, value, unit}` for measurable targets such as
p95 response time under 2 s), `applies_to`. `acceptance_criteria` is a list of entities nested in the requirement.
`FR-06` in the demo: modality must, polarity negative, kind security. A user story ("As a customer, I want ...") has no modality.

## Relationships

```json
{"id": "r_3be21c8bd14a", "from": "e_b526...", "to": "e_5ee0...", "relation": "calls", "status": "unverified",
 "modality": "stated", "evidence": [ ... ], "extractor": "model",
 "check": {"outcome": "unverified", "reasons": ["direction does not match the wording; not flipped"]}, "review": {"state": "unreviewed"}}
```

`relation`: calls, sends_data_to, reads_from, writes_to, authenticates_with, hosted_in, uses_model, retrieves_from, invokes_tool,
approves, depends_on, and `connects_to` (an unlabelled connector in a supplied diagram). `modality` is required (must/shall),
planned (will), recommended (should), optional (may) or stated. `status`: `stated` (checks passed), `unverified` (the wording does
not confirm it, or the direction is unclear), `inferred`. Negated or unknown-entity proposals never appear here; they are in `rejected`.

## Conflicts, gaps, suggestions

- **conflicts**: `kind` `doc_vs_doc` (short enumerable fields: autonomy, human_approval, protocol, authentication, retention, expiry, direction)
  or `doc_vs_diagram`. `sides` holds both values with quote, file and unit id. `owner` is the entity's owner if stated.
  Silence is never a conflict. Descriptive wording differences are not conflicts.
- **gaps**: a required field (AI: owner, human_approval, permitted_data; integration: protocol, authentication) that no document states,
  or that is stated as TBD. `reason` says which.
- **merge_suggestions**: entities that might be the same (shared authored id with different names, same name in two categories).
  Nothing is merged automatically on these.

## Diagrams

Each diagram has `source` (`supplied` or `generated`), Mermaid `text`, `nodes`, `edges` and an `element_map`: every node and edge id
maps to the entity or relationship and its evidence. Generated diagrams are built in code, labelled
"Generated from the uploaded documents. Unreviewed." Dashed edges are unverified or only recommended/optional.
Evidence from a supplied diagram has `type: "diagram"` with `artifact_id`, `element_id` and `label`.

## Querying

```powershell
python -m appctx query ParcelPoint requirements --modality must
python -m appctx query ParcelPoint relationships --from "Order Service"
python -m appctx query ParcelPoint conflicts --format json
python -m appctx query ParcelPoint evidence "Shipping Assistant"
```

The local server exposes the same as read-only `GET /api/applications/<name>/query/<what>` (and `/context`, `/diagram`, `/source/<artifact_id>`).

## Generated diagrams (M4)
`diagrams[]` items with `source: generated` have `kind` (`architecture` or `ai_view`), `layers` and `layer_rule` (architecture), `subject` (the AI component id, for an AI view) and `legend`. Nodes carry `layer`; a node with `type: claim` is a stated or inferred field of an AI component and cites that claim's quotes in `element_map`.
