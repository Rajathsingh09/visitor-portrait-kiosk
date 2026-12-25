"use client";
// Illustrations drawn in SVG: clips, clipboard clip, pen plotter animation, paper check.
import { useEffect, useRef } from "react";

const metal = (id) => <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
  <stop offset="0" stopColor="#f2f3f5" /><stop offset="0.35" stopColor="#c9ccd1" />
  <stop offset="0.6" stopColor="#9da2a9" /><stop offset="1" stopColor="#d7dade" />
</linearGradient>;

// Binder clip that "holds" the screen paper on its edges. Drawn pointing down; rotate with CSS.
export function EdgeClip({ className = "" }) {
  return <svg className={className} viewBox="0 0 140 150" aria-hidden="true">
    <defs>{metal("ec-m")}<linearGradient id="ec-d" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#3a3d42" /><stop offset="1" stopColor="#15171a" /></linearGradient></defs>
    <path d="M18 70 L122 70 L112 146 L28 146 Z" fill="url(#ec-d)" />
    <path d="M28 146 L112 146 L108 150 L32 150 Z" fill="#0c0d0f" />
    <path d="M40 72 C40 30 44 8 58 6 L82 6 C96 8 100 30 100 72" fill="none" stroke="url(#ec-m)" strokeWidth="9" strokeLinecap="round" />
    <path d="M40 72 C40 30 44 8 58 6 L82 6 C96 8 100 30 100 72" fill="none" stroke="#6b7078" strokeWidth="1.5" strokeLinecap="round" opacity=".6" />
    <rect x="22" y="70" width="96" height="8" rx="3" fill="#4a4e55" />
  </svg>;
}

// Clipboard clip (realistic chrome lever clip).
export function BoardClip({ className = "" }) {
  return <svg className={className} viewBox="0 0 360 150" aria-hidden="true">
    <defs>
      {metal("bc-m")}
      <linearGradient id="bc-s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#fbfbfc" /><stop offset="1" stopColor="#a9adb3" /></linearGradient>
      <radialGradient id="bc-r" cx=".4" cy=".35" r=".7"><stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#8d9299" /></radialGradient>
    </defs>
    <path d="M30 96 Q30 76 50 76 L310 76 Q330 76 330 96 L330 128 Q330 140 318 140 L42 140 Q30 140 30 128 Z" fill="rgba(0,0,0,.28)" transform="translate(6 8)" />
    <path d="M30 96 Q30 76 50 76 L310 76 Q330 76 330 96 L330 128 Q330 140 318 140 L42 140 Q30 140 30 128 Z" fill="url(#bc-m)" stroke="#6f747b" strokeWidth="2" />
    <path d="M118 78 Q122 22 180 18 Q238 22 242 78" fill="url(#bc-s)" stroke="#6f747b" strokeWidth="2" />
    <circle cx="180" cy="50" r="17" fill="#d9cdb8" stroke="#6f747b" strokeWidth="2" />
    <circle cx="180" cy="50" r="17" fill="none" stroke="#fff" strokeWidth="2" opacity=".5" transform="translate(-1 -1)" />
    <circle cx="70" cy="110" r="8" fill="url(#bc-r)" stroke="#6f747b" />
    <circle cx="290" cy="110" r="8" fill="url(#bc-r)" stroke="#6f747b" />
    <path d="M44 84 L316 84" stroke="#fff" strokeWidth="3" opacity=".7" strokeLinecap="round" />
  </svg>;
}

// A one-stroke face the little plotter draws, over and over.
const FACE = "M60 22 C34 22 24 48 25 74 C26 104 42 132 60 134 C78 132 94 104 95 74 C96 48 86 22 60 22 C50 23 42 31 40 41 C46 37 54 36 58 40 C52 46 44 56 44 60 C48 56 52 55 55 58 C53 61 48 62 44 60 C52 70 62 66 66 60 C69 56 74 55 77 58 C75 62 70 62 66 60 C64 70 63 80 58 90 C61 93 65 93 68 91 C63 99 55 103 47 102 C55 111 66 111 74 103 C80 110 84 116 84 124";

