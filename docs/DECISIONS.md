# Decisions and build status

## Build status

**Done (M1, tag `m1`):** ledger parser, contracts, model gateway (live / replay / fake / off, cache, budget, consent), passes 1-3,
verifier with rejected list, merge, conflicts, gaps, source authority, SQLite store, export, JSON Schema, selfcheck, eval, query, review, CLI.

**Done (M2, tag `m2`):** multi-document runs, revisions with diff, review survival across revisions, relationship checks
(negation, modality, wording, direction), generated diagrams, local server with upload / status / Summary / Architecture / JSON.

**Done (M3, tag `m3`):** all UI tabs with review controls and source highlighting, supplied-diagram parsing (Mermaid, draw.io including
compressed), `doc_vs_diagram` conflicts and diagram-only components, source authority with dates, query endpoints, delete and retention option,
`docs/APP_CONTEXT_JSON.md`, README walk-through.

**M4 complete (tag m4):** live readiness, checkpoint live run, parser structure, Case 1 rounds, layered and AI-view diagrams, UI fixes.

**v2 in progress (plan: `docs/PLATFORM-V2-PLAN.md`).** M5 slice 1 done: phases, `config/phases.json`, content-based document-type
classifier with user correction, the four-step wizard (phase, checklist, upload and confirm types, coverage preview), phase and types
recorded on each run and in the export. Still open for M5: the Case 2 live baseline (only when the user says go).
Use case 1, step 1 done (UI redesign): three screens with hash routing (Applications cards, New analysis stepper with one step at a time,
Results with left navigation); developer controls (mode, limits, keep prompts) behind a collapsed Advanced disclosure, open by default
only with `serve --dev`; review controls only when the Review mode switch is on, reviewer name asked once per browser session; plain
labels (Stated in documents / Inferred (rule shown) / Not stated, passages, facts) with one legend behind "?"; run progress by stage
from run events (stage events added; they are not in the export). Replay output and eval unchanged.

