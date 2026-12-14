"""Local web server: 127.0.0.1 only, Host and Origin checked, strict CSP, read-only query endpoints plus a few writes."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Lock, Thread
from urllib.parse import parse_qs, unquote, urlsplit

from ..core import query as queries, reviewing, service
from ..ledger.parser import MAX_UPLOAD
from ..model import Cache, ModelError

STATIC = Path(__file__).resolve().parent / "static"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json; charset=utf-8", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
ACTIVE = {}
ACTIVE_LOCK = Lock()



ROOT = Path(__file__).resolve().parents[2]


def code_stamp():
    """Newest modification time of the engine code, schema and config. A running server keeps the code it started with."""
    files = [*(ROOT / "appctx").rglob("*.py"), *(ROOT / "schemas").glob("*.json"), *(ROOT / "config").glob("*.json")]
    return max((f.stat().st_mtime for f in files if f.is_file()), default=0.0)


STARTED_WITH = code_stamp()


def code_changed():
    return code_stamp() > STARTED_WITH

class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def make_handler(data_dir, port, dev=False):
    store = service.open_store(data_dir)
    store.fail_stale_runs()
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "appctx"
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):       # request lines can contain file names; keep the console quiet
            pass

        # plumbing ---------------------------------------------------------------------------------------------
        def send(self, status, body, content_type, extra=None):
            raw = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(raw)

        def json(self, status, payload, extra=None):
            self.send(status, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8", extra)

        def guard(self, writes):
            if self.headers.get("Host") not in allowed_hosts:
                raise Problem(403, "unexpected Host header")
            if writes:
                origin = self.headers.get("Origin")
                if origin not in {f"http://{h}" for h in allowed_hosts}:
                    raise Problem(403, "unexpected Origin header")

        def body(self, limit=MAX_UPLOAD):
            length = int(self.headers.get("Content-Length") or 0)
            if length > limit:
                raise Problem(413, f"file is larger than {limit // (1024 * 1024)} MiB")
            return self.rfile.read(length)

        def dispatch(self, method):
            try:
                self.guard(method != "GET")
                url = urlsplit(self.path)
                query = {k: v[-1] for k, v in parse_qs(url.query).items()}
                self.route(method, [unquote(p) for p in url.path.strip("/").split("/")], query)
            except Problem as problem:
                self.json(problem.status, {"error": problem.message})
            except ModelError as error:
                self.json(400, {"error": str(error)})
            except (ValueError, KeyError) as error:
                self.json(400, {"error": f"bad request: {error}"})
            except Exception as error:      # never leak a stack trace to the browser
                self.json(500, {"error": f"server error: {type(error).__name__}"})

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def do_DELETE(self):
            self.dispatch("DELETE")

        # routes -----------------------------------------------------------------------------------------------
        def route(self, method, parts, query):
            if method == "GET" and parts[0] in ("", "index.html"):
                return self.static("index.html")
            if method == "GET" and parts[0] == "static":
                return self.static("/".join(parts[1:]))
            if parts[0] != "api":
                raise Problem(404, "not found")
            parts = parts[1:]
            if method == "GET" and parts == ["limits"]:
                from ..model.limits import SESSION_INPUT_LIMIT, load_limits
                limits = load_limits(service.ROOT)
                return self.json(200, {"defaults": limits.defaults(), "ceilings": limits.ceilings, "priced": limits.priced,
                                       "session": {**store.session_usage(), "limit": SESSION_INPUT_LIMIT}})
            if method == "GET" and parts == ["settings"]:
                return self.json(200, {"dev": dev, "restart_needed": code_changed()})
            if method == "GET" and parts == ["phases"]:
                from ..core.phases import load_config
                config = load_config()
                from ..core.phases import LEGACY_PHASES
                return self.json(200, {"phases": config["phases"], "sections": config["sections"], "legacy_phases": LEGACY_PHASES,
                                       "doc_types": {c: t["label"] for c, t in config["doc_types"].items()}})
            if method == "POST" and parts == ["phase"]:
                payload = json.loads(self.body(100_000) or b"{}")
                name = str(payload.get("application", "")).strip()
                if not name:
                    raise Problem(400, "application is required")
                service.set_phase(store, name, payload.get("phase"))
                return self.json(200, service.preview(store, name))
            if method == "GET" and parts == ["applications"]:
                rows = []
                for app in store.applications():
                    run = store.latest_run(app["id"], finished_only=False)
                    done = store.latest_run(app["id"])
                    rows.append({"name": app["name"], "latest_run": run["id"] if run else None, "status": run["status"] if run else None,
                                 "phase": service.get_phase(store, app), "has_results": done is not None,
                                 "phase_was": store.app_setting(app["id"], "phase")
                                 if store.app_setting(app["id"], "phase") != service.get_phase(store, app) else None,
                                 "last_run_at": (run.get("finished") or run.get("started")) if run else None})
                return self.json(200, rows)
            if method == "POST" and parts == ["upload"]:
                name, filename = query.get("application", "").strip(), Path(query.get("filename", "")).name
                if not name or not filename:
                    raise Problem(400, "application and filename are required")
                _, rows = service.ingest(store, name, [(filename, self.body())])
                return self.json(200, rows[0])
            if len(parts) >= 2 and parts[0] == "applications":
                return self.application(method, parts[1], parts[2:], query)
            if len(parts) == 2 and parts[0] == "runs":
                return self.run_info(method, parts[1], query)
            raise Problem(404, "not found")

        def application(self, method, name, rest, query):
            app = store.application(name, create=False)
            if app is None:
                raise Problem(404, "no such application")
            if method == "DELETE" and not rest:
                removed = store.delete_application(app["id"])
                Cache(Path(data_dir) / "cache").delete_for(set(removed))
                return self.json(200, {"deleted": True})
            if method == "GET" and rest == ["files"]:
                return self.json(200, store.latest_artifacts(app["id"]))
            if method == "GET" and rest == ["preview"]:
                return self.json(200, service.preview(store, name, query.get("phase")))
            if method == "POST" and rest == ["types"]:
                payload = json.loads(self.body(100_000) or b"{}")
                service.choose_type(store, name, payload["artifact_id"], payload["doc_type"], payload.get("also_covers") or [],
                                    str(payload.get("by") or "user")[:80])
                return self.json(200, service.preview(store, name))
            if method == "GET" and rest == ["estimate"]:
                return self.json(200, service.estimate(store, name))
            if method == "POST" and rest == ["runs"] and code_changed():
                return self.json(409, {"error": "The app was updated after it started. Stop it and start it again "
                                                "(python -m appctx serve), then run the analysis."})
            if method == "POST" and rest == ["runs"]:
                payload = json.loads(self.body(1_000_000) or b"{}")
                return self.start(app, payload)
            if method == "GET" and rest == ["runs"]:
                return self.json(200, [{"id": r["id"], "status": r["status"], "mode": r["mode"], "started": r["started"]} for r in store.runs(app["id"])])
            if method == "GET" and rest and rest[0] == "context":
                doc = service.current_export(store, name, query.get("run"))
                if doc is None:
                    raise Problem(404, "no finished run yet")
                if len(rest) == 1:
                    return self.json(200, doc)
            if method == "GET" and rest == ["download"]:
                doc = service.current_export(store, name, query.get("run"))
                if doc is None:
                    raise Problem(404, "no finished run yet")
                return self.send(200, json.dumps(doc, indent=2, ensure_ascii=False) + "\n", "application/json; charset=utf-8",
                                 {"Content-Disposition": 'attachment; filename="app-context.json"'})
            if method == "GET" and rest == ["diagram"]:
                from ..diagrams.generate import generate
                doc = service.current_export(store, name, query.get("run"))
                if doc is None:
                    raise Problem(404, "no finished run yet")
                statuses = set(query["status"].split(",")) if query.get("status") else None
                layers = set(query["layers"].split(",")) if query.get("layers") else None
                supplied = [d for d in doc["diagrams"] if d["source"] == "supplied"]
                return self.json(200, supplied + generate(doc, show_rejected=query.get("rejected") == "1", statuses=statuses, layers=layers))
            if method == "GET" and rest == ["diagram.drawio"]:
                from ..diagrams.generate import generate, to_drawio
                doc = service.current_export(store, name, query.get("run"))
                if doc is None:
                    raise Problem(404, "no finished run yet")
                every = [d for d in doc["diagrams"] if d["source"] == "supplied"] + generate(doc)
                chosen = next((d for d in every if d["id"] == query.get("id")), None)
                if chosen is None:
                    raise Problem(404, "no such diagram")
                return self.send(200, to_drawio(chosen), "application/xml; charset=utf-8",
                                 {"Content-Disposition": 'attachment; filename="diagram.drawio"'})
            if method == "GET" and len(rest) >= 2 and rest[0] == "query":
                doc = service.current_export(store, name, query.get("run"))
                if doc is None:
                    raise Problem(404, "no finished run yet")
                rows = queries.query(doc, rest[1], modality=query.get("modality"), from_name=query.get("from"), to_name=query.get("to"),
                                     status=query.get("status"), name=query.get("name"), evidence_for=rest[2] if len(rest) > 2 else None)
                return self.json(200, rows)
            if method == "GET" and len(rest) == 2 and rest[0] == "source":
                ledger = store.ledger(rest[1])
                if ledger is None:
                    raise Problem(404, "no such file")
                return self.json(200, {"artifact": ledger["artifact"], "blocks": ledger["blocks"], "units": ledger["units"]})
            if method == "POST" and rest == ["review"]:
                payload = json.loads(self.body(1_000_000))
                doc = service.current_export(store, name)
                if doc is None:
                    raise Problem(404, "no finished run yet")
                reviewing.record(store, doc, application=name, kind=payload["kind"], target=payload["target"],
                                 decision=payload["decision"], reason=payload.get("reason"), reviewer=payload.get("reviewer"),
                                 field=payload.get("field"), value=payload.get("value"))
                return self.json(200, {"recorded": True})
            raise Problem(404, "not found")

        def start(self, app, payload):
            mode = payload.get("mode", "fake")
            if payload.get("phase") is not None and payload["phase"] not in ("pre_development", "post_development"):
                raise Problem(400, "unknown phase")
            if mode == "live" and payload.get("live_consent") is not True:
                raise Problem(400, "live mode needs the consent box ticked")
            with ACTIVE_LOCK:
                if ACTIVE.get(app["id"]):
                    raise Problem(409, "a run is already processing for this application")
                ACTIVE[app["id"]] = True
            if not store.latest_artifacts(app["id"]):
                ACTIVE.pop(app["id"], None)
                raise Problem(400, "upload at least one file first")
            holder = {}

            def work():
                try:
                    run_id, _ = service.run(store, app["name"], mode, data_dir=data_dir, consent=payload.get("live_consent") is True,
                                            store_prompts=bool(payload.get("store_prompts")), run_id_holder=holder,
                                            max_calls=payload.get("max_calls"), max_input_tokens=payload.get("max_input_tokens"),
                                            max_output_tokens=payload.get("max_output_tokens"), phase=payload.get("phase"),
                                            baseline=payload.get("use_baseline"))
                except Exception:
                    pass       # the failure is already recorded on the run
                finally:
                    with ACTIVE_LOCK:
                        ACTIVE.pop(app["id"], None)
            Thread(target=work, daemon=True).start()
            for _ in range(200):          # the run row exists almost at once; give the caller its id
                if holder.get("run_id"):
                    break
                import time
                time.sleep(0.01)
            return self.json(202, {"run_id": holder.get("run_id")})

        def run_info(self, method, run_id, query):
            row = store.run(run_id)
            if row is None:
                raise Problem(404, "no such run")
            if method == "DELETE":
                store.delete_run(run_id)
                return self.json(200, {"deleted": True})
            events = store.events(run_id, int(query.get("after", 0)))
            return self.json(200, {"id": row["id"], "status": row["status"], "mode": row["mode"], "events": events,
                                   "finished": row["finished"], "error": row["meta"].get("error"),
                                   "usage": row["meta"].get("usage"), "cost": row["meta"].get("cost"), "limits": row["meta"].get("limits"),
                                   "problems": row["meta"].get("problems", [])})

        def static(self, name):
            path = (STATIC / name).resolve()
            if STATIC.resolve() not in path.parents or not path.is_file():
                raise Problem(404, "not found")
            kind = TYPES.get(path.suffix, "application/octet-stream")
            self.send(200, path.read_bytes(), kind)

    return Handler


def serve(data_dir, port=8765, dev=False):
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(data_dir, port, dev))
    print(f"Application Context on http://127.0.0.1:{port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
