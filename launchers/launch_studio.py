"""Quiet desktop launcher: preserve startup errors, never restart a drawing."""
import os
import subprocess
import sys

os.environ["NEXTDRAW_DEPLOYED"] = "1"
from backend.config.paths import DATA_ROOT, PROJECT_ROOT

with (DATA_ROOT / "launcher.log").open("a", encoding="utf-8") as log:
    process = subprocess.run([sys.executable, "-m", "launchers.portrait_app"], cwd=PROJECT_ROOT,
                             env=os.environ.copy(), stdout=log, stderr=log)
if process.returncode:
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Portrait Studio could not start",
                         f"See {DATA_ROOT / 'launcher.log'} for the startup error.", parent=root)
    root.destroy()
sys.exit(process.returncode)
