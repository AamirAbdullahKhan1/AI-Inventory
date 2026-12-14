"""Command line: python -m appctx <command> ..."""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

from .core import evaluate, query as queries, service
from .core.phases import PHASES
from .model import ModelError


def limits(item):
    item.add_argument("--max-calls", type=int, help="lower the per-run call limit (default 400, ceiling from APPCTX_MAX_CALLS)")
    item.add_argument("--max-input-tokens", type=int, help="lower the per-run input-token limit (default 3,000,000)")
    item.add_argument("--max-output-tokens", type=int, help="lower the per-run output-token limit (default 400,000)")
    item.add_argument("--fixtures", help=argparse.SUPPRESS)


def parser():
    top = argparse.ArgumentParser(prog="appctx", description="Application Context platform")
    top.add_argument("--data-dir", default=str(service.DATA), help="where the SQLite file and cache live")
    sub = top.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="ingest files and build the Application Context")
    run.add_argument("application")
    run.add_argument("files", nargs="*", help="documents to add (omit to re-run the files already stored)")
    run.add_argument("--mode", choices=["fake", "replay", "live", "off"], default="fake")
    run.add_argument("--live-consent", action="store_true", help="required for --mode live")
    run.add_argument("--as-of", help="date used to judge 'not yet effective' (YYYY-MM-DD, default today)")
    limits(run)
    run.add_argument("--store-prompts", action="store_true", help="keep full prompts in the cache (default: response only)")
    run.add_argument("--out", help="also write app-context.json here")
    run.add_argument("--phase", choices=PHASES, help="pre_development or post_development (default: the application's stored phase, else pre_development)")
    run.add_argument("--baseline", action="store_true", default=None, help="compare with the latest pre-development run")

    for name, text in (("export", "write app-context.json"), ("selfcheck", "verify the latest export"),):
        item = sub.add_parser(name, help=text)
        item.add_argument("application")
        item.add_argument("--out")

    pk = sub.add_parser("pack", help="run every file in <folder>/documents, then eval when a key is given")
    pk.add_argument("application")
    pk.add_argument("folder")
    pk.add_argument("--mode", choices=["fake", "replay", "live", "off"], default="replay")
    pk.add_argument("--live-consent", action="store_true")
    pk.add_argument("--as-of")
    pk.add_argument("--expected", help="answer key in the eval format")
    pk.add_argument("--store-prompts", action="store_true")
    pk.add_argument("--out")
    pk.add_argument("--phase", choices=PHASES)
    limits(pk)

    ph = sub.add_parser("phase", help="show the phase checklist, detected document types and the coverage preview")
    ph.add_argument("application")
    ph.add_argument("--set", choices=PHASES, help="store the application's phase")
    ph.add_argument("--type", action="append", default=[], metavar="FILE=TYPE[+TYPE]",
                    help="correct a file's document type, e.g. --type ClaimPilot-NFR.pdf=NFR or --type spec.docx=BRD+FRD")
    ph.add_argument("--by", default="user", help="who made the correction")

    us = sub.add_parser("usage", help="live token usage for the session")
    us.add_argument("--new-session", action="store_true", help="start a new session count (only the user should do this)")

    ev = sub.add_parser("eval", help="compare with an answer key")
    ev.add_argument("application")
    ev.add_argument("--expected", required=True)
    ev.add_argument("--json", action="store_true")

    q = sub.add_parser("query", help="ask the stored context")
    q.add_argument("application")
    q.add_argument("what", help="ai-components, features, requirements, components, relationships, gaps, conflicts, "
                                "evidence, coverage, rejected, ...")
    q.add_argument("target", nargs="?", help="for 'evidence': an entity name or id")
    q.add_argument("--modality")
    q.add_argument("--from", dest="from_name")
    q.add_argument("--to", dest="to_name")
    q.add_argument("--status")
    q.add_argument("--name")
    q.add_argument("--format", choices=["json", "table"], default="table")

    rv = sub.add_parser("review", help="record a human decision")
    rv.add_argument("application")
    rv.add_argument("kind", choices=["entity", "claim", "relationship", "conflict", "merge_suggestion", "gap"])
    rv.add_argument("target")
    rv.add_argument("decision", choices=["confirm", "reject", "edit"])
    rv.add_argument("--reason", required=True)
    rv.add_argument("--reviewer", required=True)
    rv.add_argument("--field", help="for edit: the claim field being corrected")
    rv.add_argument("--value", help="for edit: the corrected value")

    dl = sub.add_parser("delete", help="delete an application and its cached model answers")
    dl.add_argument("application")
    dl.add_argument("--yes", action="store_true")

    sv = sub.add_parser("serve", help="start the local web app on 127.0.0.1")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--dev", action="store_true", help="open the Advanced settings by default (for developers)")
    return top


