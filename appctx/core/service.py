"""Application-level operations shared by the CLI and the server."""
from datetime import date
from pathlib import Path
import secrets
import traceback

from ..extract import verify
from ..ledger import parse
from ..model import Budget, ModelError, make_provider
from ..store import Store
from . import context, drift, phases, pipeline, selfcheck

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"


def open_store(data_dir=None):
    return Store(Path(data_dir or DATA) / "appctx.sqlite")


def logical_name(filename):
    """Revisions are linked by the filename stem only."""
    return Path(filename).stem.casefold()


def ingest(store, app_name, files):
    """files: [(filename, bytes)]. Returns one status row per file; nothing is dropped silently."""
    app = store.application(app_name)
    out = []
    for filename, raw in files:
        try:
            ledger = parse(raw, filename)
        except Exception as error:      # a damaged file is reported, never fatal to the others
            out.append({"filename": filename, "status": "failed", "message": str(error)[:200]})
            continue
        if ledger["artifact"].get("role") is None:
            out.append({"filename": filename, "status": "not_parsed", "message": "unsupported file type"})
            continue
        added = store.add_artifact(app["id"], ledger, raw, logical_name(filename))
        detection = phases.classify(ledger, filename)
        store.set_detected_type(app["id"], added["artifact_id"], detection)
        out.append({"filename": filename, "status": "parsed" if ledger["artifact"]["role"] != "image" else "not_parsed",
                    "artifact_id": added["artifact_id"], "revision": added["revision"], "new": added["new"],
                    "doc_type": detection["doc_type"], "confidence": detection["confidence"]})
    return app, out


def typed_files(store, app):
    """The newest revision of each file with its document type: the user's choice when there is one, else the detection."""
    known = store.doc_types(app["id"])
    rows = []
    for item in store.latest_artifacts(app["id"]):
        entry = known.get(item["artifact_id"])
        if entry is None:                    # files uploaded before types existed are classified now
            detection = phases.classify(store.ledger(item["artifact_id"]), item["filename"])
            store.set_detected_type(app["id"], item["artifact_id"], detection)
            entry = {"detected": detection, "chosen": None, "chosen_by": None, "at": None}
        detected, chosen = entry["detected"], entry["chosen"]
        rows.append({**item, "doc_type": (chosen or detected)["doc_type"], "also_covers": (chosen or detected).get("also_covers", []),
                     "type_source": "user" if chosen else "detected", "confidence": "confirmed" if chosen else detected["confidence"],
                     "needs_confirmation": not chosen and detected["needs_confirmation"], "confirmed": bool(chosen),
                     "chosen_by": entry["chosen_by"], "detection": detected})
    return rows


def get_phase(store, app):
    return phases.canonical(store.app_setting(app["id"], "phase"))


def baseline_candidate(store, app):
    """The latest finished pre-development run, whose results a post-development run can be compared with."""
    return next((run for run in store.runs(app["id"]) if run["status"] not in ("processing", "failed")
                 and phases.canonical((run["meta"] or {}).get("phase")) == "pre_development"), None)


def set_phase(store, app_name, phase):
    phase = phases.canonical(phase)
    if phase not in phases.PHASES:
        raise ValueError(f"unknown phase '{phase}'; choose one of {', '.join(phases.PHASES)}")
    app = store.application(app_name)
    store.set_app_setting(app["id"], "phase", phase)
    return app


def choose_type(store, app_name, artifact_id, doc_type, also_covers=(), who="user"):
    config = phases.load_config()
    for code in [doc_type, *also_covers]:
        if code not in config["doc_types"]:
            raise ValueError(f"unknown document type '{code}'")
    app = store.application(app_name, create=False)
    if app is None or not any(f["artifact_id"] == artifact_id for f in typed_files(store, app)):
        raise ValueError("no such file in this application")
    store.choose_type(app["id"], artifact_id, doc_type, [c for c in also_covers if c != doc_type], who or "user")


def preview(store, app_name, phase=None):
    """The checklist and coverage preview for a phase, from the files uploaded so far."""
    app = store.application(app_name, create=False)
    if app is None:
        raise ValueError("no such application")
    phase = phase or get_phase(store, app) or "pre_development"
    files = typed_files(store, app)
    result = phases.phase_check(phase, files)
    candidate = baseline_candidate(store, app)
    result["baseline"] = {"run_id": candidate["id"], "finished": candidate.get("finished"),
                          "chosen": store.app_setting(app["id"], "baseline_run") == candidate["id"]} if candidate else None
    result["files"] = [{k: f[k] for k in ("artifact_id", "filename", "revision", "role", "doc_type", "also_covers", "type_source",
                                          "confidence", "needs_confirmation", "chosen_by")} | {"reasons": f["detection"]["reasons"]}
                       for f in files]
    return result


