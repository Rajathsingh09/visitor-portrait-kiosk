"""Offline dithering correctness, timing gates and app routing; no real hardware/API."""
import json
from pathlib import Path
import queue
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from experiments.generators.dithering import floyd_steinberg, linear_luminance, black_run_strokes, strokes_svg, generate_dither
from backend.plotter.metrics import source_digest
from backend.desktop.app import PortraitApp
from backend.svg import portrait as portrait_core


class DitherTests(unittest.TestCase):
    def test_uniform_gray_preserves_tone_and_input(self):
        for value in (0.0, 0.2, 0.5, 0.8, 1.0):
            gray = np.full((48, 48), value)
            result = floyd_steinberg(gray)
            self.assertAlmostEqual(float(result.mean()), 1-value, delta=0.025)
            np.testing.assert_array_equal(gray, value)
        checkerboard = floyd_steinberg(np.full((8, 8), 0.5))
        self.assertTrue(np.all(checkerboard[:, 1:] != checkerboard[:, :-1]))
        self.assertTrue(np.all(checkerboard[1:] != checkerboard[:-1]))

    def test_srgb_is_linearized_before_diffusion(self):
        result = linear_luminance(np.full((2, 2, 3), 128, np.uint8))
        np.testing.assert_allclose(result, 0.21586, atol=0.00001)

    def test_strokes_merge_black_runs_and_leave_white_gaps(self):
        black = np.array([[1, 1, 0, 1, 0], [1, 0, 0, 1, 1]], dtype=bool)
        strokes = black_run_strokes(black, 40, 20)
        self.assertEqual(len(strokes), 4)
        self.assertLess(strokes[0][0, 0], strokes[0][1, 0])
        self.assertGreater(strokes[2][0, 0], strokes[2][1, 0])
        self.assertLess(max(strokes[0][:, 0]), min(strokes[1][:, 0]))
        self.assertAlmostEqual(float(np.linalg.norm(strokes[1][1]-strokes[1][0])), 0.35)

    def test_real_simulator_counts_separate_dither_strokes(self):
        strokes = black_run_strokes(np.array([[1, 0, 1], [0, 1, 0]], dtype=bool), 20, 20)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dots.svg"
            path.write_text(strokes_svg(strokes), encoding="utf-8")
            estimate = portrait_core.estimate_svg(path)
        self.assertEqual(estimate["pen_lifts"], 3)
        self.assertGreater(estimate["penup_distance_m"], 0)
        self.assertLess(estimate["seconds"], 110)

    def test_auto_detail_reduction_keeps_physical_canvas_and_lossless_source(self):
        bgr = np.full((100, 80, 3), 160, np.uint8)
        calls = []
        def simulate(path):
            count = len(ET.parse(path).findall(".//{http://www.w3.org/2000/svg}path"))
            calls.append(count)
            return {"seconds": 220 if len(calls) == 1 else 80, "pen_lifts": count, "distance_m": 1}
        with tempfile.TemporaryDirectory() as folder, patch.object(portrait_core, "OUTPUT", Path(folder)), \
                patch.object(portrait_core, "estimate_svg", side_effect=simulate):
            result = generate_dither(bgr, bgr, lambda text: None, height_mm=110)
            self.assertLess(result["grid_rows"], 96)
            self.assertEqual(result["canvas_height_mm"], 110)
            self.assertEqual(result["requested_height_mm"], 110)
            self.assertEqual(len(result["resolution_trials"]), 2)
            self.assertEqual(result["source_sha256"], source_digest(cv2.imread(result["photo"])))
            self.assertTrue((Path(folder) / "comparison-metrics.csv").exists())

    def test_over_budget_dither_preserves_previous_latest(self):
        bgr = np.full((100, 80, 3), 160, np.uint8)
        with tempfile.TemporaryDirectory() as folder, patch.object(portrait_core, "OUTPUT", Path(folder)), \
                patch.object(portrait_core, "estimate_svg", return_value={"seconds": 1000, "pen_lifts": 1}):
            latest = Path(folder) / "latest.json"
            latest.write_text('{"previous": true}')
            with self.assertRaisesRegex(ValueError, "minimum grid detail"):
                generate_dither(bgr, bgr, lambda text: None)
            self.assertEqual(json.loads(latest.read_text()), {"previous": True})

    def test_dither_routes_locally_without_api_key(self):
        app = PortraitApp.__new__(PortraitApp)
        app.drawing_style = Mock()
        app.drawing_style.get.return_value = "Dithering"
        app.generation_mode = Mock()
        app.generation_mode.get.return_value = "AI photo to one-line art"
        app.ai_provider = Mock()
        app.ai_provider.get.return_value = "Gemini"
        app.subject_mode = Mock()
        app.subject_mode.get.return_value = "Single visitor"
        app.require_api_key = Mock(return_value=False)
        app.set_phase = Mock()
        app.update_controls = Mock()
        app.status = Mock()
        app.events = queue.Queue()
        app.engine = Mock()
        app.engine.generate_dither.return_value = {"mode": "dither"}
        frame = np.zeros((10, 10, 3), np.uint8)
        with patch("backend.desktop.app.threading.Thread") as worker, patch("backend.desktop.app.record_event"):
            worker.return_value.start.side_effect = lambda: worker.call_args.kwargs["target"]()
            app.start_generation(frame)
        app.require_api_key.assert_not_called()
        app.engine.generate_ai.assert_not_called()
        app.engine.generate_dither.assert_called_once_with(frame, app.report, subject_mode="single")
        self.assertEqual(app.events.get_nowait(), ("result", {"mode": "dither"}))

    def test_multiple_strokes_need_explicit_dither_style_and_still_obey_time_limit(self):
        with patch.object(portrait_core, "estimate_svg", return_value={"seconds": 20, "pen_lifts": 3}), \
                patch.object(portrait_core, "nextdraw_job") as job:
            with self.assertRaisesRegex(ValueError, "continuous"):
                portrait_core.draw_svg("unused.svg")
            job.assert_not_called()

    def test_valid_dither_reaches_driver_and_records_completed_time(self):
        strokes = black_run_strokes(np.array([[1, 0, 1], [0, 1, 0]], dtype=bool), 20, 20)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dots.svg"
            xml = strokes_svg(strokes)
            path.write_text(xml, encoding="utf-8")
            path.with_suffix(".json").write_text(json.dumps({"svg": str(path), "drawing_style": "floyd_steinberg"}))
            driver = Mock()
            driver.plot_run.return_value = xml
            driver.pen_lifts = 3
            driver.distance_pendown = 0.001
            driver.distance_total = 0.1
            with patch.object(portrait_core, "estimate_svg", return_value={"seconds": 20, "pen_lifts": 3}), \
                    patch.object(portrait_core, "nextdraw_job", return_value=driver):
                with patch("backend.svg.portrait.notify_completion"):
                    result = portrait_core.draw_svg(path, drawing_style="floyd_steinberg")
            driver.plot_run.assert_called_once_with(True)
            measured = json.loads(path.with_suffix(".drawing.json").read_text())
            self.assertEqual(measured["actual_seconds"], result)
            self.assertEqual(measured["actual_pen_lifts"], 3)
        with patch.object(portrait_core, "estimate_svg", return_value={"seconds": 111, "pen_lifts": 3}), \
                patch.object(portrait_core, "nextdraw_job") as job:
            with self.assertRaisesRegex(ValueError, "time budget"):
                portrait_core.draw_svg("unused.svg", drawing_style="floyd_steinberg")
            job.assert_not_called()


if __name__ == "__main__":
    unittest.main()
