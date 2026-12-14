"use strict";
// Every string from the server is shown with textContent. The only generated markup is the Mermaid SVG, which is
// parsed with DOMParser as image/svg+xml (Mermaid runs with securityLevel "strict" and htmlLabels off).

const AI_FIELDS = ["kind", "purpose", "model_or_provider", "hosting_or_region", "inputs", "data_sources", "outputs", "permitted_data",
  "data_classification", "permitted_actions", "prohibitions", "autonomy", "human_approval", "user_exposure", "failure_behaviour",
  "safeguards", "logging_and_monitoring", "owner", "undecided"];
const state = { app: null, doc: null, tab: "summary", highlight: null, phase: "pre_development", config: null, apps: [], dev: false,
  reviewMode: sessionStorage.getItem("reviewMode") === "1" };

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
// Plain words for the status vocabulary; the colour class stays the technical name.
const PLAIN = { stated: "Stated in documents", inferred: "Inferred (rule shown)", missing: "Not stated", unverified: "Unverified", rejected: "Rejected",
  pass: "Checked", accepted: "Confirmed", confirmed: "Confirmed", edited: "Edited", human: "Confirmed by a person" };
const put = (node, ...kids) => { node.append(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); return node; };
const badge = (text, cls, raw) => el("span", { class: "badge " + (cls || text) }, raw ? String(text) : (PLAIN[text] || String(text).replace(/_/g, " ")));
const reviewerName = () => sessionStorage.getItem("reviewer") || "";

async function api(method, path, body, raw) {
  const options = { method, headers: {} };
  if (body !== undefined) { options.body = raw ? body : JSON.stringify(body); if (!raw) options.headers["Content-Type"] = "application/json"; }
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}
const enc = encodeURIComponent;

// ---------- routing: three screens ----------
const SCREENS = ["apps", "new", "results"];
function show_screen(name) {
  for (const s of SCREENS) $("screen-" + s).hidden = s !== name;
}
async function route() {
  const hash = location.hash.replace(/^#\/?/, "");
  const [head, ...rest] = hash.split("/").map((p) => decodeURIComponent(p));
  try {
    if (head === "new") { show_screen("new"); await openWizard(rest[0] || null); }
    else if (head === "app" && rest[0]) { show_screen("results"); await openResults(rest[0], rest[1] || "summary"); }
    else { show_screen("apps"); await renderApps(); }
  } catch (error) { $("main").append(el("p", { class: "notstated" }, error.message)); }
  $("main").focus({ preventScroll: true });
}
const STATUS_WORDS = { complete: "Complete", needs_review: "Ready, needs review", partial: "Partly analysed", failed: "Failed",
  processing: "Analysing…", null: "Not analysed yet" };

// ---------- screen 1: applications ----------
async function renderApps() {
  const rows = await api("GET", "applications");
  state.apps = rows;
  if (!state.config) state.config = await api("GET", "phases");
  const phaseLabel = (p) => (state.config.phases[p] || {}).label || "Phase not chosen";
  const renamed = rows.filter((r) => r.phase_was);
  if (renamed.length && !localStorage.getItem("phase-mapping-shown")) {
    localStorage.setItem("phase-mapping-shown", "1");
    $("app-cards").before(el("p", { class: "card", role: "status" },
      "There are now two phases. Applications marked Design are Pre-development, and those marked Development are Post-development: ",
      renamed.map((r) => `${r.name} (${r.phase_was} → ${phaseLabel(r.phase)})`).join(", "), "."));
  }
  fill($("app-cards"), rows.length ? rows.map((r) => el("article", { class: "app-card" },
    el("h2", null, r.name),
    el("p", { class: "muted" }, phaseLabel(r.phase)),
    el("p", null, badge(STATUS_WORDS[r.status] || r.status, r.status === "failed" ? "missing" : r.status ? "stated" : "muted", true),
      r.last_run_at ? el("span", { class: "muted" }, " Last run " + r.last_run_at.replace("T", " ").slice(0, 16)) : null),
    el("div", { class: "row" },
      r.has_results ? el("a", { class: "button primary", href: `#/app/${enc(r.name)}` }, "Open results") : el("span", { class: "muted" }, "No results yet"),
      el("a", { class: "button", href: `#/new/${enc(r.name)}` }, "New analysis"))))
    : el("div", { class: "card" }, el("p", null, "No applications yet."), el("a", { class: "button primary", href: "#/new" }, "Start the first analysis")));
}

// ---------- screen 2: the four-step wizard ----------
const STEPS = ["Phase", "Documents", "Check", "Analyse"];
const wiz = { step: 0, name: "", phase: null, preview: null, running: false, mode: "live", estimate: null, limits: null };
async function openWizard(name) {
  if (!state.config) state.config = await api("GET", "phases");
  if (!state.apps.length) state.apps = await api("GET", "applications");
  if (name !== wiz.name || !wiz.started) {
    const row = state.apps.find((a) => a.name === name);
    Object.assign(wiz, { step: 0, name: name || "", phase: (row && row.phase) || null, preview: null, running: false, started: true, estimate: null, useBaseline: false });
    if (row) await refreshWizardPreview();
  }
  renderStep();
}
function appExists() { return state.apps.some((a) => a.name === wiz.name); }
async function refreshWizardPreview() {
  wiz.preview = appExists() ? await api("GET", `applications/${enc(wiz.name)}/preview?phase=${enc(wiz.phase || "pre_development")}`).catch(() => null) : null;
}
function renderStep() {
  fill($("stepper"), STEPS.map((label, i) => el("li", { class: i === wiz.step ? "current" : i < wiz.step ? "done" : "", "aria-current": i === wiz.step ? "step" : null },
    el("span", { class: "num" }, i < wiz.step ? "✓" : String(i + 1)), label)));
  $("back").disabled = wiz.step === 0 || wiz.running;
  $("next").hidden = wiz.step === STEPS.length - 1;
  $("step-note").textContent = "";
  const body = $("step-body");
  fill(body, "");
  [stepPhase, stepDocuments, stepCheck, stepAnalyse][wiz.step](body);
  const first = body.querySelector("h2");
  if (first) { first.setAttribute("tabindex", "-1"); first.focus({ preventScroll: false }); }
}
async function goNext() {
  const note = $("step-note");
  if (wiz.step === 0) {
    wiz.name = wiz.name.trim();
    if (!wiz.name) { note.textContent = "Give the application a name."; return; }
    if (!wiz.phase) { note.textContent = "Choose a phase."; return; }
    if (appExists()) await api("POST", "phase", { application: wiz.name, phase: wiz.phase }).catch(() => null);
    await refreshWizardPreview();
  }
  if (wiz.step === 1 && !(wiz.preview && wiz.preview.files.length)) { note.textContent = "Add at least one document."; return; }
  wiz.step = Math.min(wiz.step + 1, STEPS.length - 1);
  renderStep();
}
function goBack() { if (wiz.step > 0 && !wiz.running) { wiz.step -= 1; renderStep(); } }

function stepPhase(body) {
  const name = el("input", { type: "text", id: "wiz-name", value: wiz.name, maxlength: 80, autocomplete: "off" });
  name.addEventListener("input", () => { wiz.name = name.value; });
  put(body, el("h2", null, "Which application, and which phase is it in?"),
    el("label", { class: "field" }, "Application name", name),
    el("fieldset", { class: "choice-cards" }, el("legend", null, "Phase"),
      Object.entries(state.config.phases).map(([key, spec]) => el("label", { class: "choice" + (wiz.phase === key ? " chosen" : "") },
        el("input", { type: "radio", name: "wiz-phase", value: key, checked: wiz.phase === key,
          onchange: () => { wiz.phase = key; body.querySelectorAll(".choice").forEach((c) => c.classList.toggle("chosen", c.contains(document.activeElement) || c.querySelector("input").checked)); } }),
        el("strong", null, spec.label), el("span", null, spec.description)))));
}

function stepDocuments(body) {
  const input = el("input", { type: "file", id: "wiz-files", multiple: true, class: "visually-hidden", tabindex: "-1", "aria-hidden": "true",
    accept: ".docx,.pdf,.md,.txt,.yaml,.yml,.json,.mmd,.drawio,.xml,.png,.jpg,.jpeg,.svg" });
  const status = el("p", { class: "muted", role: "status" });
  const zone = el("div", { class: "drop", tabindex: "0", role: "button", "aria-label": "Add documents: drop files here or press Enter to choose them" },
    el("strong", null, "Drop documents here"), el("span", null, "or"), el("span", { class: "button" }, "Choose files"),
    el("span", { class: "muted" }, "Word, PDF, Markdown, text, Mermaid, draw.io, or an OpenAPI or AsyncAPI file (YAML or JSON). Images are kept but not read."));
  zone.addEventListener("click", () => input.click());
  zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); addFiles([...e.dataTransfer.files], status); });
  input.addEventListener("change", () => addFiles([...input.files], status));
  const p = wiz.preview, spec = state.config.phases[wiz.phase];
  const groups = (list, from) => list.map((g, i) => {
    const row = p ? from[i] : null, ok = row && row.present;
    return el("li", { class: ok ? "have" : "" }, el("span", { class: "tick", "aria-label": ok ? "uploaded" : "not uploaded" }, ok ? "✓" : "○"),
      el("span", null, el("strong", null, g.any_of.map((c) => state.config.doc_types[c]).join(" or ")), " ", el("span", { class: "muted" }, "– " + g.reason)));
  });
  const files = p ? p.files : [];
  const baseline = p && p.baseline && wiz.phase === "post_development" ? el("label", { class: "field" },
    el("input", { type: "checkbox", checked: wiz.useBaseline, onchange: (e) => { wiz.useBaseline = e.target.checked; } }),
    " Use the pre-development results as the baseline and report what changed (earlier design documents are then compared, not read again)") : null;
  put(body, el("h2", null, "Add the documents you have"), zone, input, status,
    files.length ? el("div", null, el("h3", null, `${files.length} file(s) added`), el("ul", { class: "plain" }, files.map((f) => el("li", null, f.filename)))) : null,
    el("h3", null, "Required"),
    el("ul", { class: "needed" }, groups(spec.required, p ? p.required : [])),
    el("h3", null, "Optional"),
    el("ul", { class: "needed" }, groups(spec.recommended, p ? p.recommended : [])),
    baseline,
    el("p", { class: "muted" }, "A missing document never blocks the analysis. The parts of the report that depend on it will say what is missing."));
}
async function addFiles(files, status) {
  if (!files.length) return;
  const notes = [];
  for (const file of files) {
    status.textContent = `Adding ${file.name}…`;
    try {
      const row = await api("POST", `upload?application=${enc(wiz.name)}&filename=${enc(file.name)}`, await file.arrayBuffer(), true);
      notes.push(`${file.name}: ${row.new === false ? "already added" : "added"}`);
    } catch (error) { notes.push(`${file.name}: ${error.message}`); }
  }
  state.apps = await api("GET", "applications");
  await api("POST", "phase", { application: wiz.name, phase: wiz.phase }).catch(() => null);
  await refreshWizardPreview();
  renderStep();
  $("step-note").textContent = notes.join("; ");
}

