"""SQLite storage. All run state lives here. WAL mode, per-call connections, writes serialised by one lock."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from threading import Lock

RUN_TABLES = ("entities", "relationships", "conflicts", "gaps", "diagrams", "rejected")
SCHEMA = """
CREATE TABLE IF NOT EXISTS applications(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artifacts(id TEXT NOT NULL, application_id TEXT NOT NULL, filename TEXT NOT NULL, logical_name TEXT NOT NULL,
  role TEXT, meta TEXT NOT NULL, raw BLOB, created TEXT NOT NULL, PRIMARY KEY(id, application_id));
CREATE TABLE IF NOT EXISTS revisions(application_id TEXT NOT NULL, logical_name TEXT NOT NULL, seq INTEGER NOT NULL, artifact_id TEXT NOT NULL,
  created TEXT NOT NULL, PRIMARY KEY(application_id, logical_name, seq));
CREATE TABLE IF NOT EXISTS blocks(id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, position INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS units(id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, block_id TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS diagram_sources(artifact_id TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(artifact_id, seq));
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, application_id TEXT NOT NULL, status TEXT NOT NULL, mode TEXT NOT NULL,
  started TEXT NOT NULL, finished TEXT, meta TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run_events(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, at TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entities(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS claims(run_id TEXT NOT NULL, entity_id TEXT NOT NULL, field TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, entity_id, field, seq));
CREATE TABLE IF NOT EXISTS relationships(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS conflicts(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS gaps(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS diagrams(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS rejected(id TEXT NOT NULL, run_id TEXT NOT NULL, application_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, id));
CREATE TABLE IF NOT EXISTS result_lists(run_id TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(run_id, name));
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, application_id TEXT NOT NULL, target_kind TEXT NOT NULL,
  target_id TEXT NOT NULL, fingerprint TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL, reviewer TEXT NOT NULL,
  at TEXT NOT NULL, edit TEXT);
CREATE TABLE IF NOT EXISTS usage_ledger(id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, run_id TEXT NOT NULL, application TEXT NOT NULL,
  mode TEXT NOT NULL, calls INTEGER NOT NULL, input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, cached_tokens INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_settings(application_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(application_id, key));
CREATE TABLE IF NOT EXISTS doc_types(application_id TEXT NOT NULL, artifact_id TEXT NOT NULL, detected TEXT NOT NULL, chosen TEXT,
  chosen_by TEXT, at TEXT, PRIMARY KEY(application_id, artifact_id));
CREATE INDEX IF NOT EXISTS idx_reviews ON reviews(application_id, target_kind, target_id);
"""


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        return db

    @contextmanager
    def read(self):
        db = self.connect()
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self):
        """The one writer: a process-wide lock, one transaction, per-call connection."""
        with self.lock:
            db = self.connect()
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

    # applications -------------------------------------------------------------------------------------------
    def application(self, name, create=True):
        from ..core.ids import stable_id
        with self.read() as db:
            row = db.execute("SELECT * FROM applications WHERE name=?", (name,)).fetchone()
        if row or not create:
            return dict(row) if row else None
        item = {"id": stable_id("app", name), "name": name, "created": now()}
        with self.write() as db:
            db.execute("INSERT OR IGNORE INTO applications VALUES(?,?,?)", (item["id"], name, item["created"]))
        return item

    def applications(self):
        with self.read() as db:
            return [dict(r) for r in db.execute("SELECT * FROM applications ORDER BY name")]

    # artifacts and revisions ---------------------------------------------------------------------------------
    def add_artifact(self, app_id, ledger, raw, logical_name):
        """Same bytes reuse the artifact. Same logical name with new bytes becomes the next revision."""
        artifact = ledger["artifact"]
        aid = artifact["artifact_id"]
        with self.write() as db:
            if db.execute("SELECT 1 FROM artifacts WHERE id=? AND application_id=?", (aid, app_id)).fetchone():
                return {"artifact_id": aid, "revision": self._seq(db, app_id, logical_name, aid), "new": False}
            db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?)",
                       (aid, app_id, artifact["filename"], logical_name, artifact.get("role"), json.dumps(artifact), raw, now()))
            for block in ledger["blocks"]:
                db.execute("INSERT OR IGNORE INTO blocks VALUES(?,?,?,?)", (block["id"], aid, block["position"], json.dumps(block)))
            for seq, unit in enumerate(ledger["units"]):
                db.execute("INSERT OR IGNORE INTO units VALUES(?,?,?,?,?)", (unit["id"], aid, unit["block_id"], seq, json.dumps(unit)))
            for seq, diagram in enumerate(ledger.get("supplied_diagrams", [])):
                db.execute("INSERT OR IGNORE INTO diagram_sources VALUES(?,?,?)", (aid, seq, json.dumps(diagram)))
            seq = (db.execute("SELECT COALESCE(MAX(seq),0) FROM revisions WHERE application_id=? AND logical_name=?",
                              (app_id, logical_name)).fetchone()[0]) + 1
            db.execute("INSERT INTO revisions VALUES(?,?,?,?,?)", (app_id, logical_name, seq, aid, now()))
            return {"artifact_id": aid, "revision": seq, "new": True}

    @staticmethod
    def _seq(db, app_id, logical_name, aid):
        row = db.execute("SELECT seq FROM revisions WHERE application_id=? AND logical_name=? AND artifact_id=?",
                         (app_id, logical_name, aid)).fetchone()
        return row[0] if row else 1

    def latest_artifacts(self, app_id):
        """The newest revision of each logical file."""
        with self.read() as db:
            rows = db.execute("""SELECT r.logical_name, r.seq, r.artifact_id, a.filename, a.role, a.meta FROM revisions r
                JOIN artifacts a ON a.id=r.artifact_id AND a.application_id=r.application_id
                WHERE r.application_id=? AND r.seq=(SELECT MAX(seq) FROM revisions WHERE application_id=r.application_id
                AND logical_name=r.logical_name) ORDER BY r.logical_name""", (app_id,)).fetchall()
        return [{"logical_name": r["logical_name"], "revision": r["seq"], "artifact_id": r["artifact_id"],
                 "filename": r["filename"], "role": r["role"], "artifact": json.loads(r["meta"])} for r in rows]

    def revisions(self, app_id):
        with self.read() as db:
            return [dict(r) for r in db.execute("SELECT logical_name, seq, artifact_id, created FROM revisions "
                                                "WHERE application_id=? ORDER BY logical_name, seq", (app_id,))]

    def ledger(self, artifact_id, app_id=None):
        with self.read() as db:
            meta = db.execute("SELECT meta FROM artifacts WHERE id=? LIMIT 1", (artifact_id,)).fetchone()
            if meta is None:
                return None
            blocks = [json.loads(r[0]) for r in db.execute("SELECT data FROM blocks WHERE artifact_id=? ORDER BY position", (artifact_id,))]
            units = [json.loads(r[0]) for r in db.execute("SELECT data FROM units WHERE artifact_id=? ORDER BY seq", (artifact_id,))]
            diagrams = [json.loads(r[0]) for r in db.execute("SELECT data FROM diagram_sources WHERE artifact_id=? ORDER BY seq", (artifact_id,))]
        return {"artifact": json.loads(meta[0]), "blocks": blocks, "units": units, "supplied_diagrams": diagrams}

    def save_derived(self, artifact_id, blocks, units, diagrams, pictures):
        """What reading the file's pictures added: OCR text (blocks and units with ids under '<artifact>:p'), diagrams read
        from pictures (diagram_sources from seq 1000) and the picture list (in the artifact's meta). Replaces what an
        earlier reading added, so re-reading never duplicates."""
        prefix = f"{artifact_id}:p"
        with self.write() as db:
            db.execute("DELETE FROM blocks WHERE artifact_id=? AND id LIKE ?", (artifact_id, prefix + "%"))
            db.execute("DELETE FROM units WHERE artifact_id=? AND id LIKE ?", (artifact_id, prefix + "%"))
            db.execute("DELETE FROM diagram_sources WHERE artifact_id=? AND seq>=1000", (artifact_id,))
            for block in blocks:
                db.execute("INSERT OR REPLACE INTO blocks VALUES(?,?,?,?)", (block["id"], artifact_id, block["position"], json.dumps(block)))
            for seq, unit in enumerate(units, 1_000_000):
                db.execute("INSERT OR REPLACE INTO units VALUES(?,?,?,?,?)", (unit["id"], artifact_id, unit["block_id"], seq, json.dumps(unit)))
            for seq, diagram in enumerate(diagrams, 1000):
                db.execute("INSERT OR REPLACE INTO diagram_sources VALUES(?,?,?)", (artifact_id, seq, json.dumps(diagram)))
            for (meta,) in db.execute("SELECT meta FROM artifacts WHERE id=?", (artifact_id,)).fetchall():
                data = json.loads(meta)
                data["pictures"] = pictures
                db.execute("UPDATE artifacts SET meta=? WHERE id=?", (json.dumps(data), artifact_id))

    def raw(self, artifact_id):
        with self.read() as db:
            row = db.execute("SELECT raw FROM artifacts WHERE id=? LIMIT 1", (artifact_id,)).fetchone()
        return row[0] if row else None

    # runs ---------------------------------------------------------------------------------------------------
    def create_run(self, run_id, app_id, mode, meta=None):
        with self.write() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?)", (run_id, app_id, "processing", mode, now(), None, json.dumps(meta or {})))

    def update_run(self, run_id, status=None, meta=None, finished=False):
        with self.write() as db:
            row = db.execute("SELECT status, meta FROM runs WHERE id=?", (run_id,)).fetchone()
            merged = {**json.loads(row["meta"]), **(meta or {})}
            db.execute("UPDATE runs SET status=?, meta=?, finished=? WHERE id=?",
                       (status or row["status"], json.dumps(merged), now() if finished else None, run_id))

    def event(self, run_id, message, level="info"):
        with self.write() as db:
            db.execute("INSERT INTO run_events(run_id, at, level, message) VALUES(?,?,?,?)", (run_id, now(), level, message))

    def run(self, run_id):
        with self.read() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return None if row is None else {**dict(row), "meta": json.loads(row["meta"])}

    def runs(self, app_id):
        with self.read() as db:
            rows = db.execute("SELECT * FROM runs WHERE application_id=? ORDER BY started DESC, rowid DESC", (app_id,)).fetchall()
        return [{**dict(r), "meta": json.loads(r["meta"])} for r in rows]

    def latest_run(self, app_id, finished_only=True):
        for run in self.runs(app_id):
            if not finished_only or run["status"] != "processing":
                return run
        return None

    def events(self, run_id, after=0):
        with self.read() as db:
            return [dict(r) for r in db.execute("SELECT id, at, level, message FROM run_events WHERE run_id=? AND id>? ORDER BY id", (run_id, after))]

    def fail_stale_runs(self):
        """A run still 'processing' at startup belonged to a server that is gone."""
        with self.write() as db:
            stale = [r[0] for r in db.execute("SELECT id FROM runs WHERE status='processing'")]
            for run_id in stale:
                db.execute("UPDATE runs SET status='failed', finished=? WHERE id=?", (now(), run_id))
                db.execute("INSERT INTO run_events(run_id, at, level, message) VALUES(?,?,?,?)",
                           (run_id, now(), "error", "server restarted while this run was processing"))
        return stale

    # run results -------------------------------------------------------------------------------------------
    LISTS = ("glossary", "unattached_facts", "libraries")      # whole lists kept per run (older runs simply have none)

    def save_results(self, run_id, app_id, results):
        with self.write() as db:
            for entity in results["entities"]:
                plain = {k: v for k, v in entity.items() if k != "claims"}
                db.execute("INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?)", (entity["id"], run_id, app_id, entity["type"], json.dumps(plain)))
                for field, claims in entity["claims"].items():
                    for seq, item in enumerate(claims):
                        db.execute("INSERT OR REPLACE INTO claims VALUES(?,?,?,?,?)", (run_id, entity["id"], field, seq, json.dumps(item)))
            for table in ("relationships", "conflicts", "gaps", "diagrams", "rejected"):
                for number, row in enumerate(results.get(table, [])):
                    key = row.get("id") or f"{table[:1]}{number}"
                    db.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?,?)", (key, run_id, app_id, json.dumps(row)))
            for name in self.LISTS:
                db.execute("INSERT OR REPLACE INTO result_lists VALUES(?,?,?)", (run_id, name, json.dumps(results.get(name, []))))

    def load_results(self, run_id):
        out = {"entities": []}
        with self.read() as db:
            claims = {}
            for r in db.execute("SELECT entity_id, field, data FROM claims WHERE run_id=? ORDER BY entity_id, field, seq", (run_id,)):
                claims.setdefault(r["entity_id"], {}).setdefault(r["field"], []).append(json.loads(r["data"]))
            for r in db.execute("SELECT id, data FROM entities WHERE run_id=? ORDER BY rowid", (run_id,)):
                entity = json.loads(r["data"])
                entity["claims"] = claims.get(r["id"], {})
                out["entities"].append(entity)
            for table in ("relationships", "conflicts", "gaps", "diagrams", "rejected"):
                out[table] = [json.loads(r[0]) for r in db.execute(f"SELECT data FROM {table} WHERE run_id=? ORDER BY rowid", (run_id,))]
            for r in db.execute("SELECT name, data FROM result_lists WHERE run_id=?", (run_id,)):
                out[r["name"]] = json.loads(r["data"])
        return out

    # reviews ------------------------------------------------------------------------------------------------
    def add_review(self, app_id, kind, target, fingerprint, decision, reason, reviewer, edit=None):
        with self.write() as db:
            db.execute("INSERT INTO reviews(application_id, target_kind, target_id, fingerprint, decision, reason, reviewer, at, edit) "
                       "VALUES(?,?,?,?,?,?,?,?,?)", (app_id, kind, target, fingerprint, decision, reason, reviewer, now(),
                                                      json.dumps(edit) if edit is not None else None))

    def reviews(self, app_id):
        """Latest decision per (kind, target)."""
        with self.read() as db:
            rows = db.execute("SELECT * FROM reviews WHERE application_id=? ORDER BY id", (app_id,)).fetchall()
        latest = {}
        for r in rows:
            item = dict(r)
            item["edit"] = json.loads(item["edit"]) if item["edit"] else None
            latest[(item["target_kind"], item["target_id"])] = item
        return latest

    # usage ledger ------------------------------------------------------------------------------------------
    def add_usage(self, run_id, application, mode, usage):
        with self.write() as db:
            db.execute("INSERT INTO usage_ledger(at, run_id, application, mode, calls, input_tokens, output_tokens, cached_tokens) VALUES(?,?,?,?,?,?,?,?)",
                       (now(), run_id, application, mode, usage.get("live_calls", 0), usage.get("prompt_tokens", 0) if mode == "live" else 0,
                        usage.get("completion_tokens", 0) if mode == "live" else 0, usage.get("cached_tokens", 0)))

    def session_start(self):
        with self.read() as db:
            row = db.execute("SELECT value FROM settings WHERE key='session_start'").fetchone()
        return row[0] if row else "1970-01-01T00:00:00Z"

    def new_session(self):
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('session_start', ?)", (now(),))

    def session_usage(self):
        """Live tokens spent since the session started (the cap applies to input tokens)."""
        with self.read() as db:
            row = db.execute("SELECT COALESCE(SUM(calls),0), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0) FROM usage_ledger "
                             "WHERE mode='live' AND at>=?", (self.session_start(),)).fetchone()
        return {"calls": row[0], "input_tokens": row[1], "output_tokens": row[2], "since": self.session_start()}

    # phase and document types -------------------------------------------------------------------------------
    def app_setting(self, app_id, key, default=None):
        with self.read() as db:
            row = db.execute("SELECT value FROM app_settings WHERE application_id=? AND key=?", (app_id, key)).fetchone()
        return json.loads(row[0]) if row else default

    def set_app_setting(self, app_id, key, value):
        with self.write() as db:
            db.execute("INSERT OR REPLACE INTO app_settings VALUES(?,?,?)", (app_id, key, json.dumps(value)))

    def set_detected_type(self, app_id, artifact_id, detection):
        """Keeps a user's choice; replaces only the detection."""
        with self.write() as db:
            db.execute("INSERT INTO doc_types(application_id, artifact_id, detected) VALUES(?,?,?) "
                       "ON CONFLICT(application_id, artifact_id) DO UPDATE SET detected=excluded.detected",
                       (app_id, artifact_id, json.dumps(detection)))

    def choose_type(self, app_id, artifact_id, doc_type, also_covers, who):
        with self.write() as db:
            found = db.execute("UPDATE doc_types SET chosen=?, chosen_by=?, at=? WHERE application_id=? AND artifact_id=?",
                               (json.dumps({"doc_type": doc_type, "also_covers": also_covers}), who, now(), app_id, artifact_id)).rowcount
        return bool(found)

    def doc_types(self, app_id):
        with self.read() as db:
            rows = db.execute("SELECT * FROM doc_types WHERE application_id=?", (app_id,)).fetchall()
        return {r["artifact_id"]: {"detected": json.loads(r["detected"]), "chosen": json.loads(r["chosen"]) if r["chosen"] else None,
                                   "chosen_by": r["chosen_by"], "at": r["at"]} for r in rows}

    # deletion -----------------------------------------------------------------------------------------------
    def delete_run(self, run_id):
        with self.write() as db:
            for table in ("claims", "entities", "relationships", "conflicts", "gaps", "diagrams", "rejected", "result_lists"):
                db.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
            db.execute("DELETE FROM run_events WHERE run_id=?", (run_id,))
            db.execute("DELETE FROM runs WHERE id=?", (run_id,))

    def delete_application(self, app_id):
        """Returns the artifact ids removed so the caller can delete matching cache entries."""
        with self.read() as db:
            run_ids = [r[0] for r in db.execute("SELECT id FROM runs WHERE application_id=?", (app_id,))]
            artifact_ids = [r[0] for r in db.execute("SELECT id FROM artifacts WHERE application_id=?", (app_id,))]
        for run_id in run_ids:
            self.delete_run(run_id)
        with self.write() as db:
            for aid in artifact_ids:
                shared = db.execute("SELECT 1 FROM artifacts WHERE id=? AND application_id<>?", (aid, app_id)).fetchone()
                if not shared:
                    for table in ("blocks", "units", "diagram_sources"):
                        db.execute(f"DELETE FROM {table} WHERE artifact_id=?", (aid,))
            db.execute("DELETE FROM artifacts WHERE application_id=?", (app_id,))
            db.execute("DELETE FROM revisions WHERE application_id=?", (app_id,))
            db.execute("DELETE FROM reviews WHERE application_id=?", (app_id,))
            db.execute("DELETE FROM app_settings WHERE application_id=?", (app_id,))
            db.execute("DELETE FROM doc_types WHERE application_id=?", (app_id,))
            db.execute("DELETE FROM applications WHERE id=?", (app_id,))
        return artifact_ids
