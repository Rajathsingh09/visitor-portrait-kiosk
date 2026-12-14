"""Compatibility launcher for tools.release."""
if __name__ == "__main__":
    from tools.release import build_release
    build_release()
else:
    import importlib,sys
    sys.modules[__name__] = importlib.import_module("tools.release")