def write(out, doc):
    Path(out).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out}")


def summary(doc):
    run = doc["run"]
    usage = run["usage"]
    cost = f"   est. cost: {run['cost']}" if run.get("cost") is not None else ""
    print(f"status: {run['status']}   mode: {run['mode']}   calls: {usage['calls']} (live {usage['live_calls']}, "
          f"cached {usage['cached_calls']}, fake {usage['fake_calls']})")
    print(f"tokens: input {usage['prompt_tokens']:,}, output {usage['completion_tokens']:,}, cached input {usage['cached_tokens']:,}{cost}")
    print("selfcheck: " + (f"{run['selfcheck']['checks']} checks, {len(run['selfcheck']['failures'])} failure(s)"))
    for warning in run["selfcheck"].get("warnings", []):
        print("  WARNING " + warning)
    for failure in run["selfcheck"]["failures"][:10]:
        print(f"  FAIL {failure['where']}: {failure['message']}")
    counts = doc["summary"]["counts"]
    print("found: " + ", ".join(f"{v} {k}" for k, v in counts.items() if v) +
          f", {doc['summary']['relationships']} relationships, {doc['summary']['conflicts']} conflicts, "
          f"{doc['summary']['gaps']} gaps, {doc['summary']['rejected']} rejected proposals")
    for reason in run["review_reasons"]:
        print(f"  needs review: {reason}")
    for problem in run["problems"]:
        print(f"  PROBLEM: {problem}")
    for source in doc["sources"]:
        print(f"  {source['filename']}: {source['status']}")


def print_preview(result):
    print(f"Phase: {result['phase_label']}")
    print("Files:")
    for f in result["files"]:
        also = f" (also {', '.join(f['also_covers'])})" if f["also_covers"] else ""
        how = "set by " + (f["chosen_by"] or "user") if f["type_source"] == "user" else f"detected, {f['confidence']} confidence"
        print(f"  {f['filename']}: {f['doc_type']}{also} - {how}")
        if f["type_source"] != "user":
            for reason in f["reasons"][:2]:
                print(f"      {reason['signal']}: {reason['text']}")
    for title, rows in (("Required", result["required"]), ("Recommended", result["recommended"])):
        print(f"{title}:")
        for row in rows:
            mark = "ok  " if row["present"] else "MISSING" if title == "Required" else "--  "
            print(f"  {mark} {' or '.join(row['labels'])}: {row['reason']}" + (f" [{', '.join(row['satisfied_by'])}]" if row["present"] else ""))
    print("Output sections:")
    for row in result["sections"]:
        print(f"  {row['label']}: {row['status'].replace('_', ' ')}. {row['message']}")
    for line in result["warnings"] + result["to_confirm"]:
        print("WARNING: " + line)


def run_and_report(store, args, name):
    _, doc = service.run(store, name, args.mode, data_dir=args.data_dir, consent=args.live_consent,
                         as_of=date.fromisoformat(args.as_of) if args.as_of else None, max_calls=args.max_calls,
                         max_input_tokens=args.max_input_tokens, max_output_tokens=args.max_output_tokens,
                         store_prompts=args.store_prompts, fixtures=args.fixtures, phase=getattr(args, "phase", None),
                         baseline=getattr(args, "baseline", None))
    summary(doc)
    return doc