const DOT = { covered: ["good", "Enough documents feed this section"], thin: ["thin", "Only one document feeds this section"],
  not_covered: ["none", "No document feeds this section yet"], always: ["good", "Always produced"] };
function stepCheck(body) {
  const p = wiz.preview, types = state.config.doc_types, spec = state.config.phases[wiz.phase];
  const relevant = new Set([...spec.required, ...spec.recommended].flatMap((g) => g.any_of));
  const rows = p.files.map((f) => {
    const chooser = el("div", { class: "chooser", hidden: true });
    const select = el("select", { "aria-label": `Document type of ${f.filename}` },
      el("optgroup", { label: "Types for this phase" }, Object.entries(types).filter(([c]) => relevant.has(c)).map(([c, label]) => el("option", { value: c, selected: c === f.doc_type }, label))),
      el("optgroup", { label: "Other types" }, Object.entries(types).filter(([c]) => !relevant.has(c)).map(([c, label]) => el("option", { value: c, selected: c === f.doc_type }, label))));
    chooser.append(select, el("button", { type: "button", class: "small primary", onclick: () => setType(f, select.value) }, "Save"),
      el("button", { type: "button", class: "small", onclick: () => { chooser.hidden = true; change.focus(); } }, "Cancel"));
    chooser.addEventListener("keydown", (e) => { if (e.key === "Escape") { chooser.hidden = true; change.setAttribute("aria-expanded", "false"); change.focus(); } });
    const change = el("button", { type: "button", class: "link", "aria-expanded": "false", onclick: () => {
      chooser.hidden = !chooser.hidden; change.setAttribute("aria-expanded", String(!chooser.hidden)); if (!chooser.hidden) select.focus(); } }, "Change");
    return el("li", { class: "file-row" },
      el("span", { class: "file-name" }, f.filename),
      el("span", { class: "chip" + (f.needs_confirmation && f.type_source !== "user" ? " unsure" : "") }, types[f.doc_type] || f.doc_type),
      f.type_source === "user" ? el("span", { class: "muted" }, "chosen by " + (f.chosen_by || "you")) : null,
      change, chooser,
      el("details", { class: "why" }, el("summary", null, "Why this type?"), el("ul", null, f.reasons.map((r) => el("li", null, r.text)))));
  });
  const notes = [...p.warnings, ...p.to_confirm];
  put(body, el("h2", null, "Check the document types"),
    el("p", { class: "muted" }, "Each type was detected from the document's content. Change any that are wrong."),
    el("ul", { class: "plain files" }, rows),
    el("h3", null, "What the report can cover"),
    el("ul", { class: "dots" }, p.sections.map((s) => {
      const [cls, short] = DOT[s.status] || ["none", s.status];
      return el("li", { title: s.message }, el("span", { class: "dot " + cls, "aria-hidden": "true" }), s.label.replace(/^\d+\.\s*/, ""),
        el("span", { class: "visually-hidden" }, `: ${short}. ${s.message}`));
    })),
    el("p", { class: "muted small-note" }, "Green: well covered. Amber: thin. Grey: nothing feeds it yet. Hover a section for details."),
    notes.length ? el("div", { class: "warn" }, el("strong", null, `${notes.length} thing(s) to know before analysing`),
      el("details", null, el("summary", null, "Show"), el("ul", null, notes.map((n) => el("li", null, n))))) : null);
}
async function setType(file, code) {
  try {
    wiz.preview = await api("POST", `applications/${enc(wiz.name)}/types`,
      { artifact_id: file.artifact_id, doc_type: code, also_covers: code === file.doc_type ? file.also_covers : [], by: reviewerName() || "user" });
    wiz.preview = await api("GET", `applications/${enc(wiz.name)}/preview?phase=${enc(wiz.phase)}`);
  } catch (error) { $("step-note").textContent = error.message; }
  renderStep();
}

