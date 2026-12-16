"""Check whether the kiosk can reach the Gemini service without a generation request."""

import threading
import time

import requests

from backend.generation.gemini import GEMINI_API_ORIGIN


class NetworkUnavailable(ValueError):
    code = "network_unavailable"


class GeminiConnection:
    def __init__(self):
        self.lock = threading.Lock()
        self.checked_at = -float("inf")
        self.available = False

    def reachable(self, *, fresh=False):
        with self.lock:
            if not fresh and time.monotonic() - self.checked_at < 4:
                return self.available
            try:
                # The service root can return 404 or 405. A response still verifies HTTPS reachability.
                with requests.head(f"{GEMINI_API_ORIGIN}/", timeout=(1.5, 1.5), allow_redirects=False) as response:
                    status = response.status_code
                    self.available = 200 <= status < 300 or status in (404, 405)
            except requests.RequestException:
                self.available = False
            self.checked_at = time.monotonic()
            return self.available
