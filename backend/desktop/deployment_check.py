"""Exercise bundled models, native libraries and offline plot simulation."""
import ssl
import tempfile
from pathlib import Path
import traceback
import platform
from importlib.metadata import version


def check_installation():
    try:
        import tkinter as tk
        import cv2
        import numpy as np
        import certifi
        from PIL import ImageTk
        from backend.svg.portrait import PortraitEngine, estimate_svg, svg_text
        from backend.generation.gemini import drawing_prompt, trace_centerlines
        from experiments.generators.dithering import floyd_steinberg
        from backend.svg.text import DEFAULT_WORDS, word_paths
        drawing_prompt()
        ssl.create_default_context(cafile=certifi.where())
        root = tk.Tk()
        root.withdraw()
        root.destroy()
        engine = PortraitEngine(lambda text: None)
        engine.face.close()
        engine.hair.close()
        art = np.full((128, 128, 3), 255, np.uint8)
        cv2.ellipse(art, (64, 64), (30, 48), 0, 0, 360, (0, 0, 0), 2)
        assert trace_centerlines(art), "Centerline tracing failed"
        assert int(floyd_steinberg(np.full((8, 8), 0.5)).sum()) == 32
        for language, words in DEFAULT_WORDS.items():
            assert word_paths(words, language)[0], f'{language} font shaping failed'
        with tempfile.TemporaryDirectory() as folder:
            svg = Path(folder) / "offline-check.svg"
            svg.write_text(svg_text(np.array([[100., 70.], [120., 90.], [100., 110.]])), encoding="utf-8")
            estimate = estimate_svg(svg)
            assert estimate["pen_lifts"] == 1, estimate
        return {"ok": True, "models": "face and hair loaded", "camera": "not opened",
                "plotter": "offline simulation only", "network": "not used", "estimate": estimate,
                "system": platform.system(), "machine": platform.machine(), "python": platform.python_version(),
                "text_languages": list(DEFAULT_WORDS),
                "packages": {p: version(p) for p in ("mediapipe", "opencv-contrib-python", "nextdraw-api", "uharfbuzz", "fonttools")}}
    except Exception:
        return {"ok": False, "error": traceback.format_exc()}
