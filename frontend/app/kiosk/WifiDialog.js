"use client";
// Operator Wi-Fi settings, opened from the small Wi-Fi icon on the landing screen.
// All network calls are in ./wifi.js.
// The password lives only in this component's state: it is cleared on success, Back and close.
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import Keyboard from "./Keyboard";
import { sound } from "./sound";
import {
  connectWifi, getWifiStatus, scanWifi, SIMULATED_PASSWORD, WIFI_PASSWORD_MAX, WIFI_PASSWORD_MIN,
} from "./wifi";

const length = (text) => Array.from(text).length;
// Caret steps in UTF-16 indices (what the input's selection uses), never splitting a surrogate pair.
const isHigh = (c) => c >= 0xd800 && c <= 0xdbff;
const isLow = (c) => c >= 0xdc00 && c <= 0xdfff;
const prevIndex = (t, i) => (i <= 0 ? 0 : i >= 2 && isLow(t.charCodeAt(i - 1)) && isHigh(t.charCodeAt(i - 2)) ? i - 2 : i - 1);
const nextIndex = (t, i) => (i >= t.length ? t.length : isHigh(t.charCodeAt(i)) && isLow(t.charCodeAt(i + 1)) ? i + 2 : i + 1);
const keepFocus = (e) => e.preventDefault(); // on mousedown: the tap must not move focus or the caret out of the field
const strength = (signal) => (signal >= 75 ? "strong" : signal >= 50 ? "good" : signal >= 25 ? "weak" : "very weak");

export function WifiIcon({ className = "" }) {
  return <svg className={className} viewBox="0 0 48 48" aria-hidden="true" focusable="false">
    <path d="M5 18a28 28 0 0 1 38 0M11 25a19 19 0 0 1 26 0M17 32a10 10 0 0 1 14 0" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
    <circle cx="24" cy="39" r="3.5" fill="currentColor" />
  </svg>;
}