const STAGES = ["Reading files", "Extracting", "Checking evidence", "Building diagrams"];
async function stepAnalyse(body) {
  const advancedOpen = state.dev;
  const consent = el("input", { type: "checkbox", id: "wiz-consent" });
  const go = el("button", { type: "button", class: "primary big", disabled: true }, "Analyse documents");
  const estimate = el("p", { class: "estimate" }, "Working out the size…");
  const modes = [["live", "Live analysis (uses cached answers when it can)"], ["replay", "Replay (cached answers only, no model calls)"],
    ["fake", "Offline demo (scripted replies)"], ["off", "Read documents only (no model)"]];
  const limitBoxes = {};
  const limits = el("div", { class: "row" }, [["calls", "Max model calls"], ["input_tokens", "Max input tokens"], ["output_tokens", "Max output tokens"]].map(([key, label]) => {
    limitBoxes[key] = el("input", { type: "number", min: 1 });
    return el("label", null, label, limitBoxes[key]);
  }));
  const keep = el("input", { type: "checkbox" });
  const advanced = el("details", { class: "advanced", open: advancedOpen }, el("summary", null, "Advanced"),
    el("fieldset", null, el("legend", null, "Mode"), modes.map(([v, label]) => el("label", { class: "inline" },
      el("input", { type: "radio", name: "wiz-mode", value: v, checked: wiz.mode === v, onchange: () => { wiz.mode = v; sync(); } }), label))),
    limits, el("p", { class: "muted", id: "limit-note" }),
    el("label", { class: "inline" }, keep, "Keep full prompts in the local cache (off: only responses are kept)"));
  const progress = el("div", { class: "progress", hidden: true },
    el("ol", { class: "stages" }, STAGES.map((s) => el("li", null, s))),
    el("div", { class: "bar", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": STAGES.length, "aria-valuenow": 0, "aria-label": "Analysis progress" }, el("span")),
    el("p", { role: "status", class: "run-line" }),
    el("details", null, el("summary", null, "Show technical log"), el("pre", { class: "log" })));
  const sync = () => { go.disabled = wiz.running || (wiz.mode === "live" && !consent.checked); };
  consent.addEventListener("change", sync);
  go.addEventListener("click", () => run(go, progress, limitBoxes, keep));
  put(body, el("h2", null, "Analyse"), estimate,
    el("label", { class: "inline consent" }, consent, "I agree to send these documents to the configured model service for analysis."),
    el("div", { class: "row" }, go), progress, advanced);
  sync();
  try {
    const [e, l] = await Promise.all([api("GET", `applications/${enc(wiz.name)}/estimate`), api("GET", "limits")]);
    estimate.textContent = `About ${e.calls} model calls, around ${Math.round((e.input_tokens + e.output_tokens) / 1000).toLocaleString()} thousand tokens` +
      (e.cost !== null ? `, about ${e.cost} in cost` : "") + ". Answers already in the cache are reused.";
    for (const key of Object.keys(limitBoxes)) { limitBoxes[key].max = l.ceilings[key]; limitBoxes[key].value = l.defaults[key]; }
    $("limit-note").textContent = `Limits can be lowered, never raised above the ceilings (${l.ceilings.calls} calls, ${l.ceilings.input_tokens.toLocaleString()} input tokens). ` +
      `Used this session: ${l.session.input_tokens.toLocaleString()} of ${l.session.limit.toLocaleString()} live input tokens.`;
  } catch (error) { estimate.textContent = error.message; }
}
function stageOf(message) {
  if (/^stage: diagrams|selfcheck/i.test(message)) return 4;
  if (/^stage: checking|relationship/i.test(message)) return 3;
  if (/entities, \d+ rejected|section\(s\)/.test(message)) return 2;
  if (/file\(s\) to process/.test(message)) return 1;
  return 0;
}
async function run(go, progress, limitBoxes, keep) {
  wiz.running = true; go.disabled = true; $("back").disabled = true;
  progress.hidden = false;
  const bar = progress.querySelector(".bar"), line = progress.querySelector(".run-line"), log = progress.querySelector(".log");
  const items = [...progress.querySelectorAll(".stages li")];
  const setStage = (n) => {
    bar.setAttribute("aria-valuenow", String(n)); bar.firstChild.style.width = `${(n / STAGES.length) * 100}%`;
    items.forEach((li, i) => { li.className = i < n - 1 ? "done" : i === n - 1 ? "current" : ""; });
  };
  let stage = 0;
  setStage(0); line.textContent = "Starting…";
  try {
    const live = wiz.mode === "live";
    const started = await api("POST", `applications/${enc(wiz.name)}/runs`, { mode: wiz.mode, phase: wiz.phase, live_consent: $("wiz-consent").checked,
      use_baseline: wiz.phase === "post_development" ? Boolean(wiz.useBaseline) : undefined,
      store_prompts: keep.checked, max_calls: live ? Number(limitBoxes.calls.value) || undefined : undefined,
      max_input_tokens: live ? Number(limitBoxes.input_tokens.value) || undefined : undefined,
      max_output_tokens: live ? Number(limitBoxes.output_tokens.value) || undefined : undefined });
    let after = 0, wait = 400; const deadline = Date.now() + 30 * 60 * 1000;
    while (Date.now() < deadline) {
      const info = await api("GET", `runs/${started.run_id}?after=${after}`);
      for (const event of info.events) {
        log.textContent += `${event.level === "error" ? "ERROR " : ""}${event.message}\n`; after = event.id;
        stage = Math.max(stage, stageOf(event.message)); setStage(stage);
        line.textContent = STAGES[Math.max(stage - 1, 0)] + "…";
      }
      if (info.status !== "processing") {
        if (info.status === "failed") { line.textContent = "The analysis failed: " + (info.error || "see the technical log"); break; }
        setStage(STAGES.length); items.forEach((li) => { li.className = "done"; });
        const u = info.usage;
        line.textContent = `Done. ${STATUS_WORDS[info.status] || info.status}.` + (u ? ` ${u.calls} model calls (${u.cached_calls || 0} from the cache).` : "");
        progress.append(el("a", { class: "button primary", href: `#/app/${enc(wiz.name)}` }, "Open results"));
        break;
      }
      await new Promise((r) => setTimeout(r, wait)); wait = Math.min(wait * 1.5, 3000);
    }
  } catch (error) { line.textContent = error.message; }
  wiz.running = false; $("back").disabled = false; go.disabled = false;
  state.apps = await api("GET", "applications");
}

// ---------- screen 3: results ----------
// The eleven report sections (plan A4), then the technical details. Old links (#/app/x/ai and so on) still land on their section.
const NAV = [["summary", "1. Summary"], ["users", "2. Users and roles"], ["stack", "3. Tech Stack"],
  ["flow", "4. How it works end to end"], ["inventory", "5. Component inventory"], ["data", "6. Data"], ["integrations", "7. Integrations"],
  ["security", "8. Security and non-functional requirements"], ["observations", "9. Security observations"],
  ["sources", "10. Coverage of the documents"], ["questions", "11. Missing information and open questions"],
  ["technical", "Export and technical details"]];
const OLD_TABS = { overview: "summary", ai: "inventory", arch: "flow", issues: "questions" };
async function openResults(name, section) {
  if (state.app !== name || !state.doc) {
    state.doc = null;                         // never show one application's results under another's name
    const doc = await api("GET", `applications/${enc(name)}/context`);
    state.app = name;
    state.doc = doc;
  }
  section = OLD_TABS[section] || section;
  state.tab = NAV.some((n) => n[0] === section) ? section : "summary";
  $("res-h").textContent = name;
  $("res-new").href = `#/new/${enc(name)}`;
  fill($("res-nav"), el("ul", null, NAV.map(([id, label]) => el("li", null,
    el("a", { href: `#/app/${enc(name)}/${id}`, "aria-current": id === state.tab ? "page" : null, class: id === "technical" ? "bottom" : "" }, label)))));
  render();
}
async function loadResults() {
  if (!state.app) return;
  state.doc = await api("GET", `applications/${enc(state.app)}/context`);
  render();
}
function render() {
  const panel = $("panel");
  panel.setAttribute("aria-label", (NAV.find((t) => t[0] === state.tab) || [0, "Results"])[1]);
  const views = { summary: summaryView, users: usersView, stack: stackView, flow: flowView, inventory: componentView, data: dataView, integrations: integrationsView,
    security: securityView, observations: observationsView, sources: coverageView, questions: questionsView, technical: technicalView };
  fill(panel, el("h2", null, (NAV.find((t) => t[0] === state.tab) || [0, ""])[1]));
  Promise.resolve(views[state.tab](panel)).catch((error) => put(panel, el("p", { class: "notstated" }, error.message)));
}
function goToSource(point) {
  state.highlight = point;
  location.hash = `#/app/${enc(state.app)}/sources`;       // section 10 holds the source reader
}

// ---------- shared pieces ----------
function quoteBox(point) {
  if (point.type === "image") return el("div", { class: "quote" }, point.label, el("cite", null, `picture ${point.picture + 1}, element ${point.element} (read by the model)`));
  if (point.type === "diagram") return el("div", { class: "quote" }, point.label, el("cite", null, `diagram element ${point.element_id}`));
  const file = state.doc.sources.find((s) => s.artifact_id === point.artifact_id);
  return el("div", { class: "quote" }, point.quote,
    el("cite", null, `${file ? file.filename : point.artifact_id} · passage ${point.unit_id.split(":").slice(1).join(":")} `,
      el("button", { type: "button", class: "small", onclick: () => goToSource(point) }, "Show in source")));
}
function reviewBadge(review) { return review.state === "unreviewed" ? null : badge(review.state); }
function reviewButtons(kind, target, review, extra) {
  if (!state.reviewMode) return reviewBadge(review);         // review controls only when the reviewer asks for them
  return el("span", { class: "review" }, reviewBadge(review),
    ["confirm", "reject"].map((d) => el("button", { type: "button", class: "small", "aria-label": `${d} ${kind.replace("_", " ")}`, onclick: () => askReview(kind, target, d, extra) }, d === "confirm" ? "Confirm" : "Reject")),
    extra && extra.field ? el("button", { type: "button", class: "small", onclick: () => askReview(kind, target, "edit", extra) }, "Edit") : null);
}
function askReview(kind, target, decision, extra) {
  const dialog = el("dialog", null);
  const known = reviewerName();
  const reviewer = el("input", { type: "text", value: known, required: true, maxlength: 80 });
  const reason = el("textarea", { required: true, rows: 3, maxlength: 400 });
  const value = decision === "edit" ? el("input", { type: "text", required: true, maxlength: 400 }) : null;
  const message = el("p", { class: "notstated" });
  const form = el("form", { method: "dialog" },
    el("h3", null, `${decision[0].toUpperCase() + decision.slice(1)} ${kind.replace("_", " ")}`),
    value ? el("label", null, "Corrected value", value) : null,
    known ? el("p", { class: "muted" }, `Reviewing as ${known}.`) : el("label", null, "Your name (asked once for this browser session)", reviewer),
    el("label", null, "Reason", reason), message,
    el("div", { class: "row" }, el("button", { type: "submit", class: "primary" }, "Save"), el("button", { type: "button", onclick: () => dialog.close() }, "Cancel")));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      sessionStorage.setItem("reviewer", reviewer.value.trim());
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
        el("td", null, badge(claim.status), claim.rule ? el("div", { class: "muted" }, "rule: " + claim.rule) : null, claim.extractor === "human" ? badge("human") : null),
        el("td", null, claim.evidence.map(quoteBox)),
        el("td", null, claim.status === "missing" ? null : reviewButtons("claim", `${entity.id}/${field}`, claim.review, { field }))));
    });
  }
  return rows;
}
const table = (head, rows) => el("table", null, el("thead", null, el("tr", null, head.map((h) => el("th", null, h)))), el("tbody", null, rows));
const value = (entity, field) => { const c = (entity.claims[field] || [])[0]; return c && c.status !== "missing" ? c.value : null; };

