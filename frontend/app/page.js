"use client";
// Visitor Portrait — Custom Katte kiosk. Draft 1.
// One 1080×1920 stage. The card, button, tab and clipboard are persistent elements that move
// between screens (snappy CSS transitions), as in Sajal's motion study.

import { useCallback, useEffect, useRef, useState } from "react";
import { checkPhoto, createJob, getConfig, getJob, getStyles, sendAction } from "./kiosk/api";
import UploadDialog from "./kiosk/UploadDialog";
import Sketchy from "./kiosk/Sketchy";
import {
  CANCEL_STATES, CAPTION_MAX, COUNTDOWN_OPACITY, COUNTDOWN_SECONDS, DEFAULT_PAPER_SIZE, FILTER_FPS, FILTER_WIDTH,
  IDLE_PROMPT_SECONDS, IDLE_RESET_SECONDS, JOB_POLL_MS, LEVELS, PAPER_SIZES, PHONE_UPLOAD, POSTCARD_MODE,
  POSTCARD_PAPER, STATUS_POLL_MS, paperLabel, paperStock,
} from "./kiosk/settings";
import { sound } from "./kiosk/sound";
import { drawCover, pencilFromImage, pencilize } from "./kiosk/pencil";
import { BoardClip, EdgeClip, Icon, PaperCheck, Plotter } from "./kiosk/art";
import Keyboard from "./kiosk/Keyboard";
import WifiDialog, { WifiIcon } from "./kiosk/WifiDialog";
import { currentVisit, endVisit, reasonFor, restoreVisit, startVisit, track } from "./kiosk/analytics";

const LANDING_CARD_RATIO = 148 / 210;
const PAPER_OPTIONS = Object.entries(PAPER_SIZES).filter(([size]) => size !== POSTCARD_PAPER).map(([size, [w, h]]) => [size, size, `${w} × ${h} mm`]);
const CAPTION_POSITIONS = [["top", "Top"], ["bottom", "Bottom"], ["left", "Left"], ["right", "Right"]];
const STORAGE_KEY = "visitor-portrait-job";
const CREATING = ["queued", "creating", "preparing"];
const DRAWING = ["ready", "drawing", "paused"];
const RECOVERY = ["interrupted", "needs_pen", "failed"];
const FINISHED = ["complete", "cancelled"];
const CONNECTION_PROMPTS = {
  plotter: ["Connect the pen plotter", "Image generation requires a connected plotter."],
  network: ["Check the internet connection", "Reconnect the kiosk to the internet to generate images."],
  camera: ["Connect the camera", "The camera needs to be ready before the kiosk can take a photo."],
};

// Use the same drag for direct touch and the Pi’s mouse emulation.
function StyleRow({ children }) {
  const gesture = useRef(null);

  function start(e) {
    if (!e.isPrimary || e.button !== 0) return;
    const row = e.currentTarget;
    gesture.current = { id: e.pointerId, x: e.clientX, y: e.clientY, left: row.scrollLeft,
      scale: row.getBoundingClientRect().width / row.offsetWidth, dragged: false };
  }

  function move(e) {
    const drag = gesture.current;
    if (!drag || drag.id !== e.pointerId || !(e.buttons & 1)) return;
    const dx = drag.x - e.clientX;
    const row = e.currentTarget;
    if (!drag.dragged) {
      if (Math.abs(dx) < 10) return;
      drag.dragged = true;
      row.setPointerCapture(e.pointerId);
    }
    row.scrollLeft = drag.left + dx / drag.scale;
  }

  // Chromium can omit the touch click after dragging against the end of the row.
  // Activate once on finger-up, then ignore any duplicate compatibility click.
  function finish(e) {
    const drag = gesture.current;
    if (!drag || drag.id !== e.pointerId) return;
    gesture.current = null;
    if (e.pointerType === "mouse" || drag.dragged) return;
    if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) >= 10) return;
    const card = e.target.closest(".style-card");
    if (card && card.contains(document.elementFromPoint(e.clientX, e.clientY))) card.click();
  }

  function suppressDragClick(e) {
    if (e.detail > 0 && ["touch", "pen"].includes(e.nativeEvent.pointerType)) {
      e.preventDefault();
      e.stopPropagation();
    }
  }

  return <div className="style-grid" onPointerDown={start} onPointerMove={move} onPointerUp={finish}
    onPointerCancel={() => { gesture.current = null; }} onClickCapture={suppressDragClick}>
    {children}
  </div>;
}

function cameraHasFrame(video, stream) {
  return video?.srcObject === stream && video?.readyState >= 2 && video.videoWidth > 0 &&
    stream?.getVideoTracks().some((track) => track.readyState === "live" && !track.muted);
}

function screenFor(job, phase) {
  if (!job) return phase;
  if (DRAWING.includes(job.state)) return "drawing";
  if (RECOVERY.includes(job.state)) return "recovery";
  if (FINISHED.includes(job.state)) return "done";
  return "creating"; // queued, creating, preparing, or anything new from the backend
}

// Stage geometry (px on the 1080×1920 stage).
function geometry(screen, orientation) {
  const P = orientation === "portrait";
  switch (screen) {
    case "landing": return { card: { x: 255, y: 420, w: 570, h: 809 }, button: 1300 };
    case "setup": return { card: P ? { x: 240, y: 290, w: 600, h: 851 } : { x: 60, y: 410, w: 960, h: 677 }, button: 1440 };
    case "pace": case "style": case "caption":
      return { card: P ? { x: 310, y: 110, w: 460, h: 652 } : { x: 90, y: 120, w: 900, h: 635 }, button: P ? 700 : 790, board: P ? "right" : "bottom" };
    case "creating": case "drawing": case "recovery":
      return { card: P ? { x: 300, y: 370, w: 480, h: 681 } : { x: 90, y: 390, w: 900, h: 635 }, button: 1710 };
    case "done": return { card: P ? { x: 240, y: 330, w: 600, h: 851 } : { x: 60, y: 430, w: 960, h: 677 }, button: 1500 };
    default: return { card: { x: 340, y: 760, w: 400, h: 567, hidden: true }, button: 1500 }; // getready
  }
}

function range(low, high) {
  if (low == null || high == null) return "a few minutes";
  const a = Math.max(1, Math.floor(low / 60)), b = Math.max(a, Math.ceil(high / 60));
  return a === b ? `about ${a} min` : `${a}–${b} min`;
}
function clock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  return m ? `${m}m ${String(s % 60).padStart(2, "0")}s` : `${s}s`;
}
const length = (text) => Array.from(text).length;

function paperAspect(paperSize, orientation) {
  const [width, height] = PAPER_SIZES[paperSize];
  return orientation === "portrait" ? width / height : height / width;
}

function fitPostcardCard(card, orientation) {
  const aspect = paperAspect(POSTCARD_PAPER, orientation);
  const frame = 24; // 12 px of border on each side of the image.
  const width = Math.min(card.w - frame, (card.h - frame) * aspect);
  const w = width + frame, h = width / aspect + frame;
  return { ...card, w, h, x: card.x + (card.w - w) / 2, y: card.y + (card.h - h) / 2 };
}

