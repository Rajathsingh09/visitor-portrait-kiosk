"""Direct AI lettering transport and vectorisation; no live API or machine."""
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from backend.generation import gemini as ai_portrait
from backend.svg import portrait as portrait_core
from backend.generation.text_art import text_art_prompt,prepare_ai_art
from backend.desktop.app import PortraitApp
from backend.svg.text import DEFAULT_WORDS


def artwork():
    image=np.full((160,200,3),255,np.uint8)
    cv2.putText(image,'Ram',(12,70),cv2.FONT_HERSHEY_SIMPLEX,1.4,(0,0,0),2)
    cv2.putText(image,'Jai',(30,125),cv2.FONT_HERSHEY_SIMPLEX,1.2,(0,0,0),2)
    return image


class AITextTests(unittest.TestCase):
    def test_prompt_requests_finished_letters_in_all_three_scripts(self):
        for language,words in DEFAULT_WORDS.items():
            prompt=text_art_prompt(words=words,language=language)
            self.assertIn(words,prompt)
            self.assertIn('FINISHED',prompt)
            self.assertIn('constant fine stroke width',prompt)
            self.assertNotIn('one continuous stroke is required',prompt)
        self.assertIn('EVERY visible person',text_art_prompt(words='Ram',subject_mode='group',face_count=2))
        self.assertIn('illustrated figures',text_art_prompt(words='Ram',scope='Whole image'))

    def test_direct_art_uses_same_svg_paths_and_no_font_layout(self):
        art=artwork()
        with tempfile.TemporaryDirectory() as folder,patch.object(portrait_core,'OUTPUT',Path(folder)), \
                patch.object(portrait_core,'estimate_svg',return_value={'seconds':900,'pen_lifts':12,'distance_m':1}):
            result=prepare_ai_art(art,art,lambda _:None,words='Jai Shri Ram',provider='Gemini',
                                  usage={'estimated_usd':.1,'estimated_inr':9.2},prompt='finished words')
            self.assertEqual(result['text_engine'],'AI finished artwork')
            self.assertFalse(result['words_verified'])
            self.assertEqual(result['seconds'],900)
            self.assertEqual(result['api_cost_usd'],.1)
            self.assertIsNone(result['time_limit_seconds'])
            self.assertTrue(Path(result['ai_image']).exists())
            tree=ET.parse(result['svg'])
            self.assertGreater(len(tree.findall('.//{http://www.w3.org/2000/svg}path')),1)
            self.assertEqual(len(tree.findall('.//{http://www.w3.org/2000/svg}text')),0)

    def test_word_contours_request_white_space_without_contradictory_shadow_fill(self):
        for language,words in DEFAULT_WORDS.items():
            prompt=text_art_prompt(words=words,language=language,layout='Follow contours')
            self.assertIn(words,prompt)
            self.assertIn('readable words themselves follow',prompt)
            self.assertIn('Leave most of the forehead, cheeks',prompt)
            self.assertIn('Do not fill shadows with text',prompt)
            self.assertNotIn('Dark areas are densely packed letters',prompt)
        # Existing tone-fill and ASCII recipes remain available.
        self.assertIn('Dark areas are densely packed letters',text_art_prompt(words='CR7'))
        self.assertIn('one character per grid cell',text_art_prompt(style='ascii'))

    def test_empty_or_filled_ai_art_is_rejected_before_driver(self):
        for value in (0,255):
            with patch.object(portrait_core,'estimate_svg') as driver:
                with self.assertRaises(ValueError):prepare_ai_art(artwork(),np.full((100,100,3),value,np.uint8))
                driver.assert_not_called()

    def test_gemini_receives_text_prompt_without_continuous_line_override(self):
        art=artwork(); ok,png=cv2.imencode('.png',art)
        response=Mock(status_code=200)
        response.json.return_value={'candidates':[{'content':{'parts':[{'inlineData':{'data':base64.b64encode(png).decode()}}]}}]}
        prompt=text_art_prompt(words=DEFAULT_WORDS['Kannada'],language='Kannada')
        with patch.object(ai_portrait.requests,'post',return_value=response) as post:
            image,_=ai_portrait.request_line_art(art,'private-test-key',lambda _:None,provider='Gemini',prompt_override=prompt)
        body=post.call_args.kwargs['json']
        self.assertEqual(body['systemInstruction']['parts'][0]['text'],prompt)
        self.assertNotIn('continuous contour',body['contents'][0]['parts'][0]['text'])
        self.assertEqual(image.shape,art.shape)

    def test_ai_engine_never_silently_falls_back_to_local_letters(self):
        engine=portrait_core.PortraitEngine.__new__(portrait_core.PortraitEngine)
        engine.generate_text=Mock()
        with patch('backend.generation.gemini.request_line_art',side_effect=ValueError('API unavailable')):
            with self.assertRaisesRegex(ValueError,'API unavailable'):
                engine.generate_ai_text(artwork(),'private-test-key',lambda _:None,scope='Whole image',words='Ram')
        engine.generate_text.assert_not_called()

    def test_ai_text_requires_api_but_local_text_does_not(self):
        app=PortraitApp.__new__(PortraitApp)
        for name,value in [('drawing_style','Words'),('text_art_engine','AI finished artwork'),('generation_mode','Local quick portrait')]:
            variable=Mock();variable.get.return_value=value;setattr(app,name,variable)
        self.assertTrue(app.needs_api())
        app.text_art_engine.get.return_value='Local letters'
        self.assertFalse(app.needs_api())


if __name__=='__main__':unittest.main()
