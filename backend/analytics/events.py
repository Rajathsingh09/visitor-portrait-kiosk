"""Allowlisted analytics events in a small SQLite store, written off the request path.

Only the fields named in KINDS are ever stored. Photos, captions, word input, recognised text,
passwords, API keys, IP addresses and raw upstream error bodies have no field here, so they are
dropped. Free text is never accepted: every string is an enumerated value or a known style key.
"""
import json
import logging
import os
import queue
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

LOG = logging.getLogger(__name__)
NAMESPACE = uuid.UUID("5b0f8a8e-8f43-4c55-9d43-6b7a0d0c4a11")
DEFAULT_RETENTION_DAYS = 365
MAX_MS = 86_400_000
PRIVATE_FILE = 0o600
UUID_TEXT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

STAGES = ("landing", "setup", "pace", "style", "caption", "creating", "drawing", "recovery", "done", "getready")
STATES = ("queued", "creating", "preparing", "ready", "drawing", "paused", "interrupted", "needs_pen",
          "failed", "complete", "cancelled")
ACTIONS = ("resume", "restart", "next_pen", "cancel", "retry", "pause", "stop", "retake")
REASONS = ("too_dark", "too_blurry", "no_face", "explicit_content", "graphic_content", "sensitive_text",
           "instruction_text", "invalid_photo", "screening_unavailable", "network", "timeout", "other")
ERROR_CODES = ("plotter_disconnected", "network_unavailable", "gemini_billing", "gemini_quota", "gemini_access",
               "gemini_unavailable", "gemini_request", "gemini_timeout", "gemini_no_image", "screening_unavailable",
               "invalid_photo", "estimate_failed", "plotter_connect_failed", "plotter_button_pause",
               "plot_keyboard_interrupt", "plotter_usb_lost", "plotter_power_lost", "plotter_homing_failed",
               "plot_interrupted", "job_error", "other")
# NextDraw driver exit codes (nextdrawcore): passed through as allowlisted codes, never as driver text.
DRIVER_CODES = {101: "plotter_connect_failed", 102: "plotter_button_pause", 103: "plot_keyboard_interrupt",
                104: "plotter_usb_lost", 105: "plotter_power_lost", 106: "plotter_homing_failed"}
BUCKETS = ("1", "2", "3-4", "5-8", "9+")
SOURCES = ("webcam", "phone")
LEVELS = ("simple", "complex")
STYLE = "style"  # validated against the live style catalogue
MS = "ms"
SECONDS = "seconds"
BOOL = "bool"
COUNT = "count"
GROUP_SIZE = "group_size"  # converted to a bucket on the way in; the exact number is not stored

COMMON_JOB = {"style": STYLE, "paper_size": ("A4", "A5", "A6", "POSTCARD"), "orientation": ("portrait", "landscape"),
              "subjects": ("single", "group"), "group_size": GROUP_SIZE}
KINDS = {
    # ---- kiosk screen (origin "client")
    "page_load": {"restored": BOOL},
    "session_start": {},
    "stage": {"stage": STAGES, "from_stage": STAGES, "from_ms": MS},
    "camera_unavailable": {"permission_denied": BOOL},
    "connection_prompt": {"prompt": ("plotter", "network", "camera")},
    "upload_open": {},
    "capture_attempt": {"source": SOURCES},
    "capture_result": {"source": SOURCES, "outcome": ("accepted", "rejected", "error"), "reason": REASONS,
                       "check_ms": MS, "subjects": ("single", "group"), "group_size": GROUP_SIZE},
    "retake": {"stage": STAGES, "trigger": ("back_to_camera", "after_job", "photo_rejected")},
    "pace_select": {"level": LEVELS},
    "style_preview": {"style": STYLE, "level": LEVELS},
    "job_submit": {**COMMON_JOB, "has_caption": BOOL, "caption_position": ("top", "bottom", "left", "right"),
                   "has_words": BOOL},
    "job_submit_failed": {"reason": REASONS + ERROR_CODES},
    "job_action": {"action": ACTIONS, "state": STATES},
    "session_end": {"reason": ("finished", "idle_reset", "back_to_landing", "retake"), "last_stage": STAGES,
                    "duration_ms": MS},
    # ---- backend (origin "server")
    "service_start": {},
    "screening": {"outcome": ("accepted", "rejected", "error"), "reason": REASONS, "duration_ms": MS,
                  "subjects": ("single", "group"), "group_size": GROUP_SIZE},
    "job_state": {**COMMON_JOB, "state": STATES, "from_state": STATES, "error_code": ERROR_CODES,
                  "control": ("pause", "stop", "retake"), "pass_index": COUNT, "passes": COUNT, "simulated": BOOL,
                  "retake": BOOL, "resumable": BOOL, "estimate_seconds": SECONDS, "actual_seconds": SECONDS,
                  "gemini_seconds": SECONDS, "svg_prepare_seconds": SECONDS, "svg_estimate_seconds": SECONDS,
                  "capture_to_gemini_ms": MS, "has_caption": BOOL, "has_words": BOOL},
    "gemini_call": {"outcome": ("success", "failure", "cancelled"), "error_code": ERROR_CODES, "duration_ms": MS},
}
CLIENT_KINDS = frozenset(k for k in KINDS if k not in ("service_start", "screening", "job_state", "gemini_call"))


