"""Check cross-platform routing without opening cameras, files or the plotter."""
import unittest
from unittest.mock import patch
import cv2
from backend.desktop import platform as desktop


class DesktopPlatformTests(unittest.TestCase):
    def test_camera_uses_native_backend_then_default_on_each_target(self):
        self.assertEqual(desktop.camera_backends("darwin"), (cv2.CAP_AVFOUNDATION, cv2.CAP_ANY))
        self.assertEqual(desktop.camera_backends("linux"), (cv2.CAP_V4L2, cv2.CAP_ANY))
        self.assertEqual(desktop.camera_backends("win32"), (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY))

    def test_mac_file_path_is_passed_as_one_argument(self):
        with patch.object(desktop.os, "name", "posix"), patch.object(desktop.sys, "platform", "darwin"), patch.object(desktop.subprocess, "Popen") as process:
            desktop.open_local_path("/Users/visitor/My Portraits/one.svg")
        process.assert_called_once_with(["open", "/Users/visitor/My Portraits/one.svg"])

    def test_linux_file_path_is_passed_as_one_argument(self):
        with patch.object(desktop.os, "name", "posix"), patch.object(desktop.sys, "platform", "linux"), patch.object(desktop.subprocess, "Popen") as process:
            desktop.open_local_path("/home/visitor/My Portraits/one.svg")
        process.assert_called_once_with(["xdg-open", "/home/visitor/My Portraits/one.svg"])


if __name__ == "__main__":
    unittest.main()
