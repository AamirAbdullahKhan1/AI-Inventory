"use strict";
// Every string from the server is shown with textContent. The only generated markup is the Mermaid SVG, which is
// parsed with DOMParser as image/svg+xml (Mermaid runs with securityLevel "strict" and htmlLabels off).

const AI_FIELDS = ["kind", "purpose", "model_or_provider", "hosting_or_region", "inputs", "data_sources", "outputs", "permitted_data",
  "data_classification", "permitted_actions", "prohibitions", "autonomy", "human_approval", "user_exposure", "failure_behaviour",
  "safeguards", "logging_and_monitoring", "owner", "undecided"];
const TABS = [["summary", "Summary"], ["ai", "AI components"], ["features", "Features and requirements"], ["arch", "Architecture"],
  ["issues", "Conflicts and gaps"], ["rejected", "Rejected"], ["sources", "Sources"], ["json", "JSON"]];
const state = { app: null, doc: null, tab: "summary", highlight: null, reviewer: "", phase: "design", config: null, apps: [], preview: null };

const $ = (id) => document.getElementById(id);

function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
}
const fill = (node, ...kids) => { node.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); return node; };
const badge = (text, cls) => el("span", { class: "badge " + (cls || text) }, String(text).replace(/_/g, " "));

async function api(method, path, body, raw) {
  const options = { method, headers: {} };
  if (body !== undefined) { options.body = raw ? body : JSON.stringify(body); if (!raw) options.headers["Content-Type"] = "application/json"; }
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}
const enc = encodeURIComponent;

