# Application Context Platform v2: phases, threat-model-ready output, data flow diagrams

Status: plan, 9 December 2026. Base: `AI Inventory 5`, branch `main`, tag `m4`.

Part A is the plan. Part B is the build prompt to paste into the build session.

---

# Part A. The plan

## A1. Goal

A client uploads the documents they have for one application and says which **phase** the application is in:
- **Design** (pre-development)
- **Development**
- **Post-development**

For that phase, the platform produces an **application context** that a threat-modelling agent (or another platform) can turn into threat scenarios. The context has four parts:
- ten fixed report sections;
- an AI inventory and an application inventory;
- an architecture diagram;
- a data flow diagram (DFD).

Threat modelling itself is **not** built here. This platform feeds it.

Code-based analysis (the client's repository) is a later use case. Nothing in v2 may block it: code evidence keeps the reserved `code` evidence type.

## A2. Principles (unchanged, and they apply to every new feature)

1. **Facts:**
   - Nothing that is not in the documents appears as a fact.
   - Every `stated` fact has an exact quote.
   - Every `inferred` fact names its rule and its sources.
   - Expected-but-absent facts are `missing`, with a note on what was searched.
2. **One graph, many views.** The ten sections, the inventories, both diagrams, the observations and the exports are all views over the same entities, claims and relationships. A fact is stored once.
3. **The model proposes, code verifies.** Narrative text, categories, observations and diagram elements come from verified facts through rules and templates, never from free model prose.
4. **Confidence is visible.** Every element carries `stated`, `inferred`, `unverified` or `user-confirmed`, and the UI and diagrams show which.
5. **Human answers are labelled.** Answers to the missing-information questionnaire become claims with `extractor: human`, shown as "confirmed by <name>", never as document facts. They can be excluded from an export.

## A3. Phase model

### A3.1 Wizard
The upload page becomes a four-step wizard:
1. **Name the application and choose the phase.** The phase is stored per run. One application can have runs in several phases, and later phases build on earlier documents.
2. **Checklist.** The required and recommended document types for that phase, with a one-line reason each.
3. **Upload.**
   - Each file is classified by **content**: headings, vocabulary, structure, document-control fields. The filename is only a hint.
   - The user sees the detected type with its evidence, for example "detected: HLD, because of headings 'Architecture overview', 'Components'", and can correct it.
   - One file may cover several types, for example a combined BRD and FRD.
4. **Coverage preview**, before processing. For each of the ten output sections it shows whether there is enough to fill it, and which missing document would fill it.
   - Example: "Section 6 will have no authentication per interface: no API specification uploaded."
   - **Missing required documents warn; they never block.**

### A3.2 Document types and phase requirements
Keep this in an editable configuration file, `config/phases.json`, so the organisation can change the lists without code.

| Phase | Required (minimum) | Recommended |
|---|---|---|
| Design | BRD **or** PRD; architecture description (HLD or equivalent) | FRD, NFR, security requirements, AI use-case or AI risk assessment, data classification policy, supplied architecture diagram |
| Development | HLD; LLD; API specification (OpenAPI or AsyncAPI) | data model or ERD, architecture decision records, deployment design, agent and prompt specifications, tool manifests, model cards, test plan |
| Post-development | as-built architecture; deployment or infrastructure description; API specification | runbooks, penetration-test report, DPIA or privacy assessment, logging and monitoring design, incident response plan, SBOM (CycloneDX or SPDX JSON), AI evaluation reports |

Document type list (closed, versioned): BRD, PRD, FRD, NFR, SECURITY_REQ, AI_RISK, DATA_POLICY, HLD, LLD, ADR, DATA_MODEL, DEPLOYMENT, API_SPEC, AGENT_SPEC, MODEL_CARD, TEST_PLAN, AS_BUILT, RUNBOOK, PENTEST, DPIA, LOGGING, IR_PLAN, SBOM, AI_EVAL, DIAGRAM, OTHER.

### A3.3 What changes per phase
- **The same extractor runs in every phase**, with phase-specific item types switched on:
  - **Development:** `api_operation`, `data_field`, `deployment_unit`.
  - **Post-development:** `network_zone`, `control`, `finding`, `dependency`.
- **The DFD level rises with the phase:**
  - Design gives a logical context diagram plus level 1.
  - Development adds payloads and endpoints.
  - Post-development gives the physical DFD with deployment zones.
- **Later phases can include earlier-phase runs as inputs.** A post-development run then shows design-versus-as-built differences as `doc_vs_doc` conflicts tagged `phase_drift`.

## A4. The ten output sections

Each section is a **view**, under `report.<key>` in the JSON. It holds ordered items that reference entity, claim and relationship IDs, plus text rendered from templates. The UI shows these ten sections as the main tabs, keeping the current AI-component presentation, which the user likes. The existing graph sections stay in the JSON for tools.

| # | Section | JSON key | Built from | Rules that matter |
|---|---|---|---|---|
| 1 | Summary | `summary` | application, phase, counts, top observations, coverage | **Templated sentences only**, each with its source IDs. No free prose. |
| 2 | Users and roles | `users_and_roles` | actors, permissions, the roles' workflows and their approvals | Only actors stated in the text. Each role lists what it can do and approve, with quotes. |
| 3 | How the application works end to end | `end_to_end` | workflows, ordered relationships, entry points | **Ordered flows, each step a verified relationship or workflow step.** The narrative is rendered from a template per step. An unverified step is shown as unverified. A gap between steps is shown as "not described", never filled. |
| 4 | Component inventory | `component_inventory` | components, AI components (with all 18 governance fields), data stores, AI absences | Two sub-lists: **application inventory** and **AI inventory**. Each item has its taxonomy category, layer, exposure (public, internal, admin, not stated) and owner. |
| 5 | Data | `data` | data entities, data stores, retention, classification, flows that carry the data | Classification is one of: personal, special-category, payment card, credentials, confidential business, public, not stated. Only a stated or rule-inferred classification is shown; the rest is "not stated". |
| 6 | Integrations and external dependencies | `integrations` | integrations, AI model providers, identity providers, SBOM dependencies (post-development) | Protocol, authentication, direction and data exchanged per integration, each as a claim. Missing values are listed. |
| 7 | Security, compliance and non-functional requirements | `security_requirements` | requirements of kind security, compliance, data and non-functional; metrics | Grouped by kind, with modality, polarity and metric. |
| 8 | Security observations | `security_observations` | the rule catalogue (A7) evaluated over the graph | **Rule-based, evidence-linked, never generic advice.** Each one carries a rule ID, category, severity, the triggering facts and their quotes. |
| 9 | Coverage of the documents | `coverage` | per-file coverage, plus coverage per output section | Section coverage: "Section 6: 5 of 6 integrations have authentication stated". |
| 10 | Missing information and open questions | `open_questions` | gaps, open decisions, unverified elements, unconfirmed trust boundaries, missing required documents | Each item can become a questionnaire question (A8). |

**Fields added for threat modelling:**
- `exposure` and `entry_points` on components and AI components.
- `classification` on data entities.
- `data_carried` on relationships, as a list of data entity IDs, each linked from its quote.
- `authentication` and `authorisation` claims on interfaces (integrations, APIs, API operations).

## A5. Taxonomy and admission rules (fixes over-extraction and double typing)

### Taxonomy
Use a closed, versioned taxonomy. The model picks from the list; `unknown` is allowed and counts as a review item. The rules are checked in code.
- **Component categories:** web front end, mobile app, API or backend service, worker or job, message broker or queue, rules engine, admin or back-office UI, identity provider, API gateway.
- **Data store categories:** relational database, document database, object storage, search or vector index, cache, data warehouse.
- **Integration categories:** external SaaS, partner API, payment provider, internal legacy system, cloud platform service.
- **AI kinds:** unchanged.

### Admission rules (what may enter an inventory at all)
- **feature:** a named capability in a heading, a table row or an explicit list of features, or a deterministic grouping (`inferred`). It is never a goal, objective or metric.
- **requirement:**
  - It needs an authored ID, or a modal verb aimed at the system, or a priority cell.
  - Business objectives, success metrics and background statements are not requirements. They go to `summary` facts.
- **actor:** a person or role that interacts with the system. A team named only as an owner is an owner, not an actor.
- **integration:** a system outside the application boundary. A component the documents list as part of the application is never also an integration.
- **data entity:** a named kind of record the system stores or moves. Generic words ("data", "information") are not entities.

### One entity, one type
- When two documents type the same name differently, keep one entity, record a `type_conflict` review item, and choose the type by a fixed precedence: the authored component table first, then the AI register, then the diagram shape, then prose.
- Never create two entities for one name.

## A6. Data flow diagram from documents

### Elements and confidence

| DFD element | Source | Expected confidence |
|---|---|---|
| External entity | actors, integrations, AI model providers | high (stated) |
| Process | components, AI components | high (stated) |
| Data store | data stores | high (stated) |
| Data flow | verified relationships (calls, sends, reads, writes, retrieves) | medium to high |
| Data on a flow | `data_carried` from quotes; in development and post-development, from API operation schemas | medium in development and post-development, low in design |
| Trust boundary | rules below; stated only when the documents name a zone, network or boundary | low to medium, mostly `inferred` |

### Trust-boundary rules
Each rule is recorded as an `inferred` claim with the rule ID and the facts it used.
- **TB-01 internet:** actors who use a channel stated as web, mobile or public sit outside an internet boundary.
- **TB-02 third party:** integrations stated as external, partner, SaaS or outbound sit outside a third-party boundary.
- **TB-03 model provider:** a stated external or cloud model service (for example Azure OpenAI) sits in its own model-provider zone.
- **TB-04 identity:** a stated identity provider sits in its own zone.
- **TB-05 deployment:** components stated to run in the same named environment (subscription, VNet, cluster, region, data centre) share a deployment zone.
- **TB-06 internal UI:** UIs stated as internal, admin or back-office sit inside the internal zone.
- **No other boundaries are drawn.** Where a flow's endpoints have no zone, the flow is marked "boundary not determined" and becomes a question in section 10.

### Rendering
- **Diagram:** Mermaid flowchart with subgraphs per zone, plus a `.drawio` export. Processes are rounded, stores are cylinders, external entities are rectangles.
- **Line styles:** a solid edge is stated, a dashed edge is inferred or unverified, and a dotted zone border is an inferred boundary.
- **Labels and legend:** each flow is labelled with its data, or "data not stated". The legend shows confidence.
- **Element map:** every element is in the `element_map` and is checked by `selfcheck`.
- **One DFD per phase run.** The level is set by the phase, as in A3.3.

## A7. Security observations rule catalogue

The catalogue is versioned at `config/observations.json`. Each rule has:
- an `id`
- a `condition` over the graph, written as a small Python predicate in `appctx/observe/rules.py` and listed in the JSON
- a `category`: STRIDE, and the OWASP Top 10 for LLM Applications 2025 where it is an AI rule
- a fixed `severity`: info, low, medium or high, set by the rule, never by the model
- a `title` template

An observation lists the triggering claims and relationships. A rule triggered by an **absence** cites the `missing` claim and its search note.

Starting set:

| ID | Fires when | Category |
|---|---|---|
| OBS-AI-01 | An agent has a tool or action that writes, pays, sends or deletes | Elevation of privilege; LLM06 Excessive Agency. **High if no human approval is stated, medium if it is.** |
| OBS-AI-02 | An AI component consumes untrusted content (end-user input, uploaded documents, resumes, emails, web) | LLM01 Prompt Injection. Notes whether a guardrail is stated in front. |
| OBS-AI-03 | An AI component's permitted data or inputs include personal, payment or special-category data, and its output reaches users | Information disclosure; LLM02 Sensitive Information Disclosure |
| OBS-AI-04 | A RAG pipeline or vector store has no stated access control or data separation | LLM08 Vector and Embedding Weaknesses |
| OBS-AI-05 | AI output drives a decision about a person (hiring, claims, credit) with no stated human approval | LLM09 Misinformation; LLM06 |
| OBS-AI-06 | An AI component has no stated owner | Governance |
| OBS-AI-07 | A public-facing LLM has no stated rate, usage or cost limit | Denial of service; LLM10 Unbounded Consumption |
| OBS-AI-08 | An MCP server or tool has no stated authentication or permission scope | Spoofing; LLM06 |
| OBS-AI-09 | Personal data is sent to an external model provider, and no hosting region is stated | Information disclosure; data residency |
| OBS-AI-10 | A prompt library or system prompts are stored with no stated access control | LLM07 System Prompt Leakage |
| OBS-INT-01 | An integration has no stated authentication | Spoofing |
| OBS-INT-02 | An integration's protocol is not stated, or is not encrypted | Information disclosure; tampering |
| OBS-FLOW-01 | A flow crosses a trust boundary with no stated authentication on the receiving side | Spoofing; tampering |
| OBS-AUTH-01 | An admin or internal UI has no stated authentication | Spoofing; elevation of privilege |
| OBS-DATA-01 | A store holding personal or payment data has no stated retention | Compliance |
| OBS-DATA-02 | Documents disagree on a security-relevant field (authentication, approval, retention, region) | Repudiation; compliance. Raised from the conflict. |
| OBS-LOG-01 | Agents or AI components make decisions, and no audit logging is stated | Repudiation |
| OBS-DOC-01 | A required document type for the phase is missing | Coverage |

## A8. Missing-information questionnaire

Section 10 items become questions with an answer type: yes or no, choose one, or short text. Examples:
- "Which authentication does the Repair Shop Network use?"
- "Is the Customer Claims Portal reachable from the internet?"

**How answers are stored:**
- Each answer is a claim with `extractor: human`, `status: stated`, and evidence of type `answer`: the question ID, the answer text, who answered and when.
- **Answers are not documents.** The UI labels them "confirmed by <name>".
- An export option `include_user_answers` (default on) leaves them out when off.

**After an answer:**
- The views, diagrams and observations recompute **without a model call.**
- `selfcheck` treats `answer` evidence as verified only when it matches a stored answer.

## A9. Development and post-development extractors

Deterministic, no model:
- **OpenAPI 2 and 3, and AsyncAPI** (JSON or YAML; PyYAML 6.0.2 is installed and is now allowed). They produce `api_operation` items: method, path, summary, request and response schemas mapped to `data_field` and data entities, security schemes mapped to authentication claims, and servers mapped to exposure hints. Evidence type `api_spec`: `{artifact_id, path, json_pointer}`, verified by resolving the pointer.
- **SBOM** (CycloneDX or SPDX JSON). It produces `dependency` items, and flags AI packages (model SDKs, vector databases, agent frameworks) as candidate AI components for review. These are never automatic.

Same document extractor, with phase item types switched on:
- **Deployment and infrastructure descriptions, and as-built architecture:** `deployment_unit` and `network_zone`. Stated zones become stated trust boundaries.
- **Penetration-test reports:** `finding` items, quoted. They appear in section 8 as **document-sourced findings**, separate from rule observations.
- **Runbooks, logging and incident-response plans:** `control` items, for example "alerts on failed logins", which the observation rules can reference.

## A10. Exports for downstream tools

1. **`app-context.json` v2.** Schema version 2.0, with the `report` object (ten sections), the graph sections, `dfd`, `observations` and `questionnaire`. A migration note from 1.0 goes in `docs/APP_CONTEXT_JSON.md`.
2. **Threat-model input pack** (`threat-model-input.json`): assets (data and stores with classification), entry points, trust zones, data flows with data carried, components with exposure, AI capabilities (tools, autonomy, approvals, guardrails), controls, observations. Every item carries IDs, confidence and quotes. This is the **primary** feed for the threat-scenario agent.
3. **Open Threat Model (OTM) export**, for tools that read OTM:
   - mapping: trust zones → `trustZones`, processes and stores → `components`, flows → `dataflows`, observations → `threats`, controls → `mitigations`;
   - pin the OTM spec version in `DECISIONS.md`.
4. **Optional: a CycloneDX ML-BOM** of the AI inventory.
5. **A printable HTML report** of the ten sections, for people.

## A11. Evaluation per phase

- **Run Case 2 (TalentLens) now,** before any v2 change. It is the honest generalisation baseline for v1.
- **New test packs.** Extend both cases with development-phase documents (LLD, OpenAPI YAML, data model, agent spec) and post-development documents (as-built architecture, deployment description, penetration-test summary, SBOM). Each pack gets answer keys covering:
  - the ten sections
  - the DFD elements and boundaries
  - the expected observations

  The planning session can write these, the same way as the first packs.
- **Real documents.** At least one real, sanitised document set from the organisation per phase, with a key written by a threat modeller. Until that exists, scores cannot be quoted outside the team.
- **New `eval` metrics:**
  - DFD elements, flows and boundaries (precision and recall)
  - observations (expected IDs per entity)
  - section completeness
  - admission precision for features, requirements and data entities

## A12. Milestones

Each milestone ends with commits, a tag, `selfcheck` at 0 failures, `eval` on all packs, and a short report.

| Tag | Scope | Done when |
|---|---|---|
| **m5** | **Baseline and phases.** Case 2 live run and report. Phase model, `config/phases.json`, document-type classifier, wizard (A3), coverage preview. | Case 2 scores reported. Each Case 1 and Case 2 file classified correctly, or flagged for confirmation. The wizard warns about missing required types. |
| **m6** | **Schema v2 and the ten sections.** Taxonomy and admission rules (A5), one entity one type, `report` view (A4), UI reorganised into the ten sections, JSON v2 with documentation. | Feature, requirement and data-entity precision on Case 1 is at least 0.8 with no recall loss. No name is typed twice. Every section renders from IDs. `selfcheck` covers the report view. |
| **m7** | **DFD and observations.** DFD model, trust-boundary rules, rendering (A6), observation catalogue (A7), section 8. | Both cases produce a DFD with every element mapped. Observations fire only with cited facts. The answer guides' risk examples (agent payment tool, resume prompt injection) appear as observations. |
| **m8** | **Questionnaire** (A8). | Answering a question updates the views and diagrams with zero model calls. Answers are labelled, and are excluded when the export option is off. |
| **m9** | **Development and post-development phases.** OpenAPI and AsyncAPI, SBOM, deployment and penetration-test extraction (A9), phase drift. | The new development and post-development packs pass `selfcheck`. API pointers resolve. A design-versus-as-built difference appears as `phase_drift`. |
| **m10** | **Exports and evaluation.** Threat-model input pack, OTM export, HTML report, evaluation on all packs (A10, A11). | The exports validate (OTM against its schema). The evaluation report covers all phases. |

**Production hardening runs as a parallel track** after m6, in a separate session:
- move off OneDrive;
- PostgreSQL behind the store interface, and a job queue;
- sign-in through Microsoft Entra ID, and tenant separation;
- Azure Key Vault and a managed identity for the model;
- retention, an audit log, monitoring and containerisation.

## A13. Decisions taken by default (change any of them before starting)

- **Primary threat-model feed:** our own `threat-model-input.json`, with OTM as an additional export.
- **Questionnaire answers:** allowed, labelled "confirmed by <name>", and excludable from exports.
- **Required documents:** warn, never block.
- **YAML:** PyYAML is allowed, for API specifications only.
- **Narrative text** (sections 1 and 3): templates over verified facts, not model prose.
- **Observation severity:** fixed per rule, never set by the model.

---

# Part B. Build prompt (paste everything below into the build session)

We are moving the Application Context Platform in `C:\Users\Asus\OneDrive\Desktop\AI Inventory 5` (branch `main`, tag `m4`) to v2. The full plan is in `docs/PLATFORM-V2-PLAN.md`, Part A. Read it completely before you start. It is the specification. Where it conflicts with an earlier prompt, the plan wins. Record each non-obvious choice in `docs/DECISIONS.md`.

**What carries over unchanged:**
- **Rules:**
  - one branch `main`, no remotes;
  - a commit per working slice, and the build status updated at each commit;
  - three docs only;
  - no `tests/` folder; scratch work stays outside the repo;
  - never read, print or copy `azure.env` values;
  - never open the old project's sealed hold-out.
- **The live budget:** per-run limits and the 20,000,000-input-token session ledger. Prefer replay. Report usage for each live run.
- **The test packs** at `C:\Users\Asus\OneDrive\Desktop\AI Inventory Test Documents\`:
  - never edit them;
  - report a suspected key error with its quote;
  - no rule, prompt or alias may name an entity, ID or phrase from either pack.

**New permissions:**
- Run Case 2 (TalentLens) live, once, as the first step, before any v2 change. Report its eval and the misses and extras grouped by cause, exactly as for Case 1. Do not tune anything on Case 2.
- PyYAML may be used, for API specifications only.
- You may add `config/phases.json` and `config/observations.json`, and new packages under `appctx/` (for example `appctx/report/`, `appctx/dfd/`, `appctx/observe/`, `appctx/specs/`).

**Work order:**
1. **The Case 2 baseline run** and its report.
2. **Milestone m5** (plan A3 and A12): phase model, document-type classifier by content with user correction, the wizard, coverage preview, and the warning for missing required documents.
3. **Milestone m6** (plan A4, A5 and A12): the taxonomy, admission rules, one entity one type with the precedence rule, the `report` view with the ten sections, the UI reorganised into the ten sections (keep the current AI-component presentation), schema v2, and `docs/APP_CONTEXT_JSON.md` updated with an example per section from Case 1.
4. **After m6, stop and report.**
   - What changed.
   - The Case 1 eval before and after, against the m6 targets.
   - Case 2 re-scored by **replay only**, with no new tuning. If the cache cannot answer because prompts changed, say so and ask before any live call on Case 2.
   - Screenshots, or a description, of the new wizard and the ten-section view.
   - Live usage.
   - Do not start m7 until I say so.

**Quality bar for every new view, diagram and section:**
- Each item references existing IDs.
- `selfcheck` is extended to verify the new structures, and passes with 0 failures.
- Nothing is rendered from model prose.
- An empty section says plainly what is missing, and which document would supply it.
