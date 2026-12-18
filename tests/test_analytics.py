"""On-device analytics: allowlist, idempotency, job correlation, reports. No network, camera or plotter."""
import csv
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from starlette.requests import Request

from backend.analytics import report
from backend.analytics.events import Recorder, clean, connect, initialize, mode_name, prune
from backend.server.store import Store

STYLES = {"contour", "crosshatching", "words"}
FORBIDDEN = ("Happy birthday Asha", "AIzaFakeKeyForTests123", "192.168.1.44", "data:image/jpeg;base64",
             "Upstream said: quota exceeded for project", "hunter2")


def client_event(kind, visit, data=None, job=None, at_ms=None):
    return {"id": str(uuid4()), "kind": kind, "visit_id": visit, "job_id": job,
            "at_ms": at_ms if at_ms is not None else int(time.time() * 1000), "data": data or {}}


class AllowlistTests(unittest.TestCase):
    def test_unknown_fields_free_text_and_secrets_are_dropped(self):
        data = {"style": "contour", "paper_size": "A6", "orientation": "portrait", "subjects": "group",
                "group_size": 3, "has_caption": True, "caption": FORBIDDEN[0], "words": "hello",
                "api_key": FORBIDDEN[1], "ip": FORBIDDEN[2], "photo": FORBIDDEN[3], "error": FORBIDDEN[4],
                "caption_position": "bottom"}
        cleaned = clean("job_submit", data, STYLES)
        self.assertEqual(cleaned, {"style": "contour", "paper_size": "A6", "orientation": "portrait",
                                   "subjects": "group", "group_bucket": "3-4", "has_caption": True,
                                   "caption_position": "bottom"})

    def test_strings_must_be_enumerated_or_known_styles(self):
        self.assertEqual(clean("style_preview", {"style": "Happy birthday"}, STYLES), {})
        self.assertEqual(clean("capture_result", {"reason": "Upstream said: boom", "outcome": "rejected"}, STYLES),
                         {"reason": "other", "outcome": "rejected"})
        self.assertEqual(clean("stage", {"stage": "setup", "from_ms": -5}, STYLES), {"stage": "setup"})
        self.assertEqual(clean("job_action", {"action": True}, STYLES), {})

    def test_mode_is_live_only_for_gemini_with_real_plotter(self):
        self.assertEqual(mode_name("gemini", "live"), "live")
        for pair in (("gemini", "simulate"), ("demo", "simulate"), (None, None)):
            self.assertEqual(mode_name(*pair), "simulation")


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.recorder = Recorder(self.root / "analytics.sqlite3", mode="live", styles=STYLES, retention=30)
        initialize(self.recorder.path)

    def rows(self):
        with connect(self.recorder.path) as db:
            return [tuple(row) for row in db.execute("SELECT kind, data, visit_id FROM events ORDER BY at")]

    def test_duplicate_client_events_are_stored_once(self):
        visit = str(uuid4())
        batch = [client_event("session_start", visit), client_event("capture_attempt", visit, {"source": "webcam"})]
        self.assertEqual(self.recorder.ingest_client(batch), 2)
        self.assertEqual(self.recorder.ingest_client(batch), 2)  # a retried batch after a lost response
        self.recorder.flush()
        self.assertEqual(len(self.rows()), 2)

    def test_colliding_data_keys_cannot_break_ingest(self):
        visit = str(uuid4())
        hostile = {"origin": "server", "event_id": "x", "job_id": "y", "kind": "gemini_call", "at": 1,
                   "visit_id": "z", "mode": "live", "source": "phone"}
        self.assertEqual(self.recorder.ingest_client([client_event("capture_attempt", visit, hostile)]), 1)
        self.recorder.flush()
        with connect(self.recorder.path) as db:
            row = db.execute("SELECT kind, origin, mode, data, visit_id FROM events").fetchone()
        self.assertEqual(tuple(row), ("capture_attempt", "client", "live", '{"source": "phone"}', visit))

    def test_group_size_survives_ingest_as_bucket_only(self):
        visit = str(uuid4())
        self.recorder.ingest_client([client_event("capture_result", visit, {"outcome": "accepted", "group_size": 6})])
        self.recorder.flush()
        self.assertEqual(json.loads(self.rows()[0][1]), {"outcome": "accepted", "group_bucket": "5-8"})

    def test_absurd_client_clock_falls_back_to_server_time(self):
        visit = str(uuid4())
        for at_ms in (10**30, 0, float("inf")):
            self.recorder.ingest_client([client_event("session_start", visit, at_ms=at_ms)])
        self.recorder.flush()
        with connect(self.recorder.path) as db:
            times = [row[0] for row in db.execute("SELECT at FROM events")]
        self.assertTrue(all(abs(value - time.time()) < 60 for value in times))

    def test_server_only_kinds_and_bad_ids_are_refused_from_the_screen(self):
        visit = str(uuid4())
        accepted = self.recorder.ingest_client([
            client_event("gemini_call", visit, {"outcome": "success"}),
            {**client_event("session_start", visit), "id": "not-a-uuid"},
            client_event("no_such_kind", visit),
        ])
        self.assertEqual(accepted, 0)

    def test_stored_rows_never_contain_forbidden_values(self):
        visit = str(uuid4())
        self.recorder.ingest_client([client_event("job_submit", visit, {
            "style": "words", "has_words": True, "words": FORBIDDEN[0], "caption": FORBIDDEN[5],
            "note": FORBIDDEN[4], "ip_address": FORBIDDEN[2]})])
        self.recorder.record("gemini_call", outcome="failure", error_code="Upstream said: 500", body=FORBIDDEN[4])
        self.recorder.flush()
        stored = json.dumps(self.rows())
        for value in FORBIDDEN:
            self.assertNotIn(value, stored)
        self.assertIn({"error_code": "other", "outcome": "failure"}, [json.loads(row[1]) for row in self.rows()])

    def test_full_queue_drops_events_instead_of_blocking(self):
        small = Recorder(self.root / "small.sqlite3", mode="live", max_queue=2)
        results = [small.record("service_start") for _ in range(5)]
        self.assertEqual(results.count(True), 2)
        self.assertEqual(small.dropped, 3)

    def test_retention_prunes_old_events(self):
        self.recorder.record("service_start", at=time.time() - 40 * 86_400)
        self.recorder.record("service_start")
        self.recorder.flush()
        self.assertEqual(prune(self.recorder.path, 30), 1)
        self.assertEqual(len(self.rows()), 1)

    def test_background_writer_persists_and_stops(self):
        recorder = Recorder(self.root / "threaded.sqlite3", mode="simulation")
        recorder.start()
        recorder.record("service_start")
        recorder.close()
        with connect(recorder.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)

    def test_disabled_by_environment(self):
        with patch.dict("os.environ", {"KIOSK_ANALYTICS": "off"}):
            off = Recorder(self.root / "off.sqlite3", mode="live")
        self.assertFalse(off.record("service_start"))