def group_bucket(size):
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        return None
    return "1" if size == 1 else "2" if size == 2 else "3-4" if size <= 4 else "5-8" if size <= 8 else "9+"


def mode_name(generation, plotting):
    """'live' only when Gemini generation and the real plotter are both on; everything else is simulation."""
    return "live" if (generation, plotting) == ("gemini", "live") else "simulation"


def clean(kind, data, styles):
    """Keep only allowlisted, well-typed values. Anything unknown is silently dropped."""
    allowed = KINDS[kind]
    result = {}
    for name, value in (data or {}).items():
        if name == "group_bucket" and "group_size" in allowed and value in BUCKETS:
            result[name] = value  # already bucketed: keeps clean() idempotent
            continue
        rule = allowed.get(name)
        if rule is None or value is None:
            continue
        if rule == BOOL:
            if isinstance(value, bool):
                result[name] = value
        elif rule in (MS, COUNT):
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= (MAX_MS if rule == MS else 10_000):
                result[name] = int(round(value))
        elif rule == SECONDS:
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 86_400:
                result[name] = round(float(value), 2)
        elif rule == GROUP_SIZE:
            bucket = group_bucket(value)
            if bucket:
                result["group_bucket"] = bucket
        elif rule == STYLE:
            if isinstance(value, str) and value in styles:
                result[name] = value
        elif isinstance(rule, tuple):
            if isinstance(value, str):
                if value in rule:
                    result[name] = value
                elif name in ("reason", "error_code") and "other" in rule:
                    result[name] = "other"
    return result


def error_code(value):
    return value if value in ERROR_CODES else ("other" if value else None)


def default_data_root():
    from backend.config.environment import project_path
    from backend.styles.gallery import OUTPUT
    value = os.environ.get("KIOSK_DATA_DIR")
    return project_path(value, "data/visitor-kiosk") if value else (OUTPUT / "visitor-kiosk").resolve()


