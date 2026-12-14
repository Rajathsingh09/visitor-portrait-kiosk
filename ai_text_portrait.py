"""Compatibility entry point; implementation is in backend.generation.text_art."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("backend.generation.text_art", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("backend.generation.text_art")
