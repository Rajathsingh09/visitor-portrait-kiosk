"""Refactor boundaries: no remote requests, new art, or physical hardware."""
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import cv2
import numpy as np
from PIL import Image
from pydantic import ValidationError
from fastapi import HTTPException

from backend.config.environment import load_env
from backend.config.paths import PROJECT_ROOT
from backend.generation.service import generate_image
from backend.prompts.compiler import comparison_prompts
from backend.styles.catalog import AI_GUIDED_STYLES
from backend.styles.gallery import MOTION_PROFILE, load_styles
from backend.svg.artwork import live_layers, prepare
from experiments.generators.cmyk import PENS
from backend.server.store import Store
from backend.server.workflow import Workflow


class StructureTests(unittest.TestCase):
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
                                 ["Cyan", "Magenta", "Yellow", "Black"] if style == "cmyk" else ["Black"])
                np.testing.assert_array_equal(cv2.imread(str(folder / "gemini.png")), artwork)
                if style in ("spiral", "tsp"):
                    self.assertEqual((folder / "portrait.svg").read_text().count("<path "), 1)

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


if __name__ == '__main__':
    unittest.main()