// ---------- setup: phase wizard ----------
async function loadApps() {
  const rows = await api("GET", "applications");
  state.apps = rows;
  const select = $("app-list");
  fill(select, el("option", { value: "" }, "(choose)"), rows.map((r) => el("option", { value: r.name }, r.name + (r.status ? ` (${r.status})` : ""))));
  if (state.app) select.value = state.app;
}
async function loadConfig() {
  state.config = await api("GET", "phases");
  fill($("phase-options"), Object.entries(state.config.phases).map(([key, spec]) =>
    el("label", { class: "phase-option" },
      el("input", { type: "radio", name: "phase", value: key, checked: key === state.phase, onchange: () => choosePhase(key) }),
      el("strong", null, spec.label), el("span", null, spec.description))));
}
function setPhaseRadio() {
  document.querySelectorAll("input[name=phase]").forEach((r) => { r.checked = r.value === state.phase; });
}
async function choosePhase(phase) {
  state.phase = phase;
  if (state.app && state.apps.some((a) => a.name === state.app)) {
    try { state.preview = await api("POST", "phase", { application: state.app, phase }); } catch (error) { $("run-status").textContent = error.message; }
  } else state.preview = null;
  renderWizard();
}
async function useApp(name) {
  state.app = name;
  $("app-name").value = name;
  const row = state.apps.find((a) => a.name === name);
  state.phase = (row && row.phase) || "design";
  setPhaseRadio();
  await loadResults();
  await refreshPreview();
}
async function refreshPreview() {
  state.preview = null;
  if (state.app && state.apps.some((a) => a.name === state.app)) {
    state.preview = await api("GET", `applications/${enc(state.app)}/preview?phase=${enc(state.phase)}`).catch(() => null);
  }
  renderWizard();
}
// The checklist and the section preview come from the server; before any upload they are drawn from the configuration alone.
function renderWizard() {
  const config = state.config;
  if (!config) return;
  const p = state.preview;
  const spec = config.phases[state.phase];
  const groupRow = (group, required) => {
    const present = p ? (required ? p.required : p.recommended).find((r) => r.any_of.join() === group.any_of.join()) : null;
    const ok = present && present.present;
    return el("div", { class: "check-row" },
      badge(ok ? "ok" : !p ? (required ? "needed" : "optional") : required ? "MISSING" : "optional", ok ? "ok" : required && p ? "MISSING" : "muted"), " ",
      el("strong", null, group.any_of.map((c) => config.doc_types[c]).join(" or ")),
      el("span", { class: "why" }, group.reason + (ok ? ` (from ${present.satisfied_by.join(", ")})` : "")));
  };
  fill($("checklist"),
    el("div", null, el("h3", null, "Required"), spec.required.map((g) => groupRow(g, true))),
    el("div", null, el("h3", null, "Recommended"), spec.recommended.map((g) => groupRow(g, false))));
  renderFileTable();
  const sections = p ? p.sections : config.sections.map((s) => ({ ...s, status: s.fed_by.length ? "not_covered" : "always",
    message: s.fed_by.length ? "Upload documents to see what feeds this section." : "Always produced from what was read." }));
  fill($("coverage-preview"), el("table", null,
    el("thead", null, el("tr", null, el("th", null, "Output section"), el("th", null, "Expected coverage"), el("th", null, "Why"))),
    el("tbody", null, sections.map((s) => el("tr", null, el("td", null, s.label), el("td", null, badge(s.status)), el("td", null, s.message))))));
  const notes = p ? [...p.warnings, ...p.to_confirm] : [];
  fill($("phase-warnings"), notes.length ? el("div", { class: "warn" }, el("ul", null, notes.map((n) => el("li", null, n)))) : null);
}
function renderFileTable() {
  const p = state.preview;
  if (!p || !p.files.length) { fill($("file-table"), el("p", { class: "muted" }, "No files uploaded yet.")); return; }
  const cov = {};
  for (const c of (state.doc ? state.doc.coverage : [])) cov[c.artifact_id] = c;
  const types = state.config.doc_types;
  fill($("file-table"), el("table", null,
    el("thead", null, el("tr", null, el("th", null, "File"), el("th", null, "Document type"), el("th", null, "How it was decided"), el("th", null, "Last run"))),
    el("tbody", null, p.files.map((f) => {
      const select = el("select", { "aria-label": `Document type of ${f.filename}` },
        Object.entries(types).map(([code, label]) => el("option", { value: code, selected: code === f.doc_type }, label)));
      select.addEventListener("change", () => setType(f, select.value));
      const how = f.type_source === "user"
        ? el("div", null, badge("confirmed"), ` by ${f.chosen_by || "user"}`)
        : el("div", null, badge(f.confidence + " confidence", f.confidence),
          f.needs_confirmation ? el("button", { type: "button", class: "small", onclick: () => setType(f, f.doc_type) }, "Confirm") : null,
          el("details", null, el("summary", null, "Why"), el("ul", null, f.reasons.map((r) => el("li", null, `${r.signal}: ${r.text}`)))));
      const c = cov[f.artifact_id];
      return el("tr", null,
        el("td", null, el("strong", null, f.filename), " ", badge("revision " + f.revision, "muted")),
        el("td", null, select, f.also_covers.length ? el("div", { class: "muted" }, "also covers: " + f.also_covers.map((x) => types[x] || x).join(", ")) : null),
        el("td", null, how),
        el("td", { class: "muted" }, c ? `${c.units} units, ${c.units_with_a_record} with a record, ${c.units_unprocessed} unprocessed` : f.role === "diagram" ? "read as a diagram" : state.doc ? "not in the last run" : "not processed yet"));
    }))));
}
async function setType(file, code) {
  try {
    state.preview = await api("POST", `applications/${enc(state.app)}/types`,
      { artifact_id: file.artifact_id, doc_type: code, also_covers: code === file.doc_type ? file.also_covers : [], by: state.reviewer || "user" });
  } catch (error) { $("run-status").textContent = error.message; }
  renderWizard();
}
async function upload() {
  const name = $("app-name").value.trim();
  if (!name) { $("run-status").textContent = "Name the application first."; return; }
  const files = [...$("files").files];
  if (!files.length) { $("run-status").textContent = "Choose at least one file."; return; }
  state.app = name;
  const notes = [];
  for (const file of files) {
    try {
      const row = await api("POST", `upload?application=${enc(name)}&filename=${enc(file.name)}`, await file.arrayBuffer(), true);
      notes.push(`${file.name}: ${row.status}${row.revision ? ` (revision ${row.revision}${row.new ? "" : ", unchanged"})` : ""}`);
    } catch (error) { notes.push(`${file.name}: ${error.message}`); }
  }
  $("run-status").textContent = notes.join("; ");
  $("files").value = "";
  await api("POST", "phase", { application: name, phase: state.phase }).catch(() => null);
  await loadApps(); await refreshPreview(); await showEstimate();
}
const mode = () => document.querySelector("input[name=mode]:checked").value;
async function showEstimate() {
  const live = mode() === "live";
  $("live-box").hidden = !live;
  $("process").disabled = live && !$("consent").checked;
  if (!live) return;
  try {
    const limits = await api("GET", "limits");
    for (const [id, key] of [["max-calls", "calls"], ["max-input", "input_tokens"], ["max-output", "output_tokens"]]) {
      const box = $(id);
      box.max = limits.ceilings[key];
      if (!box.value) box.value = limits.defaults[key];
    }
    const s = limits.session;
    $("limit-note").textContent = `Limits can be lowered, never raised above ${limits.ceilings.calls.toLocaleString()} calls / ${limits.ceilings.input_tokens.toLocaleString()} input / ${limits.ceilings.output_tokens.toLocaleString()} output tokens. ` +
      `Session so far: ${s.input_tokens.toLocaleString()} of ${s.limit.toLocaleString()} live input tokens.` + (limits.priced ? "" : " No prices are set, so cost is not shown.");
    if (state.app) {
      const e = await api("GET", `applications/${enc(state.app)}/estimate`);
      $("estimate").textContent = `Estimated ${e.calls} model calls, about ${e.input_tokens.toLocaleString()} input and ${e.output_tokens.toLocaleString()} output tokens` +
        (e.cost !== null ? `, about ${e.cost} in cost` : "") + `. ${e.note}. Cached answers are reused, so a repeat run may need fewer.`;
    }
  } catch (error) { $("estimate").textContent = error.message; }
}
async function process() {
  if (!state.app) { $("run-status").textContent = "Upload files first."; return; }
  $("process").disabled = true;
  $("log").hidden = false; $("log").textContent = "";
  try {
    const started = await api("POST", `applications/${enc(state.app)}/runs`,
      { mode: mode(), phase: state.phase, live_consent: $("consent").checked, store_prompts: $("store-prompts").checked,
        max_calls: mode() === "live" ? Number($("max-calls").value) || undefined : undefined,
        max_input_tokens: mode() === "live" ? Number($("max-input").value) || undefined : undefined,
        max_output_tokens: mode() === "live" ? Number($("max-output").value) || undefined : undefined });
    await poll(started.run_id);
  } catch (error) { $("run-status").textContent = error.message; }
  $("process").disabled = mode() === "live" && !$("consent").checked;
  await loadApps(); await loadResults(); await refreshPreview();
}
async function poll(runId) {
  let after = 0, wait = 400; const deadline = Date.now() + 30 * 60 * 1000;
  while (Date.now() < deadline) {
    const info = await api("GET", `runs/${runId}?after=${after}`);
    for (const event of info.events) { $("log").textContent += `${event.level === "error" ? "ERROR " : ""}${event.message}\n`; after = event.id; }
    $("run-status").textContent = "Run " + info.status;
    if (info.status !== "processing") {
      if (info.error) $("run-status").textContent += ": " + info.error;
      if (info.usage) $("run-status").textContent += ` (calls ${info.usage.calls}, input ${info.usage.prompt_tokens.toLocaleString()}, output ${info.usage.completion_tokens.toLocaleString()}, cached input ${info.usage.cached_tokens.toLocaleString()}` +
        (info.cost !== null && info.cost !== undefined ? `, estimated cost ${info.cost}` : "") + ")";
      return;
    }
    await new Promise((r) => setTimeout(r, wait));
    wait = Math.min(wait * 1.5, 3000);
  }
  $("run-status").textContent = "Timed out waiting; the run may still be going. Reopen the application to check.";
}