// Pen plotter illustration: rail + moving arm + pen carriage drawing FACE on a sheet.
export function Plotter({ className = "", speed = 1 }) {
  const path = useRef(null), arm = useRef(null), carriage = useRef(null), ink = useRef(null);
  useEffect(() => {
    const p = path.current; if (!p || speed === 0) return undefined;
    const length = p.getTotalLength();
    ink.current.style.strokeDasharray = `${length}`;
    let frame = 0, start = performance.now(), last = 0;
    const draw = 6000 / speed, hold = 1400, fade = 400, cycle = draw + hold + fade;
    const tick = (now) => {
      frame = requestAnimationFrame(tick);
      if (now - last < 33 || !arm.current || !carriage.current || !ink.current) return; // ~30 fps
      last = now;
      const t = (now - start) % cycle;
      const progress = Math.min(1, t / draw);
      const pt = p.getPointAtLength(progress * length);
      arm.current.setAttribute("transform", `translate(0 ${pt.y.toFixed(1)})`);
      carriage.current.setAttribute("transform", `translate(${pt.x.toFixed(1)} 0)`);
      ink.current.style.strokeDashoffset = `${length * (1 - progress)}`;
      ink.current.style.opacity = t > draw + hold ? `${1 - (t - draw - hold) / fade}` : "1";
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [speed]);
  return <svg className={className} viewBox="0 0 240 230" aria-hidden="true">
    <rect x="8" y="8" width="224" height="214" rx="14" fill="#06308C" />
    <rect x="50" y="30" width="150" height="180" fill="#F8F8F6" stroke="#000" strokeWidth="3" />
    <g transform="translate(65 40)">
      <path ref={path} d={FACE} fill="none" stroke="none" />
      <path ref={ink} d={FACE} fill="none" stroke="#111" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
      <g ref={arm}>
        <rect x="-50" y="-5" width="190" height="10" rx="3" fill="#FACA02" stroke="#000" strokeWidth="2.5" />
        <g ref={carriage}>
          <rect x="-11" y="-15" width="22" height="30" rx="4" fill="#ED6212" stroke="#000" strokeWidth="2.5" />
          <circle cx="0" cy="0" r="3.2" fill="#000" />
        </g>
      </g>
    </g>
    <rect x="16" y="22" width="26" height="196" rx="6" fill="#FACA02" stroke="#000" strokeWidth="3" />
    <rect x="22" y="30" width="14" height="180" rx="4" fill="none" stroke="#000" strokeWidth="1.5" opacity=".35" />
  </svg>;
}

// "Check the paper is on the plotter": top view of the bed with a sheet sliding in.
export function PaperCheck({ className = "", paperSize }) {
  const postcard = paperSize === "POSTCARD";
  const height = postcard ? 122 : 134;
  return <svg className={className} viewBox="0 0 520 280" aria-hidden="true">
    <rect x="30" y="30" width="400" height="230" rx="18" fill="#06308C" />
    <rect x="22" y="22" width="400" height="230" rx="18" fill="none" stroke="#000" strokeWidth="4" />
    <rect x="22" y="36" width="34" height="210" rx="8" fill="#FACA02" stroke="#000" strokeWidth="3" />
    <rect x="22" y="76" width="380" height="16" rx="4" fill="#FACA02" stroke="#000" strokeWidth="3" />
    <g className="paper-in">
      <rect x="150" y="104" width="190" height={height} fill="#000" transform="translate(7 7)" />
      <rect x="150" y="104" width="190" height={height} fill="#F8F8F6" stroke="#000" strokeWidth="3" />
      <text x="245" y="182" textAnchor="middle" fontFamily="Inter, sans-serif" fontWeight="800" fontSize={postcard ? 25 : 34} fill="#000">{postcard ? "Postcard" : paperSize}</text>
      <rect x="150" y="104" width="28" height="22" fill="#E7DBC3" stroke="#000" strokeWidth="2" />
    </g>
    <g transform="translate(410 70)">
      <circle cx="40" cy="40" r="40" fill="#000" transform="translate(5 5)" />
      <circle cx="40" cy="40" r="40" fill="#2EAD4B" stroke="#000" strokeWidth="4" />
      <path d="M22 41 L35 54 L60 27" fill="none" stroke="#fff" strokeWidth="9" strokeLinecap="round" strokeLinejoin="round" />
    </g>
  </svg>;
}

export function Icon({ name }) {
  const common = { fill: "none", stroke: "currentColor", strokeWidth: 5, strokeLinecap: "round", strokeLinejoin: "round" };
  const icons = {
    single: <><circle cx="30" cy="20" r="10" {...common} /><path d="M12 52 C12 38 20 32 30 32 C40 32 48 38 48 52" {...common} /></>,
    group: <><circle cx="21" cy="21" r="8" {...common} /><circle cx="40" cy="21" r="8" {...common} /><path d="M5 52 C5 40 12 33 21 33 C27 33 31 36 33 40" {...common} /><path d="M27 52 C27 40 32 33 40 33 C49 33 55 40 55 52" {...common} /></>,
    portrait: <rect x="16" y="6" width="28" height="48" rx="4" {...common} />,
    landscape: <rect x="6" y="16" width="48" height="28" rx="4" {...common} />,
  };
  return <svg viewBox="0 0 60 60" className="icon" aria-hidden="true">{icons[name]}</svg>;
}
