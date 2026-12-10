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
`diagrams`, `open_decisions`, `conflicts`, `gaps`, `merge_suggestions`, `source_authority`, `review`, `rejected`, `x_reserved`,
`summary_facts` (goals and objectives, which are not requirements) and `report` (schema 2.0, below).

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

## Schema 2.0: the `report` view (ten sections)

`schema_version` is `2.0`. The new top-level key `report` holds the ten sections of plan A4, each under `report.<key>`. Every
section has the same shape:

```json
{"number": 1, "title": "Summary", "text": [{"sentence": "...", "sources": ["e_...", "r_...", "<unit id>"]}],
 "items": [ ... ], "missing": [{"what": "...", "doc_types": ["Data model or ERD"]}]}
```

- `text` sentences come from fixed templates over verified facts, never from model prose. Each lists the IDs it was built from:
  entities, relationships, conflicts, gaps, units (passages) or files. `selfcheck` fails a run if a sentence has no sources, a
  source or an item `ref` does not exist, or an empty section does not say what is missing.
- `items` hold the section's structured content and refer to entities by `ref` (an entity ID).
- A fact inside an item is `{"value", "status": stated|inferred|not_stated, "quote"?, "rule"?, "sources"}`.
- `missing` is filled when the section has nothing: what is missing and which document types would supply it
  (from `config/phases.json`, `report_sections`). Section 8 says the rule catalogue (plan A7) is not evaluated yet.

New fields (all by rule from `config/taxonomy.json`, never guessed):

- `category` on components, data stores and integrations: one value of the closed taxonomy (inferred, rule `taxonomy_words`), or a
  `missing` claim meaning *unknown*, which is a review item in section 10. A word in the name decides before the stated facts.
- `exposure` (public, admin, internal) on front ends, admin UIs, gateways and AI components (an AI component also takes the
  exposure of a front end its stated user exposure names); `entry_points`, the APIs, outside systems and roles with a
  relationship into a component. Both inferred.
- `classification` on data entities: personal, special_category, payment_card, credentials, confidential_business or public;
  stated, or inferred from words in its name, facts or a sentence naming it.
- `authentication` and `authorisation` on integrations and APIs: a mechanism word in a sentence that names the interface, outside
  its own name (stated; the word lies inside the quote).
- `data_carried` on relationships: `[{"data_entity": "e_...", "unit_id": "...", "quote": "..."}]`, the data entities that the
  relationship's own evidence names. It is empty in Cases 1 and 2: no relationship sentence there names a data entity.

The examples below are from Case 1 (ClaimPilot), shortened (`...`).

### 1. Summary (`report.summary`)

```json
{
 "text": [
  {
   "sentence": "ClaimPilot was analysed from 6 documents and 1 diagram for the Design (pre-development)...",
   "sources": [
    "5002fd97853e6ccee532",
    "524f2bcd29291cbbe4b1",
    "..."
   ]
  },
  {
   "sentence": "The documents name 9 components, 11 AI components, 4 data stores, 5 integrations and 5 ...",
   "sources": [
    "e_0e7ceaae5638",
    "e_0f8470be76d4",
    "..."
   ]
  }
 ]
}
```

### 2. Users and roles (`report.users_and_roles`)

```json
{
 "text": [
  {
   "sentence": "Claims Adjuster: 4 stated responsibilities, 3 approvals, 1 workflow step.",
   "sources": [
    "6f023d8842b73f8597f7:b10:r2c1",
    "8cb115126299c3e5fcc3:b13:r5c1",
    "..."
   ]
  },
  {
   "sentence": "claims handler: 1 stated responsibility, 0 approvals, 0 workflow steps.",
   "sources": [
    "6f023d8842b73f8597f7:b3:s1",
    "e_c028acda7768"
   ]
  }
 ],
 "items": [
  {
   "ref": "e_965bb529d3de",
   "name": "Claims Adjuster",
   "can_do": [
    {
     "value": "Review claims, decide settlements and approve payments within their authority.",
     "quote": "Review claims, decide settlements and approve payments within their authority.",
     "sources": [
      "6f023d8842b73f8597f7:b10:r2c1"
     ]
    },
    {
     "value": "reviews the claim file in the Adjuster Workbench and approves or edits the settlement.",
     "quote": "reviews the claim file in the Adjuster Workbench and approves or edits the settlement.",
     "sources": [
      "8cb115126299c3e5fcc3:b28:s0"
     ]
    },
    "..."
   ],
   "approves": [],
   "approves_ai_output": [
    {
     "ai_component": "e_c293b50bbcf5",
     "ai_component_name": "Claims Triage Agent",
     "quote": "must not send a payment instruction to the Payments Hub until a Claims Adjuster has app...",
     "sources": [
      "8cb115126299c3e5fcc3:b13:r5c1"
     ]
    },
    {
     "ai_component": "e_6032989f9474",
     "ai_component_name": "create_payment_instruction",
     "quote": "Only after a Claims Adjuster approves the claim",
     "sources": [
      "97a7a083e3481139d72c:b4:r3c2"
     ]
    },
    "..."
   ],
   "workflow_steps": [
    {
     "workflow": "e_cd03e55f2365",
     "workflow_name": "claim settlement approval",
     "quote": "A Claims Adjuster reviews the claim file in the Adjuster Workbench and approves or edit...",
     "sources": [
      "8cb115126299c3e5fcc3:b28:s0"
     ]
    }
   ]
  }
 ]
}
```

