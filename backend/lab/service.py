"""Style Lab entry points. The kiosk imports shared rendering, never this module."""
from backend.svg.preparation import run_comparison, load_saved_comparison, extend_saved_comparison

__all__ = ['run_comparison', 'load_saved_comparison', 'extend_saved_comparison']
