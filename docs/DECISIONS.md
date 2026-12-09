# Decisions and build status

## Build status

**Done (M1, tag `m1`):** ledger parser (DOCX, MD, TXT, PDF, diagram sources), contracts (claims, evidence, entities, relationships),
model gateway (live / replay / fake / off, cache, budget, consent), passes 1-3, deterministic classification cues,
verifier with rejected list, feature grouping, entity merge, conflicts, gaps, source authority, SQLite store, export,
JSON Schema, selfcheck, eval, query, review, CLI (`run`, `export`, `selfcheck`, `eval`, `query`, `review`, `delete`).
Three synthetic fixtures, answer key and scripted fake replies.

**In progress:** nothing.

**Next:** M2 (re-upload and revision diff check, diagram generation and validation, local server with a minimal UI).
Then M3 (all UI tabs, supplied-diagram parsing, query endpoints, README walk-through).

**Known problems:**
- The fixtures, the answer key and the fake replies were written by the same agent that wrote the extractor. Fake-mode
  results prove the pipeline works as designed. They say nothing about real-world accuracy.
- No live model call has been made. The first one waits for explicit consent after M3.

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
