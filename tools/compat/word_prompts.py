"""Compatibility entry point; implementation is in backend.prompts.words."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("backend.prompts.words", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("backend.prompts.words")
