"""Compatibility entry point; implementation is in experiments.generators.photo_qr."""
if __name__ == "__main__":
    import runpy
    runpy.run_module("experiments.generators.photo_qr", run_name="__main__")
else:
    import importlib, sys
    sys.modules[__name__] = importlib.import_module("experiments.generators.photo_qr")