**Accuracy and efficiency round (replaces use case 1 step 2; plan `FORK-PROMPT-ACCURACY-ROUND.md`).**
Slice 0 done: `eval` reads the optional key fields `aliases`, `also_acceptable` (strict and lenient precision),
`forbidden_relationships`, `not_conflicts`, `not_actors`; metrics compare operator, value and unit only; totals and requirement-field
accuracy are reported. Every run carries an `efficiency` block (calls, input and output tokens, ratio, seconds, tokens per 1,000
characters, per document); tokens are those each answer cost when produced, so a replay reports the live figures.
Baselines (from the existing live answers): Case 1 recall 0.957, precision 0.68, 18 calls, 29,859 in / 24,630 out (ratio 0.83),
916 s; Case 2 recall 0.947, precision 0.70, 17 calls, 25,235 in / 20,252 out (ratio 0.80), 926 s. Cases 3 and 4 baselines: pending
the user's approval of live runs.
Slice 1 done: deterministic table reader (`appctx/extract/tables.py`, header synonyms in `config/tables.json`). Requirement tables
take modality from a priority cell (MoSCoW or a legend-defined code; the cell beats the sentence's verb), kind from a category cell
and the metric from a target cell; inventory tables (also transposed) create entities of the table's type with their fields as
`stated` claims; "-", TBD, n/a, "planned ..." and blank cells give `missing` claims; evidence is the cell with exact offsets. The model
pass adds no second claim for a field a table row already gave. Replay: Case 2 requirement fields modality 11/21 -> 21/21,
kind 5/7 -> 7/7, metric 0/3 -> 3/3; Case 1 and ParcelPoint unchanged; selfcheck 0 failures.
Slice 2 done: admission rules and taxonomy (`appctx/resolve/admission.py`), applied after merging and before conflicts and gaps.
Requirements need an ID, a modal word, a priority cell or user-story form; goal and background lines become `summary_facts` (new
export section); labelled rules ("Rule 1:", "BR-01" under a rules heading) are business rules even when no proposal named them; data
entities need a non-generic name and a stated property; features only from feature/epic/capability tables, lists or headings; a team
named as an owner is not an actor; connects_to only from diagram connectors; one name, one type (an inventory table's type wins, the
more specific register first; a component is never also an integration) with a `type_conflict` review item; glossary and "called X in
older documents" aliases. Replay: Case 1 recall 0.957, precision 0.68 -> 0.80; Case 2 recall 0.947 -> 0.969, precision 0.70 -> 0.83.
Slice 3 done: gaps and conflicts run on the merged, admitted entities. Durations compare on calendar averages (84 months = 7
years). Approval statements compare amounts and scope ("every X" against "only X with Y"); an approval requirement that names no
subject is compared with an AI component's approval statements about the same approved object. Direction conflicts only between
explicit one-way labels. Not done: a note under a table qualifying a cell (no general rule found that the tuning cases exercise).
Replay: Case 2 conflicts 3/4 -> 4/4, recall 0.977, precision 0.83; Case 1 unchanged.
Slice 4 done (not yet measured live): compact reply shapes (short keys, `"q":"*"` for a whole-unit quote, `"v":"="` for a value equal
to its quote, no nullable fields except where a value may be absent), a minified-JSON instruction and shorter, stable instructions;
the table reader now runs before the model and the cells it read are not sent again (requirement tables keep only the sentence for the
facts pass; inventory tables keep names and unmapped columns). Estimate from re-encoding the cached live replies: output characters
down to about 30% (Case 1 231,165 -> 71,106; Case 2 62,608 -> 18,358); document text sent down to 81% (Case 1) and 72% (Case 2).
The prompts changed, so the Case 1 and 2 caches no longer answer: replay of those cases needs a new live round. The fake provider
drops a scripted entry whose unit the request did not show (an ambiguous match is still an error); fixtures converted to the compact shape.
Live round 1 (Cases 1 and 2, new prompts): total tokens Case 1 54,489 -> 35,882 (-34%), Case 2 45,487 -> 26,265 (-42%); output/input
0.51 and 0.46. Fixes from it, all post-model: an entity named exactly as the application is rejected (the application itself); a store
or component whose name carries an AI word (prompt, LLM, embedding, guardrail, evaluator, agent) becomes an AI component unless a table
types it; a requirement without an ID that opens with the name of a system part or the application is a design statement about it, not
a requirement; when the documents label their business rules (Rule 1:, BR-01), unlabelled if/when sentences are not further rules;
merge suggestions naming an entity removed later are dropped (selfcheck failure); an excluded unit is listed in full unless a dropped
claim already quotes all of it. The deployment is a reasoning model: hidden reasoning counts as output (grouping replies cost more
tokens than their characters), so reasoning tokens are now recorded, and an AZURE_OPENAI_REASONING_EFFORT set in the environment for a
run is part of the cache key (unset, keys are unchanged).
Live round 2 ran with AZURE_OPENAI_REASONING_EFFORT=low: reasoning fell to about 8% of output, output/input 0.31 (Case 1) and
0.29 (Case 2), total tokens 41% and 47% below the baselines, run time 916 s -> 124 s and 926 s -> 97 s, with no loss of recall. Fixes
after it: requirement sentences in rule-read tables go back to the inventory pass (entities named only there were lost); relation
names follow the target (calls to an AI tool or MCP server is invokes_tool, retrieves_from a non-store is reads_from); a sentence
that opens with a known data entity or store and states a retention period is a retention claim for it in any document. Round 3
replay: Case 1 recall 0.979, precision 0.825; Case 2 recall 0.985, precision 0.849; conflicts 4/4 in both. The remaining precision
loss is mostly AI fields the documents do state but the keys do not list, and Case 2 diagram connectors without labels.

**M6 (taxonomy, threat-model fields, ten-section report, schema 2.0).** The admission rules and one-name-one-type of plan A5 landed
in the accuracy round; this milestone adds the rest. Decisions:
- The closed taxonomy (`config/taxonomy.json`, versioned) is applied by rule from words in an entity's name, then its stated facts,
  not by the model. The plan said the model picks from the list; doing it in code keeps the prompts, and so every cached answer,
  unchanged, and the result is reproducible. No word means `unknown`: a `missing` category claim that is a question in section 10.
- `exposure` is read only for front ends, admin UIs, gateways and AI components; people words ("customers", "candidates") count only
  for front ends, because back-end and AI parts are named in sentences about the people whose data they handle. An AI component
  also takes the exposure of a front end that its stated user exposure names.
- `authentication`/`authorisation` on interfaces: a mechanism word in a sentence naming the interface, outside the interface's own
  name (an identity provider called "... ID" is not thereby authenticated). `classification` on data entities, `entry_points`
  and `data_carried` on relationships are rule-derived; nothing is guessed. `data_carried` is empty in Cases 1 and 2 because no
  relationship sentence there names a data entity.
- `report` (sections 1 to 10) is built in `appctx/core/report.py` from the verified export: templated sentences, each with the IDs
  it came from. An empty section names the document types that would fill it (`config/phases.json`, `report_sections`).
  Section 8 says the rule catalogue (A7, milestone m7) is not evaluated yet. `selfcheck` checks every sentence's sources, every
  item reference, empty sections and `data_carried`.
- Schema 2.0: `report` is required; `data_carried` is allowed on relationships. The Results navigation is the ten sections plus
  "Export and technical details"; old links (overview, ai, arch, issues) land on their section, and every earlier view is kept
  inside a section (AI components and the inventory details in 4, diagrams in 3, features and requirements in 7, conflicts,
  gaps and open decisions in 10, the source reader in 9).
- One name with two types remains in Case 1: "Adjuster Workbench" is a component and also a feature. Both are in the answer key; the
  merge step already lists it as a review item (`category_merge`), so it is kept, not merged.
Eval unchanged by replay: Case 1 recall 0.979, precision 0.825 (features 1.0, requirements 0.96, data entities 1.0); Case 2 recall
0.985, precision 0.849. Replays identical; selfcheck 0 failures.
M6 follow-up: a server started before the m6 update built documents without `report` while self-check read the new schema from
disk, so the run failed at the last step ("'report' is a required property"). The schema is now read once with the code, so a
running server always checks against the schema that matches its own code; the server also notices when its code, schema or
config change after it starts, shows a banner and refuses new runs until it is restarted. UI fix: the Results screen switched
application before the new results had loaded, so a failed load showed the previous application's results under the new name.

**Next:** M6 (taxonomy, admission rules, one entity one type, the ten-section `report` view). Case 2 runs live only when the user says so.

**Known problems:**
- The fixtures, answer key and fake replies were written by the same agent that wrote the extractor. Fake-mode results prove the
  pipeline works as designed; they say nothing about real-world accuracy.
- No live model call has been made, so `live.py` (Azure transport, retries, truncation handling) is untested against a real service.
- The UI was exercised in the in-app browser only (1280 and 1024 px, keyboard-only wizard and quote, no console errors); no screen-reader pass.
- `style-src 'unsafe-inline'` is allowed in the CSP because Mermaid injects a `<style>` element into its SVG.
- Mermaid element clicks on the drawn SVG are not wired; the "Elements" list under each diagram provides the click-through to quotes.

## Decisions

Each entry is one decision. Newest at the bottom.

- **Old project is read-only reference.** Only `mermaid.min.js`, its LICENSE and SOURCE were copied (see Vendored files).
- **Vendored files.** `appctx/server/static/vendor/mermaid.min.js`: Mermaid 11.12.2, SHA-256
  `d0830a6c05546e9edb8fe20a8f545f3e0dc7c4c3134d584bad9c13a99d7a71e0`; upstream tarball SHA-256
  `c4ab1840638b1735135090c667382e89cc353b46b56761514a3d0a8a80963832`.
- **Location.** The project lives inside OneDrive because the user chose that folder. SQLite WAL files inside a synced folder
  can be locked by the sync client; `data/` is git-ignored and `--data-dir` moves it elsewhere.
- **Line endings.** `.gitattributes` keeps LF and marks `fixtures/**` as non-text so fixture bytes (and artifact ids) never change.
- **Artifact id** is the first 20 hex characters of SHA-256 of the bytes, so renaming a file never changes it.
- **Quotes are located with flexible whitespace.** A model quote may differ from the source in whitespace only. Evidence
  stores the exact source span, so `original_text[start:end] == quote` always holds even for soft-wrapped lines.
- **Names are verbatim spans.** An entity name must appear in its cited unit (case may differ; the source casing is stored).
- **Classifications come from code.** Modality, polarity, requirement kind, autonomy and AI kind are set from a cue span
  (`basis`). Without a cue the model's value is stored as `inferred` with rule `model_classification`.
- **User stories get no modality.** "As a ..., I want ..." is not a requirement strength; the modality claim is `missing`.
- **Authored ids are attributes.** They never merge entities alone. Same name with different authored ids stays apart.
  Same authored id with different names produces a "possibly the same" suggestion. Generic names (Database, Admin, ...) never
  merge across documents.
- **Stable entity id** = hash(normalised application name, type, normalised name). Normalisation ignores case, punctuation,
  camelCase/kebab splitting and a trailing plural "s".
- **Subject attribution.** A field is `named` when the unit names the entity, `row` when another cell in the same table row does,
  `adjacent` when a pronoun-led unit follows a unit naming exactly one entity, otherwise `model` (flagged in the claim note).
- **Fake replies use templates.** `{{u:text}}` (unique unit containing text), `{{ue:text#n}}` (nth unit equal to text),
  `{{e:type:Name}}` and `{{r:text}}` are resolved from the request, so scripted replies survive prompt changes. An unresolved or
  ambiguous template is a `ModelMiss` error. A miss in fake or replay mode can never reach a live provider: `live.py` is imported
  only inside `make_provider("live", ...)` after consent.
- **Budget is charged only when a request leaves the machine** (live sends), never for cache hits or fake replies.
- **SQLite writer.** One process-wide write lock around short transactions with per-call connections and WAL, instead of a
  dedicated writer thread. Same guarantee (one writer), simpler failure modes.
- **Results are stored per run; reviews are separate.** Reviews are keyed by stable ids plus an evidence fingerprint. If the
  quoted evidence changes after a decision the item shows `re_review_needed`.
- **Export has a `merge_suggestions` section** next to `conflicts`, because suggestions are not conflicts.
- **Source authority is applied after extraction.** Claims whose only evidence lies in an excluded section or document are
  removed from merged entities and listed under `source_authority.excluded` with their quote.
- **Duplicate relationships** found in several documents are merged. If one source's wording confirms it, the relationship
  is `stated` and that evidence is listed first.
- **Unprocessed units** means units that were never successfully sent to the model (failed or budget-stopped sections).
  Units that were read but produced no record are counted separately as `units_without_record`.
- **A `replay` or `fake` miss fails the run.** It is never swallowed as a partial result.
- **Replay identity.** Two runs over the same cache produce the same export except the `run` section (mode, usage counters).

## Not in v1 (and where each would plug in)

- **OpenAPI / AsyncAPI:** a parser producing `api` entities with `api_spec` evidence `{artifact_id, path, json_pointer}` (reserved).
- **Zip / GitHub intake:** a new intake step that unpacks into artifacts; ledger ids already do not depend on filenames.
- **TypeScript code graph:** an extractor returning proposals with `code` evidence `{artifact_id, commit_sha | archive_sha256, path,
  line_start, line_end, snippet_sha256}` (reserved); results go to `x_reserved.code_entities`.
- **DFD / trust boundaries:** built from relationships; `x_reserved.data_flows` and `trust_boundaries`.
- **Design-vs-implementation comparison:** a second resolver producing `doc_vs_code` conflicts alongside `doc_vs_doc`.
- **Authentication / multi-tenancy:** the server binds to 127.0.0.1 only. Applications are already isolated by id.
- **OCR / image diagrams:** images are stored as "uploaded, not parsed"; a parser could emit `supplied_diagrams`.
- **XLSX / PPTX:** new parsers returning the same ledger shape.
- **Mermaid security.** `securityLevel: "strict"`, `htmlLabels: false`; the SVG is parsed with `DOMParser` (`image/svg+xml`) and imported;
  the UI uses no `innerHTML` at all, so there is no exception to the textContent rule.
- **Diagram evidence.** Supplied diagrams give `diagram` evidence `{artifact_id, element_id, label}`; element ids are `n:<id>` and
  `e:<from>><to>:<n>`; an unlabelled connector has the label "(unlabelled connector)". Selfcheck re-parses the source to confirm both.
- **Diagram conflicts.** `doc_vs_diagram` is raised only when the diagram and a stated text relationship give the same relation in opposite
  directions. Different relations between the same pair (calls vs authenticates with) are compatible, not conflicts.
- **Diagram-only components.** A diagram label matching no entity becomes a `stated` component with `source: "diagram_only"`; its type
  is not guessed from the shape.
- **Evidence fingerprint** (for review survival) hashes the normalised quotes, not ids or offsets, so a revision that moves a sentence
  keeps its review and a revision that rewrites it asks for re-review.
- **Gaps** are only the governance fields listed in `core/vocab.py` (`AI_REQUIRED`, `INTEGRATION_REQUIRED`); other missing AI fields are
  `missing` claims, not gaps.
- **Source authority** reads `Status` table rows, `Status: x` lines and "This section/document is superseded|draft|..." notes, plus
  "effective from YYYY-MM-DD" against `as_of`. A document with no status statement is `unknown` and makes the run `needs_review`.
- **Limits (M4).** Per-run defaults 400 calls / 3,000,000 input / 400,000 output tokens; ceilings 1,000 / 8,000,000 / 1,000,000, overridable
  by `APPCTX_MAX_*` in the environment or `azure.env`. Requests above a ceiling are clamped and the run log says so. Only `APPCTX_*`
  lines of `azure.env` are read for limits; the key is read only for a consented live run.
- **Session cap.** A SQLite `usage_ledger` records live tokens per run; live runs stop at 20,000,000 live input tokens since the session
  start (`python -m appctx usage`, `--new-session` resets it and is for the user to run). The budget also checks what is left of the cap before each send.
- **Refusals and filters** (`finish_reason: content_filter`, strict-mode `refusal`) raise `NotAnalysed`; the section is listed as not
  analysed with the reason and the run is `partial`, never a crash. Truncation splits the section (fake replies can script both for testing).
- **API 400 messages** name the setting to change (`AZURE_OPENAI_REASONING_EFFORT`, `AZURE_OPENAI_API_VERSION`), with keys redacted before parsing.
- **Fake completion tokens** are estimated from the scripted reply size so run lines are never "0 out".
- **PDF layout (M4).** A PDF page is read from text positions and fonts (pypdf visitor, `ledger/pdflayout.py`): lines are grouped by
  vertical position; the body font is the most common size in the whole document; lines larger than ~1.15x, or bold and short, are
  headings; a vertical gap over ~1.45 line pitches, a list marker or a style change ends a paragraph; running header/footer lines (small text
  at the page edge) are kept with origin header/footer; consecutive lines with two or more column-aligned cells become a table (bold first row =
  header). Block text is synthesised (lines joined with newlines, cells with " | ") so unit offsets stay exact. Any failure falls back to plain
  text chunks for that page.
- **Diagram shapes (M4).** Only for elements that no document text names: draw.io `shape=cylinder*` and Mermaid `[( )]` = data_store,
  `umlActor` and `(( ))` = actor, `shape=process` = integration, else component. Recorded as an `inferred` `type` claim with rule `diagram_shape`.
  A name that matches a text entity keeps the text entity's type.
- **Document status (M4).** Status is read deterministically (no model) from a "Status" row/column in a document-control table
  (either orientation), or a short "Status: X" line in body, header or footer. Matching uses the leading words: "Approved for build" is
  approved, "Draft v0.3" is a draft, "not approved" is excluded.

## M4 Case 1 rounds (fixes by cause; no rule or prompt mentions a test-pack entity)
- **Verifier, table labels.** The prompt shows a table cell as `{Heading} text`; models copied the label into quotes and 60 field proposals were rejected. `verify.locate` now drops a leading `{label}` or `(comment)` marker and requires the rest to appear exactly; the prompt also says labels are not part of the text.
- **Verifier, unit references.** Models cited `1` for `u1` and 48 proposals were rejected. `Section.resolve` accepts `u3`, `U3`, `[u3]`, `3`.
- **Selfcheck.** A stated short value (an id such as `F5`) equal to its whole quote is accepted; this was failing runs.
- **Cue rules.** An open decision outranks `can/may` in one sentence ("... can ... is still to be decided" is undecided). Metrics: `reply/respond ... within N s` with an optional percentile gives `pNN response time <=`; an availability figure with no operator is `>=`; `support N concurrent X` is `>=`.
- **Section/table structure.** A requirement in a table cell takes its id from the first column of the row. A numbered rule (`BR-`) is accepted without if/when wording (condition recorded as `missing`).
- **Source authority.** Text under an excluded status is listed even when no claim was taken from it. Status is also read from a heading ending in a parenthesised status ("(not yet approved)") and from a lead-in ("Proposed, not yet approved: ..."); "proposed" counts as not approved.
- **Merge.** A trailing acronym in a name (`Full Name (ABC)`) becomes an alias; an acronym defined in a document becomes an alias of the named entity even when it is not an entity itself. Acronyms match as whole words, exact case.
- **Prompt (inventory).** Stricter definitions: actor is a role of person (not a team or owner); integration excludes platform products the system is built on; a model named only as what a component runs on is a field, not a component; agent tools are AI components; a client/adapter of a named external system is that system; a numbered requirement stays a requirement even when undecided.
- **Conflict rule.** `human_approval` compares only amounts and required/not-required; `autonomy` only compares stated (rule-classified) values, not model paraphrases. Wording differences are not conflicts.
- **Not fixed (key judgement or model variance):** data entities (key lists one), feature groupings and extra BRD/PRD requirements (true statements outside the key), Prompt Library typed as data store, a duplicate `Payments Hub` typed also as integration, `reads_from` vs `retrieves_from` wording.

## M4 diagrams and UI
- **Layered architecture diagram.** Subgraphs Users, Channels, Application services, AI layer, Data stores, External systems. Rule: actor to Users; data_store to Data stores; integration to External systems; ai_component to AI layer; api to Application services; component to Channels when its name or stated purpose/technology reads like a front end or an actor is connected to it, otherwise Application services. The rule text is in each diagram's `layer_rule`.
- **AI view.** One diagram per AI component: model/provider, data sources, tools and guardrails (from relationships), the stated `human_approval` value as an approval node and edge label, and actors connected to it. Only stated or inferred claims that carry a quote are drawn; `missing` is never drawn. Claim nodes carry `claim` and the claim's own quotes in `element_map`.
- **Legend, wrapped labels, clicks.** Each diagram carries a `legend` (shapes, solid/dashed, review-status borders). Edge labels are wrapped (`<br/>`) so they are not clipped. Clicking a drawn box or line opens the same quote panel as the Elements list. Diagrams draw at natural size and scroll.
- **Export.** "Download SVG" serialises the drawn SVG in the browser; "Download draw.io" serves uncompressed XML built in code (`/diagram.drawio?id=`). Above 40 nodes the page offers filters by layer (server `layers=`) and by status.
- **Selfcheck.** Every node and edge of every new view must have an `element_map` entry whose evidence points verify exactly.
- **UI.** The result panel gets a plain `aria-label` from the selected tab (the `aria-labelledby` name read as "nullnull" in some readers).

## v2 M5: phases and document types
- **Plan as a fourth doc.** `docs/PLATFORM-V2-PLAN.md` is the v2 specification. It sits beside the three working docs because it is the source the milestones are checked against.
- **Phase is per application, recorded per run.** The application keeps its current phase (`app_settings`); each run copies it into `run.phase` with the checklist result in `run.phase_check`, so a later phase change never rewrites an old run.
- **Types come from content.** `appctx/core/phases.py` scores each type from the title (10), a type code or type name in the document-control table (6), headings (2 each, at most 4), body wording (1 each, at most 4) and the file name (3). "High" confidence needs a score of 10 and 1.5 times the runner-up; anything less asks the user to confirm. Every reason is an exact piece of the file. On all 13 test-pack files and the fixtures, the type is right with the file names hidden.
- **"Non-functional" never counts as "functional".** Phrase matches skip a preceding "non-" or "non ".
- **A document with an embedded diagram stays a document** and lists `DIAGRAM` under `also_covers`.
- **The user's choice wins and is kept.** Re-uploading the same bytes refreshes only the detection; the choice, who made it and when stay. The export marks each source's `doc_type_source` as `detected` or `user`.
- **Missing documents warn, never block.** Required groups are any-of lists ("BRD or PRD"). Warnings go to the run log and `run.phase_check.warnings`.
- **Section coverage is a preview, not a promise.** A section is `covered` when two or more feeding document types are present, `thin` with one, `not_covered` with none; sections 9 and 10 are always produced. The feeding lists are in the config, so the organisation can change them.
- **Files uploaded before v2** are classified the first time they are listed.

## Round 3 (cross-document accuracy and pictures): Step 0 baselines

Live, code cc227ee, reasoning effort low, 2026-12-10. Receipt: `docs/receipts/round3-baseline.json`.

| Case | Key | Recall | Precision (strict / lenient) | Calls | Input / output tokens | Time | Largest prompt |
|---|---|---|---|---|---|---|---|
| 5 ShipWise | expected.json | 0.641 | 0.601 / 0.607 | 35 | 165,825 / 44,036 | 339 s | 7,199 (fields, HLD) |
| 6 PermitPal | expected-text-only.json | 0.848 | 0.905 / 0.905 | 16 | 15,136 / 4,398 | 101 s | 1,363 |
| 6 PermitPal | expected.json | 0.606 | 0.851 / 0.851 | (same run) | | | |

Case 5 chunking: 14 sections (FRD 6, HLD 3, BRD 2, NFR, PRD and SEC 1 each); the largest was 21,148 characters. Nothing was
cut off and no region was left unread. But 0 of the FRD's 2,622 units kept a record: a cell listing a field's values
("Draft / Sent / ...") under a Status column was taken as the FRD's own status, so the whole document was excluded as a draft.
Case 6: four pictures inside the DOCX files, one scanned PDF page and the two picture uploads were not read.

## Round 3 Part A: accuracy across documents

- **Document status from tables (found by the Case 5 baseline).** A "Status" cell now states the document's status only in a
  document-control table at the front of the document. A status column of a table with several rows (revision history, a
  requirement or field table) gives each row its own status, and only an excluded row is listed. A cell listing values
  ("Draft / Sent / Paid") is not a status. Before, such a cell excluded the whole 44-page FRD as a draft. Replaying the same
  recorded answers moved Case 5 recall from 0.641 to 0.94.
- **A1 glossary.** Built by rules from every document before extraction: "Full Name (ABBR)", "ABBR (Full Name)", "ABBR = ...",
  Term/Meaning tables (headers in config/tables.json), "formerly", "previously" and "also known as". An abbreviation needs
  the initials of the full name. Each line keeps the words it came from. Resolution uses it, so an abbreviation or old name
  used alone in another document is the same entity, and an entity proposed only by its abbreviation learns its full name.
  The glossary is in the results (`glossary`) and the self-check confirms each line is in its quote.
- **A2 search before a gap.** Before a required AI or integration field becomes a gap, every unit of every document that
  names the thing or an alias is searched for the field's words (config/field_search.json). One match with one value is
  settled by rule. Otherwise up to four passages per field go to one small model call per thing, and the answer is kept only
  if its quote is in the passage and its value is in the quote. A gap's note says which documents were searched, and whether
  "the documents don't say" or "the engine isn't sure".
- **A3 inheritance.** A tool inherits owner and human approval from the agent(s) that invoke it, when all of them agree and
  the tool states none. An entry of a register inherits an owner stated for the whole register in its section. Inherited
  values are `inferred`, with the rule, a reason naming the parent, and the parent's evidence.
- **A4 attributes before conflicts.** Integration values are filed by the attribute they name (config/integration_attributes.json):
  protocol, transport security (recorded, never compared) and authentication. Mutual TLS compares only as authentication. A
  more specific value ("OAuth 2.0 client credentials" against "OAuth 2.0") is not a conflict. A value outside the taxonomy is
  compared only with other such values. Each candidate conflict between two documents then gets one small model check
  ("same attribute of the same thing, and do they disagree?"). The verdict is kept on the conflict as `verification`; a
  conflict the check rejects is listed under rejected proposals. Without an answer (replay, model off), the conflict stays,
  marked not checked.
- **A5 values of rejected proposals.** A rejected component, store, integration, AI component or data entity gives its
  stated values to the kept entity with the same name or alias (or whose name contains it). Otherwise they stay in
  `unattached_facts`, which conflict detection still compares. Requirements, rules, features and workflows are left out:
  their fields are readings of their own sentence, which stays listed with the rejected proposal.
- **A6 registers with one column per entity.** Read by column when the header row names the entities and the first column
  names the fields (corner labels in config). Without a typed heading, a kind row naming AI kinds makes it an AI register.
  The self-check warns (without failing) when more than half the AI components have no kind.
- **A7 gap severity.** Critical: an agent or tool that writes or acts, with no stated human approval, or an AI component that
  touches personal data, with no stated permitted data. High: a missing owner, or integration authentication. Low: protocol.
  Medium: the rest. Gaps are sorted by severity. The report and UI lead with critical and high gaps and label every gap
  "the documents don't say" or "the engine isn't sure".
- **A8 eval.** Reads `not_entities`, `not_open_decisions`, `source` (picture-only recall), `integration_fields_stated`, and
  prints `trust_boundaries` and `image_checks` as a manual checklist. Sections a key leaves out are scored as empty.
- **Replay.** A replay request with no recorded answer (because the documents or the engine changed) is now a region not
  analysed, listed as a problem, so the run is `partial` instead of failing. Nothing is ever sent. Fake-mode misses stay errors.
- New result lists (`glossary`, `unattached_facts`) are stored per run in `result_lists`. The schema stays 2.0: every
  addition is optional.
- Cases 1 and 2 replay unchanged: 0.979 / 0.825 and 0.985 / 0.849. Tests in tests/ name no test-pack entity.

### Part A live re-run (Cases 1, 2, 5) and two corrections

Live, reusing every recorded answer whose request did not change: Case 1 sent 5 calls (1,181 input / 186 output tokens),
Case 2 sent 10 (2,346 / 555), and Case 5 sent 20 (40,423 / 6,856).

| Case | Before round | After Part A, live | After the corrections (replay of those answers) |
|---|---|---|---|
| 1 ClaimPilot | 0.979 / 0.825 | 0.971 / 0.824 | 0.979 / 0.825 |
| 2 TalentLens | 0.985 / 0.849 | 0.947 / 0.849 | 0.985 / 0.849 |
| 5 ShipWise | 0.641 / 0.601 | 0.949 / 0.680 | 0.956 / 0.683 |

(Recall / strict precision.) Two corrections, both from the tuning cases:
- **The conflict check is advisory when the rules established the conflict.** It dismissed "approval above GBP 2,500"
  against "above GBP 5,000" ("does not exclude") and "OAuth 2.0" against "an SSH key" for one integration ("separate
  channels"). Now it removes only a free-text conflict it says is about a different attribute or thing. Where both values
  are in the attribute taxonomy, or durations or amounts differ, its verdict stays on the conflict for the reviewer. This
  is a deliberate departure from "keep only if yes".
- **Permitted data means a permission.** The search accepted data flows ("reads from Resume Blob Storage") and even a
  prohibition ("never reads from ...") as permitted data. Its meaning and trigger words now ask for an explicit permission
  or limit. The changed search prompts have not yet been answered live.

## Round 3 Part B: reading pictures

- **B1 inventory (rules).** `appctx/ledger/pictures.py` lists every picture from a file's stored bytes, so files uploaded
  earlier are covered too:
  - DOCX body, header and footer pictures, with the unit each follows, the alt text (`wp:docPr/@descr`), the caption (the
    next paragraph starting "Figure"/"Fig." or in a caption style), the size and the hash;
  - PDF image XObjects per page; a page with no text layer and one picture is a scanned page;
  - picture uploads;
  - Markdown `![...](file)` links, where a file that was not uploaded is "referenced picture not supplied".

  Decoration is never sent: header and footer pictures, a picture repeated on most PDF pages, very small pictures, and a
  copy of a header logo elsewhere (same hash, or the same small size, at most 120,000 pixels, for a re-encoded copy).
  Pillow is optional: without it, PDF pictures that are not JPEG streams are listed as unreadable.
- **B2 without a model.** A PNG carrying draw.io XML in an `mxfile` text chunk (tEXt, zTXt or iTXt, URL-encoded or not) is
  read by the draw.io parser, exactly and with diagram authority. A PDF page drawn with rectangles and lines whose text is
  mostly short labels is a vector diagram: its label units are kept out of the prose passes, and its labels, boxes (dashed
  ones marked) and lines go to the model as coordinates. No picture is made.
- **B3 the model step.** One call per remaining picture (config/pictures.json caps it at 20 per run; the rest are listed as
  skipped), returning strict JSON with kind, nodes, edges, legend, zones, text_lines, quality and notes. The prompt names the
  picture's hash, so a cached answer is found by the picture, and replays and re-runs cost nothing. Text in a picture is
  data: instruction-like text is flagged as a possible prompt-injection attempt, on the picture's coverage entry and as a
  review reason, for m7. Whether the deployment accepts pictures is only known on the first live picture call. A rejection
  is reported as "the deployment does not accept pictures".
- **B4 into the existing machinery.** A diagram read from a picture is a supplied diagram of format "picture", merged like
  draw.io diagrams with evidence `{"type": "image", "artifact_id", "picture", "element", "label"}`. The legend maps line
  styles to relations ("dashed = event" gives sends_data_to); otherwise the edge label is read by the usual wording, else
  connects_to. Text from a scanned page or a table screenshot becomes blocks and units of the file with origin `image_ocr`
  (tables rebuilt from " | " rows, so the table reader reads them), and claims resting only on such text say "read from a
  picture (OCR): lower confidence". Pictures rank below text. A whiteboard, a picture whose caption, alt text or notes say
  draft, superseded, kept for history and the like, or a poor-quality picture has low authority: its connectors are
  `unverified`, so they can raise a question or a conflict but never state a connection. What pictures add is saved with
  the file (`store.save_derived`: OCR blocks under `<artifact>:p`, diagrams from seq 1000, the picture list in the
  artifact's meta) and replaced, not duplicated, on re-reading. Coverage lists every picture: read (and how), skipped (and
  why), not read, failed, poor quality, or missing.
- **B5 tests.** Synthetic fixtures in tests/fixtures/pictures (built by make.py; no test-pack picture is used): a DOCX with
  a captioned figure and a header logo, a draw.io-in-PNG, a whiteboard JPEG with an instruction written on it, a scanned PDF
  page and a vector-drawn PDF page, with recorded replies.
- A report fix found by the fixtures: with no AI components and no stated absences, section 4 no longer writes an
  uncited "AI inventory: 0 ..." sentence.
- Case 6 offline: 3 header logos and 1 logo copy are skipped. The draw.io PNG is read exactly. The Markdown link is
  reported as not supplied. 7 pictures would be sent.


## Round 3: a separate deployment for pictures

- Optional `AZURE_OPENAI_VISION_DEPLOYMENT` (in the environment or azure.env). When it is set and differs from the main
  deployment, the picture passes (`picture`, `picture_vector`) go to it. Every other pass uses the main deployment. The
  cache key includes the deployment, so answers from the two deployments never mix. The reasoning-effort setting is never
  sent to the vision deployment (models without reasoning reject it) and is not part of its cache key. Picture answers do
  not overwrite the recorded main deployment (`cache/_deployment.txt`). Replays route picture requests the same way.

## Round 3: section roles (the main precision fix)

- `appctx/extract/roles.py` with `config/section_roles.json`: every block gets a role and a reason, by rules only.
  - A section's role comes from the deepest heading in its path that names a role (numbering such as "4.2", "Appendix E:"
    and "E1" is ignored).
  - A table whose header row matches a role takes that role (a version, date and author table is document control; a
    risk, likelihood and mitigation table is a risk register).
  - Unmatched sections are `content`. No model call is made: the brief allowed a small call where rules can't decide, but
    the rules cover the roles that matter, and the `content` default keeps the old behaviour.
- Roles: document_control, contents, glossary, raci, stakeholders, risks, options (options considered, alternatives, market
  comparison, future ideas, not approved, out of scope, previous approach), cost, decision_records, data_model, sequence,
  user_stories, requirements, interface, architecture, content.
- **Not sent:** document control, contents, glossary (read by rules for aliases) and RACI. The model never reads them, which
  saves tokens and removes their names at the source.
- **Admission:** each role lists the entity types that may rest only on its evidence. An entity whose every passage lies in
  sections that don't admit its type is rejected, with the role and the reason. Diagram or picture evidence, or any one
  passage elsewhere, keeps it. For example:
  - no actor or component from a revision history, sign-off or RACI table;
  - no requirement from a risk register;
  - nothing but summary facts from options considered or out of scope;
  - no data entity from a logical data model alone;
  - no workflow from sequence descriptions or process flows;
  - user stories do admit requirements: the tuning keys (Cases 1, 2 and the ParcelPoint fixture) count them as
    requirements, and excluding them cost recall there. Epics admit features.
- Coverage of every document lists its sections with heading, role, reason and unit count.
- **Requirement kind:**
  1. the ID prefix (config `id_kinds.prefixes`: FR- functional, NFR- non-functional, SEC- security, and so on);
  2. then the document's type (FRD, NFR, security requirements, data policy);
  3. only then the topic words in the sentence.

  Kinds from 1 and 2 are inferred, with rule `requirement_id_scheme`.
- **Measured.** Cases 1 and 2 and ParcelPoint are unchanged (0.979/0.825, 0.985/0.849, 1.0). On Case 5's recorded answers
  (old 99-page documents), with every section still sent so the replay matches, admission alone moves precision from 0.683
  to 0.749 with recall unchanged at 0.956. The not-sent sections change Case 5's prompts, so they are measured in the live
  re-baseline.

## Round 3: identity providers, diagram arrows against text

- **Identity providers.** An integration is an identity provider when its name or purpose says users authenticate or sign
  in with or through it, or names an identity service, directory or single sign-on, or when its protocol is a sign-on
  protocol (OIDC, SAML). Its authentication counts only when some value says how the system authenticates to it. Values
  that only name the sign-on it gives users (single sign-on, OIDC, SAML, MFA) leave an authentication gap, with that reason
  and those values as evidence. Case 2: gaps 23/24 to 24/24, recall 0.985 to 0.992.
- **Diagram arrows against text.** After the diagrams are merged, every stated diagram connector is checked against each
  passage that names both ends. It becomes unverified, and a `doc_vs_diagram` conflict with both sides is raised, when:
  - the passage denies the drawn relation ("never writes to", "does not call"; a denied connects_to counts too);
  - or it limits the connector with "only"/"read-only" to a different relation.

  The diagram's edge is redrawn dashed. Cases 1 and 2 are unchanged. Case 5 replay: conflicts 2/5 to 3/5, with one extra.
- Fix: the Part B pipeline edit had moved the per-file status line out of its loop, so only the last document got a status.


## Round 3: superseded content and things outside the system's scope

- **Bug fixed.** For a table with a Status column, only the first data row's status was read; every later row was ignored.
  Every row of a status column is now read, and each excluded row is listed. A status cell on its own (not a column) works
  as before.
- **MoSCoW.** A row whose priority column (Priority, MoSCoW) says "Won't" or "Won't have" is not in this release. It is
  listed as excluded, not merged.
- **History markers.** The excluded words now include kept for history, historical, archived, no longer applies/used and
  out of date. A heading carries a status at either end ("Old flow - kept for history", "[Superseded] Batch export",
  "Withdrawn: ..."). A body note ("This section is kept for history only", "the following was superseded") marks the rest
  of its section.
- A section's status now covers its subsections (the whole heading path, not only the last heading).
- **Discussed and not approved.** A passage saying something was discussed, considered, proposed or evaluated and not
  approved, rejected, not chosen or ruled out is excluded as a statement. Options-considered, market-comparison,
  future-ideas and out-of-scope sections are handled by section roles.
- **Measured.** Cases 1, 2 and ParcelPoint are unchanged. On Case 5 (replay, old documents), the "superseded content
  listed, not merged" check goes from FAIL to ok.

## Round 3: metrics in long NFR documents, continued tables, requirement kind

- **Why metrics dropped.** On Case 5's recorded answers, 21 of 25 NFR requirements had no metric. Each was written in a
  form the metric reader did not know. It knew availability, a few latency forms and "support N concurrent X", but not
  "at least 85% of ...", "within 2 hours", "no more than 500 requests per second", or RPO/RTO. Document length was not the
  cause.
  - The reader now takes any bounded quantity: an operator word (at least, at most, within, up to, under, no more than ...),
    a number, and a unit (time, %, per-second rates, or a counted noun).
  - A share ("80% of trips") gives way to another bound in the same sentence.
  - RPO/RTO and recovery objectives are ceilings.
  - Numbers after version, section, step, tier and similar words are not targets.

  Case 5 metrics: 4/14 to 10/14 (replay).
- **Continued tables.** A PDF table continued on the next page used to have its first data row read as its header. Now a
  table whose first cell is a requirement ID, with as many columns as the previous table, takes the previous table's header
  and reads every row as data.
- **Requirement kind correction.** An FR- prefix, or an FRD, decides "functional". An NFR- prefix or NFR document means only
  "non-functional": a security, data or compliance topic (by rule, or the model's label) names the kind within it, as the
  Case 1 key does. Requirement kinds are 7/7 on Cases 1 and 2. The data topic words now include deletion after a period,
  storage in a region, and use for training.

## Round 3: fixes found while re-scoring Cases 3 and 4 offline

Found on my own output for Case 3 (its conflict list, not its key). Each fix is general and shown on synthetic tests.
- **Diagram against text.** The verb search matched words inside the entities' names ("Store" in a store's name read as
  "stores"), so the names are now masked first. "Only" with a relation of the same family (read against retrieve) refines a
  connector and does not contradict it. A limit contradicts only read against write.
- **Additive factors.** Multi-factor authentication goes with any authentication mechanism, so it never disagrees with one.
- **Report check.** A report sentence may cite an unattached fact (a conflict between rejected proposals' values). The
  check now knows those ids. Case 4's replay had failed the self-check on this.
- **Offline re-scores** (current code, recorded answers):
  - Case 3: recall 0.953, precision 0.931, conflicts 2/2, superseded ok. The stored run was 0.953/0.942.
  - Case 4: partial. 10 requests have no recorded answer because its sections and tables now read differently, so its
    numbers are not comparable. Its stored run was 0.964/0.848.

## Round 3: two picture bugs found on the first live Case 6 run

- **Text read from pictures never reached the model.** OCR units have origin `image_ocr`, which the section builder and
  several later steps did not accept: none of Case 6's 51 OCR units were sent. Every text-origin filter now includes it
  (sections, passes, relationships, admission, authority, taxonomy, diagram against text, excluded-text listing). The B5
  test had checked only the coverage status; a new test checks that the units are sent and their tables read.
- **A superseded picture still added systems.** A picture marked superseded, withdrawn, kept for history and the like (in
  its caption, alt text or first lines) had only its connectors downgraded. Now it attaches to entities that exist
  elsewhere and adds none. This follows "superseded content is listed, not merged"; its picture stays in coverage.

## Round 3: live results (docs/receipts/round3-final.json)

64 live calls, 151,021 input and 42,364 output tokens. Recall / strict precision:

| Case | Before the round | After (live) | Conflicts | Gaps |
|---|---|---|---|---|
| 1 ClaimPilot | 0.979 / 0.825 | 0.979 / 0.825 | 4/4 | 15/15 |
| 2 TalentLens | 0.985 / 0.849 | 0.992 / 0.850 | 4/4 | 24/24 |
| 4 LoanAssist (stored run) | 0.964 / 0.848 | 0.973 / 0.849 | 3/4 to 4/4 | 17/17 |
| 5 ShipWise | 0.641 / 0.601 (99 pages) | 0.946 / 0.784 (72 pages, new baseline) | 3/5 to 4/5 | 9/10 to 6/10 |
| 6 PermitPal, main | 0.583 / 0.808 | 0.769 / 0.728 | 0/3 to 1/3 | 4/7 to 5/7 |
| 6 PermitPal, vision | 0.583 / 0.808 | 0.759 / 0.695 | 1/3 | 5/7 |

- Picture-only recall on Case 6: 0/31 before, 18/31 on both deployments.
- **Recommendation: read pictures with the main deployment.** It is ahead on recall and precision. The vision deployment
  classed the whiteboard photo as an ordinary data-flow diagram, so its connectors were stated, not unverified. Pictures
  cost 13,178 input tokens on the main deployment and 10,853 on the vision one.
- Open: Case 5 gaps fell (9/10 with 20 raised, to 6/10 with 9 raised), because the FRD is no longer excluded; actors are
  the largest source of extras on Case 5 (18 found, 7 expected); features 2/9; Case 6 takes no protocol or authentication
  from the draw.io edge labels (0/4); Case 4 still fails the superseded-content check.


## Round 4, fixes 1-10 (offline; from the review of the live Case 6 run)

1. **Requirement or rule.** The rule-label pattern also matched "NFR-01" and "FR-11" (they end in R), turning requirements
   into business rules. A line that starts with a requirement-prefix ID and has a modal word is a requirement, in a bullet,
   paragraph or text read from a picture. Unlabelled "if/when ..., ..." sentences are judged per document. They are kept
   from requirement documents with no labelled rules of their own (and read by rules there when the model did not propose
   them: not quoted speech, not numbered process steps). They are rejected in design documents, where they describe
   behaviour.
2. **Connector labels** are split on separators; the parts that name a protocol or authentication (attribute taxonomy)
   become fields of the integration end.
3. **Picture node types** come from the legend first ("grey = external service"), then the shape.
4. **Notes and callouts** are never entities (pictures and draw.io). Instruction-like text in a picture is a shared pattern,
   flagged on coverage, as a review reason, and under report section 8 (security observations).
5. **Picture relations:** the label's verb first; an actor's arrow is connects_to; an unlabelled arrow into a store is never
   "calls"; only then the legend.
6. **Unverified connectors** (draft, whiteboard, superseded) are compared with text denials too.
7. **The field search** reads picture uploads' text and the other cells of a table row that names the thing.
8. **Denials:** "may not", "without write access", "no direct", "has no ... access". A negated verb wins over the first
   verb. The sentence's subject decides direction: a denial of the reverse arrow is not a contradiction.
9. **Model names** are compared: identifiers with their size or variant ("-mini" is another model); only a version or date
   suffix is the same model. Naming one of the other side's models is not a disagreement.
10. **OIDC and SAML** are sign-on protocols, not credentials: they never disagree with one.

## Round 4, fixes 11-12: features and actors

- **Features.** A table with feature or epic IDs (F1, E2 ...) is read by rules. When the documents have one, a heading or a
  passing mention is not a feature. A heading alone makes a feature only if it says feature, epic or capability ("Feature:
  Payments"). Features created by the table reader still get an entity reference, so later requests are unchanged.
- **Actors** are admitted only when they interact with the system:
  - they have a connector or are drawn in a diagram;
  - they are the subject of a requirement or user story, or "by/for X" appears in a sentence with a modal word;
  - they are listed in a users, personas or stakeholders section or table.

  Generic words (user, staff, team, people, member ...) are never actors. Stakeholder-table rows count: the Case 2 key
  expects a role whose row only states its interest.
- **Measured.** Case 1 0.979/0.830 (was 0.825), Case 2 0.992/0.855, ParcelPoint 1.0. On Case 5 (recorded answers): features
  2/9 to 6/9, actor precision 0.39 to 0.47 (all 7 found), overall precision 0.804 (was 0.781).

## Round 4, fixes 13-15: inheritance, history rows, the two failing checks

- **Inheritance** is for tools only. An MCP server, guardrail or model that an agent calls keeps its own gaps (it had
  inherited an owner and an approval rule from an agent).
- **Guardrail permitted data:** the gap is raised again where nothing states it (checked on stored Cases 3, 4, 6). Where a
  "Data allowed" column states it, it is stated, not a gap.
- **Revision history tables:** the header patterns also take "Summary of change", "Change", "Rev", "Date issued", "Details",
  "Notes". The same rule reads DOCX, PDF and Markdown tables.
- **Draft sections** headed "Draft - not approved" (or noted "this section is a draft / has not been approved") are listed
  as not in force, not merged. This was the Case 4 superseded-content failure.
- **Open decisions.** An open-issues or open-questions table is read by rules; rows marked closed, resolved or decided are
  not decisions. An item with an explicit status marker ("Decided: ...", "(resolved)", a status cell "Closed") is rejected
  however it was found. "Still to be decided" is open.
- **Case 5 open decision: the cause was PDF table reading.**
  - Cells that wrap in several columns became separate rows.
  - A long cell swallowed the next column ("stored in the UK Must South").
  - A row after a page break lost its table.

  All three are fixed from column positions. Three test PDFs now read differently (LoanAssist-PRD, ShipWise-PRD,
  ShipWise-SEC). Their recorded answers don't cover the new text, and a store keeps the old reading of an unchanged file:
  load them into a fresh data folder to get the new one. Scores for the new reading need a live round.

**Follow-up to fix 11.** A row of the feature table is admitted even when its first mention is a module heading or a
sentence. Judging the first mention had dropped three epics on Case 5 and failed its "kept apart" check. Case 5 recall
went from 0.968 to 0.978 on the stored ledger.

**Follow-up to fix 12.** Re-checking Case 4 showed that two real roles had been dropped:

- "Member" is a role in some organisations, so it is no longer rejected on the word alone.
- "Used by X", "X maintains ..." and a "People involved" heading now count as using the system.

**Case 4 replay.** Excluding the draft section (the superseded-content fix) changes what is sent to the model, so 8
requests have no recorded answer and the offline score is partial (recall 0.945). It needs a live run to measure.

## Round 4 live round (approved; Cases 4, 5 and 7)

- 55 live calls, about 112k input and 29k output tokens. Receipt: `docs/receipts/round4-live.json`.
- Case 5 ran in a separate data folder (`data/fresh-case5`) to get the new PDF reading. Its usage is in that folder's
  session count, not the main one.
- **Case 7 is the first unseen measure:** recall 0.874, precision 0.655, conflicts 2 of 5, gaps 11 of 12 (37 raised),
  picture-only 5 of 6. The superseded-content check fails, and four things that are not entities are listed as entities.
  No rule was changed after seeing these scores.

## Round 5, C1-C3: statements and field cards (general faults found from the Case 7 results)

- **C1.** An identifier with only a bracketed label or short title is not a sentence; it joins the statement it introduces.
- **C2.** A label in front of a statement ("(Withdrawn)", "[Deleted]", "Status: Withdrawn") excludes that statement and the
  rest of its paragraph. A priority label (Essential, High, P1 ...) decides modality, as a priority cell does. Priority
  columns saying out of scope or deferred are listed, not merged.
- **C3.** A two-column field/entry table under a heading that names one thing gives that thing's fields. A column title
  ("Entry", "Value") is never an entity.
- **Rules first.** In a requirements document, a statement under its own ID with a modal word or priority label is read
  by rule, whether or not the model proposed it.
- **Replay.** Joined lead-ins and card tables change some requests, so Case 7 has 12 without a recorded answer. Its
  offline figures are partial until a live run.

## Round 5, C4-C8

- **C4.** A two-column table whose row labels are those of document control is a meta table: nothing is admitted from it.
  It is still sent to the model in this version, because dropping it changes every request.
- **C5.** A table whose name column has an unfamiliar title is typed by its other columns (classification or retention:
  data entities; protocol or authentication: integrations; a type column naming AI kinds with a model column: AI
  components). Such a table is still shown to the model.
- **C6.** "At least N% of X should ... within T" has the share as its metric; the quote keeps the condition.
- **C7.** "Kept / stored / retained for N months" is a data requirement.
- **C8.** Decision records admit no requirement or rule. A recorded decision or closed issue is not a requirement. An
  if/when sentence in a numbered step of a process is not a business rule. Given / When / Then tables are read by rule.

## Round 5, N1-N3: entity noise

- **N1.** A system or AI component the text only replaces, switches off or does not select is listed as excluded with the
  quote, unless a relationship stated elsewhere makes it part of the system. Template author guidance and "[Example ...]"
  text are excluded and not sent. A heading marked "(not selected)" is an options section.
- **N2.** A category word alone ("Data stores", "AI components") is a group label, never an entity. Not applied to actors.
- **N3.** A component named only by headings is dropped when the documents have a component inventory or architecture. A
  "component" with a feature's name that only requirement documents mention is that feature's module.

## Round 5, R1-R6: relationships and conflicts

- **R1.** A plain or "calls" arrow between a pair the text already relates is added as evidence to that relation.
- **R2.** "X signs users in with Y" makes X authenticate with Y; an actor-level copy of that relation is dropped.
- **R3.** "Never connects ... directly", "does not access", "no direct access" and "only through Z" make a drawn arrow
  unverified and raise a conflict, whatever verb the arrow has.
- **R4.** A requirement's availability, RPO, RTO or response-time target is compared with design documents' statements
  about the same named thing (or the application). Retention stays with the existing data rules.
- **R5.** A table of parts and where they run gives hosting for each AI component named in a row.
- **R6.** An authentication cell saying "to be confirmed" is not answered by a sign-on protocol's name.

## Round 5, input tokens

- **Compact requests are a switch** (`APPCTX_COMPACT=1`), off by default: changing what is sent invalidates recorded
  answers, so recall with it can only be measured live. It leaves out requirement statements the rules read on their own,
  document-control tables, and entities the text does not name.
- **Measured offline (estimates, text requests):** 9 to 12% fewer input tokens. Case 7 919 -> 815 per 1,000
  characters, Case 5 1,032 -> 911. The small packs stay at 1,300 to 1,900, because the fixed instructions of their many
  calls alone are 500 to 1,000.
- **Not built:** packing small documents into one call, and merging the inventory and facts calls. Both change prompts and
  evidence handling and need live runs to judge. Prompt caching will not apply while the stable prefix is under 1,024
  tokens.

## Round 5: unseen check on Case 8

One live run, counts only; the miss list has not been read (`receipts/round5-case8-live.json`).
Recall 0.837, strict precision 0.893, conflicts 4/6, gaps 8/8, self-check 0 failures. Entities, business rules and stated
AI fields are at or near full recall. Requirements (recall 0.55) and acceptance criteria (0 of 5) did not generalise.

## Round 6, part A: what Case 8 showed (its misses were read, so it is no longer unseen)

- An ID written after a statement ("... [XX-01]", "(XX-01)", "- XX-01") belongs to it; "Withdrawn." before the ID
  excludes it. Units are not re-cut, so recorded answers still replay.
- A document's own definition of must/will/should/can/may applies to that document only.
- A priority cell sets modality for a statement with an ID or a user story; "future idea", "later release" exclude.
- Criteria written on their own lines inside a cell are read with their IDs and verify the row's ID.
- "or less / or more / at most" around a value set the operator; units are h, min, s, ms.
- Words quoted from a prompt and "kept ... so that" facts are not requirements; "Store staff" type groups that only a
  requirement mentions are not actors; an unknown category beside a target column is non-functional.

## Round 6, part B: relationships and conflicts

- An arrow the text denies ("has no access to", "never ... directly") raises the disagreement and is no longer also
  listed as a relationship; the drawing keeps it dashed.
- A legend style meaning "event or approval" is an approval from a person and an event between systems.
- "Restored within N hours" is a recovery-time statement; "it" takes the thing named in the sentence before. Recovery
  and response-time conflicts are reported under their full field names.

## Round 6, part C: tokens

- With `APPCTX_COMPACT=1`, sections of several documents share inventory, facts and relationship calls (up to about
  3,000 tokens of text). Each reply item goes back to the document whose unit it cites. Off by default: the requests
  differ, so recall can only be checked live.
- Estimated input tokens per 1,000 characters, text requests, default -> compact and batched: small packs 1,170-2,100 ->
  880-1,200; Case 7 919 -> 745; Case 5 1,034 -> 902. Calls fall by up to two thirds.
- Not built: one call for inventory and facts together. It needs a new prompt that only live runs can judge.
- Prompt caching will not apply: the longest stable prefix (facts instructions and schema) is about 900 tokens, under
  the 1,024 needed. Padding it to reach the threshold has not been tried.

## Round 6, part D: two phases

- Pre-development and Post-development. Stored "design" reads as pre-development and "development" as
  post-development; the stored value is not rewritten, and the application list says so once.
- Each phase shows Required and Optional documents with what each adds. A missing document never blocks a run.
- A post-development run can name the latest finished pre-development run as its baseline.

## Round 6, part E: post-development

- **API specifications** (OpenAPI and AsyncAPI, YAML or JSON) are read by rule and never sent to a model. The YAML
  reader is our own and covers the block and inline forms these files use; anchors and aliases are refused. A
  specification whose title names a known component or external system adds its facts there.
- **Zones** come only from deployment tables and "runs in the ... subnet" sentences.
- **Data flow diagram** (post-development only): built from stated and inferred facts; Mermaid, draw.io and JSON in
  the export. Endpoint security labels only calls into that service. Unknown zones, protocols, authentication and data
  are listed as gaps.
- **Drift** against a chosen pre-development run is a list of observations, never conflicts.
- Fixed on the way: a run without a required document failed its own self-check.
- Not tested on a realistic pack or with a model: everything here rests on synthetic fixtures. The other session's
  Case 9 is the first real check.

## Post-development, built to POST-DEV-DFD-CONCEPT (replaces the first part E above where they differ)

- **Eleven sections**: Tech Stack is section 3.
- **Read by rule, no model call**: OpenAPI, AsyncAPI, Terraform plan or state JSON, ARM templates, Kubernetes
  manifests, CycloneDX and SPDX. Resource types are mapped in `config/infrastructure.json`; others are counted in the
  run log and left out. Bicep source and resource-inventory CSV are not read. Postman collections are not read.
- **One model, many views**: flows carry status, data, classification, protocol, authentication, encryption, boundary
  and AI role. Inference uses four named rules (`diagrams/dataflow.py`, `RULES`), each needing exactly one candidate.
  A failed completeness check draws a red dotted flow to "Not stated" and asks a question in section 11.
- **Encryption** of a flow is the accepting side's stated setting, or TLS named by the protocol. A caller's own
  "HTTPS only" says nothing about its outbound connections.
- **Authority**: in post-development, claims from infrastructure files outrank specifications, then deployment or
  as-built design, runbook, LLD, HLD.
- **Views**: context, system, one per AI component. Folding views over about 25 nodes is not built.
- **Section 9**: fixed rules over the graph plus drift. Not built: administrator paths that appear only in a runbook,
  logging flows, data policy classification of flows beyond what data entities state, client answers as facts.
- **Scoring**: `eval` scores a `dfd` block in the answer key; its shape is in `core/evaluate_dfd.py`.
- All of it rests on synthetic fixtures with the model off. It has not been measured on a realistic pack.

## Round 6 live round (receipt: docs/receipts/round6-live.json)

- Compact requests stay **off**: on Cases 1 and 2 they save roughly 36 to 39 per cent of tokens per 1,000 characters
  but each lost one retention conflict and about 0.02 recall against the recorded normal runs. Case 8 held (6/6).
- Cases 4, 7 and 8 no longer have unanswered requests in replay.
- A batched run crashed on an AI component mentioned only in a neighbouring document; fixed and tested.

## Pictures and the post-development baseline

- A PDF picture is recorded only if a page paints it (`Do`), and the same picture once per file.
- In a post-development run compared with a baseline, the baseline's design documents are set aside when newer files
  describe the architecture. Requirement and policy documents still count. Without this the design was merged into what
  was built, so nothing could show as removed or changed. This departs from the concept's "design documents rank
  lowest": they are compared, not merged.

## Round 7: first unseen runs of Cases 9 and 10 (receipt: docs/receipts/round7-live.json)

- Case 9, pre-development: recall 0.948, precision 0.893, conflicts 8/9, gaps 9/10.
- Case 10, post-development: the data flow diagram is **not yet usable** for threat modelling: flow recall 0.25,
  attribute accuracy 0.15, boundary accuracy 0.0, element precision 0.46. Element recall 1.0, drift recall 0.8.
- The miss lists and keys were not read. Case 6 was re-recorded and is back to 3/3 conflicts.
