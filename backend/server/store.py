"""SQLite job state shared by the local service and its worker."""
import json
import sqlite3
import time
from contextlib import contextmanager

# Retention marker per job. NULL marks a job created before automatic cleanup existed: it is never purged.
TRACKED, PURGING, PURGED = "tracked", "purging", "purged"
# Anonymous fields that outlive a purge for timing quotes and reports. Captions, words, the photo
# fingerprint, error text and file names are dropped.
KEPT_PAYLOAD = ("generation", "plotting", "style", "paper_size", "orientation", "subjects", "subject_count",
                "experience_started_ms", "photo_captured_at_ms")
KEPT_DETAIL = ("motion_profile", "generation_pipeline", "simulated", "retake", "estimate_seconds",
               "actual_seconds", "gemini_seconds", "svg_prepare_seconds", "svg_estimate_seconds", "pen_lifts",
               "gemini_dispatched_at_ms", "error_code")


class Store:
    def __init__(self, path, *, timeout=10):
        self.path = path
        self.timeout = timeout
        self.on_change = None  # analytics hook: (key, old_state, new_state, detail, payload, at); must not block

    def _notify(self, *args):
        if self.on_change:
            try:
                self.on_change(*args)
            except Exception:  # job state must never depend on analytics
                pass

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=self.timeout)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, state TEXT NOT NULL, payload TEXT NOT NULL,
                fingerprint TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}',
                created REAL NOT NULL, updated REAL NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(state, created)")
            if "retention" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
                # Existing rows stay NULL, so cleanup never deletes anything saved before this update.
                db.execute("ALTER TABLE jobs ADD COLUMN retention TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_retention ON jobs(retention, state)")

    @staticmethod
    def read(row):
        if row is None:
            return None
        value = dict(row)
        for key in ("payload", "detail"):
            value[key] = json.loads(value[key])
        return value

    def get(self, key):
        with self.connect() as db:
            return self.read(db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone())

    def add(self, key, payload, fingerprint, save_photo):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = self.read(db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone())
            if prior:
                if prior["fingerprint"] != fingerprint:
                    raise ValueError("This job was already confirmed with different information.")
                return prior
            save_photo()
            now = time.time()
            db.execute("INSERT INTO jobs (id,state,payload,fingerprint,created,updated,retention) "
                       "VALUES (?,?,?,?,?,?,?)", (key, "queued", json.dumps(payload), fingerprint, now, now, TRACKED))
        self._notify(key, None, "queued", {}, payload, now)
        return self.get(key)

    def change(self, key, expected, state, **detail):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.read(db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone())
            if row is None or row["state"] not in expected:
                return False
            row["detail"].update(detail)
            now = time.time()
            db.execute("UPDATE jobs SET state=?,detail=?,updated=? WHERE id=?",
                       (state, json.dumps(row["detail"]), now, key))
        self._notify(key, row["state"], state, row["detail"], row["payload"], now)
        return True

    def list(self, *states):
        placeholders = ",".join("?" for _ in states)
        with self.connect() as db:
            rows = db.execute(f"SELECT * FROM jobs WHERE state IN ({placeholders}) ORDER BY created", states)
            return [self.read(row) for row in rows]

    def due(self, complete_before, recovery_before):
        """Tracked jobs whose retention ended, plus purges whose files still need removing."""
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM jobs WHERE retention=? OR (retention=? AND (state='cancelled' "
                "OR (state='complete' AND updated<=?) OR (state IN ('failed','interrupted') AND updated<=?))) "
                "ORDER BY created", (PURGING, TRACKED, complete_before, recovery_before))
            return [self.read(row) for row in rows]

    def expire(self, key, state, updated):
        """Scrub a tracked job unless it changed since it was read. Not a visitor event, so no analytics."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.read(db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone())
            if row is None or row["retention"] != TRACKED or row["state"] != state or row["updated"] != updated:
                return False
            payload = {name: row["payload"][name] for name in KEPT_PAYLOAD if name in row["payload"]}
            detail = {name: row["detail"][name] for name in KEPT_DETAIL if name in row["detail"]}
            detail["expired"] = True
            db.execute("UPDATE jobs SET payload=?,detail=?,fingerprint='',retention=? WHERE id=?",
                       (json.dumps(payload), json.dumps(detail), PURGING, key))
        return True

    def purged(self, key):
        with self.connect() as db:
            db.execute("UPDATE jobs SET retention=? WHERE id=? AND retention=?", (PURGED, key, PURGING))

    def get_drawing_range(self, payload, motion_profile, *, generation_pipeline=None):
        with self.connect() as db:
            rows = db.execute("SELECT payload, detail FROM jobs WHERE state='complete' ORDER BY updated DESC LIMIT 200")
            matches = []
            for row in rows:
                prior, detail = json.loads(row[0]), json.loads(row[1])
                matching_layout = all(prior.get(key) == payload.get(key) for key in
                                      ("style", "paper_size", "orientation", "subjects", "subject_count"))
                matching_pipeline = generation_pipeline is None or detail.get("generation_pipeline") == generation_pipeline
                if matching_layout and matching_pipeline and detail.get("motion_profile") == motion_profile:
                    if detail.get("actual_seconds") and not detail.get("simulated"):
                        matches.append(detail["actual_seconds"])
                if len(matches) == 12:
                    break
            return matches
