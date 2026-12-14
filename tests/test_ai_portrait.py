"""Offline tests: no camera access, API traffic, or plotter movement."""
import base64
import json
import queue
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

import cv2
import numpy as np

from backend.generation import gemini as ai_portrait
from backend.generation.gemini import request_line_art, trace_centerlines
from backend.svg import portrait as portrait_core
from backend.svg.portrait import PortraitEngine, continuous_route, estimate_svg, fit_to_page, svg_text, select_face_points
from backend.desktop.app import PortraitApp


def sample_drawing():
    image = np.full((512, 512, 3), 255, np.uint8)
    cv2.ellipse(image, (256, 260), (110, 170), 0, 0, 360, (0, 0, 0), 3)
    for x in (210, 300):
        cv2.ellipse(image, (x, 235), (25, 12), 0, 0, 360, (0, 0, 0), 3)
    cv2.line(image, (255, 235), (250, 285), (0, 0, 0), 3)
    cv2.line(image, (250, 285), (270, 290), (0, 0, 0), 3)
    cv2.ellipse(image, (256, 330), (36, 12), 0, 0, 180, (0, 0, 0), 3)
    return image


class AIPortraitTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("backend.desktop.app.record_event")
        patcher.start()
        self.addCleanup(patcher.stop)

    def app_without_devices(self, mode):
        app = PortraitApp.__new__(PortraitApp)
        app.generation_mode = Mock()
        app.generation_mode.get.return_value = mode
        app.api_key = "example-key"
        app.ai_provider = Mock()
        app.ai_provider.get.return_value = "OpenAI"
        app.subject_mode = Mock()
        app.subject_mode.get.return_value = "Single visitor"
        app.require_api_key = Mock(return_value=True)
        app.auto_draw_pending = False
        app.set_phase = Mock()
        app.last_ui_error = None
        app.result = None
        app.root = Mock()
        app.status = Mock()
        app.update_controls = Mock()
        app.engine = Mock()
        app.events = queue.Queue()
        app.busy = False
        return app

    def test_ai_capture_goes_directly_from_photo_to_ai_without_local_portrait(self):
        app = self.app_without_devices("AI photo to one-line art")
        frame = sample_drawing()
        app.engine.generate_ai.return_value = {"mode": "ai"}
        with patch("backend.desktop.app.threading.Thread") as worker, patch("backend.desktop.app.draw_svg") as draw:
            worker.return_value.start.side_effect = lambda: worker.call_args.kwargs["target"]()
            app.start_generation(frame)
        app.engine.generate_ai.assert_called_once_with(frame, "example-key", app.report, provider="OpenAI",
                                                       subject_mode="single", report_usage=app.report_usage)
        app.engine.generate.assert_not_called()
        draw.assert_not_called()
        self.assertEqual(app.events.get_nowait(), ("result", {"mode": "ai"}))

    def test_explicit_local_capture_does_not_call_ai_or_require_key(self):
        app = self.app_without_devices("Local quick portrait")
        app.engine.generate.return_value = {"mode": "local"}
        with patch("backend.desktop.app.threading.Thread") as worker:
            worker.return_value.start.side_effect = lambda: worker.call_args.kwargs["target"]()
            app.start_generation(sample_drawing())
        app.engine.generate.assert_called_once()
        app.engine.generate_ai.assert_not_called()
        app.require_api_key.assert_not_called()

    def test_ai_capture_with_missing_key_does_not_silently_use_local_mode(self):
        app = self.app_without_devices("AI photo to one-line art")
        app.require_api_key.return_value = False
        with patch("backend.desktop.app.threading.Thread") as worker:
            app.start_generation(sample_drawing())
        worker.assert_not_called()
        app.engine.generate.assert_not_called()
        app.engine.generate_ai.assert_not_called()
        self.assertFalse(app.busy)

    def test_capture_and_draw_confirms_paper_only_once(self):
        app = self.app_without_devices("AI photo to one-line art")
        app.camera_ready = Mock(return_value=True)
        app.frame = sample_drawing()
        app.confirm_paper = Mock(return_value=True)
        app.countdown = Mock()
        app.capture_and_draw()
        app.confirm_paper.assert_called_once()
        app.countdown.assert_called_once_with(auto_draw=True)

    def test_cancel_paper_prompt_does_not_capture(self):
        app = self.app_without_devices("AI photo to one-line art")
        app.camera_ready = Mock(return_value=True)
        app.frame = sample_drawing()
        app.confirm_paper = Mock(return_value=False)
        app.countdown = Mock()
        app.capture_and_draw()
        app.countdown.assert_not_called()

    def test_generated_result_autodraws_once_without_another_prompt(self):
        app = self.app_without_devices("AI photo to one-line art")
        app.auto_draw_pending = True
        app.metrics = Mock()
        app.show_art = Mock()
        app.draw = Mock()
        result = {"preview": "preview.png", "svg": "portrait.svg", "seconds": 60,
                  "height_mm": 110, "processing_seconds": 3, "mode": "ai", "provider": "Gemini"}
        with patch("backend.desktop.app.Image.open"):
            app.handle_event("result", result)
            app.handle_event("result", result)
        app.draw.assert_called_once_with(confirmed=True)
        self.assertFalse(app.auto_draw_pending)

    def test_generation_failure_clears_auto_draw_and_shows_the_reason(self):
        app = self.app_without_devices("AI photo to one-line art")
        app.auto_draw_pending = True
        app.phase = "generating"
        app.draw = Mock()
        with patch("backend.desktop.app.messagebox.showerror") as error_box:
            app.handle_event("error", "Gemini quota exceeded")
        self.assertFalse(app.auto_draw_pending)
        self.assertFalse(app.busy)
        app.draw.assert_not_called()
        self.assertIn("Gemini quota exceeded", error_box.call_args.args[1])

    def test_single_and_group_modes_allow_multiple_detected_faces(self):
        def face(left, top, right, bottom):
            coords = [(left, top), (right, top), (right, bottom), (left, bottom)] * 120
            return [SimpleNamespace(x=x, y=y) for x, y in coords[:478]]
        side = face(0.02, 0.1, 0.16, 0.3)
        main = face(0.35, 0.2, 0.65, 0.65)
        single = select_face_points([side, main], 1000, 1000, "single")
        group = select_face_points([main, side], 1000, 1000, "group")
        self.assertEqual(len(single), 1)
        self.assertGreater(single[0][:, 0].mean(), 300)
        self.assertEqual(len(group), 2)
        self.assertLess(group[0][:, 0].mean(), group[1][:, 0].mean())

    def test_group_tiling_recovers_side_faces_without_duplicating_the_center(self):
        def landmarks(bounds,width,offset=0):
            left,top,right,bottom=bounds
            coords=[(left,top),(right,top),(right,bottom),(left,bottom)]*120
            return [SimpleNamespace(x=(x-offset)/width,y=y/720) for x,y in coords[:478]]
        middle=(480,350,690,620);left=(260,250,390,400);right=(740,300,860,460)
        engine=PortraitEngine.__new__(PortraitEngine)
        engine.mp=SimpleNamespace(Image=lambda **kw:kw['data'],ImageFormat=SimpleNamespace(SRGB=1))
        engine.face=Mock()
        detections=[[landmarks(middle,1280)],
                    [landmarks(left,704),landmarks(middle,704)],
                    [landmarks(middle,704,288),landmarks(right,704,288)],
                    [landmarks(right,704,576)]]
        engine.face.detect.side_effect=[SimpleNamespace(face_landmarks=faces) for faces in detections]
        found=engine.detect_face_points(np.zeros((720,1280,3),np.uint8),'group')
        self.assertEqual(len(found),3)
        self.assertEqual([round(p[:,0].mean()) for p in found],[325,585,800])

    def test_group_ai_receives_the_full_photo_even_if_local_detection_misses_people(self):
        source=np.zeros((180,320,3),np.uint8)
        source[:,:50]=[20,50,200];source[:,-50:]=[200,50,20]
        face=np.array([[120,50],[190,50],[190,140],[120,140]]*120,dtype=float)
        engine=PortraitEngine.__new__(PortraitEngine)
        engine.detect_face_points=Mock(return_value=[face]);engine.finish=Mock(return_value={})
        with tempfile.TemporaryDirectory() as folder,patch.object(portrait_core,'OUTPUT',Path(folder)), \
             patch('backend.generation.gemini.request_line_art',return_value=(sample_drawing(),1)) as request, \
             patch('backend.generation.gemini.trace_centerlines',return_value=[np.array([[1.,1.],[2.,2.]])]):
            engine.generate_ai(source,'example-key',lambda _:None,subject_mode='group')
        np.testing.assert_array_equal(request.call_args.args[0],source)
        self.assertEqual(engine.finish.call_args.kwargs['metadata']['reference_scope'],'full_photo')

    def test_single_ai_keeps_the_existing_head_crop(self):
        source=np.zeros((180,320,3),np.uint8)
        face=np.array([[120,50],[190,50],[190,140],[120,140]]*120,dtype=float)
        engine=PortraitEngine.__new__(PortraitEngine)
        engine.detect_face_points=Mock(return_value=[face]);engine.finish=Mock(return_value={})
        expected=portrait_core.head_crop(source,[face])[0]
        with tempfile.TemporaryDirectory() as folder,patch.object(portrait_core,'OUTPUT',Path(folder)), \
             patch('backend.generation.gemini.request_line_art',return_value=(sample_drawing(),1)) as request, \
             patch('backend.generation.gemini.trace_centerlines',return_value=[np.array([[1.,1.],[2.,2.]])]):
            engine.generate_ai(source,'example-key',lambda _:None,subject_mode='single')
        np.testing.assert_array_equal(request.call_args.args[0],expected)
        self.assertLess(expected.shape[1],source.shape[1])

    def test_usage_based_generation_cost(self):
        cost = ai_portrait.estimate_gemini_cost({"promptTokenCount": 1000,
            "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": 1120},
                                        {"modality": "TEXT", "tokenCount": 20}],
            "thoughtsTokenCount": 80})
        self.assertAlmostEqual(cost["estimated_usd"], 0.068)
        self.assertAlmostEqual(cost["estimated_inr"], 6.295, places=3)

    def test_missing_key_never_uploads(self):
        with patch("backend.generation.gemini.requests.post") as post:
            with self.assertRaisesRegex(ValueError, "API key"):
                request_line_art(sample_drawing(), "", lambda message: None)
            post.assert_not_called()

    def test_edit_request_and_decode(self):
        drawing = sample_drawing()
        ok, png = cv2.imencode(".png", drawing)
        self.assertTrue(ok)
        response = Mock(status_code=200)
        response.json.return_value = {"data": [{"b64_json": base64.b64encode(png).decode()}]}
        with patch("backend.generation.gemini.requests.post", return_value=response) as post:
            image, elapsed = request_line_art(drawing, "example-key", lambda message: None)
        np.testing.assert_array_equal(image, drawing)
        args, options = post.call_args
        self.assertEqual(args[0], ai_portrait.EDIT_URL)
        self.assertEqual(options["data"]["model"], "gpt-image-2")
        self.assertEqual(options["files"]["image"][2], "image/jpeg")
        self.assertFalse(options["allow_redirects"])
        self.assertGreaterEqual(elapsed, 0)

    def test_api_error_redacts_key(self):
        response = Mock(status_code=401)
        response.json.return_value = {"error": {"message": "Invalid example-key"}}
        with patch("backend.generation.gemini.requests.post", return_value=response):
            with self.assertRaises(ValueError) as raised:
                request_line_art(sample_drawing(), "example-key", lambda message: None)
        self.assertNotIn("example-key", str(raised.exception))

    def test_gemini_uses_its_own_endpoint_header_and_system_instructions(self):
        image = sample_drawing()
        _, png = cv2.imencode(".png", image)
        response = Mock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}}
        ]}, "finishReason": "STOP"}]}
        with patch("backend.generation.gemini.requests.post", return_value=response) as post:
            result, _ = request_line_art(image, "example-google-key", lambda message: None, provider="Gemini")
        np.testing.assert_array_equal(result, image)
        args, options = post.call_args
        self.assertTrue(args[0].startswith("https://generativelanguage.googleapis.com/"))
        self.assertTrue(args[0].endswith("gemini-3.1-flash-image:generateContent"))
        self.assertEqual(options["headers"], {"x-goog-api-key": "example-google-key"})
        self.assertIn("systemInstruction", options["json"])
        self.assertEqual(options["json"]["generationConfig"]["responseModalities"], ["TEXT", "IMAGE"])

    def test_gemini_seed_is_sent_only_when_configured(self):
        image = sample_drawing()
        _, png = cv2.imencode(".png", image)
        response = Mock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [
            {"inlineData": {"data": base64.b64encode(png).decode()}}]}}]}
        with patch("backend.generation.gemini.requests.post", return_value=response) as post:
            request_line_art(image, "example-google-key", lambda message: None, provider="Gemini", seed=1102)
            self.assertEqual(post.call_args.kwargs["json"]["generationConfig"]["seed"], 1102)
            request_line_art(image, "example-google-key", lambda message: None, provider="Gemini")
            self.assertNotIn("seed", post.call_args.kwargs["json"]["generationConfig"])

    def test_gemini_no_image_does_not_fall_back_to_another_provider(self):
        response = Mock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [{"text": "No image"}]}, "finishReason": "STOP"}]}
        with patch("backend.generation.gemini.requests.post", return_value=response) as post:
            with self.assertRaisesRegex(ValueError, "no image"):
                request_line_art(sample_drawing(), "example-google-key", lambda message: None, provider="Gemini")
        self.assertEqual(post.call_count, 1)

    def test_group_request_includes_every_selected_person(self):
        image = sample_drawing()
        _, png = cv2.imencode(".png", image)
        response = Mock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [
            {"inlineData": {"data": base64.b64encode(png).decode()}}
        ]}}]}
        with patch("backend.generation.gemini.requests.post", return_value=response) as post:
            request_line_art(image, "example-google-key", lambda message: None,
                             provider="Gemini", subject_mode="group", face_count=2)
        instructions = post.call_args.kwargs["json"]["systemInstruction"]["parts"][0]["text"]
        self.assertIn("Include EVERY visible person", instructions)
        self.assertIn("found 2 faces; this is a guide, not a limit", instructions)
        self.assertIn("one continuous line", instructions)

    def test_interrupted_drawing_preserves_driver_state_and_does_not_report_success(self):
        with tempfile.TemporaryDirectory(prefix="nextdraw-test-") as directory:
            root = Path(directory).resolve()
            self.assertEqual(root.parent, Path(tempfile.gettempdir()).resolve())
            svg = root / "portrait.svg"
            svg.write_text(svg_text(np.array([[10., 10.], [20., 20.]])))
            import xml.etree.ElementTree as ET
            job = Mock()
            job.document = ET.parse(svg)
            job.errors.code = 105
            job.plot_run.side_effect = RuntimeError("Power loss detected")
            with patch.object(portrait_core, "estimate_svg", return_value={"seconds": 10, "pen_lifts": 1}), \
                    patch.object(portrait_core, "nextdraw_job", return_value=job):
                with self.assertRaisesRegex(RuntimeError, "Power loss"):
                    portrait_core.draw_svg(svg)
            self.assertTrue(svg.with_suffix(".interrupted.svg").exists())
            self.assertFalse(svg.with_suffix(".plotted.svg").exists())

    def test_filled_areas_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "shading"):
            trace_centerlines(np.zeros((128, 128, 3), np.uint8))

    def test_single_line_is_not_traced_twice_as_two_outlines(self):
        image = np.full((128, 128, 3), 255, np.uint8)
        cv2.line(image, (15, 64), (110, 64), (0, 0, 0), 5)
        features = trace_centerlines(image)
        self.assertEqual(len(features), 1)
        self.assertLess(np.ptp(features[0][:, 1]), 2)
        self.assertGreater(np.ptp(features[0][:, 0]), 85)
        route = continuous_route(features)
        self.assertTrue(np.isfinite(route).all())

    def test_closed_loops_and_branches_form_one_timed_stroke(self):
        features = trace_centerlines(sample_drawing())
        self.assertGreaterEqual(len(features), 5)
        route = continuous_route(features)
        svg = svg_text(fit_to_page(route, 110))
        self.assertEqual(svg.count("M "), 1)
        with tempfile.TemporaryDirectory(prefix="nextdraw-test-") as directory:
            self.assertEqual(Path(directory).resolve().parent, Path(tempfile.gettempdir()).resolve())
            path = Path(directory) / "portrait.svg"
            path.write_text(svg)
            estimate = estimate_svg(path)
        self.assertEqual(estimate["pen_lifts"], 1)
        self.assertLess(estimate["seconds"], 110)

    def test_rejected_complex_image_preserves_previous_portrait(self):
        engine = PortraitEngine.__new__(PortraitEngine)
        features = [np.array([[0., 0.], [10., 0.], [10., 10.]])]
        with tempfile.TemporaryDirectory(prefix="nextdraw-test-") as directory:
            root = Path(directory).resolve()
            self.assertEqual(root.parent, Path(tempfile.gettempdir()).resolve())
            latest = root / "latest.json"
            original = json.dumps({"mode": "local", "previous": True})
            latest.write_text(original)
            with patch.object(portrait_core, "OUTPUT", root), patch.object(
                portrait_core, "estimate_svg", side_effect=[{"seconds": 180, "pen_lifts": 1},
                                                            {"seconds": 120, "pen_lifts": 1}]):
                with self.assertRaisesRegex(ValueError, "useful portrait size"):
                    engine.finish(sample_drawing(), features, lambda message: None,
                                  110, time.perf_counter(), minimum_height=80)
            self.assertEqual(latest.read_text(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