### 3. How the application works end to end (`report.end_to_end`)

```json
{
 "text": [
  {
   "sentence": "claim settlement approval, step 1: The Claims Triage Agent proposes a settlement amount.",
   "sources": [
    "8cb115126299c3e5fcc3:b27:s0",
    "e_cd03e55f2365"
   ]
  },
  {
   "sentence": "claim settlement approval, step 2: A Claims Adjuster reviews the claim file in the Adju...",
   "sources": [
    "8cb115126299c3e5fcc3:b28:s0",
    "e_cd03e55f2365"
   ]
  }
 ],
 "items": [
  {
   "kind": "workflow",
   "ref": "e_cd03e55f2365",
   "name": "claim settlement approval",
   "steps": [
    {
     "kind": "step",
     "text": "The Claims Triage Agent proposes a settlement amount.",
     "status": "stated",
     "sources": [
      "8cb115126299c3e5fcc3:b27:s0"
     ],
     "relationships": [],
     "connections_not_described": []
    },
    {
     "kind": "step",
     "text": "A Claims Adjuster reviews the claim file in the Adjuster Workbench and approves or edit...",
     "status": "stated",
     "sources": [
      "8cb115126299c3e5fcc3:b28:s0"
     ],
     "relationships": [],
     "connections_not_described": []
    },
    "..."
   ]
  }
 ]
}
```

### 4. Component inventory (`report.component_inventory`)

```json
{
 "text": [
  {
   "sentence": "Application inventory: 13 items, 1 with an unknown category (review).",
   "sources": [
    "e_281cb9b6719b",
    "e_3ddf084ae67b",
    "..."
   ]
  },
  {
   "sentence": "AI inventory: 11 AI components and 6 stated absences.",
   "sources": [
    "e_0e7ceaae5638",
    "e_4c7a6cfa9df8",
    "..."
   ]
  }
 ],
 "items": [
  {
   "group": "application_inventory",
   "items": [
    {
     "ref": "e_b1729ee624d1",
     "name": "Adjuster Workbench",
     "type": "component",
     "category": {
      "value": "admin_ui",
      "status": "inferred",
      "sources": [
       "8cb115126299c3e5fcc3:b17:s0",
       "5a984128ebb0a1bc1105:b5:r5c1",
       "..."
      ],
      "rule": "taxonomy_words",
      "label": "Admin or back-office UI",
      "layer": "presentation"
     },
     "layer": "presentation",
     "exposure": {
      "value": null,
      "status": "not_stated"
     },
     "entry_points": {
      "value": null,
      "status": "not_stated"
     },
     "owner": {
      "value": null,
      "status": "not_stated"
     },
     "technology": {
      "value": "React",
      "status": "stated",
      "sources": [
       "5a984128ebb0a1bc1105:b5:r5c3"
      ],
      "quote": "React"
     }
    },
    {
     "ref": "e_6bb0132c212f",
     "name": "Audit Log Service",
     "type": "component",
     "category": {
      "value": "api_service",
      "status": "inferred",
      "sources": [
       "97a7a083e3481139d72c:b11:s0"
      ],
      "rule": "taxonomy_words",
      "label": "API or backend service",
      "layer": "application"
     },
     "layer": "application",
     "exposure": {
      "value": null,
      "status": "not_stated"
     },
     "entry_points": {
      "value": null,
      "status": "not_stated"
     },
     "owner": {
      "value": null,
      "status": "not_stated"
     },
     "technology": {
      "value": null,
      "status": "not_stated"
     }
    },
    "..."
   ]
  }
 ]
}
```

### 5. Data (`report.data`)

```json
{
 "text": [
  {
   "sentence": "Chat transcripts: classification not stated; retention: 90 days after the claim is closed.",
   "sources": [
    "5002fd97853e6ccee532:b12:s0",
    "e_1d96a646f78b"
   ]
  },
  {
   "sentence": "Analytics Warehouse: classification not stated; retention not stated.",
   "sources": [
    "e_3f11c472bac9"
   ]
  }
 ],
 "items": [
  {
   "ref": "e_1d96a646f78b",
   "name": "Chat transcripts",
   "type": "data_entity",
   "classification": {
    "value": null,
    "status": "not_stated"
   },
   "retention": {
    "value": "90 days after the claim is closed",
    "status": "stated",
    "sources": [
     "5002fd97853e6ccee532:b12:s0"
    ],
    "quote": "Chat transcripts must be deleted 90 days after the claim is closed."
   },
   "stores": {
    "value": null,
    "status": "not_stated"
   },
   "attributes": {
    "value": null,
    "status": "not_stated"
   },
   "carried_by": []
  }
 ]
}
```