function Bars({ signal }) {
  const filled = signal >= 75 ? 4 : signal >= 50 ? 3 : signal >= 25 ? 2 : 1;
  return <svg className="wifi-bars" viewBox="0 0 40 32" aria-hidden="true" focusable="false">
    {[0, 1, 2, 3].map((i) => <rect key={i} x={2 + i * 10} y={24 - i * 7} width="7" height={8 + i * 7} rx="2"
      fill={i < filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2" />)}
  </svg>;
}

function Lock() {
  return <svg className="wifi-lock" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <rect x="4" y="10" width="16" height="12" rx="3" fill="currentColor" />
    <path d="M8 10V7a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" strokeWidth="2.5" />
  </svg>;
}

export default function WifiDialog({ onClose, mode = "simulation" }) {
  const [status, setStatus] = useState(null); // null while checking
  const [networks, setNetworks] = useState(null);
  const [scanning, setScanning] = useState(false);
  const [view, setView] = useState("list"); // list | password | connecting
  const [target, setTarget] = useState(null);
  const [password, setPassword] = useState("");
  const [reveal, setReveal] = useState(false);
  const [keyboard, setKeyboard] = useState(false);
  const [message, setMessage] = useState(null); // { kind: "error" | "ok", text }
  const work = useRef(null);
  const heading = useRef(null);
  const field = useRef(null); // the one password input
  const restore = useRef(null); // caret/selection to put back after the next render (edit or Show/Hide)
  const titleId = useId();
  const fieldId = useId();
  const connecting = view === "connecting";
  const simulated = mode !== "networkmanager";

  const refresh = useCallback(async () => {
    work.current?.abort();
    const controller = new AbortController();
    work.current = controller;
    setScanning(true);
    try {
      setStatus(await getWifiStatus(controller.signal, mode));
      setNetworks(await scanWifi(controller.signal, mode));
    } catch (error) {
      if (error.name === "AbortError") return;
      setStatus((s) => s ?? { connected: false });
      setMessage({ kind: "error", text: error.message || "The kiosk couldn't look for networks. Try again." });
      sound.error();
    } finally {
      if (work.current === controller) setScanning(false);
    }
  }, [mode]);

  useEffect(() => { refresh(); return () => work.current?.abort(); }, [refresh]);
  useEffect(() => {
    // Password view: focus the field with the caret at the end (also after a wrong password), so the
    // touchscreen keys edit it straight away. inputMode="none" keeps the system keyboard away.
    const el = field.current;
    if (view === "password" && el) {
      const end = el.value.length;
      el.focus({ preventScroll: true });
      el.setSelectionRange(end, end);
      return;
    }
    heading.current?.focus({ preventScroll: true });
  }, [view]);

  // After an edit or Show/Hide re-renders the field, put the caret/selection back where it belongs.
  useLayoutEffect(() => {
    const el = field.current, want = restore.current;
    if (!el || !want) return;
    restore.current = null;
    placeCaret(el, want.start, want.end);
  }, [password, reveal]);

  function placeCaret(el, start, end) {
    if (document.activeElement !== el) el.focus({ preventScroll: true });
    el.setSelectionRange(start, end);
  }

  // Caret-aware edit for the touchscreen keys and the ◀ ▶ keys. Returns true when text went in.
  function edit(action) {
    const el = field.current;
    if (!el) return false;
    const n = password.length;
    const start = Math.min(el.selectionStart ?? n, n);
    const end = Math.min(el.selectionEnd ?? start, n);
    let next = password, caret = start;

    if (action.type === "insert") {
      next = password.slice(0, start) + action.text + password.slice(end);
      if (length(next) > WIFI_PASSWORD_MAX) { placeCaret(el, start, end); return false; } // at the limit: no change
      caret = start + action.text.length;
    } else if (action.type === "back") {
      if (start !== end) next = password.slice(0, start) + password.slice(end);
      else if (start > 0) { caret = prevIndex(password, start); next = password.slice(0, caret) + password.slice(start); }
    } else if (action.type === "left") {
      caret = start !== end ? start : prevIndex(password, start);
    } else if (action.type === "right") {
      caret = start !== end ? end : nextIndex(password, end);
    }

    // No text change (caret move, Backspace at the start, or a selection replaced by the same character).
    if (next === password) { placeCaret(el, caret, caret); return action.type === "insert"; }
    restore.current = { start: caret, end: caret };
    setPassword(next);
    setMessage(null);
    return action.type === "insert";
  }

  function toggleReveal() {
    sound.toggle();
    // Changing the input type can reset the selection; keep it if the field was being edited.
    const el = field.current;
    if (el && (document.activeElement === el || keyboard)) {
      const start = el.selectionStart ?? password.length;
      restore.current = { start, end: el.selectionEnd ?? start };
    }
    setReveal(!reveal);
  }

  const close = useCallback(() => { if (!connecting) { setPassword(""); onClose(); } }, [connecting, onClose]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      if (keyboard) setKeyboard(false); else close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [keyboard, close]);

  async function join(net, pass) {
    work.current?.abort();
    const controller = new AbortController();
    work.current = controller;
    setKeyboard(false); setMessage(null); setScanning(false); setView("connecting");
    try {
      const next = await connectWifi({ ssid: net.ssid, password: pass }, controller.signal, mode);
      setPassword(""); setReveal(false); setTarget(null);
      setStatus(next);
      setNetworks((list) => list?.map((n) => ({ ...n, current: n.ssid === next.ssid })) ?? list);
      setMessage({ kind: "ok", text: simulated ? `Simulated connection to ${next.ssid}.` : `Connected to ${next.ssid}.` });
      setView("list");
      sound.confirm();
    } catch (error) {
      if (error.name === "AbortError") return;
      sound.error();
      if (error.code === "wrong_password") {
        setView("password");
      } else {
        setPassword(""); setTarget(null); setView("list");
      }
      setMessage({ kind: "error", text: error.message || "The kiosk couldn't join that network. Try again." });
    }
  }

  function choose(net) {
    if (net.current || connecting) return;
    sound.pick();
    setTarget(net); setPassword(""); setReveal(false); setMessage(null);
    if (net.secure) { setView("password"); setKeyboard(true); } else join(net, "");
  }

  function back() {
    sound.back();
    setPassword(""); setReveal(false); setTarget(null); setKeyboard(false); setMessage(null); setView("list");
  }

  const canJoin = length(password) >= WIFI_PASSWORD_MIN && length(password) <= WIFI_PASSWORD_MAX;

  return <>
    {/* With the keyboard open, a tap on the dimmed area closes the keyboard, not the dialog (as before). */}
    <div className="overlay dim" onPointerDown={(e) => {
      if (e.target !== e.currentTarget) return;
      if (keyboard) { sound.keyboard(); setKeyboard(false); } else close();
    }}>
      <div className="modal wifi-modal" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId} ref={heading} tabIndex={-1}>Wi-Fi</h2>

        {view === "list" && <>
          <div className="wifi-current" role="status" aria-live="polite">
            {status == null ? <p>Checking the connection…</p>
              : status.connected ? <>
                <Bars signal={status.signal} />
                <div>
                  <p className="wifi-label">Connected to</p>
                  <p className="wifi-ssid">{status.ssid}</p>
                  {status.address && <p className="wifi-address">Kiosk address · {status.address}</p>}
                </div>
              </> : <p className="wifi-ssid">Not connected</p>}
          </div>

          {message && <p className={`wifi-msg ${message.kind}`} role={message.kind === "error" ? "alert" : "status"}>{message.text}</p>}

          <div className="wifi-list-head">
            <p className="step">Nearby networks</p>
            <button type="button" className="chip" disabled={scanning} onClick={() => { sound.tap(); setMessage(null); refresh(); }}>
              {scanning ? "Scanning…" : "Scan again"}
            </button>
          </div>
          <ul className="wifi-list" aria-busy={scanning} aria-label="Nearby networks">
            {networks?.map((n) => <li key={n.ssid}>
              <button type="button" className={`wifi-net ${n.current ? "current" : ""}`} disabled={n.current} onClick={() => choose(n)}
                aria-label={`${n.ssid}, ${strength(n.signal)} signal, ${n.current ? "connected" : n.secure ? "needs a password" : "open network"}`}>
                <Bars signal={n.signal} />
                <span className="wifi-net-name">{n.ssid}</span>
                <span className="wifi-net-meta">{n.current ? "Connected" : n.secure ? <><Lock />Password</> : "Open"}</span>
              </button>
            </li>)}
            {!networks && <li className="wifi-empty">{scanning ? "Looking for networks…" : "No list yet. Tap Scan again."}</li>}
            {networks?.length === 0 && <li className="wifi-empty">No networks found. Tap Scan again.</li>}
          </ul>

          <div className="row"><button type="button" className="secondary" onClick={() => { sound.back(); close(); }}>Close</button></div>
          {simulated && <p className="wifi-sim">Simulation · the kiosk's network doesn't change</p>}
        </>}

        {view === "password" && target && <>
          <p className="wifi-label">Join</p>
          <p className="wifi-ssid">{target.ssid}</p>
          {/* The one place the password shows: masked, or plain after Show. Tap to place the caret or select;
              the touchscreen keys edit at the caret. inputMode="none" stops the system keyboard. */}
          <div className="field wifi-password">
            <label className="field-label" htmlFor={fieldId}>Password</label>
            <input id={fieldId} ref={field} className="wifi-pw-input" type={reveal ? "text" : "password"}
              value={password} placeholder="Tap to type" inputMode="none" maxLength={WIFI_PASSWORD_MAX * 2}
              autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} data-lpignore="true"
              onChange={(e) => {
                // Only a physical keyboard reaches here; the touchscreen keys go through edit().
                const value = e.target.value;
                if (length(value) > WIFI_PASSWORD_MAX) return;
                setPassword(value); setMessage(null);
              }}
              onClick={() => { if (!keyboard) { sound.keyboard(); setKeyboard(true); } }}
              onCopy={(e) => e.preventDefault()} onCut={(e) => e.preventDefault()} onDragStart={(e) => e.preventDefault()} />
            <span className="field-count" aria-hidden="true">{length(password)}/{WIFI_PASSWORD_MAX}</span>
          </div>
          <div className="wifi-pw-tools">
            <button type="button" className="chip wifi-reveal" aria-pressed={reveal} onMouseDown={keepFocus} onClick={toggleReveal}>
              {reveal ? "Hide password" : "Show password"}
            </button>
            <div className="wifi-caret" role="group" aria-label="Move the cursor">
              <button type="button" className="chip wifi-caret-key" aria-label="Move cursor left" onMouseDown={keepFocus}
                onClick={() => edit({ type: "left" })}>◀</button>
              <button type="button" className="chip wifi-caret-key" aria-label="Move cursor right" onMouseDown={keepFocus}
                onClick={() => edit({ type: "right" })}>▶</button>
            </div>
          </div>
          {message && <p className={`wifi-msg ${message.kind}`} role="alert">{message.text}</p>}
          {!message && password && !canJoin && <p className="wifi-hint">Wi-Fi passwords have at least {WIFI_PASSWORD_MIN} characters.</p>}
          <div className="row">
            <button type="button" className="secondary" onClick={back}>Back</button>
            <button type="button" className="primary inline" disabled={!canJoin} onClick={() => { sound.tap(); join(target, password); }}>Connect</button>
          </div>
          {simulated && <p className="wifi-sim">Simulation · the password is {SIMULATED_PASSWORD}</p>}
        </>}

        {view === "connecting" && target && <div className="wifi-connecting" role="status" aria-live="polite">
          <WifiIcon className="wifi-pulse" />
          <p>Connecting to <strong>{target.ssid}</strong>…</p>
          <p className="muted">This can take up to a minute. Keep the kiosk switched on.</p>
        </div>}
      </div>
    </div>

    {/* Keys only: the Password field above is the one place the password shows (masked, or revealed by Show).
        onEdit makes the keys insert and delete at the field's caret or selection. */}
    {keyboard && view === "password" && target && <Keyboard secret preview={false} label={`Password · ${target.ssid}`} value={password}
      max={WIFI_PASSWORD_MAX} onChange={(value) => { setPassword(value); setMessage(null); }} onEdit={edit}
      onClose={() => { sound.keyboard(); setKeyboard(false); }} />}
  </>;
}