// ---------- result views ----------
function summary(panel) {
  const d = state.doc, run = d.run, counts = d.summary.counts;
  const tile = (n, label, href) => el("a", { class: "count", href: `#/app/${enc(state.app)}/${href}` }, el("b", null, n), label);
  const key = state.config ? (state.config.legacy_phases || {})[run.phase] || run.phase : null;
  const phase = run.phase && state.config ? (state.config.phases[key] || {}).label : null;
  put(panel,
    el("p", { class: "lead" }, `${state.app}${phase ? ", " + phase.toLowerCase() : ""}. Analysed ${run.as_of} from ${d.sources.length} file(s). `,
      badge(STATUS_WORDS[run.status] || run.status, run.status === "failed" ? "missing" : run.status === "complete" ? "stated" : "inferred", true)),
    el("p", { class: "muted" }, "Every item below links to the exact passage it came from. Nothing is confirmed until a reviewer confirms it (turn on Review mode)."),
    el("div", { class: "counts" },
      tile(counts.ai_components || 0, "AI components", "inventory"),
      tile((counts.components || 0) + (counts.data_stores || 0) + (counts.integrations || 0) + (counts.apis || 0), "components, data stores and integrations", "inventory"),
      tile(counts.requirements || 0, "requirements", "security"),
      tile(d.summary.relationships, "connections", "flow"),
      tile(d.summary.conflicts, "conflicts between documents", "questions"),
      tile(d.summary.gaps + (counts.open_decisions || 0), "gaps and open questions", "questions")),
    run.problems.length ? el("div", { class: "warn" }, el("strong", null, "Parts of the documents could not be fully analysed"), el("ul", null, run.problems.map((p) => el("li", null, p)))) : null,
    run.review_reasons.length ? el("div", { class: "note" }, el("strong", null, "Worth a reviewer's look: "), run.review_reasons.join("; ") + ".") : null,
    run.diff ? el("div", null, el("h3", null, "Changes since the previous analysis"),
      el("p", null, `Added: ${run.diff.added.join(", ") || "none"}. Removed: ${run.diff.removed.join(", ") || "none"}. Changed: ${run.diff.changed.join(", ") || "none"}.`)) : null,
    d.ai_absences.length ? el("div", null, el("h3", null, "What the documents say is not used"),
      d.ai_absences.map((a) => el("div", { class: "item" }, (a.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)])))) : null);
}
const INVENTORY = [["components", "Components", ["purpose", "owner", "technology"]], ["data_stores", "Data stores", ["purpose", "contents", "retention", "technology", "data_classification"]],
  ["integrations", "Integrations and external systems", ["purpose", "protocol", "authentication", "direction", "owner"]], ["apis", "APIs", ["method", "path", "purpose"]],
  ["actors", "Users and roles", ["responsibilities"]], ["data_entities", "Data", ["attributes", "classification", "retention", "stores"]]];
