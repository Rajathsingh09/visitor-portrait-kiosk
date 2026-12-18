"""SQLite job state shared by the local service and its worker."""
import json
import sqlite3
import time
from contextlib import contextmanager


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
            db.execute("INSERT INTO jobs (id,state,payload,fingerprint,created,updated) VALUES (?,?,?,?,?,?)",
                       (key, "queued", json.dumps(payload), fingerprint, now, now))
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
