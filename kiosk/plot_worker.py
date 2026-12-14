"""Compatibility entry point; implementation is in backend.plotter.worker."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("backend.plotter.worker", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("backend.plotter.worker")
