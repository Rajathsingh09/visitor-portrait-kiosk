import queue
import threading
import time
import unittest
from unittest.mock import MagicMock,patch

import numpy as np
from backend.desktop.app import PortraitApp,usable_camera_frame


class CameraRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.frame=np.zeros((64,64,3),dtype=np.uint8)
        self.frame[:32]=150
        self.app=PortraitApp.__new__(PortraitApp)
        self.app.running=True;self.app.busy=False
        self.app.frame=None;self.app.frame_time=0
        self.app.frame_lock=threading.Lock();self.app.camera_reconnect=threading.Event()
        self.app.events=queue.Queue()

    def test_black_frames_are_not_accepted_as_photos(self):
        self.assertFalse(usable_camera_frame(np.zeros((64,64,3),dtype=np.uint8)))
        self.assertFalse(usable_camera_frame(None))
        self.assertTrue(usable_camera_frame(self.frame))

    def test_black_camera_is_released_before_trying_another_backend(self):
        black=MagicMock();black.read.return_value=(True,np.zeros_like(self.frame))
        good=MagicMock();count=0
        def read():
            nonlocal count
            count+=1
            if count>1:self.app.running=False
            return True,self.frame.copy()
        good.read.side_effect=read
        def factory(index,backend):
            if backend==2:black.release.assert_called_once()
            return black if backend==1 else good
        with patch('backend.desktop.app.camera_backends',return_value=(1,2)),patch('backend.desktop.app.cv2.VideoCapture',side_effect=factory),patch('backend.desktop.app.time.sleep'):
            self.app.camera_loop()
        good.release.assert_called_once()
        self.assertIn(('camera','Camera ready'),list(self.app.events.queue))

    def test_failed_reads_reopen_the_camera_and_release_both_handles(self):
        first=MagicMock();first.read.side_effect=[(True,self.frame)]+[(False,None)]*8
        second=MagicMock();count=0
        def read():
            nonlocal count
            count+=1
            if count>1:self.app.running=False
            return True,self.frame.copy()
        second.read.side_effect=read
        with patch('backend.desktop.app.camera_backends',return_value=(1,)),patch('backend.desktop.app.cv2.VideoCapture',side_effect=[first,second]),patch('backend.desktop.app.time.sleep'),patch.object(self.app.camera_reconnect,'wait'):
            self.app.camera_loop()
        first.release.assert_called_once();second.release.assert_called_once()
        self.assertEqual(list(self.app.events.queue).count(('camera','Camera ready')),2)

    def test_stale_frames_cannot_enable_capture(self):
        self.app.frame=self.frame;self.app.frame_time=time.monotonic()-3
        self.assertFalse(self.app.camera_ready())
        self.app.frame_time=time.monotonic()
        self.assertTrue(self.app.camera_ready())


if __name__=='__main__':unittest.main()