function toDataURL(source, sw, sh, paperSize, orientation, subjects) {
  const aspect = paperAspect(paperSize, orientation);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(Math.min(1440, 1440 * aspect));
  canvas.height = Math.round(canvas.width / aspect);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const scale = (subjects === "group" ? Math.min : Math.max)(canvas.width / sw, canvas.height / sh);
  const w = sw * scale, h = sh * scale;
  ctx.drawImage(source, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h); // un-mirrored: what the plotter draws
  return canvas.toDataURL("image/jpeg", 0.9);
}

export default function Kiosk() {
  // ---- visitor choices
  const [phase, setPhase] = useState("landing");
  const [selectedPaperSize, setPaperSize] = useState(DEFAULT_PAPER_SIZE);
  const paperSize = POSTCARD_MODE ? POSTCARD_PAPER : selectedPaperSize;
  const [readyPaper, setReadyPaper] = useState(DEFAULT_PAPER_SIZE);
  const [orientation, setOrientation] = useState("portrait");
  const [subjects, setSubjects] = useState("single");
  const [subjectCount, setSubjectCount] = useState(null);
  const [photo, setPhoto] = useState("");
  const [photoSketch, setPhotoSketch] = useState("");
  const [chosenLevel, setLevel] = useState(null);
  const level = POSTCARD_MODE ? "simple" : chosenLevel;
  const [styleId, setStyleId] = useState(null);
  const [caption, setCaption] = useState("");
  const [captionPosition, setCaptionPosition] = useState("bottom");
  const [words, setWords] = useState("");
  // ---- backend
  const [config, setConfig] = useState(null);
  const [online, setOnline] = useState(null);
  const [styles, setStyles] = useState([]);
  const [job, setJob] = useState(null);
  // ---- ui
  const [camera, setCamera] = useState("off");
  const [cameraAttempt, setCameraAttempt] = useState(0);
  const [cameraPermissionDenied, setCameraPermissionDenied] = useState(false);
  const [usingPhone, setUsingPhone] = useState(false);
  const [uploading, setUploading] = useState(false); // QR phone-upload dialog open
  const [countdown, setCountdown] = useState(null);
  const [checkingPhoto, setCheckingPhoto] = useState(false);
  const [photoError, setPhotoError] = useState("");
  const [flash, setFlash] = useState(false);
  const [keyboard, setKeyboard] = useState(null);
  const [wifiOpen, setWifiOpen] = useState(false);
  const [dialog, setDialog] = useState(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");
  const [idle, setIdle] = useState(0);
  const [previewReady, setPreviewReady] = useState(false);
  const [showArtwork, setShowArtwork] = useState(false);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [restoring, setRestoring] = useState(true);

  const video = useRef(null);
  const stream = useRef(null);
  const filterCanvas = useRef(null);
  const started = useRef(null);
  const jobKey = useRef(null);
  const lastActivity = useRef(Date.now());
  const prevState = useRef(null);
  const photoCheck = useRef(null);
  const confirmedDraft = useRef(null);
  const captureTiming = useRef(null);
  const wifiButton = useRef(null);
  const stageSeen = useRef({ stage: null, at: 0 });

  const screen = screenFor(job, phase);
  const showWifi = wifiOpen && screen === "landing";
  const geo = geometry(screen, job?.orientation || orientation);
  const cardOrientation = job?.orientation || orientation;
  const demo = config?.generation === "demo";
  const live = config?.plotting === "live";
  const cameraWanted = !restoring && (screen === "landing" || screen === "setup");
  const plotterMissing = live && config.plotterConnected === false;
  const networkMissing = config?.networkAvailable === false;
  const connectionPrompt = plotterMissing && (!job || job.state === "failed") ? "plotter"
    : networkMissing && (!job || (job.state === "failed" && !job.artworkUrl)) ? "network"
    : cameraWanted && camera === "unavailable" && !usingPhone && !uploading ? "camera" : null;
  const quotedGroupCount = subjectCount > 1 ? subjectCount : null;

  const style = styles.find((s) => s.id === styleId) || null;
  const levelRange = (l) => {
    const list = styles.filter((s) => s.level === l && s.lowSeconds != null && s.highSeconds != null);
    if (!list.length) return null;
    return range(Math.min(...list.map((s) => s.lowSeconds)), Math.max(...list.map((s) => s.highSeconds)));
  };

  const notify = useCallback((message) => { setToast(message); sound.error(); }, []);
  useEffect(() => () => photoCheck.current?.abort(), []);
  useEffect(() => { if (screen !== "landing") setWifiOpen(false); }, [screen]);

  function openWifi() {
    sound.dim();
    setWifiOpen(true);
  }

  function closeWifi() {
    setWifiOpen(false);
    requestAnimationFrame(() => wifiButton.current?.focus({ preventScroll: true }));
  }

  // ---- stage scaling, kiosk hardening
  useEffect(() => {
    const fit = () => document.documentElement.style.setProperty("--scale", String(Math.min(window.innerWidth / 1080, window.innerHeight / 1920)));
    fit();
    window.addEventListener("resize", fit);
    const block = (e) => e.preventDefault();
    window.addEventListener("contextmenu", block);
    if (new URLSearchParams(location.search).has("kiosk")) document.documentElement.classList.add("kiosk-mode");
    const activity = () => { lastActivity.current = Date.now(); sound.unlock(); };
    window.addEventListener("pointerdown", activity, true);
    return () => { window.removeEventListener("resize", fit); window.removeEventListener("contextmenu", block); window.removeEventListener("pointerdown", activity, true); };
  }, []);

  useEffect(() => { if (!toast) return undefined; const t = setTimeout(() => setToast(""), 6000); return () => clearTimeout(t); }, [toast]);

  // ---- private on-device analytics (observes the flow; never changes it)
  useEffect(() => {
    const prior = stageSeen.current;
    if (prior.stage === screen) return;
    if (screen === "setup" && !currentVisit()) startVisit();
    const at = Date.now();
    track("stage", prior.stage ? { stage: screen, from_stage: prior.stage, from_ms: at - prior.at } : { stage: screen }, job?.id ?? null);
    stageSeen.current = { stage: screen, at };
  }, [screen]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (camera === "unavailable") track("camera_unavailable", { permission_denied: cameraPermissionDenied }); }, [camera]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (connectionPrompt) track("connection_prompt", { prompt: connectionPrompt }); }, [connectionPrompt]);
  useEffect(() => { if (uploading) track("upload_open"); }, [uploading]);
  useEffect(() => { if (!POSTCARD_MODE && level) track("pace_select", { level }); }, [level]);
  useEffect(() => { if (styleId) track("style_preview", { style: styleId, level }); }, [styleId]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- backend status (dot) + restore a job after a page reload
  useEffect(() => {
    let alive = true;
    let retry;
    const check = () => getConfig().then((c) => { if (alive) { setConfig(c); setOnline(true); } }).catch(() => alive && setOnline(false));
    check();
    const t = setInterval(check, STATUS_POLL_MS);
    const prior = sessionStorage.getItem(STORAGE_KEY);
    restoreVisit();
    track("page_load", { restored: Boolean(prior) });
    const restore = () => getJob(prior).then((j) => {
      if (!alive) return;
      setJob(j); setRestoring(false);
    }).catch((error) => {
      if (!alive) return;
      if (error.status === 404) {
        sessionStorage.removeItem(STORAGE_KEY); setRestoring(false);
      } else {
        retry = setTimeout(restore, STATUS_POLL_MS);
      }
    });
    if (prior) restore(); else setRestoring(false);
    return () => { alive = false; clearInterval(t); clearTimeout(retry); };
  }, []);

  // ---- styles for the chosen photo setup
  useEffect(() => {
    const abort = new AbortController();
    getStyles({ paperSize, orientation, subjects, subjectCount: quotedGroupCount }, abort.signal)
      .then((result) => { if (!abort.signal.aborted) setStyles(result); })
      .catch((e) => { if (e.name !== "AbortError") setOnline(false); });
    return () => abort.abort();
  }, [paperSize, orientation, subjects, quotedGroupCount]);

  // ---- job polling + sounds on state changes
  useEffect(() => {
    if (!job || FINISHED.includes(job.state)) return undefined;
    const abort = new AbortController();
    const t = setInterval(() => getJob(job.id, abort.signal).then((j) => {
      if (!abort.signal.aborted && j) {
        setJob((current) => current?.id === j.id && (j.updated ?? 0) >= (current.updated ?? 0) ? j : current);
        setOnline(true);
      }
    })
      .catch((e) => { if (e.name !== "AbortError") setOnline(false); }), JOB_POLL_MS);
    return () => { clearInterval(t); abort.abort(); };
  }, [job?.id, job?.state]);

  useEffect(() => {
    const s = job?.state ?? null;
    if (s !== prevState.current) {
      if (s === "complete") sound.done();
      else if (["failed", "interrupted", "needs_pen"].includes(s)) sound.error();
      prevState.current = s;
    }
    if (job?.id !== jobKey.current) { jobKey.current = job?.id ?? null; setPreviewReady(false); setShowArtwork(false); }
  }, [job]);

  useEffect(() => {
    if (!job?.retake || !FINISHED.includes(job.state)) return;
    sessionStorage.removeItem(STORAGE_KEY);
    setPaperSize(job.paperSize);
    setOrientation(job.orientation);
    setSubjects(job.subjects || "single");
    track("retake", { stage: "done", trigger: "after_job" }, job.id);
    setJob(null);
    returnToCamera();
    started.current = Date.now();
  }, [job]); // eslint-disable-line react-hooks/exhaustive-deps

  // time-left clock: counts only while the plotter is actually drawing
  useEffect(() => {
    if (job?.state !== "drawing") return undefined;
    const tick = () => setNow(Date.now() / 1000);
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [job?.state]);

  // ---- camera: on for landing + setup only
  const stopCamera = useCallback(() => {
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
  }, []);
  useEffect(() => {
    if (!cameraWanted) { setCamera("off"); return undefined; }
    let cancelled = false;
    let probeTimer;
    let startupTimer;
    const fail = (error) => {
      if (cancelled) return;
      cancelled = true;
      clearTimeout(startupTimer);
      clearTimeout(probeTimer);
      stopCamera();
      setCameraPermissionDenied(error?.name === "NotAllowedError");
      setCamera("unavailable");
      setCountdown(null);
    };
    const checkFrame = () => {
      if (cancelled) return;
      if (!cameraHasFrame(video.current, stream.current)) {
        probeTimer = setTimeout(checkFrame, 150);
        return;
      }
      clearTimeout(startupTimer);
      setCamera("ready");
    };
    setCamera("starting");
    setCameraPermissionDenied(false);
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia) { fail(); return undefined; }
    startupTimer = setTimeout(fail, 8000);
    media.getUserMedia({ audio: false, video: { width: { ideal: 1280 }, height: { ideal: 720 } } })
      .then((s) => {
        if (cancelled) { s.getTracks().forEach((t) => t.stop()); return; }
        stream.current = s;
        for (const track of s.getVideoTracks()) track.addEventListener("ended", fail, { once: true });
        if (video.current) video.current.srcObject = s;
        checkFrame();
      })
      .catch(fail);
    return () => {
      cancelled = true;
      clearTimeout(startupTimer);
      clearTimeout(probeTimer);
      stopCamera();
    };
  }, [cameraWanted, cameraAttempt, stopCamera]);

  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!cameraWanted || camera !== "unavailable" || !media) return undefined;
    const reconnect = () => setCameraAttempt((attempt) => attempt + 1);
    media.addEventListener("devicechange", reconnect);
    return () => media.removeEventListener("devicechange", reconnect);
  }, [cameraWanted, camera]);

  const attachVideo = useCallback((el) => { video.current = el; if (el && stream.current) el.srcObject = stream.current; }, []);

  // ---- live pencil filter on the landing card (15 fps, low resolution)
  useEffect(() => {
    if (screen !== "landing" || camera !== "ready") return undefined;
    const canvas = filterCanvas.current; if (!canvas) return undefined;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    let timer = 0;
    const run = () => {
      const v = video.current;
      if (v?.videoWidth) {
        const w = FILTER_WIDTH, h = Math.round(FILTER_WIDTH / LANDING_CARD_RATIO);
        if (canvas.width !== w) { canvas.width = w; canvas.height = h; }
        drawCover(ctx, v, v.videoWidth, v.videoHeight, w, h, true);
        ctx.putImageData(pencilize(ctx.getImageData(0, 0, w, h)), 0, 0);
      }
      timer = setTimeout(run, 1000 / FILTER_FPS);
    };
    run();
    return () => clearTimeout(timer);
  }, [screen, camera]);

  // ---- idle handling
  useEffect(() => {
    const watched = (!job && !uploading && ["setup", "pace", "style", "caption"].includes(phase)) || screen === "done";
    if (!watched) { setIdle(0); return undefined; }
    lastActivity.current = Date.now();
    const t = setInterval(() => {
      const secs = Math.floor((Date.now() - lastActivity.current) / 1000);
      setIdle(secs);
      if (secs >= IDLE_RESET_SECONDS) { lastActivity.current = Date.now(); endVisit("idle_reset", screen); screen === "done" ? finish() : resetAll(); }
    }, 1000);
    return () => clearInterval(t);
  }, [screen, phase, Boolean(job), uploading]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (idle === IDLE_PROMPT_SECONDS && screen !== "done") sound.alert(); }, [idle, screen]);

  // ---- actions
  function cancelPhotoCheck() {
    photoCheck.current?.abort();
    photoCheck.current = null;
    setCheckingPhoto(false);
    setPhotoError("");
  }

  function resetAll() {
    cancelPhotoCheck();
    confirmedDraft.current = null;
    captureTiming.current = null;
    setPhase("landing"); setPhoto(""); setPhotoSketch(""); setLevel(null); setStyleId(null);
    setCaption(""); setCaptionPosition("bottom"); setWords(""); setKeyboard(null); setDialog(null); setCountdown(null);
    setSubjectCount(null);
    setPaperSize(DEFAULT_PAPER_SIZE); setOrientation("portrait"); setSubjects("single");
    setUploading(false); setUsingPhone(false); started.current = null;
  }
  function finish() { // Resketch → ask for a fresh sheet
    endVisit("finished", "done");
    sessionStorage.removeItem(STORAGE_KEY);
    setReadyPaper(job?.paperSize || paperSize);
    setJob(null); setDialog(null); resetAll(); setPhase("getready");
  }

  // Validate the same framed image that either capture path will submit.
  const acceptPhoto = useCallback(async (readPhoto, fromCamera) => {
    if (photoCheck.current) return;
    const controller = new AbortController();
    photoCheck.current = controller;
    setCheckingPhoto(true);
    setPhotoError("");
    if (fromCamera) { sound.shutter(); setFlash(true); setTimeout(() => setFlash(false), 160); }
    const source = fromCamera ? "webcam" : "phone";
    const checkStarted = performance.now();
    track("capture_attempt", { source });
    try {
      const capturedAtMs = Date.now();
      const localStarted = performance.now();
      const shot = await readPhoto();
      if (controller.signal.aborted) return;
      const check = await checkPhoto(shot, subjects, controller.signal);
      if (controller.signal.aborted) return;
      captureTiming.current = fromCamera ? {
        capturedAtMs, preflightMs: Math.round(performance.now() - localStarted),
      } : null;
      confirmedDraft.current = null;
      const count = check.face_count;
      track("capture_result", { source, outcome: "accepted", check_ms: Math.round(performance.now() - checkStarted),
        subjects, group_size: Number.isInteger(count) ? count : null });
      setSubjectCount(subjects === "group" && Number.isInteger(count) && count >= 1 && count <= 100 ? count : null);
      setPhoto(shot); setLevel(null); setStyleId(null); setCaption(""); setCaptionPosition("bottom"); setWords("");
      setPhase(POSTCARD_MODE ? "style" : "pace"); setTimeout(() => sound.rise(), 120);
      pencilFromImage(shot).then((s) => s && setPhotoSketch(s));
    } catch (error) {
      if (!controller.signal.aborted) {
        track("capture_result", { source, outcome: error?.status === 422 ? "rejected" : "error", reason: reasonFor(error),
          check_ms: Math.round(performance.now() - checkStarted), subjects });
        setPhotoError(error.message);
        sound.error();
      }
    } finally {
      if (photoCheck.current === controller) {
        photoCheck.current = null;
        setCheckingPhoto(false);
      }
    }
  }, [subjects]);

  const capture = useCallback(() => {
    try {
      const v = video.current;
      if (!cameraHasFrame(v, stream.current)) {
        stopCamera(); setUsingPhone(false); setCamera("unavailable");
        return;
      }
      acceptPhoto(() => toDataURL(v, v.videoWidth, v.videoHeight, paperSize, orientation, subjects), true);
    } catch (e) {
      notify(e.message || "Couldn't take the photo. Try again.");
    } finally { setCountdown(null); }
  }, [paperSize, subjects, orientation, notify, acceptPhoto, stopCamera]);

  const acceptImage = useCallback((source) => {
    acceptPhoto(async () => {
      const img = new Image();
      img.src = source;
      try {
        await img.decode();
      } catch {
        throw new Error("That photo couldn't be opened. Try another one.");
      }
      return toDataURL(img, img.naturalWidth, img.naturalHeight, paperSize, orientation, subjects);
    }, false);
  }, [paperSize, orientation, subjects, acceptPhoto]);

  const acceptUpload = useCallback((dataUrl) => {
    setUploading(false);
    acceptImage(dataUrl);
  }, [acceptImage]);

  useEffect(() => {
    if (countdown === null) return undefined;
    const t = setTimeout(() => {
      if (countdown <= 1) capture();
      else { setCountdown(countdown - 1); sound.tick(); }
    }, 1000);
    return () => clearTimeout(t);
  }, [countdown, capture]);

  function onTab() {
    if (phase === "setup") {
      cancelPhotoCheck();
      setCountdown(null);
      endVisit("back_to_landing", "setup");
      sound.back();
      setPhase("landing");
      return;
    }
    sound.drop();
    track("retake", { stage: screen, trigger: "back_to_camera" });
    returnToCamera();
  }

  function returnToCamera() {
    cancelPhotoCheck();
    confirmedDraft.current = null;
    captureTiming.current = null;
    setPhoto(""); setPhotoSketch(""); setLevel(null); setStyleId(null); setSubjectCount(null);
    setDialog(null); setKeyboard(null); setCountdown(null); setToast("");
    setUploading(false); setUsingPhone(false);
    setCaption(""); setCaptionPosition("bottom"); setWords(""); setPhase("setup");
  }

  async function onPrimary() {
    if (busy || connectionPrompt || showWifi) return;
    switch (screen) {
      case "landing": sound.tap(); started.current = Date.now(); setPhase("setup"); break;
      case "setup":
        if (countdown !== null || checkingPhoto) return;
        if (camera === "starting" || camera === "off") { notify("The camera is still waking up."); return; }
        if (!cameraHasFrame(video.current, stream.current)) {
          stopCamera(); setUsingPhone(false); setCamera("unavailable"); return;
        }
        if (photoError) track("retake", { stage: "setup", trigger: "photo_rejected" }); // "Retake photo" tap
        sound.tick(); setCountdown(COUNTDOWN_SECONDS); break;
      case "style": if (style) { sound.tap(); setPhase("caption"); } break;
      case "caption":
        if (style?.wordsRequired && !words.trim()) { notify("Add the words for this style first."); return; }
        sound.dim(); setDialog({ kind: "generate" }); break;
      case "recovery": {
        if (job.state === "failed") return runAction("retry");
        if (job.state === "needs_pen") { sound.dim(); return setDialog({ kind: "next_pen" }); }
        sound.dim(); setDialog({ kind: job.resume ? "resume" : "restart" }); break;
      }
      case "done": sound.tap(); finish(); break;
      case "getready": sound.ready(); resetAll(); break;
      default: break;
    }
  }

  async function runAction(action) {
    if (!job) return;
    setBusy(true);
    try {
      const next = await sendAction(job.id, action);
      track("job_action", { action, state: job.state }, job.id);
      setJob((current) => current?.id === next.id && (next.updated ?? 0) >= (current.updated ?? 0) ? next : current);
      setDialog(null); sound.confirm();
    } catch (e) { showRequestError(e); } finally { setBusy(false); }
  }

  function showRequestError(error) {
    if (error.code === "plotter_disconnected") {
      setConfig((c) => ({ ...c, plotting: "live", plotterConnected: false }));
    } else if (error.code === "network_unavailable") {
      setConfig((c) => ({ ...c, networkAvailable: false }));
    } else notify(error.message);
  }

  async function onConfirm() {
    if (!dialog || busy || connectionPrompt) return;
    if (dialog.kind !== "generate") return runAction(dialog.kind);
    setBusy(true);
    try {
      const options = {
        style: style.id, paperSize, orientation, subjects, subjectCount: quotedGroupCount,
        words: style.wordsRequired ? words : "", caption, captionPosition, experienceStartedMs: started.current,
        ...captureTiming.current,
      };
      const signature = JSON.stringify(options);
      if (confirmedDraft.current?.signature !== signature || confirmedDraft.current?.photo !== photo) {
        confirmedDraft.current = { signature, photo, id: crypto.randomUUID(), confirmedAtMs: Date.now() };
      }
      const { id: jobId, confirmedAtMs } = confirmedDraft.current;
      const created = await createJob({ ...options, photo, jobId, confirmedAtMs });
      sessionStorage.setItem(STORAGE_KEY, created.id);
      track("job_submit", { style: style.id, paper_size: paperSize, orientation, subjects,
        group_size: quotedGroupCount ?? (subjects === "single" ? 1 : null), has_caption: Boolean(caption),
        caption_position: captionPosition, has_words: Boolean(style.wordsRequired && words) }, created.id);
      setDialog(null); setKeyboard(null); setJob(created); sound.confirm(); setTimeout(() => sound.drop(), 80);
    } catch (e) {
      track("job_submit_failed", { reason: reasonFor(e) });
      if (e.status === 422 && e.field === "body.photo") {
        setDialog(null); setKeyboard(null); setPhase("setup"); setPhotoError(e.message);
        sound.error();
      } else if (e.status === 422 && e.field === "body.caption") {
        setDialog(null); notify(e.message); setKeyboard("caption");
      } else showRequestError(e);
    } finally { setBusy(false); }
  }

  async function recheckConnection() {
    if (connectionPrompt === "camera") {
      setCameraAttempt((attempt) => attempt + 1);
      return;
    }
    setBusy(true);
    try {
      setConfig(await getConfig());
      setOnline(true);
    } catch (e) { notify(e.message); } finally { setBusy(false); }
  }

  // ---- labels
  const primaryLabel = {
    landing: restoring ? "Reconnecting…" : "Sketch", setup: checkingPhoto ? "Checking photo…" : photoError ? "Retake photo" : "Capture",
    pace: "Next", style: "Next", caption: "Next",
    recovery: job?.state === "failed" ? "Try again" : job?.state === "needs_pen" ? "Pen is ready" : job?.resume ? "Resume" : "Start again",
    done: "Resketch", getready: "Ready",
  }[screen];
  const primaryDisabled = restoring || (screen === "pace") || (screen === "style" && !style)
    || (screen === "setup" && (countdown !== null || checkingPhoto)) || busy;

  const photoSrc = photo || job?.photoUrl || "";
  const showLive = screen === "landing" || screen === "setup";
  const teaser = (screen === "style" || screen === "caption") && style ? style.previewUrl : null;
  const jobView = job?.state !== "cancelled" && ["creating", "drawing", "recovery", "done"].includes(screen);
  const passElapsed = job?.state === "drawing" && job.startedSeconds != null ? Math.max(0, now - job.startedSeconds) : 0;
  const timeLeft = job?.estimateSeconds != null ? job.estimateSeconds - (job.actualSeconds ?? 0) - passElapsed : null;
  const card = screen !== "landing" && (job?.paperSize || paperSize) === POSTCARD_PAPER ? fitPostcardCard(geo.card, cardOrientation) : geo.card;
  const statusTop = card.y + card.h + 56;

  return <main className="viewport">
    <div className={`stage s-${screen}`} data-screen={screen}>
      {screen === "landing" && <img className="doodles" src="/kiosk/img/doodles.svg" alt="" />}
      {screen === "landing" && !connectionPrompt && <button ref={wifiButton} type="button" className="wifi-btn"
        aria-label="Wi-Fi settings" aria-haspopup="dialog" aria-expanded={showWifi} onClick={openWifi}>
        <WifiIcon />
      </button>}

      {/* ---------- headlines (per screen) ---------- */}
      <Header screen={screen} job={job} />

      {/* ---------- the card ---------- */}
      <div className={`card ${card.hidden ? "hidden" : ""} ${cardOrientation}`}
        style={{ transform: `translate(${card.x}px, ${card.y}px)`, width: card.w, height: card.h }}>
        <div className="card-inner">
          {showLive && <video ref={attachVideo} className={`layer live ${subjects}`} autoPlay muted playsInline />}
          {showLive && camera !== "ready" && <div className="layer camera-msg">{camera === "unavailable" ? <>Camera not found<small>{PHONE_UPLOAD ? "Tap Sketch, then Upload photo." : ""}</small></> : "Waking the camera…"}</div>}
          {!showLive && photoSrc && <img className="layer" src={photoSrc} alt="Your photo" />}
          {showLive && <canvas ref={filterCanvas} className={`layer diag ${screen === "landing" && camera === "ready" ? "on" : ""}`} />}
          {teaser && <img key={teaser} className="layer diag on pop" src={teaser} alt={`${style.title} example`} />}
          {jobView && photoSketch && <img className={`layer diag ${previewReady ? "" : "on"}`} src={photoSketch} alt="" />}
          {jobView && job?.previewUrl && <img key={job.previewUrl} className={`layer pen-preview diag ${previewReady ? "on full" : ""}`}
            src={job.previewUrl} alt="Pen preview" onLoad={() => setPreviewReady(true)} />}
          {jobView && showArtwork && job?.artworkUrl && <img className="layer generated-artwork" src={job.artworkUrl} alt="Original Gemini artwork" />}
          {countdown !== null && <div className="countdown" key={countdown} style={{ opacity: COUNTDOWN_OPACITY }}>{countdown}</div>}
          {flash && <div className="flash" />}
        </div>
      </div>

      {/* ---------- landing polaroid with the plotter ---------- */}
      <div className={`polaroid landing-polaroid ${screen === "landing" ? "in" : ""}`}>
        <Plotter className="plotter" /><span>Drawn by a machine, line by line.</span>
      </div>
      {screen === "landing" && <p className="tagline">Come curious. Go custom.</p>}

      {/* ---------- setup controls ---------- */}
      <div className={`setup-controls ${POSTCARD_MODE ? "fixed-size" : ""} ${screen === "setup" ? "in" : ""}`} inert={screen !== "setup" || countdown !== null || checkingPhoto}>
        <Toggle label="People" value={subjects} options={[["single", "Single"], ["group", "Group"]]} onChange={(v) => { sound.toggle(); setSubjects(v); }} />
        <Toggle label="Orientation" className="toggle-orientation" value={orientation} options={[["portrait", "Portrait"], ["landscape", "Landscape"]]} onChange={(v) => { sound.toggle(); setOrientation(v); }} />
        {!POSTCARD_MODE && <Dropdown label="Paper size" value={paperSize} options={PAPER_OPTIONS} active={screen === "setup" && countdown === null && !checkingPhoto}
            onChange={(v) => { sound.toggle(); setPaperSize(v); }} />}
      </div>
      {PHONE_UPLOAD && <button className={`secondary upload-btn ${screen === "setup" ? "in" : ""}`} inert={screen !== "setup" || countdown !== null || checkingPhoto}
        onClick={() => { sound.dim(); setUploading(true); }}>
        <svg viewBox="0 0 40 40" aria-hidden="true"><rect x="9" y="3" width="22" height="34" rx="5" fill="none" stroke="currentColor" strokeWidth="3.5" /><path d="M20 26V12M14 17l6-6 6 6" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
        Upload photo</button>}
      {screen === "setup" && <p className="privacy">
        {demo ? "The photo check runs locally. The software preview uses saved artwork."
          : "Confirming sends your photo to Google Gemini. The kiosk removes the photo once the art is saved. Finished art stays 30 min. Failed or interrupted jobs keep files for up to 24 h."}
      </p>}

      {/* ---------- clipboard ---------- */}
      <div className={`clipboard ${geo.board || (orientation === "portrait" ? "right" : "bottom")} ${geo.board ? "in" : ""}`} inert={!geo.board}>
        <div className="board">
          <BoardClip className="board-clip" />
          <div className="sheet">
            {screen === "pace" && <div className="sheet-content" key="pace">
              <p className="step">02 · Pick a pace</p>
              <h2>How should we draw you?</h2>
              {subjects === "group" && subjectCount != null && <p className="group-count">{subjectCount === 1 ? "One face detected. Check everyone is in frame." : `Faces detected · ${subjectCount}`}</p>}
              <div className="pace-tile">
                {["simple", "complex"].map((l) => <button key={l} className={`pace ${l}`} onClick={() => { sound.pick(); setLevel(l); setStyleId(null); setPhase("style"); }}>
                  <Sketchy shape={l === "simple" ? "upper" : "lower"} seed={l === "simple" ? 3 : 7} fill />
                  <strong>{LEVELS[l].title}</strong><span>{levelRange(l) || "—"}</span>
                </button>)}
              </div>
            </div>}
            {screen === "style" && <div className="sheet-content" key="style">
              <p className="step">{POSTCARD_MODE ? "02" : "03"} · Pick a style {POSTCARD_MODE && <span className="swipe-hint">← Swipe left</span>}{!POSTCARD_MODE && <button className="chip" onClick={() => { sound.back(); setPhase("pace"); }}>← Change pace</button>}</p>
              <h2>{POSTCARD_MODE ? "Simple styles" : LEVELS[level]?.title || "Styles"}</h2>
              {subjects === "group" && <p className="group-count">
                {POSTCARD_MODE && subjectCount != null && (subjectCount === 1 ? "One face detected. Check everyone is in frame. " : "Faces detected · " + subjectCount + ". ")}
                Style examples use a sample portrait.
              </p>}
              <StyleRow>
                {styles.filter((s) => s.level === level).map((s) => <button key={s.id}
                  className={`style-card ${level} ${styleId === s.id ? "picked" : ""}`} onClick={() => { sound.pick(); setStyleId(s.id); }}>
                  <span className="teaser"><img src={s.previewUrl} alt="" /><Sketchy shape="rect" seed={s.id.length * 5} /></span>
                  <strong>{s.title}</strong><span>{range(s.lowSeconds, s.highSeconds)}</span>
                </button>)}
                {!styles.some((s) => s.level === level) && <p className="empty">{POSTCARD_MODE ? "Styles are unavailable right now." : "No styles here right now. Try the other pace."}</p>}
              </StyleRow>
            </div>}
            {screen === "caption" && <div className="sheet-content" key="caption">
              <p className="step">{POSTCARD_MODE ? "03" : "04"} · Sign it</p>
              <h2>Add a caption</h2>
              {style?.wordsRequired && <Field label="Words in your portrait" value={words} onOpen={() => { sound.keyboard(); setKeyboard("words"); }} />}
              <Field label="Caption (optional)" value={caption} onOpen={() => { sound.keyboard(); setKeyboard("caption"); }} />
              {caption.trim() && <div className="caption-position"><span>Place caption</span>
                <Toggle label="Caption position" value={captionPosition} options={CAPTION_POSITIONS} withIcons={false} onChange={(value) => { sound.toggle(); setCaptionPosition(value); }} />
              </div>}
              <div className="caption-foot">
                <div className="polaroid small"><Plotter className="plotter" /></div>
                <p><strong>{style?.title}</strong><br />{range(style?.lowSeconds, style?.highSeconds)} on the plotter</p>
              </div>
            </div>}
          </div>
        </div>
      </div>

      {/* ---------- creating / drawing / recovery status ---------- */}
      {["creating", "drawing", "recovery"].includes(screen) && job && <div className="status-block" style={{ top: statusTop }}>
        {screen !== "recovery" && <>
          <div className="polaroid status-polaroid"><Plotter className="plotter" speed={job.state === "paused" ? 0 : screen === "drawing" ? 1 : 0.8} /></div>
          <div className="status-text">
            <p className="status-title">{job.styleTitle}</p>
            {screen === "creating" ? <p>{job.state === "queued" ? "Waiting for its turn…" : job.state === "preparing" ? "Preparing pen paths…" : "Creating your sketch…"}</p>
              : <><p role="status">{job.control ? (job.control === "pause" ? "Pausing the plotter…" : "Stopping the plotter…")
                : job.state === "paused" ? "Drawing paused" : job.state === "ready" ? "Waiting for the plotter"
                  : job.simulated ? "Simulating the drawing" : "Estimated time left"}
                {timeLeft != null && !job.simulated && !job.control && job.state === "drawing" && <> · <strong>{clock(timeLeft)}</strong></>}</p>
                {job.estimateSeconds != null && <p>SVG drawing estimate · <strong>{clock(job.estimateSeconds)}</strong></p>}</>}
          </div>
          <div className="row drawing-actions">
            {job.state === "drawing" && <button className="secondary" disabled={busy || !!job.control} onClick={() => runAction("pause")}>Pause</button>}
            {job.state === "paused" && <button className="secondary" disabled={busy} onClick={() => setDialog({ kind: "resume" })}>Resume</button>}
            <button className="secondary" disabled={busy || !!job.control} onClick={() => setDialog({ kind: "stop" })}>Stop</button>
            <button className="secondary" disabled={busy || !!job.control} onClick={() => setDialog({ kind: "retake" })}>Retake</button>
          </div>
        </>}
        {screen === "recovery" && <Recovery job={job} demo={demo} busy={busy} onAction={(kind) => { sound.dim(); setDialog({ kind }); }} />}
        {job.artworkUrl && job.state !== "failed" && <button type="button" className="test-link artifact-link" onClick={() => setShowArtwork(!showArtwork)}>{showArtwork ? (job.previewUrl ? "Show pen preview" : "Show photo") : "Show Gemini artwork"}</button>}
      </div>}

      {/* ---------- done ---------- */}
      {screen === "done" && job && <div className="done-text" style={{ top: card.y + card.h + 44 }}>
        {job.state === "cancelled" ? <p>Drawing cancelled. Tap Resketch to start again.</p>
          : <><p>{job.simulated ? "Software preview complete." : "Take your portrait from the plotter."}</p>
            {demo && <p className="result-timing">This preview uses saved sample artwork.</p>}
            <div className="result-artifacts">
              {job.svgUrl && <a className="test-link artifact-link" href={job.svgUrl} download="portrait.svg">Save SVG</a>}
              {job.artworkUrl && <button type="button" className="test-link artifact-link" onClick={() => setShowArtwork(!showArtwork)}>{showArtwork ? "Show pen preview" : "Show Gemini artwork"}</button>}
            </div>
            <ResultTiming job={job} />
          </>}
      </div>}

      {/* ---------- get ready ---------- */}
      {screen === "getready" && <div className="getready">
        <PaperCheck className="paper-check big" paperSize={readyPaper} />
        <ol>
          <li><b>1</b>Take the finished portrait off the plotter.</li>
          <li><b>2</b>Put a fresh {paperStock(readyPaper)} in its place.{live && " Keep its long edge along the plotter base and secure the scrap tab."}</li>
          <li><b>3</b>Tap Ready.</li>
        </ol>
      </div>}

      {/* ---------- persistent controls ---------- */}
      <button className={`tab ${["setup", "pace", "style", "caption"].includes(screen) ? "in" : ""}`} onClick={onTab}
        inert={!["setup", "pace", "style", "caption"].includes(screen) || countdown !== null}>
        <span key={phase === "setup" ? "back" : "retake"}>{phase === "setup" ? "Go back" : "Retake"}</span>
      </button>

      <button className={`primary ${primaryLabel ? "in" : ""}`} disabled={primaryDisabled || !primaryLabel}
        style={{ transform: `translate(340px, ${geo.button}px)` }} onClick={onPrimary}>
        <span key={primaryLabel || "none"}>{primaryLabel}</span>
      </button>

      <EdgeClip className="edge-clip right" />
      <EdgeClip className="edge-clip bottom" />
      <span className={`status-dot ${online === false || plotterMissing || networkMissing ? "off" : live ? "live" : "sim"}`}
        title={online === false ? "Backend unreachable" : plotterMissing ? "Plotter disconnected" : networkMissing ? "Internet unavailable" : live ? "Plotter live" : "Plotter simulated"} />
      {config?.plotting === "simulate" && <span className="mode-label">Software preview</span>}

      {(toast || (screen === "setup" && photoError)) && <div className="toast" role="alert" onPointerDown={() => { setToast(""); setPhotoError(""); }}>
        {toast || photoError}
      </div>}

      {/* ---------- overlays ---------- */}
      {dialog && !connectionPrompt && <Dialog dialog={dialog} job={job} style={style} paperSize={job?.paperSize || paperSize} orientation={cardOrientation} live={live} busy={busy}
        onConfirm={onConfirm} onClose={() => { if (!busy) { sound.back(); setDialog(null); } }} />}

      {uploading && <UploadDialog demo={demo} onPhoto={acceptUpload} onClose={() => { sound.back(); setUploading(false); }} />}

      {keyboard && <Keyboard label={keyboard === "words" ? "Words in your portrait" : "Caption"}
        value={keyboard === "words" ? words : caption} max={CAPTION_MAX}
        onChange={keyboard === "words" ? setWords : setCaption}
        onClose={() => { sound.keyboard(); setKeyboard(null); }} />}

      {idle >= IDLE_PROMPT_SECONDS && screen !== "done" && <div className="overlay idle" onPointerDown={() => setIdle(0)}>
        <div className="modal">
          <h2>Still there?</h2>
          <p>Tap anywhere to keep going. We'll start over in {Math.max(0, IDLE_RESET_SECONDS - idle)}s.</p>
        </div>
      </div>}
      {connectionPrompt && !showWifi && <div className="overlay dim" key={connectionPrompt}>
        <div className="modal" role="alertdialog" aria-modal="true" aria-labelledby="connection-prompt-title"
          aria-describedby="connection-prompt-description">
          <h2 id="connection-prompt-title">{CONNECTION_PROMPTS[connectionPrompt][0]}</h2>
          <p id="connection-prompt-description">{connectionPrompt === "camera" && cameraPermissionDenied
            ? "Allow camera access in the browser, then check the connection again."
            : CONNECTION_PROMPTS[connectionPrompt][1]}</p>
          <div className="row">
            {connectionPrompt === "camera" && PHONE_UPLOAD && <button className="secondary" onClick={() => {
              setUsingPhone(true);
              if (screen === "landing") { started.current = Date.now(); setPhase("setup"); }
              else setUploading(true);
            }}>Use phone photo</button>}
            <button className="primary inline" autoFocus disabled={busy} onClick={recheckConnection}>
              {busy ? "Checking…" : "Check connection"}
            </button>
          </div>
          {screen === "landing" && <button ref={wifiButton} type="button" className="chip connection-wifi"
            aria-label="Wi-Fi settings" aria-haspopup="dialog" onClick={openWifi}>Wi-Fi settings</button>}
        </div>
      </div>}
      {showWifi && <WifiDialog onClose={closeWifi} mode={config?.wifiMode} />}
    </div>
  </main>;
}