@contextmanager
def connect(path):
    """Commit on success and always close, so Windows can delete the file and WAL handles stay short."""
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    with connect(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, at REAL NOT NULL, received REAL NOT NULL,
            visit_id TEXT, job_id TEXT, origin TEXT NOT NULL, mode TEXT NOT NULL, data TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS events_at ON events(at)")
        db.execute("CREATE INDEX IF NOT EXISTS events_visit ON events(visit_id)")
        db.execute("CREATE INDEX IF NOT EXISTS events_job ON events(job_id)")
    make_private(path)


def make_private(path):
    """Owner-only permissions for the store and its WAL files (no-op where chmod is unsupported)."""
    for suffix in ("", "-wal", "-shm"):
        try:
            os.chmod(f"{path}{suffix}", PRIVATE_FILE)
        except OSError:
            pass


def prune(path, retention_days):
    if not retention_days or retention_days <= 0:
        return 0
    with connect(path) as db:
        return db.execute("DELETE FROM events WHERE at < ?", (time.time() - retention_days * 86_400,)).rowcount


def retention_days():
    try:
        return int(os.environ.get("KIOSK_ANALYTICS_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    except ValueError:
        return DEFAULT_RETENTION_DAYS


class Recorder:
    """Queue events in memory and write them from one background thread.

    record() never blocks and never raises: a full queue or a database error drops the event,
    so camera capture, Gemini requests and plotting are never delayed by analytics.
    """

    def __init__(self, path, *, mode, styles=(), retention=None, max_queue=5000):
        self.path = Path(path)
        self.mode = mode
        self.styles = frozenset(styles)
        self.retention = retention_days() if retention is None else retention
        self.queue = queue.Queue(maxsize=max_queue)
        self.thread = None
        self.stopping = threading.Event()
        self.enabled = os.environ.get("KIOSK_ANALYTICS", "on").lower() not in ("0", "off", "false", "no")
        self.dropped = 0

    # ---- lifecycle
    def start(self):
        if not self.enabled or self.thread:
            return
        try:
            initialize(self.path)
            prune(self.path, self.retention)
        except sqlite3.Error:
            LOG.exception("Analytics store unavailable; events will be dropped")
            self.enabled = False
            return
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="analytics-writer", daemon=True)
        self.thread.start()

    def close(self, timeout=2):
        if self.thread:
            self.stopping.set()
            self.queue.put(None) if not self.queue.full() else None
            self.thread.join(timeout=timeout)
            self.thread = None

    # ---- producers
    def record(self, kind, *, origin="server", visit_id=None, job_id=None, at=None, event_id=None, mode=None, **data):
        return self._enqueue(kind, data, origin=origin, visit_id=visit_id, job_id=job_id, at=at,
                             event_id=event_id, mode=mode)

    def _enqueue(self, kind, data, *, origin, visit_id=None, job_id=None, at=None, event_id=None, mode=None):
        """Data is a plain dict, so caller-supplied keys can never collide with these parameters."""
        if not self.enabled or kind not in KINDS:
            return False
        try:
            now = time.time()
            row = (event_id or str(uuid.uuid4()), kind, float(at if at is not None else now), now,
                   visit_id if isinstance(visit_id, str) and UUID_TEXT.match(visit_id) else None,
                   job_id if isinstance(job_id, str) and UUID_TEXT.match(job_id) else None,
                   origin, mode or self.mode, json.dumps(clean(kind, data, self.styles), sort_keys=True))
            self.queue.put_nowait(row)
            return True
        except queue.Full:
            self.dropped += 1
            return False
        except Exception:  # analytics must never break the kiosk
            LOG.debug("Analytics event dropped", exc_info=True)
            return False

    def ingest_client(self, events):
        """Accept a batch from the kiosk screen. Unknown kinds and malformed items are skipped."""
        accepted = 0
        now = time.time()
        for item in events:
            kind, event_id = item.get("kind"), item.get("id")
            if kind not in CLIENT_KINDS or not isinstance(event_id, str) or not UUID_TEXT.match(event_id):
                continue
            at_ms = item.get("at_ms")
            try:
                at = at_ms / 1000 if isinstance(at_ms, (int, float)) and abs(at_ms / 1000 - now) < 86_400 else now
            except (OverflowError, ValueError):
                at = now
            data = item.get("data") if isinstance(item.get("data"), dict) else {}
            accepted += self._enqueue(kind, clean(kind, data, self.styles), origin="client",
                                      visit_id=item.get("visit_id"), job_id=item.get("job_id"), at=at,
                                      event_id=event_id)
        return accepted

    # ---- job hook (Store.on_change)
    def job_changed(self, key, old, new, detail, payload=None, at=None):
        if not self.enabled or old == new and not detail.get("control"):
            return
        data = {"state": new, "from_state": old}
        for name in ("pass_index", "simulated", "estimate_seconds", "actual_seconds", "gemini_seconds",
                     "svg_prepare_seconds", "svg_estimate_seconds", "retake"):
            data[name] = detail.get(name)
        data["passes"] = len(detail["passes"]) if isinstance(detail.get("passes"), list) else None
        if old == new:
            data["control"] = detail.get("control")
        if new in ("failed", "interrupted"):
            data["error_code"] = error_code(detail.get("error_code")) or (
                "plot_interrupted" if new == "interrupted" else "job_error")
        if new in ("paused", "interrupted"):
            data["resumable"] = bool(detail.get("resume"))
        captured, dispatched = (payload or {}).get("photo_captured_at_ms"), detail.get("gemini_dispatched_at_ms")
        if new == "preparing" and payload and isinstance(captured, int) and isinstance(dispatched, int):
            data["capture_to_gemini_ms"] = dispatched - captured
        if payload and new == "queued" and old is None:
            data.update(style=payload.get("style"), paper_size=payload.get("paper_size"),
                        orientation=payload.get("orientation"), subjects=payload.get("subjects"),
                        group_size=payload.get("subject_count"), has_caption=bool(payload.get("caption")),
                        has_words=bool(payload.get("words")))
        at = at or time.time()
        event_id = str(uuid.uuid5(NAMESPACE, f"{key}:{old}:{new}:{data.get('control')}:{at:.6f}"))
        self.record("job_state", job_id=key, at=at, event_id=event_id, **data)

    # ---- writer
    def flush(self):
        """Write everything queued now (used by tests and on shutdown)."""
        self._write(self._drain())

    def _drain(self):
        rows = []
        while True:
            try:
                row = self.queue.get_nowait()
            except queue.Empty:
                return rows
            if row is not None:
                rows.append(row)

    def _write(self, rows):
        if not rows:
            return
        try:
            with connect(self.path) as db:
                db.executemany("INSERT OR IGNORE INTO events (id,kind,at,received,visit_id,job_id,origin,mode,data) "
                               "VALUES (?,?,?,?,?,?,?,?,?)", rows)
        except sqlite3.Error:
            self.dropped += len(rows)
            LOG.warning("Analytics write failed; %d events dropped", len(rows))

    def _run(self):
        last_prune = time.monotonic()
        while not self.stopping.is_set():
            try:
                first = self.queue.get(timeout=2)
            except queue.Empty:
                first = None
            rows = ([first] if first is not None else []) + self._drain()
            self._write(rows)
            if time.monotonic() - last_prune > 86_400:
                last_prune = time.monotonic()
                try:
                    prune(self.path, self.retention)
                except sqlite3.Error:
                    pass
        self._write(self._drain())
