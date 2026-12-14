"""Compatibility entry point; implementation is in backend.desktop.platform."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("backend.desktop.platform", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("backend.desktop.platform")