// ---------- results ----------
async function loadResults() {
  if (!state.app) return;
  try { state.doc = await api("GET", `applications/${enc(state.app)}/context`); }
  catch (error) { state.doc = null; $("results").hidden = true; return; }
  $("results").hidden = false;
  $("download").href = `/api/applications/${enc(state.app)}/download`;
  buildTabs();
  render();
}
function buildTabs() {
  const list = $("tabs");
  fill(list, TABS.map(([id, label]) => el("button", { role: "tab", id: "tab-" + id, "aria-selected": String(id === state.tab),
    tabindex: id === state.tab ? "0" : "-1", "aria-controls": "panel", onclick: () => { state.tab = id; buildTabs(); render(); } }, label)));
  list.onkeydown = (event) => {
    const ids = TABS.map((t) => t[0]); const at = ids.indexOf(state.tab);
    const next = event.key === "ArrowRight" ? (at + 1) % ids.length : event.key === "ArrowLeft" ? (at + ids.length - 1) % ids.length : null;
    if (next === null) return;
    state.tab = ids[next]; buildTabs(); render(); $("tab-" + state.tab).focus(); event.preventDefault();
  };
}
function render() {
  const panel = $("panel");
  panel.removeAttribute("aria-labelledby");
  panel.setAttribute("aria-label", (TABS.find((t) => t[0] === state.tab) || [0, "Results"])[1]);   // a plain name: labelledby gave "nullnull" in some readers
  const views = { summary, ai: aiView, features: featuresView, arch: archView, issues: issuesView, rejected: rejectedView, sources: sourcesView, json: jsonView };
  fill(panel, "");
  Promise.resolve(views[state.tab](panel)).catch((error) => panel.append(el("p", { class: "notstated" }, error.message)));
}

