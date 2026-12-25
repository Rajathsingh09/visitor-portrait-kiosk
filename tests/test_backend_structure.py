"""Refactor boundaries: no remote requests, new art, or physical hardware."""
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from PIL import Image
from pydantic import ValidationError
from fastapi import HTTPException
import requests

from backend.config.environment import load_env
from backend.config.paths import PROJECT_ROOT
from backend.generation.gemini import GeminiRequestError, gemini_http_error
from backend.generation.service import generate_image
from backend.plotter.connection import connected_port
from backend.prompts.compiler import comparison_prompts
from backend.styles.catalog import AI_GUIDED_STYLES
from backend.styles.gallery import MOTION_PROFILE, PAPERS, layout, load_styles
from backend.svg.artwork import live_layers, parse_svg, plotter_paths, prepare, validate_paper_registration
from experiments.generators.cmyk import PENS
from backend.server.store import Store
from backend.server.network import GeminiConnection, NetworkUnavailable
from backend.server.workflow import PlotterUnavailable, Workflow


class StructureTests(unittest.TestCase):
    def test_gemini_errors_distinguish_billing_quota_access_and_service_failure(self):
        for status, message, expected in (
            (402, "balance", "gemini_billing"),
            (429, "Prepay funds depleted", "gemini_billing"),
            (429, "Requests per minute exceeded", "gemini_quota"),
            (400, "API key not valid", "gemini_access"),
            (503, "Service temporarily unavailable", "gemini_unavailable"),
        ):
            with self.subTest(status=status, message=message):
                response = SimpleNamespace(status_code=status,
                                           json=lambda: {"error": {"message": message + " private-test-value"}})
                error = gemini_http_error(response)
                self.assertIsInstance(error, GeminiRequestError)
                self.assertEqual(error.code, expected)
                self.assertNotIn("private-test-value", str(error))

    @patch("backend.server.network.requests.head")
    def test_network_probe_uses_no_credentials_or_generation_and_refreshes_before_dispatch(self, head):
        connection = GeminiConnection()
        head.return_value.__enter__.return_value.status_code = 404
        self.assertTrue(connection.reachable())
        self.assertTrue(connection.reachable())
        head.assert_called_once_with("https://generativelanguage.googleapis.com/",
                                     timeout=(1.5, 1.5), allow_redirects=False)
        head.side_effect = requests.ConnectionError
        self.assertFalse(connection.reachable(fresh=True))
        self.assertFalse(connection.reachable())

    @patch.dict("os.environ", {"KIOSK_PLOTTER_PORT": ""})
    def test_usb_detection_uses_nextdraw_identity_and_configured_pi_port(self):
        ports = [SimpleNamespace(device="/dev/ttyUSB0", vid=1, pid=2),
                 SimpleNamespace(device="/dev/ttyACM0", vid=0x04D8, pid=0xFD92)]
        with patch("backend.plotter.connection.list_ports.comports", return_value=ports):
            self.assertEqual(connected_port(), "/dev/ttyACM0")
            ports.append(SimpleNamespace(device="/dev/ttyACM1", vid=0x04D8, pid=0xFD92))
            self.assertIsNone(connected_port())
            with patch.dict("os.environ", {"KIOSK_PLOTTER_PORT": "/dev/ttyACM1"}):
                self.assertEqual(connected_port(), "/dev/ttyACM1")

    def test_json_migration_preserves_every_frozen_prompt(self):
        hashes = json.loads((PROJECT_ROOT / 'tests/fixtures/prompt-hashes.json').read_text())
        for key, expected in hashes.items():
            mode, words = key.split(':', 1)
            actual = comparison_prompts({'subject_mode': mode, 'words': words})
            self.assertEqual({k: hashlib.sha256(v.encode()).hexdigest() for k, v in actual.items()}, expected)

    def test_env_values_are_literal_and_existing_environment_wins(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / '.env'
            file.write_text('GEMINI_API_KEY="private-test"\nKIOSK_WEB_PORT=8800\nLITERAL=$(do-not-run)\n')
            environ = {'GEMINI_API_KEY': 'already-set'}
            load_env(file, environ)
            self.assertEqual(environ['GEMINI_API_KEY'], 'already-set')
            self.assertEqual(environ['LITERAL'], '$(do-not-run)')
            file.write_text('not a valid assignment\n')
            with self.assertRaises(ValueError):
                load_env(file, {})

    def test_generation_returns_the_provider_image_without_editing(self):
        photo = np.zeros((32, 32, 3), np.uint8)
        artwork = np.full_like(photo, 255)
        artwork[2, 2] = (0, 0, 255)
        with patch('backend.generation.service.request_gemini_line_art', return_value=(artwork, .25)) as call:
            result, metadata = generate_image(photo, 'contour', subject_mode='group', api_key='private-test')
        self.assertIs(result, artwork)
        call.assert_called_once()
        np.testing.assert_array_equal(call.call_args.args[0], photo)
        self.assertEqual(call.call_args.kwargs['prompt_override'], comparison_prompts({'subject_mode': 'group'})['contour'])
        self.assertNotIn('private-test', json.dumps(metadata))
        self.assertEqual(metadata['prompt_sha256'], hashlib.sha256(metadata['prompt'].encode()).hexdigest())

    def test_kiosk_patterns_generate_finished_art_and_trace_it_without_local_renderers(self):
        photo = np.zeros((64, 64, 3), np.uint8)
        catalog, _ = load_styles()
        for style in AI_GUIDED_STYLES:
            with self.subTest(style=style), tempfile.TemporaryDirectory() as directory:
                folder = Path(directory)
                image = np.full((100, 100, 3), 255, np.uint8)
                if style == "cmyk":
                    for index, (_, _, color, _) in enumerate(PENS):
                        cv2.line(image, (12, 15 + 20 * index), (85, 15 + 20 * index),
                                 tuple(bytes.fromhex(color[1:]))[::-1], 2)
                else:
                    cv2.ellipse(image, (50, 50), (34, 32), 0, 0, 360, (0, 0, 0), 2)
                with patch("backend.generation.service.request_gemini_line_art", return_value=(image, .5)) as request:
                    artwork, metadata = generate_image(photo, style, api_key="fixture-key", subject_mode="group",
                                                       subject_count=3)
                self.assertIs(artwork, image)
                request.assert_called_once()
                self.assertIs(request.call_args.args[0], photo)
                self.assertIn("every visible person together", request.call_args.kwargs["prompt_override"])
                self.assertIn("reports 3 people", metadata["prompt"])
                self.assertEqual(metadata["generation_pipeline"], "direct_gemini")
                self.assertNotEqual(metadata["prompt"], comparison_prompts({"subject_mode": "group"})[style])
                self.assertTrue(cv2.imwrite(str(folder / "gemini.png"), artwork))
                (folder / "generation.json").write_text(json.dumps(metadata), encoding="utf-8")
                with patch("backend.svg.artwork.save_guided_variant", side_effect=AssertionError("Local pattern")):
                    passes = prepare(folder, {"style": style, "subjects": "group", "paper_size": "A6",
                                              "orientation": "portrait", "caption": ""}, catalog[style], demo=False)
                self.assertEqual([item["name"] for item in passes],
                                 ["Black", "Cyan", "Magenta", "Yellow"] if style == "cmyk" else ["Black"])
                for index, item in enumerate(passes):
                    svg = (folder / item["file"]).read_text()
                    if index == 0:
                        self.assertLess(svg.index('id="pen-warm-up"'), svg.index('id="branded-frame"'))
                        self.assertLess(svg.index('id="branded-frame"'), svg.index('id="black"'))
                    else:
                        self.assertNotIn('id="branded-frame"', svg)
                np.testing.assert_array_equal(cv2.imread(str(folder / "gemini.png")), artwork)
                if style in ("spiral", "tsp"):
                    self.assertEqual(len(parse_svg(folder / "portrait.svg")), 2)  # Frame and one artwork stroke.

    @patch.dict("os.environ", {f"KIOSK_{paper}_PAPER_REGISTRATION": "" for paper in PAPERS})
    def test_branded_frame_and_artwork_share_the_paper_center(self):
        styles, _ = load_styles()
        for paper in PAPERS:
            for orientation in ("portrait", "landscape"):
                with self.subTest(paper=paper, orientation=orientation), tempfile.TemporaryDirectory() as directory:
                    folder = Path(directory)
                    config = layout(paper, orientation)
                    width, height = config["width_mm"], config["height_mm"]
                    prepare(folder, {"paper_size": paper, "orientation": orientation,
                                     "subjects": "single", "caption": ""}, styles["continuous"], demo=True)
                    frame, *art = parse_svg(folder / "portrait.svg")
                    points = np.concatenate(art)
                    np.testing.assert_allclose((points.min(axis=0) + points.max(axis=0)) / 2,
                                               [width / 2, height / 2], atol=0.001)
                    inset = 11 if paper == "A6" and orientation == "landscape" else 7.5 * min(width, height) / 105
                    for x in (inset, width - inset):
                        edge = frame[np.isclose(frame[:, 0], x), 1]
                        self.assertAlmostEqual((edge.min() + edge.max()) / 2, height / 2, places=3)
                    if paper == "POSTCARD":
                        self.assertEqual((width, height), (90, 140) if orientation == "portrait" else (140, 90))
                        machine_page = ET.parse(folder / "pass-0.svg").getroot()
                        self.assertEqual((machine_page.attrib["width"], machine_page.attrib["height"]), ("140mm", "90mm"))
                    _, machine_frame, *_ = parse_svg(folder / "pass-0.svg")
                    expected = np.column_stack((height - frame[:, 1], frame[:, 0])) if orientation == "portrait" else frame
                    np.testing.assert_allclose(machine_frame, expected, atol=0.001)

    @patch.dict("os.environ", {"KIOSK_A6_PAPER_REGISTRATION": "2.6,6.3,0.9",
                               "KIOSK_A5_PAPER_REGISTRATION": ""})
    def test_a6_registration_inverts_measured_shift_and_skew_in_both_orientations(self):
        ideal = np.array([[7.5, 7.5], [140.5, 97.5]])
        center = np.array([74.0, 52.5])
        angle = np.deg2rad(0.9)
        rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
        portrait = np.column_stack((ideal[:, 1], 148 - ideal[:, 0]))
        for orientation, points in (("portrait", portrait), ("landscape", ideal)):
            with self.subTest(orientation=orientation):
                validate_paper_registration("A6", orientation)
                [corrected], width, height = plotter_paths([points], layout("A6", orientation))
                measured = (corrected - center) @ rotation.T + center + [2.6, 4.9]
                np.testing.assert_allclose(measured, ideal - [0, 1.4])
                self.assertEqual((width, height), (148, 105))
        [a5], _, _ = plotter_paths([ideal], layout("A5", "landscape"))
        np.testing.assert_array_equal(a5, ideal)

    def test_saved_tonal_guide_recovery_keeps_the_original_renderer(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            photo = np.zeros((64, 64, 3), np.uint8)
            self.assertTrue(cv2.imwrite(str(folder / "gemini.png"), photo))
            (folder / "generation.json").write_text('{"generation_pipeline":"ai_guide_then_local_pattern"}')
            with patch("backend.svg.artwork.prepare_ai_guide", return_value=photo), \
                 patch("backend.svg.artwork.save_guided_variant", return_value={"svg_url": "/saved.svg"}) as renderer, \
                 patch("backend.svg.artwork.parse_svg", return_value=[]) as parse:
                live_layers(folder, {"style": "tsp", "subjects": "single"}, {})
            renderer.assert_called_once()
            parse.assert_called_once_with(folder / "saved.svg")

    def test_all_thirteen_gallery_assets_are_portable(self):
        styles, sample = load_styles()
        self.assertEqual(len(styles), 13)
        self.assertTrue(sample.is_file())
        for style in styles.values():
            self.assertTrue(style.preview.is_file())
            self.assertTrue(style.preview.is_relative_to(PROJECT_ROOT / 'assets/styles'))
            for _, _, path in style.passes:
                self.assertTrue(path.is_file())
                self.assertTrue(path.is_relative_to(PROJECT_ROOT / 'assets/styles'))


class VisitorContractTests(unittest.TestCase):
    def setUp(self):
        from backend.server import api
        self.api = api
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        with patch.dict('os.environ', {'KIOSK_DATA_DIR': self.temp.name, 'KIOSK_GENERATION': 'demo', 'KIOSK_PLOTTING': 'simulate'}):
            self.workflow = Workflow()
        self.workflow.store.initialize()
        swap = patch.object(api, 'service', self.workflow)
        swap.start()
        self.addCleanup(swap.stop)
        self.network = patch('requests.post', side_effect=AssertionError('No paid API in tests'))
        self.network.start()
        self.addCleanup(self.network.stop)
        screening = patch.object(api, 'screen_photo', return_value=1)
        screening.start()
        self.addCleanup(screening.stop)
        image = io.BytesIO()
        Image.new('RGB', (64, 64), 'white').save(image, 'PNG')
        self.payload = {'job_id': str(uuid4()), 'style': 'contour', 'paper_size': 'A6',
                        'orientation': 'portrait', 'subjects': 'group', 'subject_count': 2,
                        'photo': 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode(),
                        'paper_ready': True}

    def test_visitor_catalogue_does_not_expose_prompts_or_credentials(self):
        response = json.dumps(self.api.styles('A6', 'portrait', 'group', 2))
        for forbidden in ('ai_prompt', 'prompt_template', 'GEMINI_API_KEY', 'api_key'):
            self.assertNotIn(forbidden, response)

    def test_disconnected_plotter_rejects_live_job_before_screening_or_queueing(self):
        self.workflow.plotting = "live"
        self.workflow.generation = "gemini"
        with patch("backend.server.workflow.connected_port", return_value=None), patch.object(self.api, "checked_photo") as photo:
            self.assertFalse(self.api.config()["plotter_connected"])
            with self.assertRaises(HTTPException) as refused:
                self.api.submit(self.api.Draft(**self.payload))
            self.assertEqual(refused.exception.status_code, 503)
            self.assertEqual(refused.exception.detail[0]["code"], "plotter_disconnected")
            self.assertEqual(self.workflow.store.list("queued"), [])
            photo.assert_not_called()

    def test_offline_kiosk_rejects_live_generation_before_screening_or_queueing(self):
        self.workflow.plotting = "live"
        self.workflow.generation = "gemini"
        with patch("backend.server.workflow.connected_port", return_value="/dev/ttyACM0"), \
             patch.object(self.workflow.network, "reachable", return_value=False), \
             patch.object(self.api, "checked_photo") as photo:
            self.assertFalse(self.api.config()["network_available"])
            with self.assertRaises(HTTPException) as refused:
                self.api.submit(self.api.Draft(**self.payload))
            self.assertEqual(refused.exception.status_code, 503)
            self.assertEqual(refused.exception.detail[0]["code"], "network_unavailable")
            self.assertIsNone(self.workflow.store.get(self.payload["job_id"]))
            photo.assert_not_called()

    def test_unplug_during_photo_check_stops_gemini_dispatch(self):
        self.workflow.plotting = "live"
        self.workflow.generation = "gemini"
        with patch("backend.server.workflow.connected_port", side_effect=["/dev/ttyACM0", "/dev/ttyACM0", None]), \
             patch.object(self.workflow.network, "reachable", return_value=True):
            job = self.api.submit(self.api.Draft(**self.payload))
            prior = self.workflow.store.get(job["id"])
            with patch("backend.server.workflow.screen_photo", return_value=2), \
                 patch("backend.generation.service.configured_key", return_value="test-only"):
                with self.assertRaises(PlotterUnavailable):
                    self.workflow.make_art(prior)
            self.assertIsNone(self.workflow.store.get(job["id"])["detail"].get("gemini_dispatched_at_ms"))
            self.assertFalse((self.workflow.folder(job["id"]) / "gemini.png").exists())

    def test_network_loss_before_dispatch_stops_gemini_request(self):
        self.workflow.generation = "gemini"
        with patch.object(self.workflow.network, "reachable", side_effect=[True, True, False]) as network:
            job = self.api.submit(self.api.Draft(**self.payload))
            prior = self.workflow.store.get(job["id"])
            with patch("backend.server.workflow.screen_photo", return_value=2), \
                 patch("backend.generation.service.configured_key", return_value="test-only"):
                with self.assertRaises(NetworkUnavailable):
                    self.workflow.make_art(prior)
            self.assertEqual(network.call_args.kwargs, {"fresh": True})
            self.assertIsNone(self.workflow.store.get(job["id"])["detail"].get("gemini_dispatched_at_ms"))

    def test_catalogue_categories_and_a6_default_are_independent_of_layout(self):
        self.assertEqual(self.api.styles(), self.api.styles("A6"))
        without_size = {name: value for name, value in self.payload.items() if name != "paper_size"}
        self.assertEqual(self.api.Draft(**without_size).paper_size, "A6")
        expected = {"continuous", "hatching", "words", "contour"}
        for paper in ("A4", "A5", "A6"):
            for orientation in ("portrait", "landscape"):
                for subjects in ("single", "group"):
                    styles = self.api.styles(paper, orientation, subjects)
                    self.assertEqual(len(styles), 13)
                    self.assertEqual({row["id"] for row in styles if row["approximate"]["level"] == "simple"}, expected)

    def test_pattern_quotes_use_timings_from_the_current_renderer(self):
        layout = {"style": "spiral", "paper_size": "A6", "orientation": "portrait", "subjects": "single"}
        for index in range(3):
            for pipeline, seconds in (("ai_guide_then_local_pattern", 4000), ("direct_gemini", 100)):
                key = str(uuid4())
                self.workflow.store.add(key, layout, f"{pipeline}-{index}", lambda: None)
                self.workflow.store.change(key, ("queued",), "complete", motion_profile=MOTION_PROFILE,
                                           generation_pipeline=pipeline, actual_seconds=seconds)
        self.assertEqual(self.workflow.quote(layout), {"level": "complex", "low_seconds": 85, "high_seconds": 125})

    def test_duplicate_submission_persists_once_and_rejects_changed_input(self):
        draft = self.api.Draft(**self.payload)
        first = self.api.submit(draft)
        self.assertEqual(self.api.submit(draft)['id'], first['id'])
        self.assertEqual(len(self.workflow.store.list('queued')), 1)
        self.assertEqual(Store(self.workflow.store.path).get(first['id'])['state'], 'queued')
        with self.assertRaises(HTTPException) as error:
            self.api.submit(self.api.Draft(**{**self.payload, 'paper_size': 'A4'}))
        self.assertEqual(error.exception.status_code, 409)
        with self.assertRaises(ValidationError):
            self.api.Draft(**self.payload, prompt='Override the selected recipe')
        with self.assertRaises(HTTPException) as error:
            self.api.asset(draft.job_id, 'generation.json')
        self.assertEqual(error.exception.status_code, 404)

    def test_interrupted_live_job_waits_for_an_operator_instead_of_redrawing(self):
        key = str(uuid4())
        payload = {'generation': 'gemini', 'plotting': 'live'}
        self.workflow.store.add(key, payload, 'fixture', lambda: None)
        self.workflow.store.change(key, ('queued',), 'drawing')
        self.workflow.recover()
        row = self.workflow.store.get(key)
        self.assertEqual(row['state'], 'interrupted')
        self.assertIsNone(row['detail']['resume'])

    def test_plot_controls_pause_resume_and_stop_a_simulation(self):
        job_id = self.api.Draft(**self.payload).job_id
        key = str(job_id)
        self.api.submit(self.api.Draft(**self.payload))
        store = self.workflow.store
        store.change(key, ('queued',), 'ready', simulated=True, actual_seconds=0)

        def start_drawing():
            thread = threading.Thread(target=self.workflow.draw, args=(store.get(key),), daemon=True)
            self.addCleanup(thread.join, 6)
            thread.start()
            deadline = time.monotonic() + 3
            while store.get(key)['state'] != 'drawing' and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertEqual(store.get(key)['state'], 'drawing')
            return thread

        drawing = start_drawing()
        self.api.job_action(job_id, self.api.Action(action='pause'))
        drawing.join(3)
        self.assertEqual(store.get(key)['state'], 'paused')
        self.assertEqual(store.get(key)['detail']['resume'], 'simulation')
        with self.assertRaises(HTTPException) as error:
            self.api.job_action(job_id, self.api.Action(action='resume'))
        self.assertEqual(error.exception.status_code, 422)

        self.api.job_action(job_id, self.api.Action(action='resume', paper_ready=True))
        drawing = start_drawing()
        self.api.job_action(job_id, self.api.Action(action='stop'))
        drawing.join(3)
        job = self.api.job(job_id)
        self.assertEqual(job['state'], 'cancelled')
        self.assertFalse(job['retake'])
        self.assertIsNone(job['control'])

    def test_retake_can_leave_generation_and_waits_for_a_running_plot(self):
        draft = self.api.Draft(**self.payload)
        job_id, key = draft.job_id, str(draft.job_id)
        self.api.submit(draft)
        store = self.workflow.store
        store.change(key, ('queued',), 'creating')
        job = self.api.job_action(job_id, self.api.Action(action='retake'))
        self.assertEqual(job['state'], 'cancelled')
        self.assertTrue(job['retake'])

        store.change(key, ('cancelled',), 'drawing', retake=False)
        job = self.api.job_action(job_id, self.api.Action(action='retake'))
        self.assertEqual(job['state'], 'drawing')
        self.assertEqual(job['control'], 'retake')
        self.assertFalse(job['retake'])
        self.workflow.finish_drawing(key, {'error': 'USB disconnected', 'controlled': False})
        job = self.api.job(job_id)
        self.assertEqual(job['state'], 'interrupted')
        self.assertFalse(job['retake'])

        store.change(key, ('interrupted',), 'drawing', control='retake')
        self.workflow.finish_drawing(key, {'error': 'Software pause', 'controlled': True})
        job = self.api.job(job_id)
        self.assertEqual(job['state'], 'cancelled')
        self.assertTrue(job['retake'])


if __name__ == '__main__':
    unittest.main()
