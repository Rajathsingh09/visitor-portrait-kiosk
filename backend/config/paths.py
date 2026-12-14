"""Keep resources and visitor data separate on deployed desktop devices."""
import os
from pathlib import Path
import sys
from .environment import PROJECT_ROOT, project_path

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT))
INSTALL_ROOT = Path(sys.executable).resolve().parent if FROZEN else BUNDLE_ROOT
if sys.platform == "darwin":
    DEFAULT_DATA = Path.home() / "Library/Application Support/NextDrawPortraitStudio"
elif os.name == "nt":
    DEFAULT_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "NextDrawPortraitStudio"
else:
    DEFAULT_DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "nextdraw-portrait-studio"
DATA_ROOT = project_path(os.environ.get('NEXTDRAW_DATA_DIR'), 'data') if os.environ.get('NEXTDRAW_DATA_DIR') else (
    DEFAULT_DATA if FROZEN or os.environ.get("NEXTDRAW_DEPLOYED") == "1" else PROJECT_ROOT / 'data')
DATA_ROOT.mkdir(parents=True, exist_ok=True)


def resource(name):
    """Allow an editable prompt beside the executable, with a bundled default."""
    aliases = {
        'fonts': 'assets/fonts', 'web': 'frontend/style-lab', 'studio.ico': 'assets/icons/studio.ico',
        'approved-word-portrait.json': 'backend/prompts/styles/words.json',
        'approved-crosshatching.json': 'backend/prompts/locks/crosshatching-reference.json',
        'HOW TO USE.txt': 'docs/HOW TO USE.txt', 'DEPLOYMENT.txt': 'docs/DEPLOYMENT.txt',
        'contour-drawing-guide.txt': 'docs/contour-drawing-guide.txt',
        'contour-reference-examples.svg': 'docs/references/contour-reference-examples.svg',
    }
    relative = aliases.get(name, name)
    override = INSTALL_ROOT / relative
    return override if override.exists() else BUNDLE_ROOT / relative