// ---------- shared pieces ----------
function quoteBox(point) {
  if (point.type === "diagram") return el("div", { class: "quote" }, point.label, el("cite", null, `diagram element ${point.element_id}`));
  const file = state.doc.sources.find((s) => s.artifact_id === point.artifact_id);
  return el("div", { class: "quote" }, point.quote,
    el("cite", null, `${file ? file.filename : point.artifact_id} · ${point.unit_id.split(":").slice(1).join(":")} `,
      el("button", { type: "button", class: "small", onclick: () => { state.highlight = point; state.tab = "sources"; buildTabs(); render(); } }, "Show in source")));
}
function reviewBadge(review) { return review.state === "unreviewed" ? null : badge(review.state); }
function reviewButtons(kind, target, review, extra) {
  return el("span", { class: "review" }, reviewBadge(review),
    ["confirm", "reject"].map((d) => el("button", { type: "button", class: "small", "aria-label": `${d} ${kind}`, onclick: () => askReview(kind, target, d, extra) }, d === "confirm" ? "Confirm" : "Reject")),
    extra && extra.field ? el("button", { type: "button", class: "small", onclick: () => askReview(kind, target, "edit", extra) }, "Edit") : null);
}
function askReview(kind, target, decision, extra) {
  const dialog = el("dialog", null);
  const reviewer = el("input", { type: "text", value: state.reviewer, required: true, maxlength: 80 });
  const reason = el("textarea", { required: true, rows: 3, maxlength: 400 });
  const value = decision === "edit" ? el("input", { type: "text", required: true, maxlength: 400 }) : null;
  const message = el("p", { class: "notstated" });
  const form = el("form", { method: "dialog" },
    el("h3", null, `${decision[0].toUpperCase() + decision.slice(1)} ${kind.replace("_", " ")}`),
    value ? el("label", null, "Corrected value", value) : null,
    el("label", null, "Your name", reviewer), el("label", null, "Reason", reason), message,
    el("div", { class: "row" }, el("button", { type: "submit", class: "primary" }, "Save"), el("button", { type: "button", onclick: () => dialog.close() }, "Cancel")));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      state.reviewer = reviewer.value.trim();
      await api("POST", `applications/${enc(state.app)}/review`, { kind, target, decision, reason: reason.value, reviewer: reviewer.value,
        field: extra ? extra.field : undefined, value: value ? value.value : undefined });
      dialog.close(); await loadResults();
    } catch (error) { message.textContent = error.message; }
  });
  dialog.addEventListener("close", () => dialog.remove());
  dialog.append(form); document.body.append(dialog); dialog.showModal();
}
function claimRows(entity, fields) {
  const rows = [];
  for (const field of fields) {
    const claims = entity.claims[field] || [];
    if (!claims.length) { rows.push(el("tr", null, el("td", null, field.replace(/_/g, " ")), el("td", { class: "notstated" }, "Not stated"), el("td", null), el("td", null), el("td", null))); continue; }
    claims.forEach((claim, i) => {
      const value = claim.value === null ? null : typeof claim.value === "object" ? JSON.stringify(claim.value) : String(claim.value);
      rows.push(el("tr", null, el("td", null, i === 0 ? field.replace(/_/g, " ") : ""),
        el("td", null, value === null ? el("span", { class: "notstated" }, "Not stated") : value,
          claim.note ? el("div", { class: "muted" }, claim.note) : null,
          claim.basis ? el("div", { class: "muted" }, `cue: "${claim.basis.cue}"`) : null,
          claim.subject_link && claim.subject_link !== "named" ? el("div", { class: "muted" }, "subject: " + claim.subject_link) : null),
        el("td", null, badge(claim.status), claim.extractor === "human" ? badge("human") : null),
        el("td", null, claim.evidence.map(quoteBox)),
        el("td", null, claim.status === "missing" ? null : reviewButtons("claim", `${entity.id}/${field}`, claim.review, { field }))));
    });
  }
  return rows;
}
const table = (head, rows) => el("table", null, el("thead", null, el("tr", null, head.map((h) => el("th", null, h)))), el("tbody", null, rows));
const value = (entity, field) => { const c = (entity.claims[field] || [])[0]; return c && c.status !== "missing" ? c.value : null; };