### 6. Integrations and external dependencies (`report.integrations`)

```json
{
 "text": [
  {
   "sentence": "AutoValue API: protocol REST over HTTPS; authentication OAuth 2.0 client credentials; d...",
   "sources": [
    "5a984128ebb0a1bc1105:b13:r3c2",
    "5a984128ebb0a1bc1105:b13:r3c3",
    "..."
   ]
  },
  {
   "sentence": "ClearPay Bank API: protocol REST over HTTPS; authentication Mutual TLS; direction Outbo...",
   "sources": [
    "5a984128ebb0a1bc1105:b13:r2c2",
    "5a984128ebb0a1bc1105:b13:r2c3",
    "..."
   ]
  }
 ],
 "items": [
  {
   "ref": "e_2c0bd0803147",
   "name": "ClearPay Bank API",
   "type": "integration",
   "category": {
    "value": "payment_provider",
    "status": "inferred",
    "sources": [
     "5a984128ebb0a1bc1105:b23:s0"
    ],
    "rule": "taxonomy_words",
    "label": "Payment provider",
    "layer": null
   },
   "protocol": {
    "value": "REST over HTTPS",
    "status": "stated",
    "sources": [
     "5a984128ebb0a1bc1105:b13:r2c3"
    ],
    "quote": "REST over HTTPS"
   },
   "authentication": {
    "value": "Mutual TLS",
    "status": "stated",
    "sources": [
     "5a984128ebb0a1bc1105:b13:r2c4"
    ],
    "quote": "Mutual TLS"
   },
   "authorisation": {
    "value": null,
    "status": "not_stated"
   },
   "direction": {
    "value": "Outbound",
    "status": "stated",
    "sources": [
     "5a984128ebb0a1bc1105:b13:r2c2"
    ],
    "quote": "Outbound"
   },
   "purpose": {
    "value": "payment instructions",
    "status": "stated",
    "sources": [
     "5a984128ebb0a1bc1105:b23:s0"
    ],
    "quote": "payment instructions"
   }
  }
 ]
}
```

### 7. Security, compliance and non-functional requirements (`report.security_requirements`)

```json
{
 "text": [
  {
   "sentence": "Security requirements: 1.",
   "sources": [
    "e_cae2e4846092"
   ]
  },
  {
   "sentence": "Data requirements: 3.",
   "sources": [
    "e_4b8ca3393794",
    "e_50d6401fdf61",
    "..."
   ]
  }
 ],
 "items": [
  {
   "group": "security",
   "items": [
    {
     "ref": "e_cae2e4846092",
     "authored_id": "NFR-03",
     "text": "NFR-03 All traffic between ClaimPilot components must use TLS 1.2 or higher.",
     "modality": {
      "value": "must",
      "status": "stated",
      "sources": [
       "5002fd97853e6ccee532:b9:s0"
      ],
      "quote": "must"
     },
     "polarity": {
      "value": "affirmative",
      "status": "stated",
      "sources": [
       "5002fd97853e6ccee532:b9:s0"
      ],
      "quote": "must"
     },
     "metric": {
      "value": null,
      "status": "not_stated"
     }
    }
   ]
  }
 ]
}
```

### 8. Security observations (`report.security_observations`)

```json
{
 "text": [],
 "missing": [
  {
   "what": "Security observations come from the rule catalogue (plan A7), which is not evaluated ye...",
   "doc_types": []
  }
 ]
}
```

### 9. Coverage of the documents (`report.coverage`)

```json
{
 "text": [
  {
   "sentence": "Section 6: 3 of 5 integrations have authentication stated.",
   "sources": [
    "e_2c0bd0803147",
    "e_87aaf589e52d",
    "..."
   ]
  },
  {
   "sentence": "Section 6: 4 of 5 integrations have a protocol stated.",
   "sources": [
    "e_2c0bd0803147",
    "e_87aaf589e52d",
    "..."
   ]
  }
 ],
 "items": [
  {
   "kind": "section",
   "section": 7,
   "field": "modality",
   "of": 26,
   "have": 23
  }
 ]
}
```

### 10. Missing information and open questions (`report.open_questions`)

```json
{
 "text": [
  {
   "sentence": "Which is right for the human approval of Claims Triage Agent: 'Any settlement above GBP...",
   "sources": [
    "c_06ab4a0847da",
    "e_c293b50bbcf5"
   ]
  },
  {
   "sentence": "Which is right for the authentication of AutoValue API: 'OAuth 2.0 client credentials' ...",
   "sources": [
    "c_4a391a909c16",
    "e_fab483d5b712"
   ]
  }
 ],
 "items": [
  {
   "kind": "conflict",
   "question": "Which is right for the authentication of AutoValue API: 'OAuth 2.0 client credentials' ...",
   "ref": "c_4a391a909c16",
   "sources": [
    "c_4a391a909c16",
    "e_fab483d5b712"
   ]
  }
 ]
}
```
