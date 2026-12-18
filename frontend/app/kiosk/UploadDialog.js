"use client";
// "Upload photo": QR code → visitor's phone → photo appears here. All relay calls are in ./upload.js.
import { useCallback, useEffect, useRef, useState } from "react";
import qrcode from "qrcode-generator";
import { closeUploadSession, createUploadSession, getUploadSession, sendTestPhoto } from "./upload";
import { PHONE_UPLOAD_TEST_LINK, UPLOAD_POLL_MS } from "./settings";
import { sound } from "./sound";

function QR({ text }) {
  const qr = qrcode(0, "M");
  qr.addData(text); qr.make();
  const n = qr.getModuleCount();
  let d = "";
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.isDark(r, c)) d += `M${c} ${r}h1v1h-1z`;
  return <svg className="qr" viewBox={`-3 -3 ${n + 6} ${n + 6}`} shapeRendering="crispEdges" role="img" aria-label="QR code to upload a photo">
    <rect x="-3" y="-3" width={n + 6} height={n + 6} fill="#fff" /><path d={d} fill="#000" />
  </svg>;
}

function shrink(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const s = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
      const c = document.createElement("canvas");
      c.width = Math.round(img.naturalWidth * s); c.height = Math.round(img.naturalHeight * s);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(img.src); resolve(c.toDataURL("image/jpeg", 0.88));
    };
    img.onerror = reject;
    img.src = URL.createObjectURL(file);
  });
}
const mmss = (ms) => { const s = Math.max(0, Math.ceil(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

export default function UploadDialog({ demo, onPhoto, onClose }) {
  const [state, setState] = useState("starting"); // starting | waiting | received | expired | error
  const [session, setSession] = useState(null);
  const [photo, setPhoto] = useState(null);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const file = useRef(null);
  const live = useRef(null);
  const open = useRef(true); // false once the dialog has closed
  const attempt = useRef(0); // only the newest "make a code" request may show its code
  const showTest = PHONE_UPLOAD_TEST_LINK === true || (PHONE_UPLOAD_TEST_LINK === "demo" && demo);

  // Every new code asks the relay again, so it carries the kiosk's current Wi-Fi address.
  const start = useCallback(async () => {
    const mine = ++attempt.current;
    if (live.current) { closeUploadSession(live.current); live.current = null; }
    setState("starting"); setSession(null); setPhoto(null); setError("");
    try {
      const s = await createUploadSession();
      if (!open.current || mine !== attempt.current) { closeUploadSession(s.id); return; } // closed or superseded meanwhile
      live.current = s.id; setNow(Date.now()); setSession(s); setState("waiting");
    } catch (e) {
      if (open.current && mine === attempt.current) { setError(e.message); setState("error"); }
    }
  }, []);

  useEffect(() => {
    open.current = true;
    start();
    return () => { open.current = false; if (live.current) closeUploadSession(live.current); live.current = null; };
  }, [start]);

  useEffect(() => {
    if (state !== "waiting" || !session) return undefined;
    const t = setInterval(async () => {
      setNow(Date.now());
      try {
        const s = await getUploadSession(session.id);
        if (live.current !== session.id) return; // a newer code took over
        if (s.state === "received" && s.photo) { setPhoto(s.photo); setState("received"); sound.pick(); }
        else if (s.state === "expired" || Date.now() > session.expiresAt) setState("expired");
      } catch (e) {
        // The relay forgot this code (restarted or cleaned up): offer a new one instead of waiting forever.
        if (live.current === session.id && (e.status === 404 || Date.now() > session.expiresAt)) setState("expired");
        /* otherwise keep waiting; the relay may blink */
      }
    }, UPLOAD_POLL_MS);
    return () => clearInterval(t);
  }, [state, session]);

  async function testFile(e) {
    const f = e.target.files?.[0]; e.target.value = "";
    if (!f) return;
    try {
      const data = await shrink(f);
      if (state === "waiting" && session) await sendTestPhoto(session, data); // same path as a phone
      else { setPhoto(data); setState("received"); }
    } catch (err) { setError(err.message || "Couldn't read that file."); }
  }

  return <div className="overlay dim" onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="modal upload-modal" role="dialog" aria-modal="true">
      {state !== "received" && <>
        <h2>Upload from your phone</h2>
        <div className="qr-box">
          {state === "waiting" && session ? <QR text={session.uploadUrl} />
            : <div className="qr-empty">{state === "starting" ? "Making your code…" : state === "expired" ? "This code has expired." : error}</div>}
        </div>
        {state === "waiting" && session && <p className="qr-url">{session.uploadUrl.replace(/^https?:\/\//, "")}</p>}
        <ol className="qr-steps">
          <li><b>1</b>Scan with your phone camera</li>
          <li><b>2</b>Pick one photo</li>
          <li><b>3</b>It appears here</li>
        </ol>
        {state === "waiting" && session && <p className="muted">{session.network === "internet"
          ? "Works on mobile data or any Wi-Fi" : "Your phone must be on the same Wi-Fi as the kiosk"} · code expires in {mmss(session.expiresAt - now)}</p>}
        <div className="row">
          <button className="secondary" onClick={onClose}>Cancel</button>
          {(state === "expired" || state === "error") && <button className="primary inline" onClick={() => { sound.tap(); start(); }}>New code</button>}
        </div>
      </>}
      {state === "received" && photo && <>
        <h2>Use this photo?</h2>
        <div className="upload-preview"><img src={photo} alt="Photo from your phone" /></div>
        <div className="row">
          <button className="secondary" onClick={() => { sound.back(); start(); }}>Try another</button>
          <button className="primary inline" onClick={() => { sound.confirm(); live.current && closeUploadSession(live.current); live.current = null; onPhoto(photo); }}>Use photo</button>
        </div>
      </>}
      {showTest && state !== "received" && <>
        <button className="link test-link" onClick={() => file.current?.click()}>Test without a phone: pick a file</button>
        <input ref={file} type="file" accept="image/*" hidden onChange={testFile} />
      </>}
    </div>
  </div>;
}