function inventoryView(panel) {
  const d = state.doc;
  const jump = el("p", { class: "jump" }, "Jump to: ", [...INVENTORY.filter(([k]) => d[k].length).map(([k, label]) => el("a", { href: "#inv-" + k, onclick: (e) => { e.preventDefault(); $("inv-" + k).scrollIntoView(); } }, label)),
    el("a", { href: "#inv-features", onclick: (e) => { e.preventDefault(); $("inv-features").scrollIntoView(); } }, "Features and requirements")].flatMap((a, i) => i ? [" · ", a] : [a]));
  put(panel, jump);
  for (const [key, label, fields] of INVENTORY) {
    if (!d[key].length) continue;
    put(panel, el("h3", { id: "inv-" + key }, `${label} (${d[key].length})`),
      d[key].map((e) => el("details", { class: "item" }, el("summary", null, el("strong", null, (e.authored_id ? e.authored_id + " " : "") + (e.display_name || e.name)),
        e.source === "diagram_only" ? badge("only in a diagram", "inferred", true) : null),
        reviewButtons("entity", e.id, e.review),
        el("div", { class: "muted" }, "Named in: ", (e.claims.name || []).flatMap((c) => c.evidence).slice(0, 1).map(quoteBox)),
        table(["Field", "Value", "How we know", "Quote", ""], claimRows(e, fields)))));
  }
  const holder = el("div", { id: "inv-features" }, el("h3", null, "Features and requirements"));
  put(panel, holder);
  featuresView(holder);
}
function technicalView(panel) {
  const d = state.doc, run = d.run;
  put(panel, 
    el("div", { class: "row" }, el("a", { class: "button primary", href: `/api/applications/${enc(state.app)}/download` }, "Download the full JSON"),
      el("button", { type: "button", class: "danger", onclick: deleteApp }, "Delete this application")),
    el("h3", null, "Last run"),
    table(["Item", "Value"], [
      ["Status", run.status], ["Mode", run.mode], ["Phase", (state.config && state.config.phases[(state.config.legacy_phases || {})[run.phase] || run.phase] || {}).label || "not set"], ["As of", run.as_of],
      ["Model calls", `${run.usage.calls} (live ${run.usage.live_calls}, from cache ${run.usage.cached_calls}, scripted ${run.usage.fake_calls})`],
      ["Tokens", `input ${run.usage.prompt_tokens.toLocaleString()}, output ${run.usage.completion_tokens.toLocaleString()}, cached input ${run.usage.cached_tokens.toLocaleString()}`],
      ["Estimated cost", run.cost !== null && run.cost !== undefined ? String(run.cost) : "no prices set"],
      ["Self-check", `${run.selfcheck.passed ? "passed" : "FAILED"}, ${run.selfcheck.checks} checks`]].map(([k, v]) => el("tr", null, el("th", { scope: "row" }, k), el("td", null, v)))),
    run.selfcheck.failures.length ? el("ul", null, run.selfcheck.failures.slice(0, 20).map((f) => el("li", { class: "notstated" }, `${f.where}: ${f.message}`))) : null,
    el("details", null, el("summary", null, `Rejected proposals (${d.rejected.length})`), el("div", null, rejectedContent())),
    el("details", null, el("summary", null, `Merge suggestions (${d.merge_suggestions.length})`),
      d.merge_suggestions.length ? d.merge_suggestions.map((m) => el("div", { class: "item" }, el("header", null, el("span", null, badge(m.kind, "inferred"), m.reason),
        reviewButtons("merge_suggestion", m.id, m.review)))) : el("p", null, "None.")),
    el("details", { class: "json-box" }, el("summary", null, "JSON"), el("div", null, jsonContent())));
}
async function deleteApp() {
  if (!state.app || !confirm(`Delete "${state.app}", its runs, review decisions and cached model answers? This cannot be undone.`)) return;
  await api("DELETE", `applications/${enc(state.app)}`);
  state.app = null; state.doc = null; location.hash = "#/";
}

function aiView(panel) {
  const list = state.doc.ai_components;
  if (!list.length) put(panel, el("p", null, "No AI components were found in the documents."));
  for (const e of list) {
    put(panel, el("div", { class: "item" },
      el("header", null, el("strong", null, (e.authored_id ? e.authored_id + " " : "") + e.name), el("span", null, badge(value(e, "kind") || "kind not stated", "muted"), reviewButtons("entity", e.id, e.review))),
      el("p", { class: "muted" }, "Sources: " + e.sources.map((s) => (state.doc.sources.find((x) => x.artifact_id === s) || {}).filename || s).join(", ")),
      table(["Field", "Value", "How we know", "Quote", ""], claimRows(e, AI_FIELDS))));
  }
  const absent = state.doc.ai_absences;
  if (absent.length) put(panel, el("h3", null, "Stated absences"), absent.map((a) => el("div", { class: "item" }, (a.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]))));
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
    put(panel, el("div", { class: "item" }, el("header", null, el("strong", null, f.display_name || f.name),
      el("span", null, f.name_origin === "composed" ? badge("name composed", "inferred") : badge("named in document", "stated"), reviewButtons("entity", f.id, f.review))),
      (f.claims.name || []).flatMap((c) => c.evidence.map(quoteBox)),
      members.length ? el("p", { class: "muted" }, `Grouping is ${f.claims.members[0].status} (rule: ${f.claims.members[0].rule})`) : null,
      members.map(({ v }) => { used.add(v); return byLabel[v] ? reqCard(byLabel[v]) : null; })));
  }
  const rest = d.requirements.filter((r) => !used.has(r.authored_id || r.name));
  if (rest.length) put(panel, el("h3", null, "Requirements not in any feature"), rest.map(reqCard));
  if (d.business_rules.length) put(panel, el("h3", null, "Business rules"), d.business_rules.map((r) => el("div", { class: "item" },
    el("header", null, el("strong", null, "Rule"), reviewButtons("entity", r.id, r.review)), (r.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]))));
  if (d.workflows.length) put(panel, el("h3", null, "Workflows"), d.workflows.map((w) => el("div", { class: "item" }, el("header", null, el("strong", null, w.name), reviewButtons("entity", w.id, w.review)),
    ["step", "exception"].flatMap((f) => (w.claims[f] || []).map((c) => el("div", null, badge(f, f === "exception" ? "inferred" : "muted"), c.value, c.evidence.map(quoteBox)))))));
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
  put(panel, el("p", { class: "muted" }, "Generated from the uploaded documents. Unreviewed. Dashed lines are connections that are not stated plainly (unverified, inferred, or only recommended/optional)."), controls, filterRow, holder, detail);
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
  return el("div", null, el("strong", null, String(side.value)), side.evidence.map(quoteBox), el("div", { class: "muted" }, `${side.file}, passage ${side.unit_id.split(":").slice(1).join(":")}`));
}
function issuesView(panel) {
  const d = state.doc;
  put(panel, el("h3", null, "Conflicts between documents"),
    d.conflicts.length ? d.conflicts.map((c) => el("div", { class: "item" }, el("header", null, el("strong", null, `${c.entity_name}: ${c.field.replace(/_/g, " ")}`),
      el("span", null, reviewButtons("conflict", c.id, c.review))), c.owner ? el("p", { class: "muted" }, "Owner: " + c.owner) : null,
      el("div", { class: "row" }, c.sides.map(sideBox)))) : el("p", null, "No conflicts. (Silence in one document is not a conflict.)"),
    el("h3", null, "Gaps: expected but not stated"),
    d.gaps.length ? table(["Severity", "Entity", "Field", "Why", "Quote", "Review"], d.gaps.map((g) => el("tr", null,
      el("td", null, el("span", { class: `badge sev-${g.severity || "medium"}` }, g.severity || "medium")),
      el("td", null, g.entity_name), el("td", null, g.field.replace(/_/g, " ")),
      el("td", null, g.reason, g.note ? el("div", { class: "muted" }, g.note) : null), el("td", null, g.evidence.map(quoteBox)), el("td", null, reviewButtons("gap", g.id, g.review))))) : el("p", null, "No gaps."),
    el("h3", null, "Open questions in the documents"),
    d.open_decisions.length ? d.open_decisions.map((o) => el("div", { class: "item" },
      el("header", null, el("strong", null, "Open question"), reviewButtons("entity", o.id, o.review)), (o.claims.text || []).map((c) => [c.value, c.evidence.map(quoteBox)]),
      el("p", null, "Owner: ", value(o, "owner") || el("span", { class: "notstated" }, "not stated")))) : el("p", null, "None stated."));
}
function rejectedContent() {
  const d = state.doc;
  return [el("p", { class: "muted" }, "Proposals the checker refused. None of them is in the results."),
    d.rejected.length ? table(["Reason", "Proposal", "Passage"], d.rejected.map((r) => el("tr", null, el("td", null, r.reason), el("td", null, el("code", null, JSON.stringify(r.proposal))), el("td", null, r.source_unit ? r.source_unit.split(":").slice(1).join(":") : "")))) : el("p", null, "Nothing was rejected.")];
}
async function sourcesView(panel) {
  const d = state.doc;
  const select = el("select", null, d.sources.filter((s) => s.role === "document").map((s) => el("option", { value: s.artifact_id }, s.filename)));
  const body = el("div", { class: "diagram" });
  if (state.highlight) select.value = state.highlight.artifact_id;
  put(panel, el("details", { open: !state.highlight }, el("summary", null, "Files and how much of each was used"),
      table(["File", "Type", "Passages", "Used in a fact", "Not processed", "Tables"], d.coverage.map((c) => { const s = d.sources.find((x) => x.artifact_id === c.artifact_id) || {};
        return el("tr", null, el("td", null, c.filename), el("td", null, s.doc_type && state.config ? state.config.doc_types[s.doc_type] || s.doc_type : ""), el("td", null, c.units),
          el("td", null, c.units_with_a_record), el("td", null, c.units_unprocessed), el("td", null, c.tables_found)); }))),
    d.source_authority.records.length ? el("details", null, el("summary", null, "Document status (approved, draft, withdrawn)"), table(["File", "Scope", "Status", "Effect", "Evidence"],
      d.source_authority.records.map((r) => el("tr", null, el("td", null, r.filename), el("td", null, r.scope + (r.section ? ": " + r.section : "")), el("td", null, r.status),
        el("td", null, badge(r.effect, r.effect === "excluded" ? "missing" : r.effect === "unknown" ? "inferred" : "stated", true)), el("td", null, r.evidence ? quoteBox(r.evidence) : "no status statement found"))))) : null,
    d.source_authority.excluded.length ? el("details", null, el("summary", null, `Left out because of document status (${d.source_authority.excluded.length})`), table(["Item", "Quote"],
      d.source_authority.excluded.map((x) => el("tr", null, el("td", null, `${x.entity} (${x.field})`), el("td", null, x.quote))))) : null,
    el("h3", null, "Read a document"), el("label", null, "Document", select), body);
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
      put(body, pre);
    }
    if (focus) focus.scrollIntoView({ block: "center" });
  }
  select.addEventListener("change", () => { state.highlight = null; load(); });
  await load();
}
function jsonContent() {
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
  return [el("div", { class: "row" }, search, copy), found, out];
}


