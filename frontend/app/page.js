"use client";

import { useCallback, useEffect, useRef, useState } from "react";

const API = "/api/kiosk";
const paperDimensions = { A4: [210, 297], A5: [148, 210], A6: [105, 148] };
const defaults = { paper_size: "A6", orientation: "portrait", subjects: "single" };
const finished = ["complete", "cancelled"];
const drawingStates = ["ready", "drawing", "interrupted", "needs_pen"];
const captions = ["top", "bottom", "left", "right"];

async function request(path, body, signal) {
  const response = await fetch(API + path, {
    ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
    cache: "no-store",
    signal,
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    const error = new Error(typeof detail === "string" ? detail : detail?.[0]?.message || "The kiosk could not complete that step.");
    error.retakePhoto = response.status === 422 && detail?.[0]?.field === "body.photo";
    throw error;
  }
  return data;
}

function duration(seconds) {
  if (!Number.isFinite(seconds)) return "Estimating";
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  return minutes ? `${minutes}m ${whole % 60}s` : `${whole}s`;
}

function range(estimate) {
  return estimate ? `${Math.max(1, Math.floor(estimate.low_seconds / 60))}–${Math.ceil(estimate.high_seconds / 60)} min` : "Estimate pending";
}

function fileURL(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

function Choice({ title, options, value, onChange }) {
  return <fieldset>
    <legend>{title}</legend>
    <div className="choices">{options.map(([key, label]) =>
      <button key={key} type="button" className="choice" aria-pressed={value === key}
        onClick={() => onChange(key)}>{label}</button>
    )}</div>
  </fieldset>;
}

function Diagonal({ upper, lower, label }) {
  return <div className="diagonal" aria-label={label}>
    <div className="upper">{upper}</div>
    <div className="lower">{lower}</div>
  </div>;
}

function Sheet({ src, orientation, alt, className = "" }) {
  return <div className={`sheet ${orientation} ${className}`}>
    {src && <img src={src} alt={alt} />}
  </div>;
}

export default function VisitorKiosk() {
  const [screen, setScreen] = useState(1);
  const [options, setOptions] = useState(defaults);
  const [config, setConfig] = useState(null);
  const [styles, setStyles] = useState([]);
  const [camera, setCamera] = useState("loading");
  const [countdown, setCountdown] = useState(null);
  const [checkingPhoto, setCheckingPhoto] = useState(false);
  const [photoRejected, setPhotoRejected] = useState(false);
  const [sample, setSample] = useState(false);
  const [photo, setPhoto] = useState("");
  const [picker, setPicker] = useState(false);
  const [level, setLevel] = useState("");
  const [selected, setSelected] = useState("");
  const [words, setWords] = useState("");
  const [caption, setCaption] = useState("");
  const [position, setPosition] = useState("bottom");
  const [dialog, setDialog] = useState(null);
  const [job, setJob] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const media = useRef(null);
  const video = useRef(null);
  const epoch = useRef(0);
  const confirmed = useRef(null);
  const experienceStarted = useRef(null);

  const style = styles.find((item) => item.id === selected);
  const example = styles.find((item) => item.id === "continuous")?.preview_url || `${API}/styles/continuous/preview`;
  const demo = config?.generation === "demo";

  const stopCamera = useCallback(() => {
    epoch.current += 1;
    media.current?.getTracks().forEach((track) => track.stop());
    media.current = null;
  }, []);

  const startCamera = useCallback(async () => {
    if (media.current) {
      if (video.current) video.current.srcObject = media.current;
      return;
    }
    const token = ++epoch.current;
    setCamera("loading");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false, video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      if (token !== epoch.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      media.current = stream;
      if (video.current) video.current.srcObject = stream;
      setCamera("ready");
    } catch {
      if (token === epoch.current) setCamera("unavailable");
    }
  }, []);

  const attachVideo = useCallback((element) => {
    video.current = element;
    if (element && media.current) element.srcObject = media.current;
  }, []);

  useEffect(() => {
    request("/config").then(setConfig).catch((e) => setError(e.message));
    const prior = sessionStorage.getItem("visitor-portrait-job");
    if (prior) request(`/jobs/${prior}`).then(setJob).catch(() => sessionStorage.removeItem("visitor-portrait-job"));
    return stopCamera;
  }, [stopCamera]);

  useEffect(() => {
    if ((screen === 1 || screen === 2) && !job && !sample) startCamera();
    else stopCamera();
  }, [screen, Boolean(job), sample, startCamera, stopCamera]);

  useEffect(() => {
    const abort = new AbortController();
    request(`/styles?${new URLSearchParams(options)}`, null, abort.signal)
      .then(setStyles).catch((e) => { if (e.name !== "AbortError") setError(e.message); });
    return () => abort.abort();
  }, [options]);

  useEffect(() => {
    if (!job || finished.includes(job.state)) return;
    const abort = new AbortController();
    const poll = setInterval(() => request(`/jobs/${job.id}`, null, abort.signal)
      .then(setJob).catch((e) => { if (e.name !== "AbortError") setError(e.message); }), 750);
    return () => { clearInterval(poll); abort.abort(); };
  }, [job?.id, job?.state]);

  const capture = useCallback(async () => {
    setCheckingPhoto(true);
    setCountdown(null);
    try {
      let candidate;
      if (sample) {
        const result = await fetch(`${API}/sample-photo?subjects=${options.subjects}`);
        if (!result.ok) throw new Error("The saved photo is unavailable.");
        candidate = await fileURL(await result.blob());
      } else {
        const live = video.current;
        if (!live?.videoWidth) throw new Error("The camera is still getting ready. Try again.");
        const canvas = document.createElement("canvas");
        const [paperWidth, paperHeight] = paperDimensions[options.paper_size];
        const aspect = options.orientation === "portrait" ? paperWidth / paperHeight : paperHeight / paperWidth;
        canvas.width = Math.round(Math.min(1440, 1440 * aspect));
        canvas.height = Math.round(canvas.width / aspect);
        const context = canvas.getContext("2d");
        const scale = (options.subjects === "group" ? Math.min : Math.max)(
          canvas.width / live.videoWidth, canvas.height / live.videoHeight,
        );
        const w = live.videoWidth * scale, h = live.videoHeight * scale;
        context.fillStyle = "#fff";
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.drawImage(live, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h);
        candidate = canvas.toDataURL("image/jpeg", 0.90);
      }
      await request("/photo-check", { photo: candidate, subjects: options.subjects });
      setPhoto(candidate);
      setPhotoRejected(false);
      setPicker(false); setLevel(""); setSelected(""); setWords(""); setCaption("");
      confirmed.current = null;
      setScreen(3);
    } catch (e) {
      setPhotoRejected(Boolean(e.retakePhoto));
      setError(e.message);
    } finally {
      setCheckingPhoto(false);
    }
  }, [sample, options]);

  useEffect(() => {
    if (countdown === null) return;
    const timer = setTimeout(() => {
      if (countdown === 1) capture();
      else setCountdown(countdown - 1);
    }, 1000);
    return () => clearTimeout(timer);
  }, [countdown, capture]);

  function change(key, value) {
    setOptions((current) => ({ ...current, [key]: value }));
  }

  function retake() {
    setPicker(false); setLevel(""); setError(""); setPhotoRejected(false); setScreen(2);
  }

  async function confirm() {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (dialog === "generate") {
        const id = confirmed.current ||= crypto.randomUUID();
        const committed = await request("/jobs", { job_id: id, style: selected, ...options, photo,
          experience_started_ms: experienceStarted.current,
          words: style?.words_required ? words : "", caption, caption_position: position, paper_ready: true });
        sessionStorage.setItem("visitor-portrait-job", committed.id);
        setJob(committed);
      } else {
        setJob(await request(`/jobs/${job.id}/action`, { action: dialog, paper_ready: true }));
      }
      setDialog(null);
    } catch (e) {
      if (dialog === "generate" && e.retakePhoto) {
        setDialog(null);
        retake();
        setPhotoRejected(true);
      }
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    sessionStorage.removeItem("visitor-portrait-job");
    confirmed.current = null;
    experienceStarted.current = null;
    setJob(null); setScreen(1); setPhoto(""); setSelected(""); setError("");
    setOptions(defaults); setSample(false); setCaption(""); setWords(""); setPosition("bottom");
    setPhotoRejected(false);
  }

  const activeScreen = job ? finished.includes(job.state) ? 7
    : drawingStates.includes(job.state) ? 6 : 5 : screen;
  const cameraVideo = <video ref={attachVideo} autoPlay muted playsInline className={options.subjects === "group" ? "contained" : ""} />;
  const startCapture = () => { setError(""); setCountdown(5); };
  const actions = {
    resume: ["Resume drawing?", "Confirm the same sheet is still aligned and the pen is ready."],
    restart: ["Start again on fresh paper?", "Load the same paper size in the same position and secure the home-corner scrap tab."],
    next_pen: ["Continue with the next pen?", `Mount the ${job?.passes?.[job.pass_index]?.name || "next"} pen. Keep the sheet and home-corner scrap tab secured.`],
    cancel: ["Cancel this drawing?", "The plot will be removed from the queue."],
    retry: ["Retry this sketch?", "If no generated image was saved, retrying sends a new Gemini request."],
  };

  return <main className="kiosk">
    <header className="masthead">
      <span>Visitor Portrait</span>
      <div>{demo && <span className="mode">Software preview</span>}<span className="step"> {activeScreen} / 7</span></div>
    </header>
    {error && !dialog && <p className="error" role="alert">{error}</p>}

    {activeScreen === 1 && <section className="stack welcome">
      <h1>Turn your photo into a drawing</h1>
      <Diagonal label="Live camera and saved sketch example"
        upper={<>{cameraVideo}{camera !== "ready" && <span className="camera-label">Camera preview</span>}</>}
        lower={<img src={example} alt="Example of a continuous-line portrait" />} />
      <button className="primary" onClick={() => { experienceStarted.current = Date.now(); setError(""); setScreen(2); }}>Start portrait</button>
    </section>}

    {activeScreen === 2 && <section className="stack">
      <h1>Set up your photo</h1>
      <p>Load the sheet with its long edge parallel to the plotter base. Choose the paper size and how the drawing should face.</p>
      <div className="capture-layout">
        <div className={`camera-box ${options.orientation}`}>
          {sample ? <img src={`${API}/sample-photo?subjects=${options.subjects}`} alt="Saved sample photo" /> : cameraVideo}
          {!sample && camera !== "ready" && <span className="camera-label">Camera unavailable</span>}
          {countdown !== null && <span className="countdown" aria-live="polite">{countdown}</span>}
        </div>
        <div className="form" inert={countdown !== null || checkingPhoto}>
          <Choice title="Paper size" value={options.paper_size} onChange={(v) => change("paper_size", v)}
            options={Object.keys(paperDimensions).map((paper) => [paper, paper])} />
          <Choice title="Drawing orientation" value={options.orientation} onChange={(v) => change("orientation", v)}
            options={[["portrait","Portrait"],["landscape","Landscape"]]} />
          <Choice title="Who’s in the photo?" value={options.subjects} onChange={(v) => change("subjects", v)}
            options={[["single","Single"],["group","Group"]]} />
          {camera === "unavailable" && !sample && <button onClick={startCamera}>Try camera again</button>}
          {demo && <button onClick={() => setSample(!sample)}>{sample ? "Use live camera" : "Use saved sample photo"}</button>}
          <button className="primary" onClick={startCapture} disabled={(!sample && camera !== "ready") || countdown !== null || checkingPhoto}>
            {photoRejected ? "Retake photo" : "Take photo"}
          </button>
        </div>
      </div>
      {checkingPhoto && <p role="status">Checking photo…</p>}
    </section>}

    {activeScreen === 3 && <section className="stack">
      <h1>{picker ? "Choose a style" : "Review your photo"}</h1>
      <div className="review-layout">
        <div className="stack">
          <Sheet src={photo} orientation={options.orientation} alt="Captured photo" className="photo-sheet" />
          <button onClick={retake}>Retake photo</button>
        </div>
        {!picker ? <button className="primary" onClick={() => setPicker(true)}>Choose a style →</button>
          : <div className="style-panel">
              <div className="levels" aria-label="Drawing time categories">
                <button className="simple" aria-pressed={level === "simple"} onClick={() => setLevel("simple")}>Simple</button>
                <button className="complex" aria-pressed={level === "complex"} onClick={() => setLevel("complex")}>Complex</button>
              </div>
              {level && <div className="gallery" aria-label={`${level} styles`}>
                {styles.filter((item) => item.approximate.level === level).map((item) =>
                  <button key={item.id} className="style-card" onClick={() => { setSelected(item.id); setError(""); setScreen(4); }}>
                    <Sheet src={item.preview_url} orientation={options.orientation} alt={`${item.title} example`} />
                    <strong>{item.title}</strong><span>{range(item.approximate)}</span>
                  </button>
                )}
                {styles.every((item) => item.approximate.level !== level) && <p>Choose the other timing category to see more styles.</p>}
              </div>}
            </div>}
      </div>
    </section>}

    {activeScreen === 4 && style && <section className="stack">
      <h1>{style.title}</h1>
      <div className="review-layout">
        <div className="stack">
          <Diagonal label="Captured photo and style example" upper={<img src={photo} alt="Captured photo" />}
            lower={<img src={style.preview_url} alt="Saved style example" />} />
          <span className="muted">Photo and style example</span>
        </div>
        <div className="form">
          {style.words_required && <label>Words in the portrait <input value={words} maxLength={20}
            onChange={(e) => setWords(e.target.value)} placeholder="Up to 20 characters" /></label>}
          <label>Caption (optional) <input value={caption} maxLength={20} onChange={(e) => setCaption(e.target.value)} placeholder="Up to 20 characters" /></label>
          {caption.trim() && <Choice title="Caption position" options={captions.map((p) => [p, p[0].toUpperCase() + p.slice(1)])}
            value={position} onChange={setPosition} />}
          <div className="row"><button onClick={() => setScreen(3)}>Back</button><button onClick={retake}>Retake photo</button></div>
          <button className="primary" disabled={style.words_required && !words.trim()} onClick={() => { setError(""); setDialog("generate"); }}>Generate</button>
        </div>
      </div>
    </section>}

    {activeScreen === 5 && job && <section className="stack centered" aria-live="polite">
      <h1>{job.state === "failed" ? "Your sketch needs attention" : "Creating your sketch"}</h1>
      <Sheet src={job.photo_url} orientation={job.orientation} alt="Your captured photo" className="photo-sheet" />
      {job.state === "failed" ? <>
        <p className="error">{job.error}</p>
        <div className="row"><button onClick={() => setDialog("retry")}>Retry</button><button onClick={() => setDialog("cancel")}>Cancel</button></div>
      </> : <p>{job.state === "queued" ? "Waiting for its turn" : job.state === "preparing" ? "Preparing the SVG and drawing estimate" : "Preparing the illustration"}</p>}
    </section>}

    {activeScreen === 6 && job && <section className="stack centered" aria-live="polite">
      <h1>{job.state === "needs_pen" ? "Change the pen" : job.state === "interrupted" ? "Drawing interrupted" : job.state === "ready" ? "Ready to draw" : "Drawing your portrait"}</h1>
      <Sheet src={job.preview_url} orientation={job.orientation} alt="Fitted pen path preview" />
      <p>{job.style_title} · {job.paper_size} {job.orientation} · {duration(job.estimate_seconds)} drawing estimate</p>
      {job.simulated && <p className="muted">Simulating the drawing</p>}
      {job.state === "drawing" && !job.simulated && <p className="muted">Use the NextDraw Pause button to interrupt the drawing.</p>}
      {job.state === "interrupted" && <div className="stack"><p className="error">{job.error}</p><div className="row">
        {job.resume && <button onClick={() => setDialog("resume")}>Resume</button>}
        <button onClick={() => setDialog("restart")}>Restart on fresh paper</button>
        <button onClick={() => setDialog("cancel")}>Cancel</button>
      </div></div>}
      {job.state === "needs_pen" && <div className="row"><button className="primary" onClick={() => setDialog("next_pen")}>Pen is ready</button>
        <button onClick={() => setDialog("cancel")}>Cancel</button></div>}
    </section>}

    {activeScreen === 7 && job && <section className="stack centered">
      <h1>{job.state === "cancelled" ? "Drawing cancelled" : job.simulated ? "Preview complete" : "Your portrait is ready"}</h1>
      {job.state === "complete" && <>
        <Sheet src={job.preview_url} orientation={job.orientation} alt="Finished portrait layout" />
        {!job.simulated && <p>
          {job.timing?.experience_seconds != null && `Total ${duration(job.timing.experience_seconds)} · `}
          {job.timing?.gemini_seconds != null && `Gemini ${duration(job.timing.gemini_seconds)} · `}
          Plotter {duration(job.timing?.plot_seconds)}
        </p>}
        <a href={job.svg_url} download="portrait.svg">Save SVG</a>
      </>}
      <button className="primary" onClick={reset}>Start a new portrait</button>
    </section>}

    {dialog && <div className="overlay"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="question">
      {dialog === "generate" ? <>
        <h2 id="question">Generate this portrait?</h2>
        <p>{style?.title} · {options.paper_size} {options.orientation}</p>
        <p>Approximate drawing time <strong>{range(style?.approximate)}</strong></p>
        <p>{config?.plotting === "live" ? "Confirm the selected sheet size is loaded with its long edge along the plotter base, and the pen and home-corner scrap tab are ready." : "This walkthrough uses simulated plotting."}</p>
      </> : <><h2 id="question">{actions[dialog]?.[0]}</h2><p>{actions[dialog]?.[1]}</p></>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row"><button disabled={busy} onClick={() => { setDialog(null); setError(""); }}>Back</button>
        <button className="primary" disabled={busy} onClick={confirm}>{busy ? "Working…" : "Confirm"}</button></div>
    </section></div>}
  </main>;
}
