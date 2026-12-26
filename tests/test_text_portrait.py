"""Text geometry, Indic shaping, local routing and style-specific plot limits."""
import json
from pathlib import Path
import queue
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from backend.svg import portrait as portrait_core
from backend.desktop.app import PortraitApp
from backend.svg.text import DEFAULT_WORDS, clean_words, word_paths, generate_text, paths_svg, fill_words


class TextPortraitTests(unittest.TestCase):
    def test_three_scripts_have_real_nonempty_finite_strokes(self):
        for language,words in DEFAULT_WORDS.items():
            clean,tokens = clean_words(words,language)
            self.assertEqual(clean,words)
            for token in tokens:
                paths,width,density = word_paths(token,language)
                self.assertTrue(paths); self.assertGreater(width,0); self.assertGreater(density,0)
                self.assertTrue(all(np.isfinite(p).all() for p in paths))
                self.assertLess(max(float(p[:,1].max()) for p in paths),1.05)

    def test_blank_unsupported_language_emoji_and_controls_are_rejected(self):
        for text,lang in [('', 'Hindi'), ('hello','Unknown'), ('hello😀','English'), ('A\x00B','English')]:
            with self.assertRaises(ValueError): clean_words(text,lang)

    def test_punctuation_is_not_enlarged_to_letter_height(self):
        dot,_,_=word_paths('.')
        letter,_,_=word_paths('M')
        self.assertLess(np.ptp(np.vstack(dot)[:,1]),np.ptp(np.vstack(letter)[:,1])*.25)

    def test_no_svg_text_fonts_or_raw_xml_in_paths(self):
        xml=paths_svg([np.array([[30,30],[40,40]])],'<hello & राम>')
        tree=ET.fromstring(xml)
        self.assertEqual(tree.find('{http://www.w3.org/2000/svg}title').text,'<hello & राम>')
        self.assertNotIn('<text',xml)
        self.assertEqual(len(tree.findall('.//{http://www.w3.org/2000/svg}path')),1)

    def test_word_tone_changes_density_without_changing_letter_size(self):
        light,light_meta=fill_words(np.full((200,160),.2),100,140,['Ram'],'English',4)
        dark,dark_meta=fill_words(np.full((200,160),.8),100,140,['Ram'],'English',4)
        self.assertGreater(dark_meta['word_count'],light_meta['word_count']*3)
        self.assertTrue(dark_meta['constant_letter_size'])
        np.testing.assert_allclose(np.diff(light[0],axis=0),np.diff(dark[0],axis=0),atol=1e-10)

    def test_new_styles_can_exceed_two_minutes_and_preserve_source(self):
        photo=np.full((100,80,3),210,np.uint8)
        cv2.ellipse(photo,(40,50),(23,38),0,0,360,(35,35,35),-1)
        with tempfile.TemporaryDirectory() as folder, patch.object(portrait_core,'OUTPUT',Path(folder)), \
                patch.object(portrait_core,'estimate_svg',return_value={'seconds':600,'pen_lifts':100,'distance_m':1}):
            for style in ('ascii','word_portrait'):
                result=generate_text(photo,photo,lambda _:None,style=style,words=DEFAULT_WORDS['Kannada'],language='Kannada',detail='Coarse')
                self.assertEqual(result['seconds'],600)
                self.assertIsNone(result['time_limit_seconds'])
                self.assertEqual(result['api_cost_usd'],0)
                np.testing.assert_array_equal(cv2.imread(result['photo']),photo)
                tree=ET.parse(result['svg'])
                self.assertGreater(len(tree.findall('.//{http://www.w3.org/2000/svg}path')),1)

    def test_empty_image_preserves_previous_portrait(self):
        photo=np.full((100,80,3),255,np.uint8)
        with tempfile.TemporaryDirectory() as folder, patch.object(portrait_core,'OUTPUT',Path(folder)):
            latest=Path(folder)/'latest.json'; latest.write_text('{"previous":true}')
            with self.assertRaisesRegex(ValueError,'No text strokes'):
                generate_text(photo,photo,lambda _:None)
            self.assertEqual(json.loads(latest.read_text()),{'previous':True})

    def test_contour_words_have_real_paths_for_each_language(self):
        photo=np.full((200,160,3),255,np.uint8)
        cv2.ellipse(photo,(80,100),(55,85),0,0,360,(0,0,0),3)
        with tempfile.TemporaryDirectory() as folder, patch.object(portrait_core,'OUTPUT',Path(folder)), \
                patch.object(portrait_core,'estimate_svg',return_value={'seconds':300,'pen_lifts':50,'distance_m':1}):
            for language,words in DEFAULT_WORDS.items():
                result=generate_text(photo,photo,lambda _:None,style='word_portrait',words=words,language=language,layout='Follow contours')
                self.assertGreater(result['word_count'],0)
                self.assertEqual(result['text_layout'],'Follow contours')

    def test_whole_image_does_not_require_detectable_faces(self):
        engine=portrait_core.PortraitEngine.__new__(portrait_core.PortraitEngine)
        engine.detect_face_points=Mock(side_effect=AssertionError('No face detection for uploaded artwork'))
        photo=np.full((10,10,3),200,np.uint8)
        with patch('backend.svg.text.generate_text',return_value={'ok':True}) as generate:
            self.assertEqual(engine.generate_text(photo,scope='Whole image'),{'ok':True})
            np.testing.assert_array_equal(generate.call_args.args[1],photo)
        engine.detect_face_points.assert_not_called()

    def test_word_generation_is_local_and_never_auto_draws(self):
        app=PortraitApp.__new__(PortraitApp)
        for name,value in [('drawing_style','Words'),('generation_mode','AI photo to one-line art'),
                           ('ai_provider','Gemini'),('subject_mode','Group portrait (up to 4)'),
                           ('text_words',DEFAULT_WORDS['Hindi']),('text_language','Hindi'),
                           ('text_scope','Whole image'),('text_layout','Follow contours'),('text_detail','Coarse')]:
            variable=Mock(); variable.get.return_value=value; setattr(app,name,variable)
        app.require_api_key=Mock(side_effect=AssertionError('No API dependency'))
        app.set_phase=Mock(); app.update_controls=Mock(); app.status=Mock(); app.events=queue.Queue(); app.engine=Mock()
        app.engine.generate_text.return_value={'mode':'local'}
        photo=np.zeros((10,10,3),np.uint8)
        with patch('backend.desktop.app.threading.Thread') as worker, patch('backend.desktop.app.record_event'):
            worker.return_value.start.side_effect=lambda:worker.call_args.kwargs['target']()
            app.start_generation(photo,auto_draw=True)
        self.assertFalse(app.auto_draw_pending)
        app.engine.generate_ai.assert_not_called()
        self.assertEqual(app.engine.generate_text.call_args.kwargs['subject_mode'],'group')
        self.assertEqual(app.engine.generate_text.call_args.kwargs['language'],'Hindi')

    def test_long_text_reaches_driver_but_long_line_art_stays_blocked(self):
        xml=paths_svg([np.array([[30,30],[40,40]])],'Text')
        with tempfile.TemporaryDirectory() as folder:
            svg=Path(folder)/'text.svg'; svg.write_text(xml)
            driver=Mock(); driver.plot_run.return_value=xml; driver.pen_lifts=3
            driver.distance_pendown=1; driver.distance_total=2
            with patch.object(portrait_core,'estimate_svg',return_value={'seconds':900,'pen_lifts':3}), \
                    patch.object(portrait_core,'nextdraw_job',return_value=driver):
                for style in ('line_art','floyd_steinberg'):
                    with self.assertRaisesRegex(ValueError,'time budget'): portrait_core.draw_svg(svg,style)
                driver.plot_run.assert_not_called()
                with patch("backend.svg.portrait.notify_completion"):
                    portrait_core.draw_svg(svg,'word_portrait')
                driver.plot_run.assert_called_once_with(True)


if __name__=='__main__': unittest.main()
