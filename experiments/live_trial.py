"""Ask for a session-only Gemini key, then serve the local live kiosk."""
import os

import uvicorn

from backend.generation.gemini import configured_key


def main():
    if not configured_key("Gemini"):
        import tkinter as tk
        from tkinter import simpledialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            key = simpledialog.askstring("Visitor Kiosk · Gemini setup",
                                         "Paste your Gemini API key for this live trial.",
                                         show="*", parent=root)
        finally:
            root.destroy()
        if not key or not key.strip():
            return
        os.environ["GEMINI_API_KEY"] = key.strip()
    os.environ["KIOSK_GENERATION"] = "gemini"
    os.environ["KIOSK_PLOTTING"] = "live"
    uvicorn.run("kiosk.api:app", host="127.0.0.1", port=8792, access_log=False)


if __name__ == "__main__":
    main()