def main(argv=None):
    args = parser().parse_args(argv)
    store = service.open_store(args.data_dir)
    try:
        if args.command == "run":
            files = []
            for name in args.files:
                path = Path(name)
                if not path.is_file():
                    print(f"error: {name} is not a file", file=sys.stderr)
                    return 2
                files.append((path.name, path.read_bytes()))
            if files:
                _, rows = service.ingest(store, args.application, files)
                for row in rows:
                    print(f"{row['filename']}: {row['status']}" + (f" (revision {row['revision']}{'' if row['new'] else ', unchanged'})" if "revision" in row else
                                                                    f" - {row.get('message', '')}"))
            elif store.application(args.application, create=False) is None:
                print("error: no files given and the application does not exist yet", file=sys.stderr)
                return 2
            doc = run_and_report(store, args, args.application)
            if args.out:
                write(args.out, doc)
            return 0 if doc["run"]["status"] != "failed" else 1
        if args.command == "phase":
            app = store.application(args.application, create=False)
            if app is None:
                print("error: no such application", file=sys.stderr)
                return 2
            if args.set:
                service.set_phase(store, args.application, args.set)
            files = {f["filename"]: f for f in service.typed_files(store, app)}
            for item in args.type:
                name, _, codes = item.partition("=")
                if name not in files or not codes:
                    print(f"error: '{item}' must be FILE=TYPE with a file of this application", file=sys.stderr)
                    return 2
                first, *rest = codes.upper().split("+")
                service.choose_type(store, args.application, files[name]["artifact_id"], first, rest, args.by)
            print_preview(service.preview(store, args.application))
            return 0
        if args.command == "usage":
            if args.new_session:
                store.new_session()
            used = store.session_usage()
            from .model.limits import SESSION_INPUT_LIMIT
            print(f"live usage this session (since {used['since']}): {used['calls']} calls, {used['input_tokens']:,} input tokens "
                  f"of {SESSION_INPUT_LIMIT:,}, {used['output_tokens']:,} output tokens")
            return 0
        if args.command == "pack":
            folder = Path(args.folder) / "documents"
            files = sorted(p for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []
            if not files:
                print(f"error: no files in {folder}", file=sys.stderr)
                return 2
            _, rows = service.ingest(store, args.application, [(p.name, p.read_bytes()) for p in files])
            for row in rows:
                print(f"{row['filename']}: {row['status']}" + (f" (revision {row['revision']}{'' if row['new'] else ', unchanged'})" if "revision" in row else ""))
            doc = run_and_report(store, args, args.application)
            if args.out:
                write(args.out, doc)
            if args.expected:
                print()
                print(evaluate.format_report(evaluate.run_eval(doc, evaluate.load_expected(args.expected))))
            return 0 if doc["run"]["status"] != "failed" else 1
        doc = service.current_export(store, args.application) if args.command in ("export", "selfcheck", "eval", "query", "review") else None
        if args.command in ("export", "selfcheck", "eval", "query", "review") and doc is None:
            print("error: no finished run for that application", file=sys.stderr)
            return 2
        if args.command == "export":
            write(args.out or "app-context.json", doc)
        elif args.command == "selfcheck":
            result = doc["run"]["selfcheck"]
            print(f"{result['checks']} checks, {len(result['failures'])} failure(s)")
            for failure in result["failures"]:
                print(f"  FAIL {failure['where']}: {failure['message']}")
            return 0 if result["passed"] else 1
        elif args.command == "eval":
            report = evaluate.run_eval(doc, evaluate.load_expected(args.expected))
            print(json.dumps(report, indent=2) if args.json else evaluate.format_report(report))
        elif args.command == "query":
            rows = queries.query(doc, args.what, modality=args.modality, from_name=args.from_name, to_name=args.to_name,
                                 status=args.status, name=args.name, evidence_for=args.target)
            print(json.dumps(rows, indent=2, ensure_ascii=False) if args.format == "json" else queries.table(rows if isinstance(rows, list) else [rows], doc))
        elif args.command == "review":
            from .core import reviewing
            reviewing.record(store, doc, args)
            print("recorded")
        elif args.command == "delete":
            app = store.application(args.application, create=False)
            if app is None:
                print("no such application")
                return 2
            if not args.yes:
                print("this deletes the application, its runs, reviews and cached model answers; repeat with --yes")
                return 2
            from .model import Cache
            removed = store.delete_application(app["id"])
            print(f"deleted; {Cache(Path(args.data_dir) / 'cache').delete_for(set(removed))} cached answer(s) removed")
        elif args.command == "serve":
            from .server import serve
            serve(args.data_dir, args.port, args.dev)
    except ModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
