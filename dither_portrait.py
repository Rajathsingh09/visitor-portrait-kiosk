"""Compatibility entry point; implementation is in experiments.generators.dithering."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("experiments.generators.dithering", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("experiments.generators.dithering")
