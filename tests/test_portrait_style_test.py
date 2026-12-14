"""Geometry, Gemini routing and experiment isolation; no live API or USB."""
import json
import base64
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock
import xml.etree.ElementTree as ET
import urllib.request
from urllib.error import HTTPError

import cv2
import numpy as np

from backend.svg import preparation as lab
from backend.config.paths import resource
from backend.prompts.registry import read_json
from backend.prompts.words import word_prompt


def fixture():
    image = np.full((160, 130, 3), 255, np.uint8)
    cv2.ellipse(image, (65, 70), (40, 55), 0, 0, 360, (0, 0, 0), 2)
    cv2.line(image, (50, 60), (55, 65), (0, 0, 0), 2)
    cv2.line(image, (78, 60), (82, 65), (0, 0, 0), 2)
    cv2.line(image, (50, 95), (80, 95), (0, 0, 0), 2)
    return image


class StyleSoftwareTests(unittest.TestCase):
    def test_approved_crosshatching_prompt_is_preserved(self):
        import hashlib
        approval=json.loads(resource('approved-crosshatching.json').read_text(encoding='utf-8'))
        prompt=lab.comparison_prompts({})['hatching']
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(),approval['prompt_sha256'])
        catalog=lab.style_catalog(lab.comparison_prompts({}))
        self.assertTrue(next(s for s in catalog['styles'] if s['id']=='hatching')['approved'])

    def test_economical_prompts_keep_words_and_limit_only_the_requested_styles(self):
        prompts = lab.comparison_prompts({'language': 'Kannada', 'words': '\u0ca8\u0cae\u0cb8\u0ccd\u0c95\u0cbe\u0cb0'})
        self.assertIn('bold hand-shaped calligram portraiture', prompts['words'])
        self.assertIn('\u0ca8\u0cae\u0cb8\u0ccd\u0c95\u0cbe\u0cb0', prompts['words'])
        self.assertIn('eight to sixteen', prompts['contour'])
        shared_photo = read_json('common.json')['portrait_base']
        for mode in ('single', 'group'):
            with self.subTest(mode=mode):
                direct = lab.comparison_prompts({'subject_mode': mode})
                for style in ('continuous', 'contour'):
                    self.assertEqual(direct[style].count(shared_photo), 1)
                    self.assertNotIn('natural skin and hair colours', direct[style])
                self.assertIn('single short, subtle connection', direct['continuous'])
                for retired_target in ('11 cm', 'two minutes', 'two-minute'):
                    self.assertNotIn(retired_target, direct['continuous'])
                    self.assertNotIn(retired_target, lab.enhancement_prompt('continuous', {}))
                for style in lab.AI_GUIDED_STYLES:
                    self.assertEqual(direct[style], lab.AI_TONE_GUIDE_PROMPT)

    def test_word_reference_is_preserved_and_runtime_prompt_uses_visitor_inputs(self):
        import hashlib
        record = json.loads(resource('approved-word-portrait.json').read_text(encoding='utf-8'))
        self.assertEqual(hashlib.sha256(record['prompt'].encode()).hexdigest(), record['prompt_sha256'])
        prompt = lab.comparison_prompts({'language': 'English', 'words': 'Epic', 'word_size': 'Standard'})['words']
        self.assertIn('"Epic"', prompt)
        self.assertIn('thick SOLID BLACK BODIES', prompt)
        for trial_detail in ('CR7', 'serious expression', 'centre hair part', 'complete long hair'):
            self.assertNotIn(trial_detail, prompt)
        catalogue = lab.style_catalog(lab.comparison_prompts({}))
        self.assertTrue(next(style for style in catalogue['styles'] if style['id']=='words')['approved'])

    def test_word_options_leave_other_styles_unchanged_and_validate_before_requests(self):
        normal = lab.comparison_prompts({'words': 'CR7', 'word_size': 'Standard'})
        large = lab.comparison_prompts({'words': 'CR7', 'word_size': 'Large'})
        for style in normal.keys() - {'words'}:
            self.assertEqual(normal[style], large[style])
        with patch('backend.svg.preparation.request_line_art') as request, \
             tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'Standard or Large'):
                lab.run_comparison(fixture(), {'word_size': 'invalid'}, Path(directory))
            request.assert_not_called()

    def test_word_input_over_twenty_characters_is_rejected_before_api(self):
        with patch('backend.svg.preparation.request_line_art') as request, \
             tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, '20 characters'):
                lab.run_comparison(fixture(), {'words': 'A' * 21, 'styles': ['words'],
                                               'categories': ['ai']}, Path(directory))
            request.assert_not_called()

    def test_comparison_uses_the_locked_kiosk_profile_for_multistroke_styles(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.estimate_svg', return_value={'seconds': 12, 'pen_lifts': 1}) as simulator:
            lab.save_variant(Path(directory), 'ai-hatching', 'Crosshatching',
                             [np.array([[0., 0.], [10., 20.]])], lab.layout_options({}), style='hatching')
            settings = simulator.call_args.kwargs['settings']
            self.assertEqual((settings['speed_pendown'], settings['accel'], settings['reordering']), (80, 75, 2))

    def test_photo_qr_is_available_offline_and_cannot_spend_an_api_request(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.configured_key',return_value=''), \
             patch('backend.svg.preparation.request_line_art') as request, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            folder=Path(directory)/('f'*20)
            result=lab.run_comparison(fixture(),{'categories':['offline'],'styles':['photo_qr']},folder)
            self.assertEqual([v['name'] for v in result['variants']],['offline-photo_qr'])
            self.assertEqual(result['requests'],[])
            self.assertEqual(result['api_estimate_usd'],0)
            self.assertEqual(result['variants'][0]['quiet_zone_modules'],4)
            self.assertFalse(result['variants'][0]['qr_physical_scan_tested'])
            self.assertTrue((folder/'offline-photo_qr.bitmap.png').exists())
            with self.assertRaisesRegex(ValueError,'is available in'):
                lab.run_comparison(fixture(),{'categories':['hybrid'],'styles':['photo_qr']},folder)
        request.assert_not_called()

    def test_new_styles_route_to_offline_spiral_and_pure_ai_qr(self):
        guide = np.full((160, 130, 3), 255, np.uint8)
        cv2.ellipse(guide, (65, 70), (40, 55), 0, 0, 360, (50, 95, 145), -1)
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',return_value=(guide,.1)) as request, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            folder = Path(directory)
            result = lab.run_comparison(fixture(), {
                'categories': ['ai','offline'], 'styles': ['spiral','halftone','photo_qr'], 'api_key': 'local-test',
            }, folder)
            self.assertEqual({v['name'] for v in result['variants']},
                             {'offline-spiral','offline-halftone','offline-photo_qr',
                              'ai-spiral','ai-halftone','ai-photo_qr'})
            self.assertEqual(request.call_count, 2)
            self.assertEqual({r['style'] for r in result['requests']}, {'photo_qr','portrait_guide'})
            paths = ET.parse(folder/'offline-spiral.svg').findall('.//{http://www.w3.org/2000/svg}path')
            self.assertEqual(len(paths), 1)
            self.assertTrue(paths[0].attrib['d'].startswith('M 74.0000,105.0000 L '))
            self.assertEqual(paths[0].attrib['d'].count('M'), 1)

    def test_paper_dimensions_orientation_coverage_and_proportions(self):
        source = [np.array([[1., 2.], [11., 22.]])]
        for paper, dimensions in lab.PAPERS.items():
            for orientation in ('portrait', 'landscape'):
                with self.subTest(paper=paper, orientation=orientation):
                    options = lab.layout_options(dict(paper=paper, orientation=orientation, coverage=.7))
                    expected = dimensions if orientation == 'portrait' else dimensions[::-1]
                    self.assertEqual((options['width_mm'], options['height_mm']), expected)
                    points = np.concatenate(lab.fit_strokes(source, options))
                    np.testing.assert_allclose((points.min(0) + points.max(0))/2, np.array(expected)/2)
                    self.assertAlmostEqual(np.ptp(points[:, 1])/np.ptp(points[:, 0]), 2.)
                    ratios = np.ptp(points, axis=0)/(np.array(expected)-16)
                    self.assertAlmostEqual(max(ratios), .7)
                    self.assertTrue((points >= 8).all())
                    self.assertTrue((points <= np.array(expected)-8).all())

    def test_reject_invalid_or_nonfinite_layout(self):
        for data in ({'paper':'A3'}, {'orientation':'diagonal'}, {'coverage':float('nan')},
                     {'coverage':float('inf')}, {'coverage':0}, {'coverage':1.1}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                lab.layout_options(data)

    def test_smaller_percentage_scales_ink_length_without_distortion(self):
        source = [np.array([[0., 0.], [10., 20.], [4., 25.]])]
        lengths=[]
        for coverage in (.5, .7):
            paths=lab.fit_strokes(source,lab.layout_options({'coverage':coverage}))
            lengths.append(sum(np.linalg.norm(np.diff(p,axis=0),axis=1).sum() for p in paths))
        self.assertAlmostEqual(lengths[1]/lengths[0], .7/.5)

    def test_crosshatch_uses_density_and_leaves_white_empty(self):
        white = np.full((80,80,3),255,np.uint8)
        self.assertEqual(lab.offline_hatch(white), [])
        medium=lab.offline_hatch(np.full_like(white,150))
        dark=lab.offline_hatch(np.full_like(white,40))
        self.assertGreater(len(medium),0)
        self.assertGreater(len(dark),len(medium))
        self.assertTrue(all(len(p)==2 for p in dark))

    def test_actual_svg_dimensions_and_constant_pen_width(self):
        options=lab.layout_options({})
        root=ET.fromstring(lab.svg_paths([np.array([[10.,20.],[30.,40.]])],options,'A & B'))
        self.assertEqual(root.get('width'),'148mm')
        self.assertEqual(root.get('height'),'210mm')
        group=root.find('{http://www.w3.org/2000/svg}g')
        self.assertEqual(group.get('fill'),'none')
        self.assertEqual(group.get('stroke-width'),'0.35')

    def test_prompts_do_not_force_contours_and_hatching_into_one_stroke(self):
        prompts = lab.comparison_prompts({})
        self.assertIn('pen lifts are allowed', prompts['contour'])
        self.assertIn('pen lifts are allowed', prompts['hatching'])
        self.assertIn('single continuous, unbroken black line', prompts['continuous'])

    @patch('backend.svg.preparation.configured_key', return_value='')
    @patch('backend.svg.preparation.request_line_art')
    def test_missing_key_causes_no_api_calls(self,request,key):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            lab.run_comparison(fixture(),{},Path(folder))
        request.assert_not_called()

    def test_real_client_receives_same_photo_and_keeps_key_out_of_artifacts(self):
        calls=[]
        def request(photo,key,report,**kwargs):
            calls.append((photo.copy(),key,kwargs))
            kwargs['usage'].update(estimated_usd=.01)
            return fixture(), .1
        estimate={'seconds':10.,'pen_lifts':1,'distance_m':1.,'penup_distance_m':0.,'total_distance_m':1.}
        data=dict(api_key='private-test-secret',hybrid=True)
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',side_effect=request), \
             patch.dict('sys.modules',{'nextdraw':SimpleNamespace(NextDraw=object)}), \
             patch('backend.svg.preparation.estimate_svg',return_value=estimate) as simulator:
            folder=Path(directory)/('a'*20)
            result=lab.run_comparison(fixture(),data,folder)
            self.assertEqual(len(calls),12)
            self.assertEqual(len(result['variants']),18)
            self.assertEqual(simulator.call_count,18)
            self.assertFalse(result['physical_drawing_started'])
            self.assertEqual(result['api_estimate_usd'],.12)
            for photo,key,kwargs in calls:
                self.assertEqual(key,'private-test-secret')
                self.assertEqual(kwargs['provider'],'Gemini')
            for photo,_,kwargs in calls[:6]:
                np.testing.assert_array_equal(photo,fixture())
                self.assertNotIn('reference_bgr',kwargs)
            for photo,_,kwargs in calls[6:]:
                self.assertNotEqual(photo.shape,fixture().shape)
                np.testing.assert_array_equal(kwargs['reference_bgr'],fixture())
            direct_prompts = lab.comparison_prompts({})
            expected = {direct_prompts[s] for s in lab.STYLE_ORDER} | {lab.enhancement_prompt(s,{}) for s in lab.STYLE_ORDER}
            self.assertEqual({call[2]['prompt_override'] for call in calls},expected)
            for style,(_,_,kwargs) in zip(lab.STYLE_ORDER,calls[:6]):
                prompt=kwargs['prompt_override']
                if style == 'words':
                    self.assertIn('uploaded photograph', prompt)
                    self.assertIn('bold hand-shaped calligram portraiture', prompt)
                elif style in ('continuous','contour'):
                    self.assertTrue(prompt.startswith('Use the supplied photograph as the identity reference.'))
                self.assertEqual(prompt, direct_prompts[style])
                self.assertNotIn('OFFLINE SKETCH',prompt)
                self.assertNotIn('Image 2',prompt)
            for _,_,kwargs in calls[6:]:
                prompt=kwargs['prompt_override']
                self.assertNotIn('This input is a photograph',prompt)
            for path in folder.glob('*.json'):
                self.assertNotIn('private-test-secret',path.read_text(encoding='utf-8'))
            continuous=ET.parse(folder/'ai-continuous.svg')
            paths=continuous.findall('.//{http://www.w3.org/2000/svg}path')
            self.assertEqual(len(paths),1)
            self.assertEqual(paths[0].get('d').count('M'),1)

    def test_driver_error_keeps_preview_and_does_not_invent_a_time(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.estimate_svg',side_effect=ImportError('Application Control blocked lxml')):
            folder=Path(directory)
            result=lab.save_variant(folder,'test','Test',[np.array([[0.,0.],[10.,20.]])],lab.layout_options({}))
            self.assertIsNone(result['seconds'])
            self.assertIsNone(result['pen_lifts'])
            self.assertIn('Application Control',result['timing_error'])
            self.assertTrue((folder/'test.png').exists())
            self.assertTrue((folder/'test.svg').exists())

    def test_bad_ai_lines_do_not_discard_successful_other_styles(self):
        calls=[]
        traced=lab.trace_art(fixture())
        def trace(image,**kwargs):
            if not calls:
                calls.append(True)
                raise ValueError('Too much detail')
            return traced
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',return_value=(fixture(),.1)), \
             patch('backend.svg.preparation.trace_art',side_effect=trace), \
             patch.dict('sys.modules',{'nextdraw':SimpleNamespace(NextDraw=object)}), \
             patch('backend.svg.preparation.estimate_svg',return_value={'seconds':20.,'pen_lifts':1}):
            result=lab.run_comparison(fixture(),{'api_key':'secret','hybrid':False},Path(directory)/('b'*20))
            self.assertEqual(len(result['variants']),5)
            self.assertEqual(result['errors'][0]['style'],'continuous')
            self.assertEqual(len(result['requests']),6)

    def test_pure_offline_has_six_styles_without_a_key_or_api_request(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.configured_key',return_value=''), \
             patch('backend.svg.preparation.request_line_art') as request, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            result=lab.run_comparison(fixture(),{'categories':['offline']},Path(directory)/('c'*20))
        request.assert_not_called()
        self.assertEqual(len(result['variants']),6)
        self.assertEqual({v['style'] for v in result['variants']},set(lab.STYLE_ORDER))
        self.assertEqual({v['category'] for v in result['variants']},{'offline'})
        self.assertEqual(result['api_estimate_usd'],0)
        self.assertEqual(result['requests'],[])

    def test_hybrid_sends_six_offline_sketches_to_gemini_then_vectorizes_the_results(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',return_value=(fixture(),.1)) as request, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            result=lab.run_comparison(fixture(),{'api_key':'private','categories':['hybrid']},Path(directory)/('d'*20))
        self.assertEqual(request.call_count,6)
        self.assertTrue(all('OFFLINE SKETCH' in call.kwargs['prompt_override'] for call in request.call_args_list))
        self.assertEqual(len(result['variants']),6)
        self.assertEqual({v['category'] for v in result['variants']},{'hybrid'})
        self.assertTrue(all(v['hybrid_direction']=='offline_then_ai_v1' for v in result['variants']))
        self.assertTrue(all(v['input_kind']=='offline_sketch' for v in result['requests']))
        self.assertFalse(next(v for v in result['variants'] if v['style']=='words')['words_verified'])

    def test_missing_ai_dithering_ascii_and_words_are_generated_individually(self):
        for style in ('dithering','ascii','words'):
            with self.subTest(style=style),tempfile.TemporaryDirectory() as directory, \
                 patch('backend.svg.preparation.request_line_art',return_value=(fixture(),.1)) as request, \
                 patch('backend.svg.preparation.driver_available',return_value=False):
                result=lab.run_comparison(fixture(),{'api_key':'private','categories':['ai'],'styles':[style]},Path(directory)/('e'*20))
                request.assert_called_once()
                self.assertEqual(result['variants'][0]['name'],'ai-'+style)
                self.assertEqual(result['requests'][0]['style'],style)

    def test_completed_ai_previews_are_reused_when_generating_missing_results(self):
        def request(photo,key,report,**kwargs):
            kwargs['usage']['estimated_usd']=.01
            return fixture(),.1
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',side_effect=request) as client, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            first=Path(directory)/('a'*20)
            previous=lab.run_comparison(fixture(),{'api_key':'private','categories':['ai'],'styles':['continuous','contour','hatching']},first)
            client.reset_mock()
            result=lab.run_comparison(fixture(),{'api_key':'private'},Path(directory)/('b'*20),resume_folder=first)
            self.assertEqual(client.call_count,9)
            self.assertEqual(len(result['variants']),18)
            self.assertEqual(result['reused_ai_images'],3)
            self.assertAlmostEqual(result['api_estimate_usd'],.09)
            self.assertAlmostEqual(result['total_api_estimate_usd'],.12)
            self.assertEqual(result['variants'][0]['preview_url'],previous['variants'][0]['preview_url'])

    def test_legacy_ai_first_hybrids_are_archived_and_not_presented_as_new_enhancements(self):
        saved={'variants':[{'name':'hybrid-contour'},{'name':'ai-contour'},{'name':'offline-contour'}]}
        normalized=lab.normalize_saved_comparison(saved)
        self.assertEqual([v['name'] for v in normalized['variants']],['ai-contour','offline-contour'])
        self.assertEqual(normalized['archived_ai_first_hybrid_count'],1)
        self.assertEqual(len(saved['variants']),3)

    def test_changed_photo_prompt_regenerates_only_stale_ai_and_keeps_matching_hybrid(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art',return_value=(fixture(),.1)) as request, \
             patch('backend.svg.preparation.driver_available',return_value=False):
            first=Path(directory)/('a'*20)
            options={'api_key':'private','categories':['ai','hybrid'],'styles':['words'],'words':'CR7'}
            original=lab.run_comparison(fixture(),dict(options),first)
            request.reset_mock()
            original_prompt = word_prompt
            with patch('backend.prompts.compiler.word_prompt', side_effect=lambda words, language:
                              original_prompt(words, language) + '\nClear photo reference.'):
                updated=lab.run_comparison(fixture(),dict(options),Path(directory)/('b'*20),resume_folder=first)
            request.assert_called_once()
            self.assertEqual(updated['reused_ai_images'],1)
            hybrid=next(v for v in updated['variants'] if v['category']=='hybrid')
            self.assertEqual(hybrid['preview_url'],original['variants'][1]['preview_url'])
            direct=next(v for v in updated['variants'] if v['category']=='ai')
            self.assertIn('Clear photo reference.',direct['ai_prompt'])
            self.assertEqual(direct['word_layout'],'Letter outlines')

    def test_group_word_trial_cannot_reuse_a_solo_preview_and_keeps_the_full_photo(self):
        photo = fixture()
        with tempfile.TemporaryDirectory() as directory, \
             patch('backend.svg.preparation.request_line_art', return_value=(photo, .1)) as request, \
             patch('backend.svg.preparation.driver_available', return_value=False), \
             patch('backend.svg.preparation.outline_paths', return_value=[np.array([[20., 20.], [30., 35.]])]):
            options = {'api_key': 'private', 'categories': ['ai'], 'styles': ['words'], 'words': 'Epic'}
            first = Path(directory) / ('a' * 20)
            lab.run_comparison(photo, dict(options), first)
            request.reset_mock()
            group = lab.run_comparison(photo, {**options, 'subject_mode': 'group'},
                                       Path(directory) / ('b' * 20), resume_folder=first)
            request.assert_called_once()
            np.testing.assert_array_equal(request.call_args.args[0], photo)
            self.assertEqual(group['reused_ai_images'], 0)
            self.assertEqual(group['variants'][0]['subject_mode'], 'group')
            self.assertTrue(request.call_args.kwargs['prompt_override'].startswith('GROUP COMPOSITION'))
            with self.assertRaisesRegex(ValueError, 'single or group'):
                lab.run_comparison(photo, {**options, 'subject_mode': 'invalid'},
                                   Path(directory) / ('c' * 20))
            self.assertEqual(request.call_count, 1)

    def test_group_sketch_trials_keep_the_full_photo_and_invalidate_solo_previews(self):
        photo = fixture()
        for style in ('continuous', 'contour', 'hatching'):
            with self.subTest(style=style), tempfile.TemporaryDirectory() as directory, \
                 patch('backend.svg.preparation.request_line_art', return_value=(photo, .1)) as request, \
                 patch('backend.svg.preparation.driver_available', return_value=False), \
                 patch('backend.svg.preparation.trace_art', return_value=[np.array([[20., 20.], [30., 35.]])]):
                options = {'api_key': 'private', 'categories': ['ai'], 'styles': [style]}
                first = Path(directory) / ('a' * 20)
                lab.run_comparison(photo, dict(options), first)
                request.reset_mock()
                group = lab.run_comparison(photo, {**options, 'subject_mode': 'group'},
                                           Path(directory) / ('b' * 20), resume_folder=first)
                request.assert_called_once()
                np.testing.assert_array_equal(request.call_args.args[0], photo)
                self.assertEqual(group['reused_ai_images'], 0)
                self.assertEqual(group['variants'][0]['subject_mode'], 'group')
                prompt = request.call_args.kwargs['prompt_override']
                self.assertTrue(prompt.startswith('GROUP PHOTO COMPOSITION'))
                self.assertNotIn('SINGLE VISITOR:', prompt)
                if style == 'continuous':
                    self.assertEqual(group['variants'][0]['stroke_count'], 1)

    def test_four_sketch_styles_preserve_provider_image_and_pass_it_directly_to_svg_converter(self):
        artwork = fixture()
        artwork[2, 2] = (0, 0, 255)
        artwork[2, 3] = (255, 0, 0)
        artwork[2, 4] = (200, 200, 200)
        original = artwork.copy()
        for style in ('continuous', 'contour', 'hatching', 'words'):
            with self.subTest(style=style), tempfile.TemporaryDirectory() as directory, \
                 patch('backend.svg.preparation.request_line_art', return_value=(artwork, .1)) as request, \
                 patch('backend.svg.preparation.driver_available', return_value=False), \
                 patch('backend.svg.preparation.trace_art', return_value=[np.array([[20., 20.], [30., 35.]])]) as trace, \
                 patch('backend.svg.preparation.outline_paths', return_value=[np.array([[20., 20.], [30., 35.]])]) as outline:
                folder = Path(directory) / ('a' * 20)
                result = lab.run_comparison(fixture(), {'api_key': 'private', 'categories': ['ai'],
                                            'styles': [style], 'words': 'Epic'}, folder)
                shown = cv2.imread(str(folder / ('ai-' + style + '.ai.png')))
                converter = outline if style == 'words' else trace
                np.testing.assert_array_equal(shown, original)
                np.testing.assert_array_equal(converter.call_args.args[0], original)
                np.testing.assert_array_equal(artwork, original)
                request.assert_called_once()
                self.assertNotIn('monochrome_enforced', result['variants'][0])
                self.assertFalse(result['physical_drawing_started'])

    def test_gemini_transport_sends_lossless_sketch_and_identity_photo_as_two_images(self):
        from backend.generation.gemini import request_line_art
        _,png=cv2.imencode('.png',fixture())
        response=Mock(status_code=200)
        response.json.return_value={'candidates':[{'content':{'parts':[{'inlineData':{'data':base64.b64encode(png).decode()}}]}}]}
        sketch=np.full((210,148,3),255,np.uint8);sketch[50:80,60]=0
        with patch('backend.generation.gemini.requests.post',return_value=response) as post:
            request_line_art(sketch,'private',lambda message:None,provider='Gemini',prompt_override='Enhance',reference_bgr=fixture())
        parts=post.call_args.kwargs['json']['contents'][0]['parts']
        self.assertEqual(parts[1]['inlineData']['mimeType'],'image/png')
        self.assertEqual(parts[2]['inlineData']['mimeType'],'image/jpeg')
        decoded=cv2.imdecode(np.frombuffer(base64.b64decode(parts[1]['inlineData']['data']),np.uint8),cv2.IMREAD_COLOR)
        np.testing.assert_array_equal(decoded,sketch)

    def test_documented_instructions_cover_all_six_styles_and_three_categories(self):
        catalog=lab.style_catalog(lab.comparison_prompts({}))
        self.assertEqual(list(catalog['categories']),['ai','hybrid','offline'])
        self.assertEqual([v['id'] for v in catalog['styles']],list(lab.STYLE_ORDER))
        for style in catalog['styles']:
            self.assertTrue(style['references'])
            self.assertTrue(style['ai_prompt'])
            self.assertTrue(style['offline_recipe'])
            self.assertTrue(all(ref['url'].startswith('https://') for ref in style['references']))

    def test_ai_small_dither_marks_and_ascii_punctuation_are_not_filtered_out(self):
        image=np.full((128,128,3),255,np.uint8)
        image[32,32]=0
        image[64,64]=0
        self.assertEqual(len(lab.trace_art(image,min_length=0,maximum_curves=100000)),2)

    def test_style_refiner_labels_and_fixed_seeds_for_the_four_styles(self):
        revisions = {'continuous': 'one-line-connected-marks-v3', 'contour': 'clean-contour-shared-photo-v3',
                     'hatching': 'economical-solo-contours-v2'}
        for style, revision in revisions.items():
            self.assertEqual(lab.style_metadata(style,'ai',{},'prompt')['prompt_revision'],revision)
        self.assertEqual(lab.style_metadata('words','ai',{},'prompt')['prompt_revision'],
                         'word-reference-source-faithful-monochrome-v6')
        self.assertEqual(set(lab.GEMINI_SEEDS),{'continuous','contour','hatching','words'})
        self.assertEqual(len(set(lab.GEMINI_SEEDS.values())),4)

    def test_line_styles_keep_small_solid_dots_such_as_a_bindi(self):
        image=fixture()
        cv2.circle(image,(65,40),6,(0,0,0),-1)  # filled dot that thinning would shrink to a speck
        before=lab.trace_art(image,keep_dots=False)
        after=lab.trace_art(image)
        self.assertEqual(len(after),len(before)+1)
        spiral=after[-1]
        self.assertLess(np.abs(spiral.mean(axis=0)-[65,40]).max(),2)
        self.assertLessEqual(np.linalg.norm(spiral-[65,40],axis=1).max(),6)
        self.assertEqual(lab.solid_dots(np.uint8(cv2.cvtColor(fixture(),cv2.COLOR_BGR2GRAY)<180)*255),[])

    def test_words_are_shaped_and_inserted_into_prompts_in_each_supported_script(self):
        for language,words in lab.DEFAULT_WORDS.items():
            with self.subTest(language=language):
                data={'language':language,'words':words}
                prompt=lab.comparison_prompts(data)['words']
                self.assertIn(words,prompt)
                self.assertIn(language,prompt)
                self.assertTrue(lab.offline_strokes('words',np.full((80,80,3),40,np.uint8),data))

    def test_invalid_categories_or_words_are_rejected_before_provider_calls(self):
        with patch('backend.svg.preparation.request_line_art') as request:
            for data in ({'categories':[]},{'categories':['unknown']},{'categories':'ai'},
                         {'language':'French'},{'words':''}):
                with self.subTest(data=data),tempfile.TemporaryDirectory() as directory,self.assertRaises(ValueError):
                    lab.run_comparison(fixture(),{'api_key':'private',**data},Path(directory))
            request.assert_not_called()


class StyleHTTPTests(unittest.TestCase):
    def setUp(self):
        from backend.lab import server as local_studio
        self.studio=local_studio
        self.server=ThreadingHTTPServer(('127.0.0.1',0),local_studio.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.url=f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()

    def post(self,data,origin=None,path='/api/style-test/start'):
        request=urllib.request.Request(self.url+path,data=json.dumps(data).encode(),
            headers={'Content-Type':'application/json',**({'Origin':origin} if origin else {})})
        try:
            with urllib.request.urlopen(request) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)

    def test_style_test_website_is_served(self):
        with urllib.request.urlopen(self.url+'/style-test') as response:
            self.assertIn('Generate comparison with Gemini',response.read().decode())

    def test_development_reload_keeps_session_key_and_defers_while_preparing(self):
        with patch.object(self.studio,'STYLE_RELOAD',True), \
             patch.object(self.studio,'STYLE_RELOAD_STAMP',(-1,)), \
             patch.object(self.studio,'STYLE_SESSION_KEY','private-session-test'), \
             patch.object(self.studio.importlib,'reload',side_effect=lambda module:module) as reload:
            self.studio.style_backend()
            self.assertEqual(reload.call_count,3)
            self.assertEqual(self.studio.STYLE_SESSION_KEY,'private-session-test')
            self.studio.STYLE_RELOAD_STAMP=(-1,)
            self.studio.PREPARE.acquire()
            try:
                self.studio.style_backend()
                self.assertEqual(reload.call_count,3)
            finally:
                self.studio.PREPARE.release()

    def test_missing_key_and_foreign_origin_make_no_jobs_or_api_calls(self):
        with patch('backend.generation.gemini.configured_key',return_value=''),patch.object(self.studio.POOL,'submit') as worker:
            self.assertEqual(self.post({})[0],400)
            self.assertEqual(self.post({'api_key':'example'},'https://example.com')[0],403)
            worker.assert_not_called()

    def test_job_response_does_not_persist_or_return_the_session_key(self):
        with patch.object(self.studio.POOL,'submit') as worker:
            status,data=self.post({'api_key':'private-http-secret','image':'example'})
            try:
                self.assertEqual(status,200)
                self.assertNotIn('private-http-secret',json.dumps(data))
                self.assertNotIn('private-http-secret',json.dumps(self.studio.STYLE_JOBS[data['id']]))
                worker.assert_called_once()
            finally:
                if status==200:
                    self.studio.PREPARE.release()
                    self.studio.STYLE_JOBS.pop(data['id'],None)

    def test_test_artifacts_cannot_read_project_files(self):
        for path in ('/style-test-output/../backend/desktop/app.py',
                     '/style-test-output/'+('a'*20)+'/../../backend/desktop/app.py'):
            with self.subTest(path=path),self.assertRaises(HTTPError) as error:
                urllib.request.urlopen(self.url+path)
            self.assertEqual(error.exception.code,404)

    def test_documentation_catalog_contains_the_six_actual_generation_prompts(self):
        with urllib.request.urlopen(self.url+'/api/style-test/catalog') as response:
            value=json.load(response)
        self.assertEqual([s['id'] for s in value['styles']],list(lab.STYLE_ORDER))
        self.assertIn('Floyd',next(s for s in value['styles'] if s['id']=='dithering')['ai_prompt'])

    def test_pure_offline_http_request_does_not_require_gemini_credentials(self):
        with patch('backend.generation.gemini.configured_key',return_value=''),patch.object(self.studio.POOL,'submit') as worker:
            status,data=self.post({'categories':['offline'],'image':'example'})
            try:
                self.assertEqual(status,200)
                worker.assert_called_once()
            finally:
                if status==200:
                    self.studio.PREPARE.release()
                    self.studio.STYLE_JOBS.pop(data['id'],None)

    def test_restore_prefers_an_expanded_copy_without_modifying_the_original(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(self.studio,'STYLE_OUTPUT',Path(directory)):
            folder=Path(directory)/('a'*20);folder.mkdir()
            original=folder/'comparison.json';original.write_text('{"original":true}',encoding='utf-8')
            (folder/'comparison-expanded.json').write_text('{"expanded_without_api_calls":true}',encoding='utf-8')
            with urllib.request.urlopen(self.url+'/api/style-test/latest') as response:
                value=json.load(response)
            self.assertTrue(value['result']['expanded_without_api_calls'])
            self.assertEqual(original.read_text(encoding='utf-8'),'{"original":true}')

    def test_desktop_key_is_session_only_and_never_returned_by_status_or_clear(self):
        with patch.object(self.studio,'STYLE_SESSION_KEY',''), \
             patch('backend.generation.gemini.configured_key',return_value=''), \
             patch('tkinter.Tk') as root, \
             patch('tkinter.simpledialog.askstring',return_value='private-native-test-key') as dialog, \
             patch('pathlib.Path.write_text',side_effect=AssertionError('Credentials must not be written')):
            status,result=self.post({},path='/api/style-test/key-dialog')
            self.assertEqual(status,200)
            self.assertTrue(result['key_configured'])
            self.assertNotIn('private-native-test-key',json.dumps(result))
            self.assertEqual(dialog.call_args.kwargs['show'],'*')
            with urllib.request.urlopen(self.url+'/api/style-test/status') as response:
                health=json.load(response)
            self.assertTrue(health['session_key'])
            self.assertNotIn('private-native-test-key',json.dumps(health))
            status,result=self.post({},path='/api/style-test/clear-session-key')
            self.assertEqual(status,200)
            self.assertFalse(result['key_configured'])
            self.assertEqual(self.studio.STYLE_SESSION_KEY,'')
            root.return_value.destroy.assert_called_once()

    def test_foreign_origin_cannot_open_key_dialog_or_clear_session_credentials(self):
        with patch.object(self.studio,'enter_style_key_on_desktop') as dialog:
            for endpoint in ('/api/style-test/key-dialog','/api/style-test/clear-session-key'):
                self.assertEqual(self.post({},'https://example.com',endpoint)[0],403)
            dialog.assert_not_called()


if __name__=='__main__':
    unittest.main()