// ---------- tabs ----------
function summary(panel) {
  const d = state.doc, run = d.run, counts = d.summary.counts;
  const total = Object.entries(counts).filter(([, v]) => v);
  panel.append(
    el("p", null, "Run status: ", badge(run.status, run.status === "complete" ? "stated" : run.status === "failed" ? "missing" : "inferred"),
      ` mode ${run.mode}, as of ${run.as_of}. Calls ${run.usage.calls} (live ${run.usage.live_calls}, cached ${run.usage.cached_calls}, scripted ${run.usage.fake_calls}); tokens: input ${run.usage.prompt_tokens.toLocaleString()}, output ${run.usage.completion_tokens.toLocaleString()}, cached input ${run.usage.cached_tokens.toLocaleString()}` +
      (run.cost !== null && run.cost !== undefined ? `; estimated cost ${run.cost}.` : ".")),
    el("p", null, "Self-check: ", badge(run.selfcheck.passed ? "passed" : "FAILED", run.selfcheck.passed ? "stated" : "missing"), ` ${run.selfcheck.checks} checks.`),
    run.selfcheck.failures.length ? el("ul", null, run.selfcheck.failures.slice(0, 20).map((f) => el("li", { class: "notstated" }, `${f.where}: ${f.message}`))) : null,
    run.problems.length ? el("div", { class: "warn" }, el("strong", null, "Problems"), el("ul", null, run.problems.map((p) => el("li", null, p)))) : null,
    run.review_reasons.length ? el("div", { class: "warn" }, el("strong", null, "Needs review: "), run.review_reasons.join("; ")) : null,
    el("div", { class: "counts" }, total.map(([k, v]) => el("div", { class: "count" }, el("b", null, v), k.replace(/_/g, " "))),
      ["relationships", "conflicts", "gaps", "merge_suggestions", "rejected"].map((k) => el("div", { class: "count" }, el("b", null, d.summary[k]), k.replace(/_/g, " ")))),
    run.diff ? el("div", null, el("h3", null, "Changes since the previous run"),
      el("p", null, `Added: ${run.diff.added.join(", ") || "none"}. Removed: ${run.diff.removed.join(", ") || "none"}. Changed: ${run.diff.changed.join(", ") || "none"}.`)) : null,
    el("h3", null, "Files"),
    table(["File", "Status", "Units", "With a record", "Unprocessed", "Tables", "Not read", "Relationship sentences not reviewed"],
      d.coverage.map((c) => { const s = d.sources.find((x) => x.artifact_id === c.artifact_id);
        return el("tr", null, el("td", null, c.filename), el("td", null, badge(s ? s.status : "parsed")), el("td", null, c.units), el("td", null, c.units_with_a_record),
          el("td", null, c.units_unprocessed), el("td", null, c.tables_found), el("td", null, c.regions_not_read.length + c.pages_unread.length),
          el("td", null, c.candidate_relationship_sentences_not_reviewed)); })),
    d.source_authority.records.length ? el("div", null, el("h3", null, "Source authority"), table(["File", "Scope", "Status", "Effect", "Evidence"],
      d.source_authority.records.map((r) => el("tr", null, el("td", null, r.filename), el("td", null, r.scope + (r.section ? ": " + r.section : "")), el("td", null, r.status),
        el("td", null, badge(r.effect, r.effect === "excluded" ? "missing" : r.effect === "unknown" ? "inferred" : "stated")), el("td", null, r.evidence ? quoteBox(r.evidence) : "no status statement found"))))) : null,
    d.source_authority.excluded.length ? el("div", null, el("h3", null, "Excluded from the context"), table(["Item", "Quote"],
      d.source_authority.excluded.map((x) => el("tr", null, el("td", null, `${x.entity} (${x.field})`), el("td", null, x.quote))))) : null);
}
function aiView(panel) {
  const list = state.doc.ai_components;
  if (!list.length) panel.append(el("p", null, "No AI components were found in the documents."));
  for (const e of list) {
    panel.append(el("div", { class: "item" },
      el("header", null, el("strong", null, (e.authored_id ? e.authored_id + " " : "") + e.name), el("span", null, badge(value(e, "kind") || "kind not stated", "muted"), reviewButtons("entity", e.id, e.review))),
      el("p", { class: "muted" }, "Sources: " + e.sources.map((s) => (state.doc.sources.find((x) => x.artifact_id === s) || {}).filename || s).join(", ")),
      table(["Field", "Value", "Status", "Quote", "Review"], claimRows(e, AI_FIELDS))));
  }
  const absent = state.doc.ai_absences;
  if (absent.length) panel.append(el("h3", null, "Stated absences"), absent.map((a) => el("div", { class: "item" }, (a.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]))));
}
function featuresView(panel) {
  const d = state.doc, byLabel = {};
  for (const r of d.requirements) byLabel[r.authored_id || r.name] = r;
  const used = new Set();
  const reqCard = (r) => {
    const modal = value(r, "modality"), pol = value(r, "polarity"), kind = value(r, "kind"), metric = value(r, "metric");
    return el("div", { class: "item" }, el("header", null, el("strong", null, r.authored_id || r.display_name || r.name),
      el("span", null, modal ? badge(modal, "stated") : badge("modality not stated", "missing"), pol ? badge(pol, pol === "negative" ? "missing" : "stated") : null,
        kind ? badge(kind, "muted") : null, reviewButtons("entity", r.id, r.review))),
      (r.claims.text || []).map((c) => [el("p", null, c.value), c.evidence.map(quoteBox)]),
      metric ? el("p", null, `Metric: ${metric.name} ${metric.operator} ${metric.value} ${metric.unit}`) : null,
      value(r, "applies_to") ? el("p", { class: "muted" }, "Applies to: " + value(r, "applies_to") + ((r.claims.applies_to[0].subject_link === "adjacent") ? " (from the previous sentence)" : "")) : null,
      (r.acceptance_criteria || []).length ? el("div", null, el("strong", null, "Acceptance criteria"), r.acceptance_criteria.map((c) => el("div", null, c.authored_id + " ", (c.claims.text || []).map((t) => t.value)))) : null);
  };
  for (const f of d.features) {
    const members = (f.claims.members || []).flatMap((c) => c.value.map((v) => ({ v, c })));
    panel.append(el("div", { class: "item" }, el("header", null, el("strong", null, f.display_name || f.name),
      el("span", null, f.name_origin === "composed" ? badge("name composed", "inferred") : badge("named in document", "stated"), reviewButtons("entity", f.id, f.review))),
      (f.claims.name || []).flatMap((c) => c.evidence.map(quoteBox)),
      members.length ? el("p", { class: "muted" }, `Grouping is ${f.claims.members[0].status} (rule: ${f.claims.members[0].rule})`) : null,
      members.map(({ v }) => { used.add(v); return byLabel[v] ? reqCard(byLabel[v]) : null; })));
  }
  const rest = d.requirements.filter((r) => !used.has(r.authored_id || r.name));
  if (rest.length) panel.append(el("h3", null, "Requirements not in any feature"), rest.map(reqCard));
  if (d.business_rules.length) panel.append(el("h3", null, "Business rules"), d.business_rules.map((r) => el("div", { class: "item" },
    el("header", null, el("strong", null, "Rule"), reviewButtons("entity", r.id, r.review)), (r.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]))));
  if (d.workflows.length) panel.append(el("h3", null, "Workflows"), d.workflows.map((w) => el("div", { class: "item" }, el("header", null, el("strong", null, w.name), reviewButtons("entity", w.id, w.review)),
    ["step", "exception"].flatMap((f) => (w.claims[f] || []).map((c) => el("div", null, badge(f, f === "exception" ? "inferred" : "muted"), c.value, c.evidence.map(quoteBox)))))));
  if (d.open_decisions.length) panel.append(el("h3", null, "Open decisions"), d.open_decisions.map((o) => el("div", { class: "item" },
    el("header", null, el("strong", null, "Open decision"), reviewButtons("entity", o.id, o.review)), (o.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]),
    el("p", null, "Owner: ", value(o, "owner") || el("span", { class: "notstated" }, "not stated")))));
  if (d.actors.length) panel.append(el("h3", null, "Actors"), el("p", null, d.actors.map((a) => a.name).join(", ")));
}
const SHAPE_MARK = { component: "▭", ai_component: "⬡", data_store: "⛁", integration: "▣", actor: "◯" };
async function archView(panel) {
  const statuses = ["stated", "unverified"];
  const chosen = new Set(statuses); let rejected = false; let layers = null;
  const holder = el("div", { class: "diagram" }), detail = el("div", { class: "item" }, "Click a box or a line in a diagram, or an item in its element list, to see the quotes.");
  const filterRow = el("div", { class: "row" });
  const controls = el("div", { class: "row" }, statuses.map((s) => el("label", { class: "inline" }, el("input", { type: "checkbox", checked: true,
      onchange: (e) => { e.target.checked ? chosen.add(s) : chosen.delete(s); draw(); } }), `Show ${s} connections`)),
    el("label", { class: "inline" }, el("input", { type: "checkbox", onchange: (e) => { rejected = e.target.checked; draw(); } }), "Show rejected"));
  panel.append(el("p", { class: "muted" }, "Generated from the uploaded documents. Unreviewed. Dashed lines are connections that are not stated plainly (unverified, inferred, or only recommended/optional)."), controls, filterRow, holder, detail);
  function legend(diagram) {
    return el("details", null, el("summary", null, "Legend"), el("ul", { class: "plain" }, (diagram.legend || []).map((item) =>
      el("li", null, el("strong", null, item.kind === "shape" ? SHAPE_MARK[item.sample] : item.kind === "line" ? (item.sample === "solid" ? "──" : "- -") : "▢"), item.label)),
      diagram.layer_rule ? el("li", { class: "muted" }, "Layer rule: " + diagram.layer_rule) : null));
  }
  function wire(svg, diagram) {
    const byKey = new Map(diagram.nodes.map((n) => [n.id.replace(/:/g, "_"), n.id]));
    for (const g of svg.querySelectorAll("g.node")) {
      const match = /^flowchart-(.+)-\d+$/.exec(g.id);
      const id = match && byKey.get(match[1]);
      if (!id) continue;
      g.style.cursor = "pointer"; g.setAttribute("tabindex", "0"); g.setAttribute("role", "button");
      g.setAttribute("aria-label", "Show quotes for " + diagram.nodes.find((n) => n.id === id).label);
      g.addEventListener("click", () => show(diagram, id));
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); show(diagram, id); } });
    }
    const paths = [...svg.querySelectorAll("path.flowchart-link")], labels = [...svg.querySelectorAll(".edgeLabels .edgeLabel")];
    diagram.edges.forEach((edge, i) => {
      for (const item of [paths[i], labels[i]]) {
        if (!item) continue;
        item.style.cursor = "pointer";
        item.addEventListener("click", () => show(diagram, edge.id));
      }
      if (paths[i]) paths[i].style.strokeWidth = "2.5px";
    });
  }
  async function draw() {
    const query = `status=${[...chosen].join(",")}&rejected=${rejected ? 1 : 0}` + (layers ? `&layers=${[...layers].map(enc).join(",")}` : "");
    const diagrams = await api("GET", `applications/${enc(state.app)}/diagram?${query}`);
    fill(holder, "");
    const main = diagrams.find((d) => d.kind === "architecture");
    if (main && main.layers && (main.nodes.length > 40 || layers)) {
      if (!layers) layers = new Set(main.layers);
      fill(filterRow, el("strong", null, "Layers:"), main.layers.concat(LAYER_ALL.filter((l) => !main.layers.includes(l) && layers.has(l))).map((name) => el("label", { class: "inline" },
        el("input", { type: "checkbox", checked: layers.has(name), onchange: (e) => { e.target.checked ? layers.add(name) : layers.delete(name); draw(); } }), name)));
    }
    if (!diagrams.length) { holder.append("No components or connections were found."); return; }
    for (const [n, diagram] of diagrams.entries()) {
      const box = el("div", { class: "diagram-box" }, el("h3", null, diagram.title), el("p", { class: "muted" }, diagram.caption || ""));
      holder.append(box);
      let svgNode = null;
      try {
        const { svg } = await window.mermaid.render(`diagram-${Date.now()}-${n}`, diagram.text);
        const parsed = new DOMParser().parseFromString(svg, "image/svg+xml");
        if (parsed.querySelector("parsererror")) throw new Error("the diagram could not be drawn");
        svgNode = document.importNode(parsed.documentElement, true);
        box.append(svgNode);
        const view = (svgNode.getAttribute("viewBox") || "").split(/\s+/).map(Number);
        if (view.length === 4 && view[2] > 0) {                      // draw at natural size and scroll, instead of shrinking a wide diagram to a speck
          svgNode.style.maxWidth = "none"; svgNode.style.width = Math.min(view[2], 2600) + "px"; svgNode.style.height = "auto";
        }
        wire(svgNode, diagram);
      } catch (error) { box.append(el("p", { class: "notstated" }, "Diagram could not be drawn: " + error.message), el("pre", { class: "json" }, diagram.text)); }
      box.append(el("div", { class: "row" }, legend(diagram),
        svgNode ? el("button", { type: "button", class: "small", onclick: () => saveSvg(svgNode, diagram.title) }, "Download SVG") : null,
        el("a", { class: "button small", href: `/api/applications/${enc(state.app)}/diagram.drawio?id=${enc(diagram.id)}`, download: "diagram.drawio" }, "Download draw.io")));
      box.append(el("details", null, el("summary", null, "Elements"), el("ul", { class: "plain" },
        diagram.nodes.map((node) => el("li", null, el("button", { class: "small", type: "button", onclick: () => show(diagram, node.id) }, node.label), badge(node.type, "muted"))),
        diagram.edges.map((edge) => { const from = diagram.nodes.find((x) => x.id === edge.from), to = diagram.nodes.find((x) => x.id === edge.to);
          return el("li", null, el("button", { class: "small", type: "button", onclick: () => show(diagram, edge.id) }, `${from.label} → ${to.label}`), badge(edge.label, "muted"), badge(edge.status), edge.modality && edge.modality !== "stated" ? badge(edge.modality, "muted") : null); }))));
    }
  }
  function saveSvg(svg, title) {
    const clone = svg.cloneNode(true);
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    const blob = new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" });
    const link = el("a", { href: URL.createObjectURL(blob), download: title.replace(/[^\w]+/g, "-") + ".svg" });
    document.body.append(link); link.click(); link.remove();
  }
  function show(diagram, id) {
    const info = diagram.element_map[id];
    const node = diagram.nodes.find((x) => x.id === id), edge = diagram.edges.find((x) => x.id === id);
    const label = (x) => diagram.nodes.find((n) => n.id === x).label;
    let target = null, review = "unreviewed";
    if (node && node.type !== "claim") { target = ["entity", node.entity]; review = node.review; }
    else if (edge && edge.relationship) { target = ["relationship", edge.relationship]; review = (state.doc.relationships.find((r) => r.id === edge.relationship) || { review: { state: "unreviewed" } }).review.state; }
    fill(detail, el("header", null, el("strong", null, node ? node.label : `${label(edge.from)} ${edge.label} ${label(edge.to)}`),
      target ? reviewButtons(target[0], target[1], { state: review }) : null),
      node && node.claim ? el("p", { class: "muted" }, `Field "${node.claim.replace(/_/g, " ")}" of the AI component (${node.status}).`) : null,
      info.evidence.length ? info.evidence.map(quoteBox) : el("p", { class: "notstated" }, "No quote is attached to this element."));
  }
  await draw();
}
const LAYER_ALL = ["Users", "Channels", "Application services", "AI layer", "Data stores", "External systems"];
function sideBox(side) {
  return el("div", null, el("strong", null, String(side.value)), side.evidence.map(quoteBox), el("div", { class: "muted" }, `${side.file}, unit ${side.unit_id.split(":").slice(1).join(":")}`));
}
function issuesView(panel) {
  const d = state.doc;
  panel.append(el("h3", null, "Conflicts between documents"),
    d.conflicts.length ? d.conflicts.map((c) => el("div", { class: "item" }, el("header", null, el("strong", null, `${c.entity_name}: ${c.field.replace(/_/g, " ")}`),
      el("span", null, reviewButtons("conflict", c.id, c.review))), c.owner ? el("p", { class: "muted" }, "Owner: " + c.owner) : null,
      el("div", { class: "row" }, c.sides.map(sideBox)))) : el("p", null, "No conflicts. (Silence in one document is not a conflict.)"),
    el("h3", null, "Gaps"),
    d.gaps.length ? table(["Entity", "Field", "Why", "Quote", "Review"], d.gaps.map((g) => el("tr", null, el("td", null, g.entity_name), el("td", null, g.field.replace(/_/g, " ")),
      el("td", null, g.reason, g.note ? el("div", { class: "muted" }, g.note) : null), el("td", null, g.evidence.map(quoteBox)), el("td", null, reviewButtons("gap", g.id, g.review))))) : el("p", null, "No gaps."),
    el("h3", null, "Merge suggestions"),
    d.merge_suggestions.length ? d.merge_suggestions.map((m) => el("div", { class: "item" }, el("header", null, el("span", null, badge(m.kind, "inferred"), m.reason),
      reviewButtons("merge_suggestion", m.id, m.review)))) : el("p", null, "None."));
}
function rejectedView(panel) {
  const d = state.doc;
  panel.append(el("p", { class: "muted" }, "Proposals the verifier refused. None of them is in the context."),
    d.rejected.length ? table(["Reason", "Proposal", "Source unit"], d.rejected.map((r) => el("tr", null, el("td", null, r.reason), el("td", null, el("code", null, JSON.stringify(r.proposal))), el("td", null, r.source_unit ? r.source_unit.split(":").slice(1).join(":") : "")))) : el("p", null, "Nothing was rejected."));
}
async function sourcesView(panel) {
  const d = state.doc;
  const select = el("select", null, d.sources.filter((s) => s.role === "document").map((s) => el("option", { value: s.artifact_id }, s.filename)));
  const body = el("div", { class: "diagram" });
  if (state.highlight) select.value = state.highlight.artifact_id;
  panel.append(el("label", null, "Document", select), body);
  async function load() {
    const data = await api("GET", `applications/${enc(state.app)}/source/${select.value}`);
    fill(body, "");
    const h = state.highlight && state.highlight.artifact_id === select.value ? state.highlight : null;
    let focus = null;
    for (const block of data.blocks) {
      const text = block.original_text || "", pre = el("pre", { class: "src-block", "data-block": block.id });
      if (h && h.block_id === block.id) {
        pre.append(text.slice(0, h.start)); focus = el("mark", { class: "focus" }, text.slice(h.start, h.end)); pre.append(focus, text.slice(h.end));
      } else pre.append(text);
      body.append(pre);
    }
    if (focus) focus.scrollIntoView({ block: "center" });
  }
  select.addEventListener("change", () => { state.highlight = null; load(); });
  await load();
}
function jsonView(panel) {
  const text = JSON.stringify(state.doc, null, 2), lines = text.split("\n");
  const out = el("pre", { class: "json" }, text), found = el("div", { class: "muted" });
  const search = el("input", { type: "text", placeholder: "Search the JSON", "aria-label": "Search the JSON" });
  search.addEventListener("input", () => {
    const q = search.value.trim().toLowerCase();
    if (!q) { fill(found, ""); out.textContent = text; return; }
    const hits = lines.map((l, i) => [i + 1, l]).filter(([, l]) => l.toLowerCase().includes(q));
    found.textContent = `${hits.length} matching line(s)` + (hits.length > 300 ? ", showing the first 300" : "");
    out.textContent = hits.slice(0, 300).map(([n, l]) => `${n}: ${l}`).join("\n");
  });
  const copy = el("button", { type: "button", onclick: async () => { await navigator.clipboard.writeText(text); copy.textContent = "Copied"; setTimeout(() => (copy.textContent = "Copy"), 1500); } }, "Copy");
  panel.append(el("div", { class: "row" }, search, copy), found, out);
}

// ---------- wiring ----------
window.addEventListener("DOMContentLoaded", async () => {
  window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", htmlLabels: false, flowchart: { htmlLabels: false }, theme: "neutral" });
  $("upload").addEventListener("click", upload);
  $("app-name").addEventListener("change", () => { state.app = $("app-name").value.trim() || null; refreshPreview(); });
  $("process").addEventListener("click", process);
  $("consent").addEventListener("change", showEstimate);
  document.querySelectorAll("input[name=mode]").forEach((r) => r.addEventListener("change", showEstimate));
  $("app-list").addEventListener("change", (e) => e.target.value && useApp(e.target.value));
  $("delete-app").addEventListener("click", async () => {
    if (!state.app || !confirm(`Delete "${state.app}", its runs, review decisions and cached model answers? This cannot be undone.`)) return;
    await api("DELETE", `applications/${enc(state.app)}`);
    state.app = null; state.doc = null; $("results").hidden = true; $("app-name").value = ""; state.preview = null; renderWizard(); await loadApps();
  });
  await loadConfig();
  await loadApps();
  renderWizard();
});