class JobHookAndReportTests(unittest.TestCase):
    """Drive the real job Store through success, retake and failure, then build the private report."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.recorder = Recorder(self.root / "analytics.sqlite3", mode="live", styles=STYLES)
        initialize(self.recorder.path)
        self.store = Store(self.root / "jobs.sqlite3")
        self.store.initialize()
        self.store.on_change = self.recorder.job_changed

    def add_job(self, style="contour", generation="gemini", plotting="live", caption="", count=1):
        key = str(uuid4())
        now_ms = int(time.time() * 1000)
        payload = {"style": style, "paper_size": "A6", "orientation": "portrait",
                   "subjects": "single" if count == 1 else "group", "subject_count": count, "caption": caption,
                   "words": "", "generation": generation, "plotting": plotting,
                   "experience_started_ms": now_ms - 60_000, "photo_captured_at_ms": now_ms - 30_000}
        self.store.add(key, payload, "fingerprint", lambda: None)
        return key, now_ms

    def complete(self, key, now_ms, simulated=False):
        self.store.change(key, ("queued",), "creating")
        self.store.change(key, ("creating",), "creating", gemini_dispatched_at_ms=now_ms - 28_000)
        self.recorder.record("gemini_call", job_id=key, outcome="success", duration_ms=21_500)
        self.store.change(key, ("creating",), "preparing", gemini_seconds=21.5)
        self.store.change(key, ("preparing",), "ready", passes=[{"file": "pass-0.svg"}], pass_index=0,
                          estimate_seconds=300, svg_prepare_seconds=1.2, svg_estimate_seconds=3.4,
                          simulated=simulated, actual_seconds=0)
        self.store.change(key, ("ready",), "drawing", control=None)
        self.store.change(key, ("drawing",), "drawing", control="pause")
        self.store.change(key, ("drawing",), "paused", resume="resume.svg", control=None, actual_seconds=100)
        self.store.change(key, ("paused",), "ready")
        self.store.change(key, ("ready",), "drawing", control=None)
        self.store.change(key, ("drawing",), "complete", actual_seconds=330, control=None, resume=None)

    def test_report_separates_live_and_simulation_and_counts_retakes_and_failures(self):
        visit = str(uuid4())
        live_key, now_ms = self.add_job(caption=FORBIDDEN[0])
        self.complete(live_key, now_ms)
        failed_key, _ = self.add_job(style="crosshatching")
        self.store.change(failed_key, ("queued",), "creating")
        self.store.change(failed_key, ("creating",), "creating", gemini_dispatched_at_ms=now_ms)
        self.recorder.record("gemini_call", job_id=failed_key, outcome="failure", error_code="gemini_quota",
                             duration_ms=4_000)
        self.store.change(failed_key, ("creating",), "failed", error=FORBIDDEN[4], error_code="gemini_quota")
        self.store.change(failed_key, ("failed",), "queued", error=None)  # visitor tapped Try again
        sim_key, sim_ms = self.add_job(generation="demo", plotting="simulate")
        self.recorder.job_changed(sim_key, None, "queued", {}, None, time.time())

        events = [client_event("session_start", visit), client_event("stage", visit, {"stage": "setup"}),
                  client_event("capture_attempt", visit, {"source": "webcam"}),
                  client_event("capture_result", visit, {"source": "webcam", "outcome": "rejected",
                                                         "reason": "too_dark", "check_ms": 900}),
                  client_event("retake", visit, {"stage": "setup", "trigger": "photo_rejected"}),
                  client_event("capture_attempt", visit, {"source": "phone"}),
                  client_event("capture_result", visit, {"source": "phone", "outcome": "accepted", "check_ms": 700,
                                                         "subjects": "single", "group_size": 1}),
                  client_event("style_preview", visit, {"style": "contour"}),
                  client_event("style_preview", visit, {"style": "crosshatching"}),
                  client_event("job_submit", visit, {"style": "contour", "paper_size": "A6",
                                                     "orientation": "portrait", "subjects": "single",
                                                     "group_size": 1, "has_caption": True}, live_key),
                  client_event("job_action", visit, {"action": "pause", "state": "drawing"}, live_key),
                  client_event("job_action", visit, {"action": "resume", "state": "paused"}, live_key),
                  client_event("session_end", visit, {"reason": "finished", "last_stage": "done",
                                                      "duration_ms": 420_000})]
        self.recorder.ingest_client(events)
        abandoned = str(uuid4())
        self.recorder.ingest_client([client_event("session_start", abandoned),
                                     client_event("stage", abandoned, {"stage": "style", "from_stage": "pace",
                                                                      "from_ms": 8_000}),
                                     client_event("session_end", abandoned, {"reason": "idle_reset",
                                                                             "last_stage": "style"})])
        self.recorder.flush()

        built, stored_events, jobs = report.build(self.root)
        live, sim = built["modes"]["live"], built["modes"]["simulation"]
        visitor, ops = live["visitor"], live["operational"]
        self.assertEqual(visitor["sessions_started"], 2)
        self.assertEqual(visitor["visits_with_successful_drawing"], 1)
        self.assertEqual(visitor["capture_attempts_by_source"], {"webcam": 1, "phone": 1})
        self.assertEqual(visitor["capture_rejection_reasons"], {"too_dark": 1})
        self.assertEqual(visitor["retakes_per_visit"]["max"], 1)
        self.assertEqual(visitor["retakes_total"], 1)
        self.assertEqual(visitor["retakes_by_trigger"], {"photo_rejected": 1})
        self.assertEqual(visitor["dropoff_last_stage_without_job"], {"style": 1})
        self.assertEqual(visitor["distinct_styles_previewed_per_visit"]["max"], 2)
        self.assertEqual(visitor["style_selected"], {"contour": 1})
        self.assertEqual(visitor["controls_used"], {"pause": 1, "resume": 1})
        self.assertEqual(ops["jobs_started"], 2)
        self.assertEqual(ops["successful_drawings"], 1)
        self.assertEqual(ops["jobs_by_style"]["crosshatching"], {"started": 1, "queued": 1})
        self.assertEqual(ops["failures_by_stage_and_cause"], {"creating -> failed: gemini_quota": 1})
        self.assertEqual(ops["failures_by_category"], {"gemini_api": 1})
        self.assertEqual(ops["recovery_actions"], {"failed -> queued": 1, "paused -> ready": 1})
        self.assertEqual(ops["plot_controls_applied"], {"pause": 1})
        self.assertEqual(ops["gemini_calls"], 2)
        self.assertEqual(ops["gemini_seconds_success"]["median"], 21.5)
        self.assertEqual(ops["gemini_seconds_failure"]["n"], 1)
        self.assertEqual(ops["plot_actual_over_estimate"]["median"], 1.1)
        self.assertAlmostEqual(ops["capture_to_gemini_seconds"]["min"], 2.0, places=1)
        self.assertEqual(ops["queue_wait_seconds"]["n"], 2)
        # Simulation is reported on its own and never added to live totals.
        self.assertEqual(sim["operational"]["jobs_started"], 1)
        self.assertEqual(sim["visitor"]["sessions_started"], 0)

        folder = report.write_csv(self.root / "export", built, stored_events, jobs)
        exported = "".join(path.read_text(encoding="utf-8") for path in folder.glob("*.csv"))
        for value in FORBIDDEN:
            self.assertNotIn(value, exported)
        with (folder / "summary.csv").open(encoding="utf-8") as summary:
            rows = list(csv.DictReader(summary))
        self.assertIn({"mode": "live", "section": "operational", "metric": "successful_drawings", "group": "",
                       "value": "1"}, rows)
        self.assertTrue(report.verify(self.root)["ok"])

    def test_driver_codes_distinguish_usb_and_power_loss(self):
        for code in ("plotter_usb_lost", "plotter_power_lost", None):
            key, now_ms = self.add_job()
            self.store.change(key, ("queued",), "drawing")
            self.store.change(key, ("drawing",), "interrupted", error="driver text 104", error_code=code)
        self.recorder.flush()
        ops = report.build(self.root)[0]["modes"]["live"]["operational"]
        self.assertEqual(ops["failures_by_category"], {"usb": 1, "power": 1, "plotter": 1})
        self.assertEqual(sorted(ops["failures_by_stage_and_cause"]),
                         ["drawing -> interrupted: plot_interrupted", "drawing -> interrupted: plotter_power_lost",
                          "drawing -> interrupted: plotter_usb_lost"])
        self.assertNotIn("driver text", json.dumps(report.build(self.root)[1]))

    @unittest.skipIf(__import__("os").name == "nt", "POSIX permissions")
    def test_store_and_exports_are_owner_only(self):
        self.recorder.record("service_start")
        self.recorder.flush()
        initialize(self.recorder.path)
        folder = report.write_csv(self.root / "export", *report.build(self.root))
        self.assertEqual((self.recorder.path.stat().st_mode & 0o777), 0o600)
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual((folder / "events.csv").stat().st_mode & 0o777, 0o600)

    def test_date_filter_excludes_other_days(self):
        self.recorder.record("service_start", at=time.time() - 10 * 86_400)
        self.recorder.record("service_start")
        self.recorder.flush()
        today = time.strftime("%Y-%m-%d")
        built, _, _ = report.build(self.root, since=today, until=today)
        self.assertEqual(built["modes"]["live"]["operational"]["service_starts"], 1)

    def test_cli_writes_csv_export(self):
        self.recorder.record("service_start")
        self.recorder.flush()
        with patch("sys.stdout"), patch("sys.stderr"):
            self.assertEqual(report.main(["--data-dir", str(self.root), "--csv", str(self.root / "out")]), 0)
            self.assertEqual(report.main(["--data-dir", str(self.root), "--verify"]), 0)
        self.assertEqual({p.name for p in (self.root / "out").iterdir()}, {"summary.csv", "events.csv", "jobs.csv"})


class WorkflowAnalyticsTests(unittest.TestCase):
    def setUp(self):
        from backend.server.workflow import Workflow
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with patch.dict("os.environ", {"KIOSK_DATA_DIR": self.temp.name, "KIOSK_GENERATION": "gemini",
                                       "KIOSK_PLOTTING": "live"}):
            self.workflow = Workflow()
        self.workflow.store.initialize()
        initialize(self.workflow.analytics.path)

    def events(self, kind):
        self.workflow.analytics.flush()
        with connect(self.workflow.analytics.path) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT data FROM events WHERE kind=?", (kind,))]

    def test_plot_result_code_reaches_the_job_and_analytics(self):
        key = str(uuid4())
        self.workflow.store.add(key, {"generation": "gemini", "plotting": "live", "style": "contour"}, "f", lambda: None)
        self.workflow.store.change(key, ("queued",), "drawing", actual_seconds=0, control=None)
        self.workflow.finish_drawing(key, {"error": "Lost power (driver text)", "error_code": "plotter_power_lost",
                                           "elapsed_seconds": 12})
        row = self.workflow.store.get(key)
        self.assertEqual((row["state"], row["detail"]["error_code"]), ("interrupted", "plotter_power_lost"))
        interrupted = [e for e in self.events("job_state") if e.get("state") == "interrupted"]
        self.assertEqual(interrupted[0]["error_code"], "plotter_power_lost")

    def test_successful_gemini_call_uses_saved_request_timing(self):
        key = str(uuid4())
        folder = self.workflow.folder(key)
        folder.mkdir()
        (folder / "capture.jpg").write_bytes(b"fixture")
        payload = {"generation": "gemini", "plotting": "live", "style": "contour", "paper_size": "A6",
                   "orientation": "portrait", "subjects": "single"}
        self.workflow.store.add(key, payload, "f", lambda: None)

        def fake_generate(target, job, on_dispatch):
            on_dispatch(int(time.time() * 1000))
            time.sleep(0.3)  # stands in for artefact writes that must not count as Gemini time
            (target / "generation.json").write_text(json.dumps({"seconds": 0.05}), encoding="utf-8")

        with patch("backend.server.workflow.generate", side_effect=fake_generate), \
                patch("backend.server.workflow.read_generation", return_value={"seconds": 0.05}), \
                patch("backend.server.workflow.prepare", side_effect=RuntimeError("stop after generation")), \
                patch.object(self.workflow, "require_plotter"), patch.object(self.workflow, "require_network"), \
                patch("backend.server.workflow.validate_paper_registration"), \
                patch("backend.server.workflow.screen_photo"):
            with self.assertRaises(RuntimeError):
                self.workflow.make_art(self.workflow.store.get(key))
        self.assertEqual(self.events("gemini_call"), [{"duration_ms": 50, "outcome": "success"}])

    def test_failed_gemini_call_records_code_and_duration(self):
        from backend.generation.gemini import GeminiRequestError
        key = str(uuid4())
        self.workflow.folder(key).mkdir()
        (self.workflow.folder(key) / "capture.jpg").write_bytes(b"fixture")
        self.workflow.store.add(key, {"generation": "gemini", "plotting": "live", "style": "contour",
                                      "paper_size": "A6", "orientation": "portrait", "subjects": "single"},
                                "f", lambda: None)

        def failing(target, job, on_dispatch):
            on_dispatch(int(time.time() * 1000))
            raise GeminiRequestError("gemini_quota")

        with patch("backend.server.workflow.generate", side_effect=failing), \
                patch.object(self.workflow, "require_plotter"), patch.object(self.workflow, "require_network"), \
                patch("backend.server.workflow.validate_paper_registration"), \
                patch("backend.server.workflow.screen_photo"):
            with self.assertRaises(GeminiRequestError):
                self.workflow.make_art(self.workflow.store.get(key))
        calls = self.events("gemini_call")
        self.assertEqual([(c["outcome"], c["error_code"]) for c in calls], [("failure", "gemini_quota")])


class EndpointTests(unittest.TestCase):
    def setUp(self):
        from backend.server import api
        from backend.server.workflow import Workflow
        self.api = api
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with patch.dict("os.environ", {"KIOSK_DATA_DIR": self.temp.name, "KIOSK_GENERATION": "demo",
                                       "KIOSK_PLOTTING": "simulate", "KIOSK_WEB_PORT": "8800",
                                       "KIOSK_API_PORT": "8801"}):
            self.workflow = Workflow()
        self.workflow.store.initialize()
        initialize(self.workflow.analytics.path)
        swap = patch.object(api, "service", self.workflow)
        swap.start()
        self.addCleanup(swap.stop)
        env = patch.dict("os.environ", {"KIOSK_WEB_PORT": "8800", "KIOSK_API_PORT": "8801"})
        env.start()
        self.addCleanup(env.stop)

    def request(self, client="127.0.0.1", **headers):
        values = {"host": "127.0.0.1:8801", **headers}
        return Request({"type": "http", "method": "POST", "client": (client, 1234),
                        "headers": [(key.encode(), value.encode()) for key, value in values.items()]})

    def batch(self):
        visit = str(uuid4())
        return self.api.EventBatch(events=[client_event("session_start", visit),
                                           client_event("upload_open", visit, {"caption": FORBIDDEN[0]})])

    def test_events_are_accepted_only_from_the_kiosk_screen(self):
        for request in (self.request(), self.request(origin="https://visitor.example"),
                        self.request(client="192.168.1.44", origin="http://127.0.0.1:8800"),
                        self.request(origin="http://127.0.0.1:8800", host="192.168.1.10:3100")):
            with self.subTest(headers=request.headers), self.assertRaises(HTTPException) as denied:
                self.api.analytics_events(request, self.batch())
            self.assertEqual(denied.exception.status_code, 403)
        result = self.api.analytics_events(self.request(origin="http://127.0.0.1:8800"), self.batch())
        self.assertEqual(result, {"accepted": 2})
        self.workflow.analytics.flush()
        with connect(self.workflow.analytics.path) as db:
            stored = json.dumps([tuple(row) for row in db.execute("SELECT * FROM events")])
        self.assertNotIn(FORBIDDEN[0], stored)
        self.assertIn('"simulation"', stored)

    def test_there_is_no_http_report_route(self):
        paths = {route.path for route in self.api.app.routes}
        self.assertIn("/api/kiosk/analytics/events", paths)
        self.assertFalse([path for path in paths if "report" in path or "export" in path])

    def test_photo_check_records_rejection_reason_without_the_photo(self):
        from backend.server.photo_quality import PhotoRejected
        with patch.object(self.api, "normal_photo", return_value=b"jpeg"), \
                patch.object(self.api, "screen_photo", side_effect=PhotoRejected("too_dark", "Too dark")):
            with self.assertRaises(HTTPException):
                self.api.photo_check(self.api.PhotoCheck(photo="data:image/jpeg;base64," + "A" * 40, subjects="single"))
        self.workflow.analytics.flush()
        with connect(self.workflow.analytics.path) as db:
            kind, data = db.execute("SELECT kind, data FROM events").fetchone()
        self.assertEqual(kind, "screening")
        self.assertEqual(json.loads(data)["reason"], "too_dark")
        self.assertNotIn("base64", data)


if __name__ == "__main__":
    unittest.main()