// ---------- the eleven report sections ----------
// Every sentence below is the report's own templated text; the counts of its sources are shown, never new wording.
const section = (key) => state.doc.report[key];
const byId = (id) => ["components", "ai_components", "data_stores", "data_entities", "integrations", "apis", "actors", "workflows", "requirements"]
  .map((k) => state.doc[k].find((e) => e.id === id)).find(Boolean);
function sentences(lines) {
  return lines.length ? el("ul", { class: "report-lines" }, lines.map((l) => el("li", null, l.sentence,
    el("span", { class: "muted", title: l.sources.join(", ") }, ` (${l.sources.length} source${l.sources.length === 1 ? "" : "s"})`)))) : null;
}
function missingNote(key) {
  const m = section(key).missing;
  return m.length ? el("div", { class: "note" }, m.map((x) => el("p", null, x.what,
    x.doc_types.length ? ` Documents that would supply it: ${x.doc_types.join(", ")}.` : ""))) : null;
}
function factCell(f) {
  if (!f || f.value === null || f.value === undefined || f.value === "unknown") return el("span", { class: "notstated" }, f && f.value === "unknown" ? "Unknown (review)" : "Not stated");
  const shown = Array.isArray(f.value) ? f.value.join(", ") : String(f.label || f.value).replace(/_/g, " ");
  return el("span", null, shown, " ", badge(f.status), f.rule ? el("div", { class: "muted" }, "rule: " + f.rule) : null,
    f.quote ? el("div", { class: "muted" }, `"${f.quote}"`) : null);
}
function entityDetails(e, fields) {
  return el("details", { class: "item" }, el("summary", null, el("strong", null, (e.authored_id ? e.authored_id + " " : "") + (e.display_name || e.name))),
    reviewButtons("entity", e.id, e.review),
    el("div", { class: "muted" }, "Named in: ", (e.claims.name || []).flatMap((c) => c.evidence).slice(0, 1).map(quoteBox)),
    table(["Field", "Value", "How we know", "Quote", ""], claimRows(e, fields)));
}
function summaryView(panel) {
  put(panel, sentences(section("summary").text));
  summary(panel);
}
function usersView(panel) {
  const s = section("users_and_roles");
  put(panel, sentences(s.text), missingNote("users_and_roles"));
  for (const item of s.items) {
    const actor = byId(item.ref);
    put(panel, el("div", { class: "item" }, el("header", null, el("strong", null, item.name), actor ? reviewButtons("entity", actor.id, actor.review) : null),
      item.can_do.length ? [el("h4", null, "What this role does"), el("ul", null, item.can_do.map((d) => el("li", null, d.value, d.quote && d.quote !== d.value ? el("div", { class: "muted" }, `"${d.quote}"`) : null)))] : el("p", { class: "notstated" }, "No responsibilities stated."),
      item.approves_ai_output.length || item.approves.length ? [el("h4", null, "What this role approves"), el("ul", null,
        item.approves_ai_output.map((a) => el("li", null, `${a.ai_component_name}: `, el("span", { class: "muted" }, `"${a.quote}"`))),
        item.approves.map((a) => el("li", null, `${a.target_name} `, badge(a.status), a.quote ? el("div", { class: "muted" }, `"${a.quote}"`) : null)))] : null,
      item.workflow_steps.length ? [el("h4", null, "Workflow steps"), el("ul", null, item.workflow_steps.map((w) => el("li", null, `${w.workflow_name}: `, el("span", { class: "muted" }, `"${w.quote}"`))))] : null,
      actor ? el("details", null, el("summary", null, "Facts and quotes"), table(["Field", "Value", "How we know", "Quote", ""], claimRows(actor, ["responsibilities"]))) : null));
  }
}
async function flowView(panel) {
  const s = section("end_to_end");
  put(panel, missingNote("end_to_end"));
  for (const flow of s.items) {
    if (flow.kind === "workflow") {
      put(panel, el("div", { class: "item" }, el("header", null, el("strong", null, "Workflow: " + flow.name)),
        el("ol", null, flow.steps.map((st) => el("li", null, st.kind !== "step" ? badge(st.kind, st.kind === "exception" ? "inferred" : "muted") : null, " ", st.text, " ", badge(st.status),
          st.connections_not_described.map(([a, b]) => el("div", { class: "notstated" },
            `The connection between ${(byId(a) || {}).name || a} and ${(byId(b) || {}).name || b} is not described.`)))))));
    } else {
      const name = (id) => { const e = byId(id); return e ? (e.display_name || e.name) : id; };
      put(panel, el("div", { class: "item" }, el("header", null, el("strong", null, flow.name)),
        el("ol", null, flow.steps.map((st) => { const rel = state.doc.relationships.find((r) => r.id === st.relationship);
          return el("li", null, `${name(st.from)} ${st.relation.replace(/_/g, " ")} ${name(st.to)}`, " ", badge(st.status),
            st.data_carried.length ? el("span", { class: "muted" }, " carries " + st.data_carried.map(name).join(", ")) : null,
            rel && rel.evidence.length ? el("details", null, el("summary", null, "Quote"), rel.evidence.slice(0, 2).map(quoteBox)) : null); }))));
    }
  }
  const holder = el("div", null, el("h3", null, "Architecture diagrams"));
  put(panel, holder);
  await archView(holder);
  await dataFlowView(panel);
}
function saveText(text, name, type) {
  const link = el("a", { href: URL.createObjectURL(new Blob([text], { type })), download: name });
  document.body.append(link); link.click(); link.remove();
}
// post-development only: the data flow diagram for security review, and what changed since the pre-development baseline
async function dataFlowView(panel) {
  const flow = state.doc.data_flow, drift = state.doc.drift;
  if (flow) {
    const name = (id) => (flow.nodes.find((n) => n.id === id) || { name: id }).name;
    const box = el("div", { class: "diagram-box" });
    const select = el("select", { "aria-label": "Diagram level", onchange: () => draw() }, flow.levels.map((v, i) => el("option", { value: i, selected: i === 1 }, v.title)));
    let level = flow.levels[1];
    const draw = async () => {
      level = flow.levels[Number(select.value)];
      fill(box, "");
      try {
        const { svg } = await window.mermaid.render(`dataflow-${Date.now()}`, level.mermaid);
        const node = document.importNode(new DOMParser().parseFromString(svg, "image/svg+xml").documentElement, true);
        const view = (node.getAttribute("viewBox") || "").split(/\s+/).map(Number);
        if (view.length === 4 && view[2] > 0) { node.style.maxWidth = "none"; node.setAttribute("width", view[2]); node.setAttribute("height", view[3]); }
        box.append(node);
      } catch (error) { box.append(el("p", { class: "notstated" }, "Diagram could not be drawn: " + error.message), el("pre", { class: "json" }, level.mermaid)); }
    };
    const quotes = (f) => f.evidence.map((p) => p.quote || p.label || "").filter(Boolean).join("\n");
    const shown = (value) => value ? value : el("span", { class: "notstated" }, "Not stated");
    put(panel, el("h3", null, "Data flow diagram"),
      el("p", { class: "muted" }, flow.caption + " Solid lines are stated or drawn in a supplied diagram, dashed lines are inferred by a named rule, red dotted lines are missing information. ⇄ marks a flow that crosses a trust boundary."),
      el("div", { class: "row" }, select,
        el("button", { type: "button", class: "small", onclick: () => saveText(level.mermaid, "data-flow.mmd", "text/plain") }, "Download Mermaid"),
        el("button", { type: "button", class: "small", onclick: () => saveText(level.drawio, "data-flow.drawio", "application/xml") }, "Download draw.io"),
        el("button", { type: "button", class: "small", onclick: () => saveText(JSON.stringify(flow, null, 2), "data-flow.json", "application/json") }, "Download JSON")),
      box,
      table(["ID", "From", "To", "Status", "Data", "Protocol", "Authentication", "Encryption", "Boundary", "AI role"],
        flow.flows.map((f) => el("tr", { title: quotes(f) }, el("td", null, f.id, f.changed_since_design ? el("div", null, badge("changed since design", "inferred", true)) : null), el("td", null, name(f.from)), el("td", null, name(f.to)),
          el("td", null, badge(f.status, f.status === "missing" ? "missing" : f.status === "inferred" ? "inferred" : "stated", true),
            f.rule && flow.rules[f.rule] ? el("div", { class: "muted" }, flow.rules[f.rule]) : null),
          el("td", null, shown(f.data.join(", ")), f.classification ? el("div", { class: "muted" }, f.classification) : null),
          el("td", null, shown(f.protocol)), el("td", null, shown(f.authentication)), el("td", null, shown(f.encryption)),
          el("td", null, f.crosses_boundary === null ? "Unknown" : f.boundary || "No"), el("td", null, f.ai_role || "")))),
      el("p", { class: "muted" }, "Point at a row to read the words it came from."),
      flow.gaps.length ? el("details", null, el("summary", null, `${flow.gaps.length} question(s) the documents leave open`),
        el("ol", null, flow.gaps.map((g) => el("li", null, g.missing)))) : null);
    await draw();
  }
  if (drift) put(panel, el("h3", null, "Changes since the pre-development baseline"),
    el("p", { class: "muted" }, "For a person to check. A difference is not by itself a fault."),
    drift.length ? driftList(drift) : el("p", null, "No differences were found."));
}
function componentView(panel) {
  const s = section("component_inventory"), d = state.doc;
  put(panel, sentences(s.text), missingNote("component_inventory"));
  const app = (s.items.find((g) => g.group === "application_inventory") || { items: [] }).items;
  if (app.length) put(panel, el("h3", null, "Application inventory"),
    table(["Name", "Type", "Category", "Layer", "Exposure", "Owner"], app.map((i) => el("tr", null, el("td", null, i.name), el("td", null, i.type.replace(/_/g, " ")),
      el("td", null, factCell(i.category)), el("td", null, i.layer || el("span", { class: "notstated" }, "not stated")), el("td", null, factCell(i.exposure)), el("td", null, factCell(i.owner))))),
    el("details", null, el("summary", null, "Facts and quotes for each item"), d.components.map((e) => entityDetails(e, ["category", "exposure", "entry_points", "purpose", "owner", "technology"])),
      d.data_stores.map((e) => entityDetails(e, ["category", "purpose", "contents", "retention", "technology", "data_classification"]))));
  const ai = (s.items.find((g) => g.group === "ai_inventory") || { items: [] }).items;
  if (ai.length) put(panel, el("h3", null, "AI inventory"),
    table(["Name", "Kind", "Exposure", "Owner", "Governance fields stated"], ai.map((i) => el("tr", null, el("td", null, i.name), el("td", null, factCell(i.kind)),
      el("td", null, factCell(i.exposure)), el("td", null, factCell(i.owner)), el("td", null, `${i.governance_fields_stated} of 18`)))));
  const holder = el("div", null);
  put(panel, holder);
  aiView(holder);
}
function dataView(panel) {
  const s = section("data"), d = state.doc;
  put(panel, missingNote("data"));
  if (s.items.length) put(panel, table(["Name", "Type", "Classification", "Retention", "Carried by"], s.items.map((i) => el("tr", null, el("td", null, i.name),
    el("td", null, i.type.replace(/_/g, " ")), el("td", null, factCell(i.classification)), el("td", null, factCell(i.retention)),
    el("td", null, (i.carried_by || []).length ? `${i.carried_by.length} connection(s)` : "")))),
    el("p", { class: "muted" }, "Classification is one of: personal, special category, payment card, credentials, confidential business, public. Only a stated or rule-inferred value is shown."),
    d.data_entities.map((e) => entityDetails(e, ["classification", "attributes", "retention", "stores"])));
}
function stackView(panel) {
  const s = section("tech_stack"), kinds = { technology: "Technology", ai_model: "AI model or provider", hosting: "Hosting or region", library: "Library" };
  put(panel, missingNote("tech_stack"));
  if (s.items.length) put(panel, table(["Kind", "Name", "Used by"], s.items.map((i) => el("tr", null, el("td", null, kinds[i.kind] || i.kind),
    el("td", null, i.value, i.version ? el("span", { class: "muted" }, " " + i.version) : null, i.ai ? badge("AI", "inferred") : null), el("td", null, i.used_by.map((x) => (byId(x) || {}).name || x).join(", "))))));
}
function integrationsView(panel) {
  const s = section("integrations"), d = state.doc;
  put(panel, missingNote("integrations"));
  const interfaces = s.items.filter((i) => i.ref && i.type);
  if (interfaces.length) put(panel, table(["Name", "Category", "Protocol", "Authentication", "Authorisation", "Direction", "Data exchanged"],
    interfaces.map((i) => el("tr", null, el("td", null, i.name), el("td", null, i.category ? factCell(i.category) : "API"), el("td", null, factCell(i.protocol)),
      el("td", null, factCell(i.authentication)), el("td", null, factCell(i.authorisation)), el("td", null, factCell(i.direction)),
      el("td", null, i.data_exchanged.map((x) => (byId(x) || {}).name || x).join(", "))))));
  const providers = s.items.filter((i) => i.kind === "ai_model_provider"), idps = s.items.filter((i) => i.kind === "identity_provider");
  if (providers.length) put(panel, el("h3", null, "AI models and providers"), el("ul", null, providers.map((p) => el("li", null, p.value, el("span", { class: "muted" }, " used by " + p.used_by.map((x) => (byId(x) || {}).name || x).join(", "))))));
  if (idps.length) put(panel, el("h3", null, "Identity providers"), el("ul", null, idps.map((p) => el("li", null, p.name))));
  put(panel, el("details", null, el("summary", null, "Facts and quotes for each integration"),
    d.integrations.map((e) => entityDetails(e, ["category", "purpose", "protocol", "authentication", "authorisation", "direction", "owner"])),
    d.apis.map((e) => entityDetails(e, ["method", "path", "purpose", "authentication", "authorisation"]))));
}
function securityView(panel) {
  const s = section("security_requirements"), d = state.doc;
  put(panel, sentences(s.text), missingNote("security_requirements"));
  for (const group of s.items) {
    put(panel, el("h3", null, group.group.replace(/_/g, "-").replace(/^./, (c) => c.toUpperCase()) + " requirements"),
      table(["ID", "Requirement", "Modality", "Polarity", "Metric"], group.items.map((r) => el("tr", null, el("td", null, r.authored_id || ""), el("td", null, r.text),
        el("td", null, factCell(r.modality)), el("td", null, factCell(r.polarity)),
        el("td", null, r.metric.value ? `${r.metric.value.name || ""} ${r.metric.value.operator} ${r.metric.value.value} ${r.metric.value.unit || ""}` : "")))));
  }
  const holder = el("details", null, el("summary", null, `All features, requirements, business rules and workflows (${d.requirements.length} requirements)`));
  put(panel, holder);
  featuresView(holder);
}
function observationsView(panel) {
  const s = section("security_observations"), found = s.items.filter((i) => i.kind === "observation"), drift = s.items.filter((i) => i.kind === "drift");
  const names = { high: "High", medium: "Medium", low: "Low" };
  if (!found.length) put(panel, sentences(s.text));
  put(panel, missingNote("security_observations"));
  if (found.length) put(panel, el("h3", null, `Observations to check (${found.length})`), el("ul", null, found.map((o) => el("li", null,
    el("span", { class: `badge sev-${o.severity}` }, names[o.severity]), " ", o.text))));
  if (drift.length) put(panel, el("h3", null, `Changes since the pre-development baseline (${drift.length})`), driftList(drift));
}
function driftList(drift) {
  return el("ul", { class: "plain" }, drift.map((o) => el("li", null, badge(o.change, "muted"), ` ${o.what.replace(/_/g, " ")}: ${o.what === "relationship" ? o.subject.replace(/_/g, " ") : o.subject}`,
    o.field ? ` (${o.field.replace(/_/g, " ")}: ${o.before} → ${o.after})` : "")));
}
async function coverageView(panel) {
  put(panel, sentences(section("coverage").text));
  await sourcesView(panel);
}
function questionsView(panel) {
  const s = section("open_questions");
  const severityLabel = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };
  const openLabel = { not_stated: "the documents don't say", not_sure: "the engine isn't sure" };
  const serious = s.items.filter((i) => i.kind === "gap" && (i.severity === "critical" || i.severity === "high"));
  const kinds = { conflict: "Conflicts", gap: "Not stated", open_decision: "Open decisions", unverified_relationship: "Unconfirmed connections",
    unknown_category: "Unknown categories", missing_document: "Missing documents", data_flow: "Holes in the data flow diagram, most serious first" };
  put(panel, el("p", { class: "muted" }, `${s.items.length} question(s). Each one can be answered later in the questionnaire.`), missingNote("open_questions"));
  const gapLine = (i) => el("li", null, el("span", { class: `badge sev-${i.severity || "medium"}` }, severityLabel[i.severity] || "Medium"), " ",
    i.question, " ", el("span", { class: "muted" }, `(${openLabel[i.open_as] || openLabel.not_stated})`));
  if (serious.length) put(panel, el("h3", null, `Critical and high gaps (${serious.length})`), el("ul", null, serious.map(gapLine)));
  for (const [kind, label] of Object.entries(kinds)) {
    const items = s.items.filter((i) => i.kind === kind && !serious.includes(i));
    if (!items.length) continue;
    put(panel, el("h3", null, `${kind === "gap" && serious.length ? "Other gaps" : label} (${items.length})`),
      el("ul", null, items.map((i) => (kind === "gap" ? gapLine(i) : el("li", null, i.question)))));
  }
  const holder = el("details", null, el("summary", null, "Conflicts, gaps and open decisions with their quotes"));
  put(panel, holder);
  issuesView(holder);
}

// ---------- wiring ----------
window.addEventListener("DOMContentLoaded", async () => {
  window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", htmlLabels: false, flowchart: { htmlLabels: false }, theme: "neutral" });
  const settings = await api("GET", "settings").catch(() => ({ dev: false }));
  state.dev = !!settings.dev;
  if (settings.restart_needed) document.body.prepend(el("div", { class: "warn", role: "alert" },
    el("strong", null, "This app was updated after it started. "), "Stop it and start it again (python -m appctx serve) before running an analysis."));
  state.config = await api("GET", "phases");
  const toggle = $("review-mode");
  toggle.checked = state.reviewMode; toggle.setAttribute("aria-checked", String(state.reviewMode));
  toggle.addEventListener("change", () => {
    state.reviewMode = toggle.checked; toggle.setAttribute("aria-checked", String(toggle.checked));
    sessionStorage.setItem("reviewMode", toggle.checked ? "1" : "0");
    if (!$("screen-results").hidden && state.doc) render();
  });
  $("help").addEventListener("click", () => $("legend-dialog").showModal());
  $("next").addEventListener("click", goNext);
  $("back").addEventListener("click", goBack);
  window.addEventListener("hashchange", route);
  await route();
});
