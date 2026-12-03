"""Keep resources and visitor data separate on deployed desktop devices."""
import os
from pathlib import Path
import sys

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
INSTALL_ROOT = Path(sys.executable).resolve().parent if FROZEN else BUNDLE_ROOT
if sys.platform == "darwin":
    DEFAULT_DATA = Path.home() / "Library/Application Support/NextDrawPortraitStudio"
elif os.name == "nt":
    DEFAULT_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NextDrawPortraitStudio"
else:
    DEFAULT_DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "nextdraw-portrait-studio"
DATA_ROOT = Path(os.environ["NEXTDRAW_DATA_DIR"]).expanduser() if os.environ.get("NEXTDRAW_DATA_DIR") else (
    DEFAULT_DATA if FROZEN or os.environ.get("NEXTDRAW_DEPLOYED") == "1" else BUNDLE_ROOT)
DATA_ROOT.mkdir(parents=True, exist_ok=True)


def resource(name):
    """Allow an editable prompt beside the executable, with a bundled default."""
    override = INSTALL_ROOT / name
    return override if override.exists() else BUNDLE_ROOT / name