function Header({ screen, job }) {
  const content = {
    landing: [null, <>Sketch yourself<br />on Custom Katte</>, "Take a photo. Our plotter draws you, line by line."],
    setup: ["01 · Set up", "Strike a pose.", null],
    creating: [null, "Making your sketch.", "Look at the plotter — it starts in a moment."],
    drawing: [null, "Look at the plotter.", "Your portrait is being drawn right now."],
    recovery: [null, job?.state === "failed" ? "That didn't work." : job?.state === "needs_pen" ? "Change the pen." : "The plotter stopped.", null],
    done: [null, job?.state === "cancelled" ? "Drawing cancelled." : "Made at Katte. Made by you.", null],
    getready: [null, "Get the plotter ready.", "For the next visitor."],
  }[screen];
  if (!content) return null;
  const [step, title, sub] = content;
  return <header className={`header h-${screen}`} key={screen + (typeof title === "string" ? title : "")}>
    {step && <p className="step">{step}</p>}
    <h1>{title}</h1>
    {sub && <p className="sub">{sub}</p>}
  </header>;
}

function Toggle({ label, value, options, onChange, className = "", withIcons = true }) {
  const index = options.findIndex(([k]) => k === value);
  return <div className={`toggle ${className}`} role="radiogroup" aria-label={label}>
    <span className="thumb" style={{ width: `${100 / options.length}%`, transform: `translateX(${index * 100}%)` }} />
    {options.map(([k, label]) => <button key={k} type="button" role="radio" aria-checked={value === k} className={value === k ? "on" : ""}
      onClick={() => value !== k && onChange(k)}>{withIcons && <Icon name={k} />}{label}</button>)}
  </div>;
}

