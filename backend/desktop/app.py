"""Webcam -> AI continuous-line portrait -> SVG -> NextDraw, with a local option."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import traceback
import unicodedata

import cv2
from PIL import Image, ImageTk, ImageChops, ImageOps
from backend.svg.portrait import ROOT, OUTPUT, PortraitEngine, draw_svg, LIMIT_SECONDS
from backend.generation.gemini import configured_key
from backend.server.events import record_event
from backend.config.paths import resource
from backend.desktop.platform import FONT_FAMILY, camera_backends, open_local_path, open_in_inkscape


def usable_camera_frame(frame):
    if frame is None or frame.ndim != 3 or not frame.size:
        return False
    pixels = frame[::16, ::16, :3]
    return int(pixels.max()) >= 8 and int(pixels.max()) - int(pixels.min()) >= 3


class PortraitApp:
    def __init__(self, session=None):
        session = session or {}
        self.root = tk.Tk()
        self.root.title("NextDraw Portrait Studio")
        icon = resource("studio.ico")
        if os.name == "nt" and icon.exists():
            self.root.iconbitmap(str(icon))
        self.root.geometry("1280x820")
        self.root.minsize(950, 680)
        self.root.configure(bg="#f3f2ee")
        self.configure_styles()
        self.events = queue.Queue()
        self.frame = None
        self.frame_lock = threading.Lock()
        self.frame_time = 0.0
        self.camera_reconnect = threading.Event()
        self.running = True
        self.busy = False
        self.auto_draw_pending = False
        self.phase = "starting"
        self.draw_started = None
        self.session_cost_usd = 0.0
        self.session_cost_inr = 0.0
        self.last_ui_error = None
        self.engine = None
        self.result = None
        provider = session.get("provider", "Gemini")
        if provider not in ("Gemini", "OpenAI"):
            provider = "Gemini"
        self.ai_provider = tk.StringVar(value=provider)
        self.api_keys = {name: configured_key(name) for name in ("Gemini", "OpenAI")}
        if session.get("api_key"):
            self.api_keys[provider] = str(session["api_key"])
        self.api_key = self.api_keys[provider]
        self.generation_mode = tk.StringVar(value="AI photo to one-line art")
        self.subject_mode = tk.StringVar(value=session.get("subject_mode", "Single visitor"))
        self.drawing_style = tk.StringVar(value=session.get("drawing_style", "Line art"))
        self.text_language = tk.StringVar(value="English")
        self.text_words = tk.StringVar(value="Jai Shri Ram")
        self.text_scope = tk.StringVar(value="Face only")
        self.text_layout = tk.StringVar(value="Tone fill")
        self.text_detail = tk.StringVar(value="Standard")
        self.text_art_engine = tk.StringVar(value="Local letters")
        self.text_hint = tk.StringVar(value="Local processing · No AI calls · ₹0 API cost")
        self.preview_source = None
        self.camera_status = "Starting camera..."
        self.status = tk.StringVar(value="Loading local face models and starting webcam...")
        self.metrics = tk.StringVar(value="One continuous line · Under 2 minutes of drawing")
        self.countdown_text = tk.StringVar(value="")
        self.stage_text = tk.StringVar(value="Starting camera and portrait models...")
        self.cost_text = tk.StringVar(value="About ₹6.3 per AI portrait · Estimated, before tax")
        self.badge_text = tk.StringVar(value="STARTING")
        self.build_interface()
        self.build_settings()
        self.change_style()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.report_callback_exception = self.callback_error
        record_event("app_started", pid=os.getpid(), provider=provider, version="studio-1.3-ai-text-art")
        threading.Thread(target=self.camera_loop, daemon=True).start()
        threading.Thread(target=self.load_engine, daemon=True).start()
        latest = OUTPUT / "latest.json"
        if latest.exists():
            try:
                self.events.put(("restore", json.loads(latest.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                pass
        self.root.after(40, self.tick)
        self.root.after(150, self.maximize_window)

    def maximize_window(self):
        try:
            if sys.platform in ("win32", "darwin"):
                self.root.state("zoomed")
            else:
                self.root.attributes("-zoomed", True)
        except tk.TclError:
            self.root.geometry(f"{self.root.winfo_screenwidth()}x{max(680, self.root.winfo_screenheight()-80)}+0+0")

    def configure_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f2ee")
        style.configure("TLabel", background="#f3f2ee", foreground="#20312d", font=(FONT_FAMILY, 11))
        style.configure("Muted.TLabel", foreground="#69736e", font=(FONT_FAMILY, 10))
        style.configure("Eyebrow.TLabel", foreground="#69736e", font=(FONT_FAMILY, 9, "bold"))
        style.configure("Title.TLabel", font=(FONT_FAMILY, 26, "bold"))
        style.configure("Stage.TLabel", font=(FONT_FAMILY, 13, "bold"))
        style.configure("TButton", font=(FONT_FAMILY, 11), padding=(16, 10),
                        background="#ffffff", foreground="#20312d", borderwidth=1)
        style.map("TButton", background=[("active", "#e9eae5")])
        style.configure("Primary.TButton", font=(FONT_FAMILY, 13, "bold"), padding=(26, 13),
                        background="#235b48", foreground="white", borderwidth=0)
        style.map("Primary.TButton", background=[("disabled", "#a7b7af"), ("active", "#184734")],
                  foreground=[("disabled", "#f1f5f2")])
        style.configure("TCombobox", padding=(10, 9), arrowsize=16, font=(FONT_FAMILY, 11),
                        fieldbackground="white", background="white", foreground="#20312d")
        style.map("TCombobox", fieldbackground=[("readonly", "white")],
                  selectbackground=[("readonly", "white")], selectforeground=[("readonly", "#20312d")])
        style.configure("Studio.Horizontal.TProgressbar", background="#235b48", troughcolor="#dedfd8",
                        borderwidth=0, thickness=5)

    def build_interface(self):
        outer = ttk.Frame(self.root, padding=(26, 20, 26, 14))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        titles = ttk.Frame(header)
        titles.pack(side="left")
        ttk.Label(titles, text="NEXTDRAW 8511  /  PORTRAIT EXPERIMENTS", style="Eyebrow.TLabel").pack(anchor="w")
        ttk.Label(titles, text="Portrait Studio", style="Title.TLabel").pack(anchor="w", pady=(2, 0))
        ttk.Label(titles, text="From a photo to a portrait on paper.", style="Muted.TLabel").pack(anchor="w")
        self.badge = tk.Label(header, textvariable=self.badge_text, bg="#e2e9e2", fg="#235b48",
                              font=(FONT_FAMILY, 9, "bold"), padx=16, pady=8)
        self.badge.pack(side="right", anchor="n", pady=8)

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill="x", pady=(20, 18))
        ttk.Label(toolbar, text="Portrait for", style="Muted.TLabel").pack(side="left", padx=(0, 10))
        self.subject_picker = ttk.Combobox(toolbar, textvariable=self.subject_mode,
                                          values=("Single visitor", "Group portrait (up to 4)"),
                                          state="readonly", width=20, font=(FONT_FAMILY, 11))
        self.subject_picker.pack(side="left")
        ttk.Label(toolbar, text="Style", style="Muted.TLabel").pack(side="left", padx=(14, 8))
        self.style_picker = ttk.Combobox(toolbar, textvariable=self.drawing_style,
                                        values=("Line art", "Dithering", "ASCII", "Words"), state="readonly", width=14,
                                        font=(FONT_FAMILY, 11))
        self.style_picker.pack(side="left")
        self.style_picker.bind("<<ComboboxSelected>>", self.change_style)
        self.capture_button = ttk.Button(toolbar, text="Capture & Draw  →", style="Primary.TButton",
                                          command=self.capture_and_draw, state="disabled")
        self.capture_button.pack(side="left", padx=14)
        self.settings_button = ttk.Button(toolbar, text="Settings & tools", command=self.show_settings)
        self.settings_button.pack(side="right")

        self.text_panel = ttk.Frame(outer)
        self.text_panel.pack(fill="x", pady=(0, 14))
        ttk.Label(self.text_panel, text="Language", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.language_picker = ttk.Combobox(self.text_panel, textvariable=self.text_language,
                                           values=("English", "Hindi", "Kannada"), state="readonly", width=12)
        self.language_picker.grid(row=1, column=0, padx=(0, 12), pady=(4, 8))
        self.language_picker.bind("<<ComboboxSelected>>", self.change_text_language)
        ttk.Label(self.text_panel, text="Your words (Words style)", style="Muted.TLabel").grid(row=0, column=1, sticky="w")
        self.words_entry = ttk.Entry(self.text_panel, textvariable=self.text_words, width=32,
                                      font=("Nirmala UI" if os.name == "nt" else FONT_FAMILY, 12))
        self.words_entry.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=(4, 8))
        self.text_panel.columnconfigure(1, weight=1)
        for col, label, variable, values, attr in (
                (2, "Image area", self.text_scope, ("Face only", "Whole image"), "scope_picker"),
                (3, "Word layout", self.text_layout, ("Tone fill", "Follow contours"), "layout_picker"),
                (4, "Detail", self.text_detail, ("Coarse", "Standard", "Fine"), "detail_picker")):
            ttk.Label(self.text_panel, text=label, style="Muted.TLabel").grid(row=0, column=col, sticky="w")
            picker = ttk.Combobox(self.text_panel, textvariable=variable, values=values, state="readonly", width=15)
            picker.grid(row=1, column=col, padx=(0, 12), pady=(4, 8)); setattr(self, attr, picker)
        ttk.Label(self.text_panel, text="Generate with", style="Muted.TLabel").grid(row=2, column=0, sticky="w")
        self.text_engine_picker = ttk.Combobox(self.text_panel, textvariable=self.text_art_engine,
                                               values=("Local letters", "AI finished artwork"), state="readonly", width=24)
        self.text_engine_picker.grid(row=2, column=1, sticky="w", pady=(0, 10))
        actions = ttk.Frame(self.text_panel); actions.grid(row=3, column=0, columnspan=5, sticky="ew")
        self.text_preview_button = ttk.Button(actions, text="Preview saved photo", command=self.improve_ai)
        self.text_preview_button.pack(side="left")
        self.text_draw_button = ttk.Button(actions, text="Draw preview", command=self.draw)
        self.text_draw_button.pack(side="left", padx=8)
        ttk.Label(actions, textvariable=self.text_hint, style="Muted.TLabel", wraplength=420).pack(side="left", padx=8)
        self.text_panel.pack_forget()
        for variable in (self.text_language, self.text_words, self.text_scope, self.text_layout, self.text_detail):
            variable.trace_add("write", lambda *_: self.update_controls())
        self.text_art_engine.trace_add("write", lambda *_: self.change_style())

        previews = ttk.Frame(outer)
        previews.pack(fill="both", expand=True)
        previews.columnconfigure(0, weight=1, uniform="preview")
        previews.columnconfigure(1, weight=1, uniform="preview")
        previews.rowconfigure(1, weight=1)
        ttk.Label(previews, text="01  /  LIVE CAMERA", style="Eyebrow.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 10))
        ttk.Label(previews, text="02  /  DRAWING PREVIEW", style="Eyebrow.TLabel").grid(row=0, column=1, sticky="w", padx=(18, 0), pady=(0, 10))
        self.camera_canvas = tk.Canvas(previews, bg="#1c2825", highlightthickness=0, height=160)
        self.camera_canvas.grid(row=1, column=0, sticky="nsew")
        self.art_canvas = tk.Canvas(previews, bg="white", highlightthickness=1, highlightbackground="#e0e3dc", height=160)
        self.art_canvas.grid(row=1, column=1, sticky="nsew", padx=(18, 0))
        self.art_canvas.bind("<Configure>", lambda event: self.show_art())
        ttk.Label(previews, text="Face the camera. Capture begins after a 5-second countdown.",
                  style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=(9, 0))
        ttk.Label(previews, text="Preview enlarged to show the linework.",
                  style="Muted.TLabel").grid(row=2, column=1, sticky="w", padx=(18, 0), pady=(9, 0))

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(16, 0))
        ttk.Label(footer, textvariable=self.countdown_text, font=(FONT_FAMILY, 15, "bold"),
                  foreground="#235b48").pack(anchor="w")
        ttk.Label(footer, textvariable=self.stage_text, style="Stage.TLabel").pack(anchor="w", pady=(0, 7))
        self.progress = ttk.Progressbar(footer, style="Studio.Horizontal.TProgressbar", mode="indeterminate")
        self.progress.pack(fill="x")
        self.status_label = ttk.Label(footer, textvariable=self.status, style="Muted.TLabel", wraplength=1000)
        self.status_label.pack(anchor="w", pady=(7, 4))
        footer.bind("<Configure>", lambda event: self.status_label.configure(wraplength=max(400, event.width-4)))
        ttk.Label(footer, textvariable=self.metrics, style="Muted.TLabel").pack(anchor="w", pady=(0, 3))
        bottom = ttk.Frame(footer)
        bottom.pack(fill="x")
        ttk.Label(bottom, textvariable=self.cost_text, style="Muted.TLabel").pack(side="left")
        ttk.Label(bottom, text="Pause the arm with its hardware button.", style="Muted.TLabel").pack(side="right")

    def build_settings(self):
        self.settings = tk.Toplevel(self.root)
        self.settings.withdraw()
        self.settings.title("Settings & tools — Portrait Studio")
        self.settings.transient(self.root)
        self.settings.resizable(False, False)
        self.settings.protocol("WM_DELETE_WINDOW", self.hide_settings)
        self.settings.bind("<Escape>", lambda event: self.hide_settings())
        content = ttk.Frame(self.settings, padding=26)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="Settings & tools", style="Stage.TLabel").pack(anchor="w")
        ttk.Label(content, text="Set up once, then return to Capture & Draw.", style="Muted.TLabel").pack(anchor="w", pady=(4, 18))
        setup = ttk.Frame(content)
        setup.pack(fill="x")
        ttk.Label(setup, text="Portrait method").grid(row=0, column=0, sticky="w", pady=8)
        self.mode_picker = ttk.Combobox(setup, textvariable=self.generation_mode,
                                       values=("AI photo to one-line art", "Local quick portrait"),
                                       state="readonly", width=30, font=(FONT_FAMILY, 11))
        self.mode_picker.grid(row=0, column=1, padx=(22, 0), pady=8, sticky="ew")
        ttk.Label(setup, text="AI provider").grid(row=1, column=0, sticky="w", pady=8)
        self.provider_picker = ttk.Combobox(setup, textvariable=self.ai_provider,
                                           values=("Gemini", "OpenAI"), state="readonly", width=30, font=(FONT_FAMILY, 11))
        self.provider_picker.grid(row=1, column=1, padx=(22, 0), pady=8, sticky="ew")
        self.provider_picker.bind("<<ComboboxSelected>>", self.change_provider)
        self.key_button = ttk.Button(content, text="Set API key…", command=lambda: self.run_tool(self.api_key_dialog))
        self.key_button.pack(anchor="w", pady=(8, 4))
        ttk.Label(content, text="Line art and AI finished artwork use the selected AI provider.\nDithering and Local letters run without API calls.\nText styles show an estimate and are not limited to two minutes.",
                  style="Muted.TLabel").pack(anchor="w", pady=(5, 18))
        ttk.Separator(content).pack(fill="x", pady=(0, 16))
        ttk.Label(content, text="Saved portrait & preview tools", style="Stage.TLabel").pack(anchor="w")
        tools = ttk.Frame(content)
        tools.pack(fill="x", pady=(12, 0))
        self.ai_button = ttk.Button(tools, text="Regenerate preview", command=lambda: self.run_tool(self.improve_ai))
        self.ai_button.grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 8))
        self.load_button = ttk.Button(tools, text="Load photo", command=lambda: self.run_tool(self.load_photo))
        self.load_button.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        self.open_button = ttk.Button(tools, text="Open SVG in Inkscape", command=lambda: self.run_tool(self.open_svg))
        self.open_button.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.draw_button = ttk.Button(tools, text="Draw saved portrait", command=lambda: self.run_tool(self.draw))
        self.draw_button.grid(row=1, column=1, sticky="ew")
        tools.columnconfigure((0, 1), weight=1)
        ttk.Label(content, text="Regenerate and Load photo create a preview only.", style="Muted.TLabel").pack(anchor="w", pady=(10, 16))
        extra = ttk.Frame(content)
        extra.pack(fill="x")
        ttk.Button(extra, text="Saved portraits", command=self.open_portraits).pack(side="left")
        self.dither_saved_button = ttk.Button(extra, text="Dither saved photo", command=lambda: self.run_tool(self.dither_saved_photo))
        self.dither_saved_button.pack(side="left", padx=(8, 0))
        ttk.Button(content, text="Reconnect camera", command=self.reconnect_camera).pack(anchor="w", pady=(12, 0))
        ttk.Button(content, text="Done", style="Primary.TButton", command=self.hide_settings).pack(anchor="e", pady=(18, 0))

    def show_settings(self):
        if self.busy:
            return
        self.update_controls()
        self.settings.deiconify()
        self.settings.update_idletasks()
        self.center_dialog(self.settings)
        self.settings.grab_set()

    def hide_settings(self):
        self.settings.grab_release()
        self.settings.withdraw()

    def center_dialog(self, dialog):
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")

    def run_tool(self, action):
        self.hide_settings()
        action()

    def open_portraits(self):
        OUTPUT.mkdir(exist_ok=True)
        open_local_path(OUTPUT)

    def report(self, text):
        self.events.put(("status", text))

    def report_usage(self, usage):
        self.events.put(("usage", usage))

    def set_phase(self, phase, text):
        self.phase = phase
        self.stage_text.set(text)
        if hasattr(self, "badge_text"):
            self.badge_text.set({"idle": "READY", "done": "DONE", "error": "NEEDS ATTENTION",
                                 "countdown": "CAPTURING", "generating": "CREATING", "drawing": "DRAWING"}.get(phase, "STARTING"))
            self.badge.configure(bg="#f4e2d7" if phase == "error" else "#e2e9e2",
                                 fg="#9d4729" if phase == "error" else "#235b48")
        self.progress.stop()
        if phase in ("generating", "countdown"):
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.configure(mode="determinate", value=0)

    def confirm_paper(self, saved=False):
        group = ((self.result or {}).get("subject_mode") == "group" if saved
                 else self.subject_mode.get().startswith("Group"))
        layout = "\nFor a group portrait, place the sheet in landscape orientation." if group else ""
        text_job = saved and (self.result or {}).get("drawing_style") in ("ascii", "word_portrait")
        timing = (f"\n\nText portrait estimate: {self.result['seconds']/60:.1f} minutes. Lettering uses multiple pen strokes."
                  if text_job else "")
        if text_job and self.result.get("text_engine") == "AI finished artwork":
            timing += "\nThis is AI-composed lettering. Check the preview for misspelled or unreadable small words."
        action = "Click OK to draw the displayed preview." if saved else "Click OK to continue. Capture & Draw will capture, generate and draw automatically."
        return messagebox.askokcancel("Fresh paper placed?",
            "Is a fresh sheet placed and secured, with the pen mounted and drawing area clear?"
            + layout + timing + "\n\n" + action,
            parent=self.root)

    def capture_and_draw(self):
        if self.busy or not self.engine or not self.camera_ready():
            return
        if self.needs_api() and not self.require_api_key():
            return
        if self.selected_text():
            self.countdown(auto_draw=False)
            return
        if not self.confirm_paper():
            record_event("capture_cancelled_at_paper_prompt")
            self.status.set("Cancelled. Place a fresh sheet when you are ready.")
            return
        record_event("capture_paper_confirmed", subjects=self.subject_mode.get())
        self.countdown(auto_draw=True)

    def callback_error(self, error_type, error, trace):
        self.fail("App callback", error)

    def fail(self, stage, error):
        self.busy = False
        self.auto_draw_pending = False
        self.draw_started = None
        self.set_phase("error", f"Stopped during {stage}")
        self.status.set(str(error))
        self.update_controls()
        if str(error) != self.last_ui_error:
            self.last_ui_error = str(error)
            record_event("operation_failed", stage=stage, reason=str(error),
                         svg=(self.result or {}).get("svg"))
            messagebox.showerror(f"{stage} stopped", str(error) + "\n\nNo automatic retry will start. Your saved portrait is kept.", parent=self.root)

    def load_engine(self):
        try:
            self.engine = PortraitEngine(self.report)
            self.events.put(("loaded", None))
        except Exception as error:
            self.events.put(("error", str(error)))
            traceback.print_exc()

    def camera_loop(self):
        while self.running:
            self.camera_reconnect.clear()
            camera = None
            candidate = None
            try:
                for backend in camera_backends():
                    candidate = cv2.VideoCapture(int(os.environ.get("NEXTDRAW_CAMERA_INDEX", "0")), backend)
                    candidate.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                    candidate.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                    for _ in range(8):
                        ok, frame = candidate.read()
                        if ok and usable_camera_frame(frame):
                            camera = candidate
                            break
                        time.sleep(0.05)
                    if camera is not None:
                        with self.frame_lock:
                            self.frame, self.frame_time = frame, time.monotonic()
                        break
                    candidate.release()
                    candidate = None
                if camera is None:
                    self.events.put(("camera", "Camera unavailable or black. Check its cover; reconnecting..."))
                else:
                    self.events.put(("camera", "Camera ready"))
                    failures = 0
                    while self.running and not self.camera_reconnect.is_set():
                        ok, frame = camera.read()
                        if ok and usable_camera_frame(frame):
                            failures = 0
                            with self.frame_lock:
                                self.frame, self.frame_time = frame, time.monotonic()
                        else:
                            failures += 1
                            if failures >= 8:
                                break
                        time.sleep(0.02)
            except Exception as error:
                record_event("camera_reconnect", reason=str(error))
            finally:
                if camera is not None:
                    camera.release()
                elif candidate is not None:
                    candidate.release()
                with self.frame_lock:
                    self.frame, self.frame_time = None, 0.0
            if self.running:
                self.events.put(("camera", "Reconnecting camera..."))
                self.camera_reconnect.wait(1.0)

    def reconnect_camera(self):
        if self.busy:
            return
        with self.frame_lock:
            self.frame, self.frame_time = None, 0.0
        self.camera_reconnect.set()
        self.status.set("Reconnecting camera...")
        self.update_controls()

    def camera_ready(self):
        with self.frame_lock:
            return self.frame is not None and time.monotonic() - self.frame_time < 2.0

    def update_controls(self):
        dither = self.selected_dither()
        text = self.selected_text(); local = dither or (text and not self.selected_text_ai())
        self.mode_picker.configure(state="disabled" if self.busy or dither or text else "readonly")
        self.provider_picker.configure(state="disabled" if self.busy or local else "readonly")
        self.subject_picker.configure(state="disabled" if self.busy else "readonly")
        self.style_picker.configure(state="disabled" if self.busy else "readonly")
        self.key_button.configure(state="disabled" if self.busy or local else "normal")
        self.capture_button.configure(state="normal" if self.engine and self.camera_ready() and not self.busy else "disabled")
        self.capture_button.configure(text="Capture & Preview  →" if text else "Capture & Draw  →")
        self.open_button.configure(state="normal" if self.result else "disabled")
        self.ai_button.configure(state="normal" if self.engine and self.result and not self.busy else "disabled")
        self.draw_button.configure(state="normal" if self.result and not self.busy else "disabled")
        self.load_button.configure(state="normal" if self.engine and not self.busy else "disabled")
        self.settings_button.configure(state="disabled" if self.busy else "normal")
        self.dither_saved_button.configure(state="normal" if self.engine and self.result and not self.busy else "disabled")
        if hasattr(self, "text_panel"):
            self.text_engine_picker.configure(state="disabled" if self.busy else "readonly")
            words = self.drawing_style.get() == "Words"
            for widget in (self.language_picker, self.layout_picker):
                widget.configure(state="readonly" if words and not self.busy else "disabled")
            self.words_entry.configure(state="normal" if words and not self.busy else "disabled")
            for widget in (self.scope_picker, self.detail_picker):
                widget.configure(state="disabled" if self.busy else "readonly")
            self.text_preview_button.configure(state="normal" if self.result and self.engine and not self.busy else "disabled")
            ready = self.result and self.result.get("drawing_style") == ("word_portrait" if words else "ascii")
            if ready:
                options = self.text_options()
                ready = all(self.result.get(key) == options[source] for key,source in
                            (("language","language"),("text_scope","scope"),("text_layout","layout"),("text_detail","detail")))
                if words: ready = ready and self.result.get("words") == unicodedata.normalize("NFC", " ".join(self.text_words.get().split()))
                ready = ready and self.result.get("text_engine", "Local letters") == self.text_art_engine.get()
            self.text_draw_button.configure(state="normal" if ready and not self.busy else "disabled")

    def selected_dither(self):
        variable = getattr(self, "drawing_style", None)
        return variable is not None and variable.get() == "Dithering"

    def needs_api(self):
        return self.selected_text_ai() or (not self.selected_dither() and not self.selected_text() and self.generation_mode.get() == "AI photo to one-line art")

    def selected_text_ai(self):
        variable = getattr(self, "text_art_engine", None)
        return self.selected_text() and variable is not None and variable.get() == "AI finished artwork"

    def selected_text(self):
        variable = getattr(self, "drawing_style", None)
        return variable is not None and variable.get() in ("ASCII", "Words")

    def text_options(self):
        ascii_style = self.drawing_style.get() == "ASCII"
        return {"style": "ascii" if ascii_style else "word_portrait",
                "words": "" if ascii_style else self.text_words.get(),
                "language": "English" if ascii_style else self.text_language.get(),
                "scope": self.text_scope.get(), "layout": "Tone fill" if ascii_style else self.text_layout.get(), "detail": self.text_detail.get()}

    def change_text_language(self, event=None):
        from backend.svg.text import DEFAULT_WORDS
        if self.text_words.get() in DEFAULT_WORDS.values():
            self.text_words.set(DEFAULT_WORDS[self.text_language.get()])
        self.update_controls()

    def change_style(self, event=None):
        if self.selected_text():
            self.text_panel.pack(fill="x", pady=(0, 14), after=self.style_picker.master)
            ai = self.selected_text_ai()
            self.text_hint.set("AI composes all lettering · Inspect words and estimate before drawing" if ai
                               else "Local · ₹0 API cost · Letter spacing controls light and dark")
            self.cost_text.set(f"AI artwork uses {self.ai_provider.get()} billing · Cost shown when available" if ai
                               else f"Text art: ₹0 API cost  ·  AI session estimate: ₹{self.session_cost_inr:.2f}")
        else:
            self.text_panel.pack_forget()
        self.update_controls()
        self.status.set("AI will compose the finished lettering. Review the image for spelling and likeness before drawing."
                        if self.selected_text_ai() else "Text art is local. Capture or load a photo, inspect the estimate, then Draw preview. Use Whole image for uploaded artwork."
                        if self.selected_text() else "Floyd–Steinberg dithering: local processing, separate tiny strokes, same drawing-time limit."
                        if self.selected_dither() else "Continuous line art selected. Capture & Draw starts a new portrait.")

    def dither_saved_photo(self):
        if self.busy or not self.engine or not self.result:
            return
        self.drawing_style.set("Dithering")
        self.subject_mode.set("Group portrait (up to 4)" if self.result.get("subject_mode") == "group" else "Single visitor")
        frame = cv2.imread(self.result["photo"])
        if frame is None:
            self.status.set("The saved source photo could not be read.")
            return
        self.start_generation(frame, height_mm=self.result["height_mm"], reference=self.result)
        # Preview only: this action never starts the arm.

    def api_key_dialog(self):
        provider = self.ai_provider.get()
        dialog = tk.Toplevel(self.root)
        dialog.title(f"{provider} API key - this session only")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        content = ttk.Frame(dialog, padding=20)
        content.pack()
        ttk.Label(content, text=f"Enter your {provider} API key below. It is masked and kept in memory only.").pack(anchor="w")
        ttk.Label(content, text=f"AI requests upload the selected photo or crop to {provider} and use your API billing.").pack(anchor="w", pady=(4, 12))
        entry = ttk.Entry(content, show="*", width=70)
        entry.pack(fill="x")
        def use_key():
            key = entry.get().strip()
            if not key:
                return
            self.api_key = key
            self.api_keys[provider] = key
            entry.delete(0, "end")
            self.status.set("API key set for this session. Press Capture & Draw.")
            dialog.destroy()
        actions = ttk.Frame(content)
        actions.pack(fill="x", pady=(12, 0))
        ttk.Button(actions, text="Use key for this session", command=use_key).pack(side="left")
        ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
        dialog.grab_set()
        self.center_dialog(dialog)
        dialog.bind("<Return>", lambda event: use_key())
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        entry.focus_set()

    def change_provider(self, event=None):
        provider = self.ai_provider.get()
        self.api_key = self.api_keys.get(provider, "") or configured_key(provider)
        self.status.set(f"{provider} selected. " + ("API key available for this session." if self.api_key else "Set its API key before generating."))

    def improve_ai(self):
        if self.busy or not self.engine or not self.result:
            return
        if self.needs_api() and not self.require_api_key():
            return
        frame = cv2.imread(self.result["photo"])
        if frame is None:
            self.status.set("Could not read the saved photo. Capture a new portrait first.")
            return
        self.start_generation(frame)

    def require_api_key(self):
        if not self.api_key:
            self.api_key = configured_key(self.ai_provider.get())
        if not self.api_key:
            self.api_key_dialog()
            return False
        return True

    def countdown(self, remaining=5, auto_draw=False):
        if remaining == 5:
            if self.busy:
                return
            if self.needs_api() and not self.require_api_key():
                return
            self.busy = True
            self.auto_draw_pending = auto_draw
            self.set_phase("countdown", "Step 1/3: Capturing the photo")
            record_event("capture_started", auto_draw=auto_draw)
            self.update_controls()
        if remaining:
            self.countdown_text.set(f"Look towards the camera — capturing in {remaining}...")
            self.root.after(1000, lambda: self.countdown(remaining-1, auto_draw=auto_draw))
            return
        self.countdown_text.set("")
        with self.frame_lock:
            frame = (self.frame.copy() if self.frame is not None
                     and time.monotonic() - self.frame_time < 2.0 else None)
        if frame is None:
            self.busy = False
            self.auto_draw_pending = False
            self.status.set("Camera frame unavailable; try again.")
            self.update_controls()
            return
        self.start_generation(frame, auto_draw=auto_draw)

    def start_generation(self, frame, use_ai=None, auto_draw=False, height_mm=None, reference=None):
        dither = self.selected_dither()
        text = self.selected_text()
        text_options = self.text_options() if text else None
        if use_ai is None:
            use_ai = self.needs_api()
        if dither:
            use_ai = False
        if text:
            use_ai = self.selected_text_ai()
            auto_draw = False  # Review an uncapped lettering estimate before moving the arm.
        if use_ai and not self.require_api_key():
            self.busy = False
            self.auto_draw_pending = False
            self.update_controls()
            return
        self.busy = True
        self.auto_draw_pending = auto_draw
        self.last_ui_error = None
        self.set_phase("generating", "Step 2/3: Generating the portrait and checking the SVG")
        self.update_controls()
        provider = self.ai_provider.get()
        subjects = "group" if self.subject_mode.get().startswith("Group") else "single"
        record_event("generation_started", provider=provider if use_ai else "local",
                     drawing_style=text_options["style"] if text else "floyd_steinberg" if dither else "line_art",
                     subjects=subjects, auto_draw=auto_draw)
        self.status.set(f"Sending your photo and contour drawing instructions to {provider}..."
                        if use_ai else "Processing your photo locally...")
        def work():
            try:
                dither_options = {"subject_mode": subjects}
                if height_mm is not None:
                    dither_options["height_mm"] = height_mm
                if reference is not None:
                    dither_options["reference"] = reference
                result = (self.engine.generate_ai_text(frame, self.api_key, self.report, provider=provider,
                                                      subject_mode=subjects, report_usage=self.report_usage, **text_options) if text and use_ai else
                          self.engine.generate_text(frame, self.report, subject_mode=subjects, **text_options) if text else
                          self.engine.generate_dither(frame, self.report, **dither_options) if dither else
                          self.engine.generate_ai(frame, self.api_key, self.report, provider=provider,
                                                 subject_mode=subjects, report_usage=self.report_usage) if use_ai
                          else self.engine.generate(frame, self.report, subject_mode=subjects))
                self.events.put(("result", result))
            except Exception as error:
                self.events.put(("error", str(error)))
                traceback.print_exc()
        threading.Thread(target=work, daemon=True).start()

    def load_photo(self):
        if self.busy or not self.engine:
            return
        if self.needs_api() and not self.require_api_key():
            return
        path = filedialog.askopenfilename(filetypes=[("Photos", "*.jpg *.jpeg *.png *.webp")])
        if path:
            frame = cv2.imread(path)
            if frame is not None:
                self.start_generation(frame)

    def show_art(self):
        if self.preview_source is None:
            self.art_canvas.delete("all")
            w, h = self.art_canvas.winfo_width(), self.art_canvas.winfo_height()
            self.art_canvas.create_text(w/2, h/2-12, text="Your next portrait starts here.",
                                       fill="#849088", font=(FONT_FAMILY, 15))
            self.art_canvas.create_text(w/2, h/2+22, text="Choose a style, then capture or load a photo.",
                                       fill="#a1aaa4", font=(FONT_FAMILY, 10), width=max(100, w-50))
            return
        w, h = max(self.art_canvas.winfo_width(), 1), max(self.art_canvas.winfo_height(), 1)
        image = self.preview_source.copy()
        # The SVG retains its real paper placement; only the screen preview is enlarged.
        bounds = ImageChops.difference(image, Image.new("RGB", image.size, "white")).getbbox()
        if bounds:
            image = ImageOps.expand(image.crop(bounds), border=32, fill="white")
        image.thumbnail((max(1, w-36), max(1, h-36)), Image.Resampling.LANCZOS)
        self.art_image = ImageTk.PhotoImage(image)
        self.art_canvas.delete("all")
        self.art_canvas.create_image(w/2, h/2, image=self.art_image)

    def open_svg(self):
        if not self.result:
            return
        open_in_inkscape(self.result["svg"])

    def draw(self, confirmed=False):
        if self.busy or not self.result:
            return
        if not confirmed and not self.confirm_paper(saved=True):
            return
        self.busy = True
        svg = self.result["svg"]
        self.auto_draw_pending = False
        self.draw_started = time.perf_counter()
        self.set_phase("drawing", "Step 3/3: Drawing on paper")
        record_event("drawing_started", svg=svg, estimated_seconds=self.result["seconds"])
        self.update_controls()
        self.status.set("Drawing on paper. Use the machine's pause button if needed.")
        def work():
            try:
                seconds = draw_svg(svg, drawing_style=self.result.get("drawing_style", "line_art"))
                self.events.put(("drawn", {"seconds": seconds, "svg": svg}))
            except Exception as error:
                self.events.put(("error", str(error)))
                traceback.print_exc()
        threading.Thread(target=work, daemon=True).start()

    def handle_event(self, kind, value):
        if kind == "status":
            self.status.set(value)
        elif kind == "loaded":
            self.set_phase("idle", "Ready to create a portrait")
            self.status.set("Face the webcam and press Capture & Preview, or load a photo from Settings."
                            if self.selected_text() else "Face the webcam and press Capture & Draw."
                            if self.api_key or not self.needs_api() else "Set the selected provider's API key, then press Capture & Draw.")
        elif kind == "camera":
            self.camera_status = value
            if not self.busy:
                self.status.set(value)
                if value == "Camera ready" and self.engine:
                    self.set_phase("idle", "Ready to create a portrait")
        elif kind == "error":
            self.fail(self.phase, value)
        elif kind == "usage":
            self.session_cost_usd += value["estimated_usd"]
            self.session_cost_inr += value["estimated_inr"]
            self.cost_text.set(f"Last AI portrait: ₹{value['estimated_inr']:.2f}  ·  Session: ₹{self.session_cost_inr:.2f}  ·  Estimated, before tax")
            record_event("generation_cost_estimated", **value)
        elif kind in ("result", "restore"):
            auto_draw = self.auto_draw_pending if kind == "result" else False
            self.auto_draw_pending = False
            self.result = value
            if kind == "restore" and value.get("drawing_style") in ("ascii", "word_portrait"):
                self.drawing_style.set("ASCII" if value["drawing_style"] == "ascii" else "Words")
                self.text_language.set(value.get("language", "English"))
                self.text_words.set(value.get("words", "Jai Shri Ram"))
                self.text_scope.set(value.get("text_scope", "Face only"))
                self.text_layout.set(value.get("text_layout", "Tone fill"))
                self.text_detail.set(value.get("text_detail", "Standard"))
                self.text_art_engine.set(value.get("text_engine", "Local letters"))
                self.change_style()
            self.preview_source = Image.open(value["preview"]).convert("RGB")
            self.show_art()
            self.busy = False
            dither = value.get("drawing_style") == "floyd_steinberg"
            text = value.get("drawing_style") in ("ascii", "word_portrait")
            mode = value.get("provider", "AI") + " portrait" if value.get("mode") == "ai" else "Local portrait"
            detail = f"Floyd–Steinberg  ·  {value['grid_columns']}×{value['grid_rows']} grid  ·  {value['pen_lifts']} strokes" if dither else "One continuous line"
            if text:
                detail = (("AI-composed ASCII" if value.get("text_engine")=="AI finished artwork" else f"ASCII · {value['grid_columns']}×{value['grid_rows']} characters") if value['drawing_style']=="ascii"
                          else f"Words · {value['language']} · {value['text_layout']}") + f" · {value['pen_lifts']:,} strokes"
            if value.get("subject_mode") == "group" and value.get("face_count"):
                detail = f"{value['face_count']} people detected  ·  " + detail
            timing = f"{value['seconds']/60:.1f} min" if text else f"{value['seconds']:.0f}s"
            self.metrics.set(f"{detail}  ·  Drawing estimate: {timing}  ·  {value['height_mm']:.0f} mm high")
            if text and value.get("text_engine") == "AI finished artwork":
                cost = value.get("cost_estimate", {})
                self.cost_text.set(f"AI text artwork: ₹{cost['estimated_inr']:.2f} estimated · Before tax"
                                   if "estimated_inr" in cost else "AI-generated artwork · Generation cost unavailable for this imported preview")
            elif dither or text:
                self.cost_text.set(f"{'Text art' if text else 'Dithering'}: ₹0 API cost  ·  AI session estimate: ₹{self.session_cost_inr:.2f}")
            record_event("generation_completed" if kind == "result" else "portrait_restored",
                         svg=value["svg"], estimated_seconds=value["seconds"], auto_draw=auto_draw)
            saved_cost = value.get("cost_estimate", {})
            if not dither and saved_cost and self.session_cost_usd == 0:
                self.cost_text.set(f"Saved AI portrait: ₹{saved_cost['estimated_inr']:.2f}  ·  Estimated, before tax")
            if auto_draw:
                self.draw(confirmed=True)
            else:
                self.set_phase("idle", "Ready to create a portrait")
                self.status.set("AI preview ready. Inspect spelling, likeness and small letters, then check the drawing estimate."
                                if text and value.get("text_engine") == "AI finished artwork" else "Preview ready. Check the drawing estimate, then Draw preview when paper is ready."
                                if text else "Face the camera and press Capture & Draw. Saved portrait tools are in Settings.")
        elif kind == "drawn":
            self.busy = False
            self.draw_started = None
            self.set_phase("done", f"Done in {value['seconds']:.1f} seconds — replace the paper for the next visitor")
            self.progress.configure(value=100)
            self.status.set("Ready for the next visitor. Press Capture & Draw after replacing the sheet.")
            (OUTPUT / "last-drawing.json").write_text(json.dumps({"actual_seconds": value["seconds"], "svg": value["svg"]}, indent=2))
            record_event("drawing_completed", **value)

    def tick(self):
        try:
            self.update_tick()
        except Exception as error:
            self.fail("App update", error)
        finally:
            if self.running:
                self.root.after(60, self.tick)

    def update_tick(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            self.handle_event(kind, value)
        if self.busy and self.phase == "drawing" and self.draw_started:
            elapsed = time.perf_counter() - self.draw_started
            estimate = max(1, self.result["seconds"])
            self.stage_text.set(f"Step 3/3: Drawing — {elapsed:.0f}s elapsed / about {estimate:.0f}s estimated")
            self.progress.configure(value=min(98, elapsed / estimate * 100))
        with self.frame_lock:
            frame = None if self.frame is None else self.frame.copy()
        if frame is not None:
            image = Image.fromarray(cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB))
            w, h = max(self.camera_canvas.winfo_width(), 1), max(self.camera_canvas.winfo_height(), 1)
            image.thumbnail((w, h), Image.Resampling.LANCZOS)
            self.camera_image = ImageTk.PhotoImage(image)
            self.camera_canvas.delete("all")
            self.camera_canvas.create_image(w/2, h/2, image=self.camera_image)
        self.update_controls()

    def close(self):
        if self.busy:
            self.status.set("Wait for the current operation, or use the machine's hardware pause button.")
            return
        self.running = False
        record_event("app_closed_by_user")
        self.root.destroy()


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser()
    parser.add_argument("--session-stdin", action="store_true",
                        help="Read provider/key once from a private parent-process input pipe")
    parser.add_argument("--session-pipe", help="Read a one-time in-memory session from a local Windows pipe")
    parser.add_argument("--self-check-report", help="Run offline deployment checks and write a JSON report; never moves the arm")
    args = parser.parse_args()
    if args.self_check_report:
        from backend.desktop.deployment_check import check_installation
        check = check_installation()
        Path(args.self_check_report).write_text(json.dumps(check, indent=2), encoding="utf-8")
        sys.exit(0 if check["ok"] else 1)
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        instance_mutex = kernel.CreateMutexW(None, False, "Local\\NextDrawPortraitStudio")
        if ctypes.get_last_error() == 183:
            notice = tk.Tk()
            notice.withdraw()
            messagebox.showinfo("Portrait Studio is already open", "Use the existing Portrait Studio window. Only one copy can use the camera and plotter.", parent=notice)
            notice.destroy()
            sys.exit(0)
    else:
        import fcntl
        instance_lock = (ROOT / "studio-instance.lock").open("a+")
        try:
            fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            notice = tk.Tk()
            notice.withdraw()
            messagebox.showinfo("Portrait Studio is already open", "Use the existing Portrait Studio window.", parent=notice)
            notice.destroy()
            sys.exit(0)
    if sys.stdout is None:
        sys.stdout = open(ROOT / "app-output.log", "a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open(ROOT / "app-errors.log", "a", encoding="utf-8", buffering=1)
    if args.session_pipe:
        with open(args.session_pipe, "r", encoding="utf-8") as pipe:
            session = json.loads(pipe.readline())
    else:
        session = json.loads(sys.stdin.readline()) if args.session_stdin else None
    def fatal_error(error_type, error, trace):
        record_event("fatal_error", reason=str(error), traceback="".join(traceback.format_exception(error_type, error, trace)))
        sys.__excepthook__(error_type, error, trace)
    sys.excepthook = fatal_error
    app = PortraitApp(session=session)
    app.root.mainloop()
