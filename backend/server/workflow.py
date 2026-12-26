"""Persistent job worker. One owner handles the local queue and plotter."""
import json
import logging
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from backend.analytics.events import Recorder, mode_name
from backend.generation.gemini import GeminiRequestError
from backend.generation.service import DIRECT_GEMINI
from backend.styles.catalog import AI_GUIDED_STYLES
from backend.svg.artwork import generate, prepare, read_generation, validate_paper_registration, write_json
from backend.styles.gallery import MOTION_PROFILE, OUTPUT, ROOT, load_styles
from backend.config.environment import project_path
from backend.plotter.connection import PLOTTER_REQUIRED, connected_port
from .network import GeminiConnection, NetworkUnavailable
from .photo_screening import PhotoScreeningUnavailable, screen_photo
from .store import TRACKED, Store
from backend.plotter.notifications import notify_completion

LOG = logging.getLogger(__name__)
COMPLETE_RETENTION = 30 * 60  # seconds a finished portrait stays viewable
RECOVERY_RETENTION = 24 * 60 * 60  # seconds a failed or interrupted job stays recoverable
SWEEP_INTERVAL = 60


class PlotterUnavailable(ValueError):
    code = "plotter_disconnected"


class JobCancelled(Exception):
    pass


@contextmanager
def queue_owner(file):
    with file.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if not stream.tell():
                stream.write(b"1")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Workflow:
    def __init__(self):
        self.root = (project_path(os.environ['KIOSK_DATA_DIR'], 'data/visitor-kiosk')
                     if os.environ.get('KIOSK_DATA_DIR') else (OUTPUT / 'visitor-kiosk').resolve())
        self.root.mkdir(parents=True, exist_ok=True)
        self.styles, self.sample = load_styles()
        self.generation = os.environ.get("KIOSK_GENERATION", "demo")
        self.plotting = os.environ.get("KIOSK_PLOTTING", "simulate")
        if self.generation not in ("demo", "gemini") or self.plotting not in ("simulate", "live"):
            raise ValueError("Invalid kiosk generation or plotting configuration.")
        if self.generation == "demo" and self.plotting == "live":
            raise ValueError("The screen demo must use simulated plotting.")
        direct = OUTPUT / "nextdraw-direct-env" / "Scripts" / "python.exe"
        self.plot_python = os.environ.get("KIOSK_NEXTDRAW_PYTHON", str(direct if direct.is_file() else sys.executable))
        self.store = Store(self.root / "jobs.sqlite3")
        self.analytics = Recorder(self.root / "analytics.sqlite3", mode=mode_name(self.generation, self.plotting),
                                  styles=self.styles)
        self.store.on_change = self.analytics.job_changed
        self.network = GeminiConnection()
        self.submission_lock = threading.Lock()
        self.wifi_switching = False
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.active = None  # job the queue thread is working on; its files are never purged
        self.untrusted = set()  # job folders cleanup refused to touch, reported once each

    def folder(self, key):
        return self.root / str(uuid.UUID(key))

    @contextmanager
    def running(self):
        with queue_owner(self.root / "worker.lock"):
            self.store.initialize()
            self.analytics.start()
            self.analytics.record("service_start")
            self.recover()
            self.sweep()
            thread = threading.Thread(target=self.loop, name="portrait-queue", daemon=True)
            thread.start()
            cleanup = threading.Thread(target=self.sweep_loop, name="portrait-cleanup", daemon=True)
            cleanup.start()
            try:
                yield
            finally:
                self.stop.set()
                self.wake.set()
                thread.join(timeout=2)
                cleanup.join(timeout=2)
                self.analytics.close()

    def sweep_loop(self):
        while not self.stop.wait(SWEEP_INTERVAL):
            self.sweep()

    def trusted_folder(self, key):
        """A job's own folder, only when it is a plain folder directly inside the kiosk data."""
        try:
            folder = self.folder(key)
        except ValueError:
            return None
        expected = os.path.join(os.path.realpath(self.root), folder.name)
        if (os.path.islink(folder) or not os.path.isdir(folder)
                or os.path.normcase(os.path.realpath(folder)) != os.path.normcase(expected)):
            return None
        return folder

    def discard_capture(self, row, *, artwork):
        """Delete the visitor's photo as soon as nothing can need it again."""
        folder = self.trusted_folder(row["id"]) if row.get("retention") == TRACKED else None
        if folder is None:
            return
        try:
            if artwork:
                # Restart and retry render from gemini.png, so it must be safely on disk first.
                for name in ("generation.json", "gemini.png"):
                    saved = folder / name
                    if os.path.islink(saved) or not saved.is_file() or not saved.stat().st_size:
                        return
                    with saved.open("rb+") as stream:
                        os.fsync(stream.fileno())
                if os.name != "nt":
                    handle = os.open(folder, os.O_RDONLY)
                    try:
                        os.fsync(handle)
                    finally:
                        os.close(handle)
            for name in ("capture.jpg", "capture.jpg.part"):
                photo = folder / name
                if photo.is_file() and not os.path.islink(photo):
                    photo.unlink()
        except OSError:
            LOG.warning("Job %s photo could not be deleted yet; it goes with the job's other files", row["id"])

    def remove_files(self, key):
        """Delete the files a job wrote. False leaves the purge pending for the next sweep."""
        try:
            path = self.folder(key)
        except ValueError:
            return True  # only UUID jobs have a folder
        if not os.path.lexists(path):
            return True
        folder = self.trusted_folder(key)
        if folder is None:
            if key not in self.untrusted:
                self.untrusted.add(key)
                LOG.warning("Job %s folder is not a plain folder inside the kiosk data; left untouched", key)
            return False
        emptied = True
        with os.scandir(folder) as entries:
            for entry in entries:
                # Jobs write plain files only. Links and folders are not ours to remove.
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    emptied = False
                    continue
                try:
                    os.unlink(entry.path)
                except OSError:
                    emptied = False
        if emptied:
            try:
                os.rmdir(folder)
            except OSError:
                return False
        return emptied

    def sweep(self, now=None, *, only=None):
        """Purge jobs whose retention ended. Jobs created before cleanup existed are never selected."""
        try:
            now = time.time() if now is None else now
            for row in self.store.due(now - COMPLETE_RETENTION, now - RECOVERY_RETENTION):
                key = row["id"]
                if (only and key != only) or key == self.active:
                    continue
                if row["retention"] == TRACKED:
                    # Serialized with visitor actions, so a retry or resume either wins or sees the job expired.
                    with self.submission_lock:
                        if key == self.active or not self.store.expire(key, row["state"], row["updated"]):
                            continue
                if self.remove_files(key):
                    self.store.purged(key)
        except Exception:
            LOG.exception("Automatic cleanup failed; it will be retried")

    def recover(self):
        for row in self.store.list("creating", "preparing", "drawing"):
            state, key = row["state"], row["id"]
            if state == "drawing" and row["detail"].get("simulated"):
                self.finish_drawing(key, {"error": "Simulation stopped.", "controlled": True, "resume": "simulation"})
            elif state == "preparing" or (state == "creating" and row["payload"]["generation"] == "demo") or (
                    state == "creating" and (self.folder(key) / "gemini.png").is_file()):
                self.store.change(key, (state,), "queued")
            elif state == "creating":
                self.store.change(key, (state,), "failed",
                                  error="Generation stopped before the result was saved. Retry to request a new image.")
            else:
                name = row["detail"].get("driver_result")
                result = self.folder(key) / name if name else None
                if result and result.is_file():
                    data = json.loads(result.read_text(encoding="utf-8"))
                    self.finish_drawing(key, data)
                    continue
                self.store.change(key, (state,), "interrupted", resume=None, control=None,
                                  error="Plotting stopped before completion could be verified.")

    def quote(self, payload):
        price = self.styles[payload["style"]].quote(payload["paper_size"], payload["orientation"], payload["subjects"])
        pipeline = DIRECT_GEMINI if payload["style"] in AI_GUIDED_STYLES else None
        measured = self.store.get_drawing_range(payload, MOTION_PROFILE, generation_pipeline=pipeline)
        if len(measured) >= 3:
            center = statistics.median(measured)
            price.update(low_seconds=round(center * .85), high_seconds=round(center * 1.25))
        return price

    def current_mode(self, row):
        payload = row["payload"]
        return payload["generation"] == self.generation and payload["plotting"] == self.plotting

    def plotter_connected(self):
        return self.plotting == "live" and connected_port() is not None

    def require_plotter(self):
        if self.plotting == "live" and not self.plotter_connected():
            raise PlotterUnavailable(PLOTTER_REQUIRED)

    def require_network(self, *, fresh=False):
        if self.generation == "gemini" and not self.network.reachable(fresh=fresh):
            raise NetworkUnavailable("Check the internet connection. The kiosk must reach Gemini to generate an image.")

    def loop(self):
        while not self.stop.is_set():
            try:
                held = self.store.list("needs_pen", "interrupted", "paused")
                if not any(self.current_mode(row) and not row["detail"].get("expired") for row in held):
                    rows = [row for row in self.store.list("ready", "queued") if self.current_mode(row)]
                    if rows:
                        row = rows[0]
                        self.active = row["id"]
                        try:
                            if row["state"] == "queued":
                                self.make_art(row)
                            else:
                                self.draw(row)
                        except (PlotterUnavailable, NetworkUnavailable, GeminiRequestError) as error:
                            self.store.change(row["id"], ("creating",), "failed", error=str(error),
                                              error_code=error.code)
                        except JobCancelled:
                            pass
                        except Exception as error:
                            LOG.exception("Job %s failed", row["id"])
                            key = row["id"]
                            message = (str(error) if isinstance(error, (ValueError, PhotoScreeningUnavailable))
                                       else "The job could not continue.")
                            self.store.change(key, ("queued", "creating", "preparing", "ready"),
                                              "failed", error=message)
                            self.store.change(key, ("drawing",), "interrupted", error=message, control=None)
                        finally:
                            self.active = None
                            self.sweep(only=row["id"])  # a job cancelled mid-work is purged once the worker lets go
                        continue
            except Exception:
                LOG.exception("Queue processing failed")
            self.wake.wait(0.4)
            self.wake.clear()

    def driver(self, folder, file, result, action, *, job_id=None):
        command = [self.plot_python, '-m', 'backend.plotter.worker', action,
                   str(folder / file), str(folder / "profile.json"), str(folder / result)]
        if job_id:
            command.extend((str(self.store.path), job_id))
        with (folder / "driver.log").open("ab") as logs:
            environment = dict(os.environ, NEXTDRAW_COMPLETION_ALERTS="0")
            subprocess.run(command, stdout=logs, stderr=logs, check=True,
                           env=environment, cwd=ROOT,
                           timeout=180 if action == "estimate" else None,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        return json.loads((folder / result).read_text(encoding="utf-8"))

    def make_art(self, row):
        key, payload = row["id"], row["payload"]
        folder = self.folder(key)
        if not self.store.change(key, ("queued",), "creating", error=None, error_code=None):
            return
        demo = payload["generation"] == "demo"
        if not demo:
            if not (folder / "gemini.png").is_file():
                self.require_plotter()
                self.require_network()
                validate_paper_registration(payload["paper_size"], payload["orientation"])
                screen_photo((folder / "capture.jpg").read_bytes(), payload["subjects"])

            dispatched = []

            def record_dispatch(timestamp):
                self.require_plotter()
                self.require_network(fresh=True)
                if not self.store.change(key, ("creating",), "creating",
                                         gemini_dispatched_at_ms=max(timestamp, time.time_ns() // 1_000_000)):
                    raise JobCancelled()
                dispatched.append(time.monotonic())

            outcome, code = "failure", "other"
            try:
                generate(folder, payload, on_dispatch=record_dispatch)
                outcome, code = "success", None
            except JobCancelled:
                outcome, code = "cancelled", None
                raise
            except GeminiRequestError as error:
                code = error.code
                raise
            finally:
                # Count only requests actually sent. Failures and cancellations time dispatch -> error here;
                # a success is recorded below with Gemini's own saved timing (request + image decode only).
                if dispatched and outcome != "success":
                    self.analytics.record("gemini_call", job_id=key, outcome=outcome, error_code=code,
                                          duration_ms=(time.monotonic() - dispatched[0]) * 1000)
            self.discard_capture(row, artwork=True)
        generation = read_generation(folder)
        gemini_seconds = generation.get("seconds")
        if not demo and dispatched:
            saved = gemini_seconds if isinstance(gemini_seconds, (int, float)) else time.monotonic() - dispatched[0]
            self.analytics.record("gemini_call", job_id=key, outcome="success", duration_ms=saved * 1000)
        if not self.store.change(key, ("creating",), "preparing", gemini_seconds=gemini_seconds):
            return
        prepare_started = time.monotonic()
        passes = prepare(folder, payload, self.styles[payload["style"]], demo)
        estimate_started = time.monotonic()
        estimates = []
        for index, item in enumerate(passes):
            if self.store.get(key)["state"] != "preparing":
                return
            value = self.driver(folder, item["file"], f"estimate-{index}.json", "estimate")
            if value.get("error"):
                raise ValueError(value["error"])
            estimates.append(value)
        write_json(folder / "plan.json", {"passes": passes, "estimates": estimates})
        first_state = "needs_pen" if payload["plotting"] == "live" and len(passes) > 1 else "ready"
        self.store.change(key, ("preparing",), first_state, passes=passes, pass_index=0, actual_seconds=0,
                          motion_profile=MOTION_PROFILE,
                          generation_pipeline=generation.get("generation_pipeline"),
                          simulated=payload["plotting"] == "simulate", resume=None,
                          estimate_seconds=round(sum(e["seconds"] for e in estimates)),
                          svg_prepare_seconds=round(estimate_started - prepare_started, 2),
                          svg_estimate_seconds=round(time.monotonic() - estimate_started, 2),
                          pen_lifts=sum(e["pen_lifts"] for e in estimates))
        if demo:
            self.discard_capture(row, artwork=False)  # the walkthrough never reads the photo

    def draw(self, row):
        key, detail = row["id"], row["detail"]
        folder = self.folder(key)
        if detail["simulated"]:
            if not self.store.change(key, ("ready",), "drawing", started=time.time(), control=None):
                return
            started = time.monotonic()
            remaining = max(0.0, 5 - detail.get("actual_seconds", 0))
            while time.monotonic() - started < remaining:
                if self.stop.wait(.1):
                    return
                if self.store.get(key)["detail"].get("control"):
                    self.finish_drawing(key, {"error": "Paused", "controlled": True, "resume": "simulation",
                                              "elapsed_seconds": round(time.monotonic() - started, 2)})
                    return
            self.finish_drawing(key, {"seconds": remaining, "elapsed_seconds": remaining})
            return
        item = detail["passes"][detail["pass_index"]]
        source = detail.get("resume") or item["file"]
        action = "resume" if detail.get("resume") else "plot"
        destination = f"plot-{uuid.uuid4().hex}.json"
        if not self.store.change(key, ("ready",), "drawing", started=time.time(), driver_result=destination, control=None):
            return
        self.finish_drawing(key, self.driver(folder, source, destination, action, job_id=key))

    def finish_drawing(self, key, result):
        with self.submission_lock:
            row = self.store.get(key)
            if not row or row["state"] != "drawing":
                return
            detail = row["detail"]
            control = detail.get("control")
            error = result.get("error")
            resume = result.get("resume")
            elapsed = detail.get("actual_seconds", 0) + result.get("elapsed_seconds", result.get("seconds", 0))
            if control in ("stop", "retake") and (not error or result.get("controlled")):
                self.store.change(key, ("drawing",), "cancelled", resume=None, error=None, control=None,
                                  retake=control == "retake", actual_seconds=elapsed)
            elif error:
                paused = control == "pause" and result.get("controlled") and resume
                self.store.change(key, ("drawing",), "paused" if paused else "interrupted",
                                  resume=resume, error=None if paused else error, control=None, actual_seconds=elapsed,
                                  error_code=None if paused else result.get("error_code"))
            elif detail.get("simulated"):
                self.store.change(key, ("drawing",), "complete", actual_seconds=elapsed, resume=None, control=None)
            else:
                self.finish_pass(row, result)

    def finish_pass(self, row, result):
        detail, key = row["detail"], row["id"]
        elapsed = detail.get("actual_seconds", 0) + result.get("elapsed_seconds", result["seconds"])
        next_index = detail["pass_index"] + 1
        if next_index < len(detail["passes"]):
            self.store.change(key, ("drawing",), "needs_pen", pass_index=next_index, actual_seconds=elapsed,
                              resume=None, error=None, control=None)
        else:
            changed = self.store.change(key, ("drawing",), "complete", actual_seconds=elapsed, resume=None, error=None,
                                        control=None)
            if changed and not detail.get("simulated"):
                notify_completion(self.folder(key) / "portrait.svg", elapsed)