// Touch dropdown in the toggle style: a big button, and a list that opens upwards over the photo card.
// A tap outside lands on a backdrop that stays until the click ends, so it never also presses what is underneath.
function Dropdown({ label, value, options, onChange, active = true }) {
  const [open, setOpen] = useState(false);
  const button = useRef(null);
  const list = useRef(null);
  const current = options.find(([k]) => k === value) || options[0];
  useEffect(() => { if (!active) setOpen(false); }, [active]);
  useEffect(() => { if (open) list.current?.querySelector('[aria-selected="true"]')?.focus(); }, [open]);
  const close = () => { setOpen(false); button.current?.focus(); };
  const pick = (k) => { close(); if (k !== value) onChange(k); };
  const move = (e) => {
    const items = [...(list.current?.querySelectorAll('[role="option"]') || [])];
    const i = items.indexOf(document.activeElement);
    const to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: items.length - 1 }[e.key];
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); close(); }
    else if (to !== undefined) { e.preventDefault(); items[Math.max(0, Math.min(items.length - 1, to))]?.focus(); }
    else if ((e.key === "Enter" || e.key === " ") && i >= 0) { e.preventDefault(); pick(items[i].dataset.value); }
  };
  return <div className={`dropdown ${open ? "open" : ""}`}>
    <button ref={button} type="button" className="dropdown-button" aria-haspopup="listbox" aria-expanded={open}
      aria-label={`${label}: ${current[1]}, ${current[2]}`} onClick={() => setOpen(!open)}
      onKeyDown={(e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setOpen(true); } }}>
      <span className="dropdown-value">{current[1]}<small>{current[2]}</small></span>
      <svg className="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 15l7-7 7 7" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
    </button>
    {open && <>
      <div className="dropdown-backdrop" onClick={close} />
      <ul ref={list} role="listbox" aria-label={label} className="dropdown-list" onKeyDown={move}>
        {options.map(([k, text, sub]) => <li key={k} role="option" tabIndex={-1} data-value={k} aria-selected={k === value}
          className={k === value ? "on" : ""} onClick={() => pick(k)}><strong>{text}</strong><span>{sub}</span></li>)}
      </ul>
    </>}
  </div>;
}

