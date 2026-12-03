"""Quiet desktop launcher: preserve startup errors, never restart a drawing."""
import os
from pathlib import Path
import subprocess
import sys

os.environ["NEXTDRAW_DEPLOYED"] = "1"
from app_paths import DATA_ROOT

project = Path(__file__).resolve().parent
with (DATA_ROOT / "launcher.log").open("a", encoding="utf-8") as log:
    process = subprocess.run([sys.executable, str(project / "portrait_app.py")], cwd=project,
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
