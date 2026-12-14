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
from backend.styles.gallery import load_styles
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