function Field({ label, value, onOpen }) {
  return <button className="field" onClick={onOpen}>
    <span className="field-label">{label}</span>
    <span className={`field-value ${value ? "" : "empty"}`}>{value || `Up to ${CAPTION_MAX} characters`}</span>
    <span className="field-count">{length(value)}/{CAPTION_MAX}</span>
  </button>;
}

function Recovery({ job, demo, busy, onAction }) {
  const canCancel = CANCEL_STATES.includes(job.state);
  const pen = job.passes?.[job.passIndex]?.name;
  const aiError = job.errorCode?.startsWith("gemini_") ? job.error : null;
  return <div className="recovery">
    <p>{job.state === "failed" ? (aiError || (demo ? "We couldn't make your sketch this time. Tap Try again."
      : "We couldn't make your sketch. Try again may request a new Gemini image."))
      : job.state === "needs_pen" ? `Put the ${pen || "next"} pen in the plotter.`
      : "Check the paper hasn't moved, then carry on."}</p>
    <div className="row">
      {job.state === "interrupted" && job.resume && <button className="secondary" disabled={busy} onClick={() => onAction("restart")}>Start again on fresh paper</button>}
      {canCancel && <button className="secondary" disabled={busy} onClick={() => onAction("cancel")}>Cancel</button>}
      <button className="secondary" disabled={busy} onClick={() => onAction("retake")}>Retake</button>
    </div>
  </div>;
}

