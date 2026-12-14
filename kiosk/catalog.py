"""Compatibility entry point; implementation is in backend.styles.gallery."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("backend.styles.gallery", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("backend.styles.gallery")
