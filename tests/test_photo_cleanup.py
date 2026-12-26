"""Automatic photo cleanup: temporary fixtures only, no Gemini request and no plotter."""
import base64
import io
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from PIL import Image

from backend.server.store import Store
from backend.server.workflow import Workflow
from backend.styles.gallery import MOTION_PROFILE

WORKFLOW = "backend.server.workflow"
ARTIFACTS = ("capture.jpg", "gemini.png", "generation.json", "portrait.svg", "preview.png", "pass-0.svg",
             "plan.json", "driver.log")
PAYLOAD = {"style": "contour", "paper_size": "A6", "orientation": "portrait", "subjects": "single",
           "subject_count": 1, "caption": "visitor caption", "caption_position": "bottom", "words": "visitor words",
           "experience_started_ms": 1, "photo_captured_at_ms": 2}


class PhotoCleanupTests(unittest.TestCase):
    def setUp(self):
        from backend.server import api
        self.api = api
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def start(self, generation="gemini", plotting="live"):
        with patch.dict("os.environ", {"KIOSK_DATA_DIR": self.temp.name, "KIOSK_GENERATION": generation,
                                       "KIOSK_PLOTTING": plotting}):
            self.workflow = Workflow()
        self.store = self.workflow.store
        self.store.initialize()
        for swap in (patch.object(self.api, "service", self.workflow),
                     patch.object(self.api, "screen_photo", return_value=1),
                     patch("requests.post", side_effect=AssertionError("No paid API in tests"))):
            swap.start()
            self.addCleanup(swap.stop)

    def job(self, state="queued", files=("capture.jpg",), **detail):
        key = str(uuid4())
        folder = self.workflow.folder(key)
        folder.mkdir()
        for name in files:
            (folder / name).write_bytes(b"fixture")
        payload = {**PAYLOAD, "generation": self.workflow.generation, "plotting": self.workflow.plotting}
        self.store.add(key, payload, "fingerprint", lambda: None)
        if state != "queued":
            self.store.change(key, ("queued",), state, **detail)
        return key, folder

    def forget(self, key):
        """Make a job look like one saved before automatic cleanup existed."""
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET retention=NULL WHERE id=?", (key,))

    @contextmanager
    def online(self):
        with patch.object(self.workflow, "require_plotter"), patch.object(self.workflow, "require_network"), \
                patch(WORKFLOW + ".validate_paper_registration"), patch(WORKFLOW + ".screen_photo"):
            yield

    def test_photo_is_deleted_once_artwork_is_saved_and_retry_renders_from_it(self):
        self.start()
        key, folder = self.job()

        def saved(target, job, on_dispatch):
            on_dispatch(int(time.time() * 1000))
            (target / "generation.json").write_text('{"seconds": 0.05}', encoding="utf-8")
            (target / "gemini.png").write_bytes(b"artwork")

        with self.online(), patch(WORKFLOW + ".generate", side_effect=saved), \
                patch(WORKFLOW + ".prepare", side_effect=RuntimeError("stop after generation")):
            with self.assertRaises(RuntimeError):
                self.workflow.make_art(self.store.get(key))
        self.assertFalse((folder / "capture.jpg").exists())
        self.assertTrue((folder / "gemini.png").is_file())

        self.store.change(key, ("preparing",), "queued")
        with self.online(), patch(WORKFLOW + ".screen_photo", side_effect=AssertionError("The photo is gone")), \
                patch(WORKFLOW + ".prepare", return_value=[]):
            self.workflow.make_art(self.store.get(key))
        self.assertEqual(self.store.get(key)["state"], "ready")
        self.assertNotIn("photo_url", self.api.job(UUID(key)))

    def test_photo_is_kept_until_artwork_exists_and_for_jobs_created_before_cleanup(self):
        self.start()
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                key, folder = self.job()
                if legacy:
                    self.forget(key)

                def generated(target, job, on_dispatch, legacy=legacy):
                    (target / "generation.json").write_text("{}", encoding="utf-8")
                    if legacy:
                        (target / "gemini.png").write_bytes(b"artwork")

                with self.online(), patch(WORKFLOW + ".generate", side_effect=generated), \
                        patch(WORKFLOW + ".prepare", side_effect=RuntimeError("stop after generation")):
                    with self.assertRaises(RuntimeError):
                        self.workflow.make_art(self.store.get(key))
                self.assertTrue((folder / "capture.jpg").is_file())

    def test_walkthrough_photo_is_deleted_after_successful_preparation(self):
        self.start("demo", "simulate")
        key, folder = self.job()
        with patch(WORKFLOW + ".prepare", side_effect=RuntimeError("preparation failed")):
            with self.assertRaises(RuntimeError):
                self.workflow.make_art(self.store.get(key))
        self.assertTrue((folder / "capture.jpg").is_file())
        self.store.change(key, ("preparing",), "queued")
        with patch(WORKFLOW + ".prepare", return_value=[]):
            self.workflow.make_art(self.store.get(key))
        self.assertEqual(self.store.get(key)["state"], "ready")
        self.assertFalse((folder / "capture.jpg").exists())

    def test_finished_portrait_is_purged_after_thirty_minutes_and_keeps_anonymous_timing(self):
        self.start()
        key, folder = self.job("complete", files=ARTIFACTS, actual_seconds=42, motion_profile=MOTION_PROFILE,
                               passes=[{"name": "Black", "file": "pass-0.svg"}], error="driver text")
        unrelated = self.workflow.root / "operator-notes.txt"
        unrelated.write_text("keep", encoding="utf-8")
        done = self.store.get(key)["updated"]

        self.workflow.sweep(now=done + 29 * 60)
        self.assertEqual({item.name for item in folder.iterdir()}, set(ARTIFACTS))

        self.workflow.sweep(now=done + 31 * 60)
        self.assertFalse(folder.exists())
        row = self.store.get(key)
        self.assertEqual((row["state"], row["retention"], row["fingerprint"], row["updated"]),
                         ("complete", "purged", "", done))
        self.assertEqual(row["payload"], {name: value for name, value in {
            **PAYLOAD, "generation": "gemini", "plotting": "live"}.items()
            if name not in ("caption", "caption_position", "words")})
        self.assertEqual(row["detail"], {"actual_seconds": 42, "motion_profile": MOTION_PROFILE, "expired": True})
        self.assertEqual(self.store.get_drawing_range(row["payload"], MOTION_PROFILE), [42])
        self.assertTrue(unrelated.is_file())
        self.assertTrue(self.store.path.is_file())
        job = self.api.job(UUID(key))
        for name in ("photo_url", "artwork_url", "preview_url", "svg_url"):
            self.assertNotIn(name, job)

    def test_failed_and_interrupted_jobs_stay_recoverable_for_a_day_then_cannot_restart(self):
        self.start()
        for state, action in (("failed", "retry"), ("interrupted", "restart")):
            with self.subTest(state=state):
                key, folder = self.job(state, files=("gemini.png", "portrait.svg"), error="stopped")
                stopped = self.store.get(key)["updated"]
                self.workflow.sweep(now=stopped + 23 * 3600)
                self.assertTrue((folder / "gemini.png").is_file())
                self.assertEqual(self.store.get(key)["retention"], "tracked")

                self.workflow.sweep(now=stopped + 25 * 3600)
                self.assertFalse(folder.exists())
                with self.assertRaises(HTTPException) as refused:
                    self.api.job_action(UUID(key), self.api.Action(action=action, paper_ready=True))
                self.assertEqual(refused.exception.status_code, 409)
                self.assertEqual(self.store.get(key)["state"], state)
                self.assertEqual(self.api.job_action(UUID(key), self.api.Action(action="cancel"))["state"],
                                 "cancelled")

    def test_a_retry_that_arrives_first_keeps_the_job(self):
        self.start()
        key, folder = self.job("failed", files=("gemini.png",))
        seen = self.store.get(key)
        self.store.change(key, ("failed",), "queued", error=None)
        self.assertFalse(self.store.expire(key, seen["state"], seen["updated"]))
        self.workflow.sweep(now=seen["updated"] + 2 * 86_400)
        self.assertTrue((folder / "gemini.png").is_file())
        self.assertEqual(self.store.get(key)["retention"], "tracked")

    def test_cancelled_job_is_purged_at_once_but_not_while_the_worker_is_inside_it(self):
        self.start("demo", "simulate")
        image = io.BytesIO()
        Image.new("RGB", (64, 64), "white").save(image, "PNG")
        draft = self.api.Draft(job_id=str(uuid4()), style="contour", paper_size="A6", orientation="portrait",
                               subjects="single", paper_ready=True,
                               photo="data:image/png;base64," + base64.b64encode(image.getvalue()).decode())
        self.api.submit(draft)
        folder = self.workflow.folder(str(draft.job_id))
        self.assertTrue((folder / "capture.jpg").is_file())
        job = self.api.job_action(draft.job_id, self.api.Action(action="cancel"))
        self.assertEqual((job["state"], job["expired"], job["retake"]), ("cancelled", True, False))
        self.assertNotIn("photo_url", job)
        self.assertFalse(folder.exists())
        self.assertEqual(self.store.get(str(draft.job_id))["fingerprint"], "")
        with self.assertRaises(HTTPException) as refused:
            self.api.submit(draft)
        self.assertEqual(refused.exception.status_code, 409)

        key, folder = self.job("creating")
        self.workflow.active = key  # the queue thread is still generating
        self.assertEqual(self.api.job_action(UUID(key), self.api.Action(action="stop"))["state"], "cancelled")
        self.workflow.sweep()
        self.assertTrue((folder / "capture.jpg").is_file())
        self.assertEqual(self.store.get(key)["payload"]["caption"], "visitor caption")
        self.workflow.active = None
        self.workflow.sweep(only=key)
        self.assertFalse(folder.exists())

    def test_jobs_created_before_cleanup_are_never_purged(self):
        self.start()
        jobs = [self.job("cancelled", files=ARTIFACTS), self.job("complete", files=ARTIFACTS),
                self.job("failed", files=ARTIFACTS)]
        for key, _ in jobs:
            self.forget(key)
        self.workflow.sweep(now=time.time() + 30 * 86_400)
        for key, folder in jobs:
            self.assertEqual({item.name for item in folder.iterdir()}, set(ARTIFACTS))
            row = self.store.get(key)
            self.assertIsNone(row["retention"])
            self.assertEqual((row["payload"]["caption"], row["fingerprint"]), ("visitor caption", "fingerprint"))

    def test_existing_database_gains_the_marker_without_tracking_old_rows(self):
        path = Path(self.temp.name) / "jobs.sqlite3"
        db = sqlite3.connect(path)
        db.execute("""CREATE TABLE jobs (id TEXT PRIMARY KEY, state TEXT NOT NULL, payload TEXT NOT NULL,
            fingerprint TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}', created REAL NOT NULL, updated REAL NOT NULL)""")
        db.execute("INSERT INTO jobs (id,state,payload,fingerprint,created,updated) "
                   "VALUES ('old','cancelled','{}','f',1,1)")
        db.commit()
        db.close()
        store = Store(path)
        store.initialize()
        store.initialize()
        self.assertIsNone(store.get("old")["retention"])
        self.assertEqual(store.due(time.time(), time.time()), [])
        store.add("new", {}, "f", lambda: None)
        self.assertEqual(store.get("new")["retention"], "tracked")

    def test_cleanup_removes_only_plain_files_inside_the_job_folder(self):
        self.start()
        key, folder = self.job("cancelled", files=("gemini.png",))
        (folder / "nested").mkdir()
        (folder / "nested" / "keep.txt").write_text("not a job file", encoding="utf-8")
        self.workflow.sweep()
        self.assertFalse((folder / "gemini.png").exists())
        self.assertTrue((folder / "nested" / "keep.txt").is_file())
        self.assertEqual(self.store.get(key)["retention"], "purging")

    def test_cleanup_never_follows_a_linked_job_folder(self):
        self.start()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        private = Path(outside.name) / "capture.jpg"
        private.write_bytes(b"unrelated")
        key = str(uuid4())
        link = self.workflow.folder(key)
        try:
            os.symlink(outside.name, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symbolic links are unavailable here.")
        self.addCleanup(lambda: os.path.islink(link) and os.unlink(link))
        self.store.add(key, {**PAYLOAD, "generation": "gemini", "plotting": "live"}, "fingerprint", lambda: None)
        self.workflow.discard_capture(self.store.get(key), artwork=False)
        self.store.change(key, ("queued",), "cancelled")
        self.workflow.sweep()
        self.assertTrue(private.is_file())
        self.assertTrue(os.path.islink(link))

    def test_startup_purges_what_became_due_while_the_kiosk_was_off(self):
        self.start("demo", "simulate")
        _, folder = self.job("cancelled", files=ARTIFACTS)
        with self.workflow.running():
            self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