function ResultTiming({ job }) {
  const timings = [["Total", job.timing.experience_seconds], ["Gemini", job.timing.gemini_seconds],
    [job.simulated ? "Simulation" : "Plotter", job.timing.plot_seconds]];
  const completed = timings.filter(([, value]) => Number.isFinite(value));
  const captureToGemini = job.timing.capture_to_gemini_seconds;
  return <>
    {completed.length > 0 && <p className="result-timing">{completed.map(([label, value]) => `${label} ${clock(value)}`).join(" · ")}</p>}
    {Number.isFinite(captureToGemini) && <p className="result-timing">Capture to Gemini {captureToGemini.toFixed(2)}s</p>}
  </>;
}

function Dialog({ dialog, job, style, paperSize, orientation, live, busy, onConfirm, onClose }) {
  const paper = paperLabel(paperSize);
  const paperSetup = "Load the sheet with its long edge along the plotter base. Check the pen, home-corner scrap tab, and drawing area.";
  const copy = {
    generate: { title: "Sketch the portrait?", body: <><p>{style?.title} · {paper} · {orientation}</p><p className="muted">Approximate drawing time</p>
      <p className="big">{range(style?.lowSeconds, style?.highSeconds)}</p></>, paper: `I have placed the matching ${paperStock(paperSize)} on the plotter.`, detail: paperSetup },
    resume: { title: "Carry on drawing?", body: <p>The plotter will pick up where it stopped.</p>, paper: "Check the sheet hasn't moved", detail: "Confirm that the pen is mounted and the drawing area is clear." },
    restart: { title: "Start again?", body: <p>Your portrait will be drawn again from the beginning.</p>, paper: `Put a fresh ${paperStock(paperSize)} on the plotter`, detail: paperSetup },
    next_pen: { title: "Pen ready?", body: <p>Put the {job?.passes?.[job?.passIndex]?.name || "next"} pen in the plotter.</p>, paper: "Keep the same sheet in place", detail: "Keep the home-corner scrap tab secure and the drawing area clear." },
    cancel: { title: "Cancel this drawing?", body: <p>Your portrait won't be drawn.</p>, paper: null },
    stop: { title: "Stop this drawing?", body: <p>This ends the current portrait.</p>, paper: null, confirm: "Stop drawing" },
    retake: { title: "Retake the photo?", body: <p>The current portrait will end and the kiosk will return to the camera.</p>, paper: null, confirm: "Retake photo" },
  }[dialog.kind];
  return <div className="overlay dim" onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="modal" role="dialog" aria-modal="true">
      <h2>{copy.title}</h2>
      {copy.body}
      {copy.paper && <div className="paper-row"><PaperCheck className="paper-check" paperSize={paperSize} /><p>{copy.paper}</p>
        {live && copy.detail && <p className="paper-detail">{copy.detail}</p>}</div>}
      <div className="row">
        <button className="secondary" disabled={busy} onClick={onClose}>{dialog.kind === "cancel" ? "Keep drawing" : "Not yet"}</button>
        <button className="primary inline" disabled={busy} onClick={onConfirm}>{busy ? "One moment…" : copy.confirm || (dialog.kind === "cancel" ? "Yes, cancel" : "Confirm")}</button>
      </div>
    </div>
  </div>;
}
