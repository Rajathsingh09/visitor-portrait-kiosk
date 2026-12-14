"""Offline local-reference rendering bridge: no AI calls or physical plots."""
import base64
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from urllib.error import HTTPError
from unittest.mock import Mock,patch

import cv2
import numpy as np

from backend.lab import server as studio


def sample():
    image=np.full((240,180,3),255,np.uint8)
    cv2.putText(image,'RAM',(10,95),cv2.FONT_HERSHEY_SIMPLEX,1.2,(0,0,0),2)
    cv2.putText(image,'JAI',(20,160),cv2.FONT_HERSHEY_SIMPLEX,1.1,(0,0,0),2)
    _,png=cv2.imencode('.png',image)
    return 'data:image/png;base64,'+base64.b64encode(png).decode()


class LocalBridgeTests(unittest.TestCase):
    def test_only_supported_lettering_styles_reach_driver(self):
        with patch.object(studio,'estimate_svg') as driver:
            with self.assertRaisesRegex(ValueError,'ASCII and Word'):
                studio.prepare_plot({'style':'halftone','image':sample()})
            driver.assert_not_called()

    def test_real_offline_simulation_uses_paths_without_any_ai(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(studio,'OUTPUT',Path(folder)), \
                patch('requests.post',side_effect=AssertionError('No remote AI')):
            result=studio.prepare_plot({'style':'words','image':sample(),'source':sample()})
            self.assertGreater(result['pen_lifts'],1)
            self.assertGreater(result['seconds'],0)
            self.assertFalse(result['ai_used']);self.assertEqual(result['api_cost_usd'],0)
            self.assertNotIn('<text',Path(result['svg']).read_text())

    def test_empty_or_dark_background_is_rejected(self):
        for value in (0,255):
            _,png=cv2.imencode('.png',np.full((80,80,3),value,np.uint8))
            data='data:image/png;base64,'+base64.b64encode(png).decode()
            with self.assertRaises(ValueError):studio.prepare_plot({'style':'ascii','image':data})

    def test_draw_requires_explicit_confirmation_and_connected_device(self):
        studio.JOBS['ready-test']={'state':'ready','result':{'svg':'unused.svg','style':'words'}}
        for data in ({'id':'ready-test'}, {'id':'ready-test','confirmed':True}):
            response=self.post('/api/draw',data)
            self.assertEqual(response[0],400)
        self.assertIn('disconnected',self.post('/api/draw',{'id':'ready-test','confirmed':True})[1]['error'])

    def setUp(self):
        self.status=patch.object(studio,'device_status',return_value={'devices':[],'drawing':False,'app':'Portrait Studio Local'});self.status.start();self.addCleanup(self.status.stop)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),studio.Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url=f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()

    def post(self,path,data,origin=None):
        request=urllib.request.Request(self.url+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json',**({'Origin':origin} if origin else {})})
        try:
            with urllib.request.urlopen(request) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)

    def test_foreign_origin_cannot_prepare_or_start(self):
        for path in ('/api/prepare','/api/draw'):
            self.assertEqual(self.post(path,{'confirmed':True},'https://example.com')[0],403)

    def test_visitor_and_project_paths_are_not_served(self):
        for path in ('/backend/desktop/app.py','/output/../../backend/desktop/app.py','/fonts/../backend/desktop/app.py'):
            with self.assertRaises(HTTPError) as error:urllib.request.urlopen(self.url+path)
            self.assertEqual(error.exception.code,404)

    def test_reference_has_no_remote_fonts_and_keeps_graphemes(self):
        text=(studio.WEB/'portrait-studio.html').read_text(encoding='utf-8')
        self.assertNotIn('fonts.googleapis.com',text)
        self.assertIn('Intl.Segmenter',text)
        self.assertIn('Prepare pen drawing',text)
        self.assertIn('gridSample(A, cols, rows)',text)
        self.assertIn('Word portrait',text)


if __name__=='__main__':unittest.main()