def index_for(store, sources):
    return verify.Index([store.ledger(s["artifact_id"]) for s in sources])


def entity_signature(entity):
    return str(sorted((f, sorted((str(c["value"]), verify.fingerprint(c["evidence"])) for c in cs))
                      for f, cs in entity["claims"].items() if f != "name"))


def diff(old, new):
    old_map = {e["id"]: e for e in old["entities"]}
    new_map = {e["id"]: e for e in new["entities"]}
    return {"added": sorted(new_map[i]["name"] for i in new_map if i not in old_map),
            "removed": sorted(old_map[i]["name"] for i in old_map if i not in new_map),
            "changed": sorted(new_map[i]["name"] for i in new_map if i in old_map and
                              entity_signature(new_map[i]) != entity_signature(old_map[i]))}


# requirements and policy stay in force once the application is built; designs are what it is compared against
STILL_IN_FORCE = {"BRD", "PRD", "FRD", "NFR", "SECURITY_REQ", "AI_RISK", "DATA_POLICY", "DPIA"}
DESCRIBES_THE_BUILD = {"AS_BUILT", "HLD", "LLD", "DEPLOYMENT"}


def baseline_only(store, baseline_run, check):
    """{artifact_id: filename} of the baseline's design documents, set aside when newer files describe the architecture."""
    before = store.run(baseline_run)
    known = set((before or {}).get("meta", {}).get("doc_types", {}))
    newer = [f for f in check["files"] if f["artifact_id"] not in known]
    if not any(f["doc_type"] in DESCRIBES_THE_BUILD for f in newer):
        return {}                   # nothing newer describes the architecture: the design is all there is
    return {f["artifact_id"]: f["filename"] for f in check["files"]
            if f["artifact_id"] in known and f["doc_type"] not in STILL_IN_FORCE}


def finalise(store, app, results, meta, mode, reviews):
    doc = context.build(results, meta, reviews, app, mode=mode)
    index = index_for(store, meta["sources"])
    check = selfcheck.check(doc, index)
    doc["run"]["selfcheck"] = check
    if not check["passed"]:
        doc["run"]["status"] = "failed"
    return doc


