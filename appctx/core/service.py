"""Application-level operations shared by the CLI and the server."""
from datetime import date
from pathlib import Path
import secrets
import traceback

from ..extract import verify
from ..ledger import parse
from ..model import Budget, ModelError, make_provider
from ..store import Store
from . import context, pipeline, selfcheck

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
        out.append({"filename": filename, "status": "parsed" if ledger["artifact"]["role"] != "image" else "not_parsed",
                    "artifact_id": added["artifact_id"], "revision": added["revision"], "new": added["new"]})
    return app, out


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


def finalise(store, app, results, meta, mode, reviews):
    doc = context.build(results, meta, reviews, app, mode=mode)
    index = index_for(store, meta["sources"])
    check = selfcheck.check(doc, index)
    doc["run"]["selfcheck"] = check
    if not check["passed"]:
        doc["run"]["status"] = "failed"
    return doc


def run(store, app_name, mode, *, root=ROOT, data_dir=DATA, consent=False, as_of=None, max_calls=None,
        max_input_tokens=None, max_output_tokens=None, store_prompts=False, log=print, fixtures=None, run_id_holder=None):
    """Execute one run. Returns (run_id, export). A failure is recorded on the run, never swallowed."""
    from ..model.limits import SESSION_INPUT_LIMIT, load_limits
    app = store.application(app_name, create=False)
    if app is None:
        raise ModelError(f"unknown application '{app_name}'")
    limits = load_limits(root)
    chosen, notes = limits.resolve(max_calls, max_input_tokens, max_output_tokens)
    previous = store.latest_run(app["id"])
    run_id = "run_" + secrets.token_hex(5)
    store.create_run(run_id, app["id"], mode, {"limits": chosen})
    if run_id_holder is not None:
        run_id_holder["run_id"] = run_id
    for note in notes:
        store.event(run_id, note)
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
        results, meta = pipeline.run_pipeline(store, app, provider, run_id=run_id, as_of=as_of or date.today(), budget=budget,
                                              log=lambda m: store.event(run_id, m), on_gateway=lambda g: holder.update(gateway=g))
        usage = meta["usage"]
        meta["limits"] = chosen
        meta["cost"] = limits.cost(usage["prompt_tokens"], usage["completion_tokens"]) if mode == "live" else None
        meta["diff"] = diff(store.load_results(previous["id"]), results) if previous else None
        store.save_results(run_id, app["id"], results)
        doc = finalise(store, app, results, meta, mode, store.reviews(app["id"]))
        meta["selfcheck"] = doc["run"]["selfcheck"]
        store.update_run(run_id, doc["run"]["status"], meta, finished=True)
        for failure in doc["run"]["selfcheck"]["failures"][:20]:
            store.event(run_id, f"selfcheck: {failure['where']}: {failure['message']}", "error")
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
