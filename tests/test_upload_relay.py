"""Runs the phone upload relay's Node tests (loopback only, no dependencies) as part of the Python suite."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "frontend" / "upload-server" / "relay.test.mjs"


@unittest.skipIf(shutil.which("node") is None, "Node.js is not installed")
class UploadRelayTests(unittest.TestCase):
    def test_relay_node_suite(self):
        result = subprocess.run(["node", "--test", str(TESTS)], cwd=ROOT, capture_output=True, text=True,
                                timeout=180, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-2000:])



class RelaySecretIsolationTests(unittest.TestCase):
    """run.py hands the kiosk token only to the relay, even when it sits in the project .env."""

    def test_token_in_project_env_never_reaches_the_api_or_next(self):
        from backend.config.environment import load_env
        from backend.server.run import child_environment
        with tempfile.TemporaryDirectory() as folder:
            dotenv = Path(folder) / ".env"
            dotenv.write_text("RELAY_KIOSK_TOKEN=" + "t" * 40 + "\nRELAY_KIOSK_TOKEN_FILE=/secret/token\nGEMINI_API_KEY=g\n", encoding="utf-8")
            parent = {}
            load_env(dotenv, parent)  # what run.py itself sees
            api = child_environment(parent, python=True, relay=False)
            relay = child_environment(parent, python=False, relay=True)
            web = child_environment(parent, python=False, relay=False)
            load_env(dotenv, api)  # the API process re-reads .env at import (setdefault)
            self.assertEqual((api["RELAY_KIOSK_TOKEN"], api["RELAY_KIOSK_TOKEN_FILE"]), ("", ""))
            self.assertEqual(api["GEMINI_API_KEY"], "g")
            self.assertEqual((web["RELAY_KIOSK_TOKEN"], web["RELAY_KIOSK_TOKEN_FILE"]), ("", ""))
            self.assertNotIn("GEMINI_API_KEY", web)
            self.assertEqual(relay["RELAY_KIOSK_TOKEN"], "t" * 40)
            self.assertNotIn("GEMINI_API_KEY", relay)


if __name__ == "__main__":
    unittest.main()
