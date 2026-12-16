"use client";
// Sajal's English touchscreen keyboard for captions and Word Sketch.
import { useState } from "react";

const ROWS = [
  ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
  ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
  ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
  ["shift", "z", "x", "c", "v", "b", "n", "m", "back"],
  ["!", "?", ".", "-", "'", "space", "done"],
];
// Operator Wi-Fi passwords: same keys, with the symbols common in passphrases on the last row.
const PASSWORD_ROWS = [...ROWS.slice(0, 4), ["@", "#", "_", ".", "-", "!", "space", "done"]];

const length = (text) => Array.from(text).length;
const mask = (text) => { const n = length(text); return n > 24 ? `…${"•".repeat(23)}` : "•".repeat(n); };

// secret: show bullets instead of the typed text (passwords) and start in lower case.
// preview={false}: keys only. The caller shows the value in its own field (Wi-Fi password), and the
// rest of the screen stays tappable above the keys. Captions and Word Sketch keep the default preview.
// onEdit (opt-in, Wi-Fi password only): the caller owns the caret. Keys send { type: "insert", text } or
// { type: "back" } and the caller edits at its caret or selection, applies the limit, and returns true when
// text went in. Taps on the keyboard then keep focus (and the caret) in the caller's field.
// Without onEdit (Captions, Word Sketch) the keyboard appends and deletes at the end, exactly as before.
export default function Keyboard({ label, value, max, onChange, onClose, onEdit, secret = false, preview = true }) {
  const [shift, setShift] = useState(!secret && value.length === 0);
  const rows = secret ? PASSWORD_ROWS : ROWS;

  const press = (key) => {
    if (key === "done") return onClose();
    if (key === "shift") return setShift(!shift);
    if (onEdit) {
      if (key === "back") return onEdit({ type: "back" });
      const text = key === "space" ? " " : shift ? key.toUpperCase() : key;
      if (onEdit({ type: "insert", text }) && shift) setShift(false);
      return;
    }
    if (key === "back") return onChange(Array.from(value).slice(0, -1).join(""));
    const ch = key === "space" ? " " : shift ? key.toUpperCase() : key;
    if (length(value) >= max) return;
    onChange(value + ch);
    if (shift) setShift(false);
  };

  return <div className={`kb-layer ${preview ? "" : "kb-layer-bare"}`} onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className={`kb ${secret ? "kb-secret" : ""} ${preview ? "" : "kb-bare"}`} lang="en"
      onMouseDown={onEdit ? (e) => e.preventDefault() : undefined}
      role={preview ? undefined : "group"} aria-label={preview ? undefined : `Keyboard · ${label}`}>
      {preview && <div className="kb-preview">
        <span className="kb-label">{label}</span>
        <span className="kb-text">{secret ? mask(value) : value}<i className="caret" /></span>
        <span className={`kb-count ${length(value) >= max ? "full" : ""}`}>{length(value)}/{max}</span>
      </div>}
      <div className="kb-keys">
        {rows.map((row, index) => <div className="kb-row" key={index}>
          {row.map((key) => <button key={key} type="button"
            className={`key k-${key} ${key === "shift" && shift ? "on" : ""}`}
            onClick={() => press(key)}>
            {key === "space" ? "space" : key === "back" ? "⌫" : key === "shift" ? "⇧" : key === "done" ? "Done" : shift ? key.toUpperCase() : key}
          </button>)}
        </div>)}
      </div>
    </div>
  </div>;
}