def run(store, app_name, mode, *, root=ROOT, data_dir=DATA, consent=False, as_of=None, max_calls=None,
        max_input_tokens=None, max_output_tokens=None, store_prompts=False, log=print, fixtures=None, run_id_holder=None, phase=None,
        baseline=None):
    """Execute one run. Returns (run_id, export). A failure is recorded on the run, never swallowed."""
    from ..model.limits import SESSION_INPUT_LIMIT, load_limits
    app = store.application(app_name, create=False)
    if app is None:
        raise ModelError(f"unknown application '{app_name}'")
    limits = load_limits(root)
    chosen, notes = limits.resolve(max_calls, max_input_tokens, max_output_tokens)
    if phase:
        set_phase(store, app_name, phase)
    if baseline is not None:          # True: compare with the latest pre-development run; False: compare with nothing
        candidate = baseline_candidate(store, app) if baseline else None
        store.set_app_setting(app["id"], "baseline_run", candidate["id"] if candidate else None)
    check = preview(store, app_name)
    phase_meta = {"phase": check["phase"],
                  "doc_types": {f["artifact_id"]: {"doc_type": f["doc_type"], "also_covers": f["also_covers"], "source": f["type_source"],
                                                   "confidence": f["confidence"]} for f in check["files"]},
                  "phase_check": {k: check[k] for k in ("phase", "phase_label", "required", "recommended", "sections", "warnings", "to_confirm")}}
    previous = store.latest_run(app["id"])
    run_id = "run_" + secrets.token_hex(5)
    store.create_run(run_id, app["id"], mode, {"limits": chosen})
    if run_id_holder is not None:
        run_id_holder["run_id"] = run_id
    for note in notes:
        store.event(run_id, note)
    store.event(run_id, f"phase: {check['phase_label']}")
    for warning in check["warnings"] + check["to_confirm"]:
        store.event(run_id, warning, "warning")
    holder = {}
    try:
        remaining = None
        if mode == "live":
            used = store.session_usage()["input_tokens"]
            remaining = SESSION_INPUT_LIMIT - used
            if remaining <= 0:
                raise ModelError(f"the session limit of {SESSION_INPUT_LIMIT:,} live input tokens is used up ({used:,}); "
                                 "live work stops until the user decides (python -m appctx usage --new-session)")
        provider = make_provider(mode, data_dir=data_dir, root=root, fixtures=fixtures, consent=consent,
                                 store_prompts=store_prompts)
        budget = Budget(chosen["calls"], chosen["input_tokens"], chosen["output_tokens"], remaining)
        compared = store.app_setting(app["id"], "baseline_run")
        set_aside = baseline_only(store, compared, check) if check["phase"] == "post_development" and compared else {}
        if set_aside:
            store.event(run_id, "compared with the design, not read again as what was built: " + ", ".join(sorted(set_aside.values())))
        results, meta = pipeline.run_pipeline(store, app, provider, run_id=run_id, as_of=as_of or date.today(), budget=budget,
                                              set_aside=set(set_aside),
                                              log=lambda m: store.event(run_id, m), on_gateway=lambda g: holder.update(gateway=g),
                                              phase=check["phase"])
        usage = meta["usage"]
        meta["limits"] = chosen
        meta.update(phase_meta)
        meta["cost"] = limits.cost(usage["prompt_tokens"], usage["completion_tokens"]) if mode == "live" else None
        if check["phase"] == "post_development" and compared:
            meta["baseline_run"] = compared
            meta["drift"] = drift.compare(store.load_results(compared), results)
        store.event(run_id, "stage: diagrams and self-check")
        meta["diff"] = diff(store.load_results(previous["id"]), results) if previous else None
        store.save_results(run_id, app["id"], results)
        doc = finalise(store, app, results, meta, mode, store.reviews(app["id"]))
        meta["selfcheck"] = doc["run"]["selfcheck"]
        store.update_run(run_id, doc["run"]["status"], meta, finished=True)
        for failure in doc["run"]["selfcheck"]["failures"][:20]:
            store.event(run_id, f"selfcheck: {failure['where']}: {failure['message']}", "error")
        for warning in doc["run"]["selfcheck"].get("warnings", []):
            store.event(run_id, f"selfcheck warning: {warning}", "warning")
        return run_id, doc
    except Exception as error:
        message = f"{type(error).__name__}: {error}"
        store.event(run_id, message, "error")
        if not isinstance(error, ModelError):
            store.event(run_id, traceback.format_exc()[-600:], "error")
        store.update_run(run_id, "failed", {"error": message}, finished=True)
        raise
    finally:
        gateway = holder.get("gateway")
        if gateway is not None:
            store.add_usage(run_id, app_name, mode, gateway.usage.snapshot())


def current_export(store, app_name, run_id=None):
    """Rebuild the export for a stored run, applying today's review decisions."""
    app = store.application(app_name, create=False)
    if app is None:
        return None
    row = store.run(run_id) if run_id else store.latest_run(app["id"])
    if row is None or "sources" not in row["meta"]:
        return None
    results = store.load_results(row["id"])
    doc = finalise(store, app, results, row["meta"], row["mode"], store.reviews(app["id"]))
    return doc


def estimate(store, app_name):
    """A rough size of a live run before it starts: calls and input tokens (characters / 4)."""
    from ..extract.sections import build_sections
    app = store.application(app_name, create=False)
    calls = tokens = 0
    rows = []
    for item in store.latest_artifacts(app["id"]):
        if item["role"] != "document":
            continue
        ledger = store.ledger(item["artifact_id"])
        parts = build_sections(ledger)
        chars = sum(len(s.text) for s in parts)
        file_calls = 2 * len(parts) + 1
        file_tokens = int(chars / 4 * 2.3) + 900 * file_calls    # text is sent in passes 1 and 2, plus instructions
        rows.append({"filename": item["filename"], "sections": len(parts), "calls": file_calls, "input_tokens": file_tokens})
        calls += file_calls
        tokens += file_tokens
    calls += 1                                                 # one feature-grouping call
    from ..model.limits import load_limits
    limits = load_limits(ROOT)
    total = tokens + 1500
    output = int(total * 0.35)                                 # replies are compact JSON: a rough 35% of the input
    return {"calls": calls, "input_tokens": total, "output_tokens": output, "cost": limits.cost(total, output), "files": rows,
            "note": "estimate only: characters / 4, instructions included"}
