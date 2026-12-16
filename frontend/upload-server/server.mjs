// Visitor Portrait — phone photo upload relay (Draft 2). No dependencies; Node 20+.
//
// The kiosk shows a QR code. The visitor's phone opens /u/<session>, picks a photo and sends it here.
// The kiosk (and only the kiosk, on this machine) creates sessions and collects the photo.
//
// Kiosk-only (must come from this machine — the Next.js app forwards /api/upload/* here):
//   POST   /sessions            -> 201 { id, upload_url, expires_at } | 503 no LAN address
//   GET    /sessions/:id        -> 200 { id, state: waiting|received|expired, expires_at, photo? }
//   DELETE /sessions/:id        -> 204   (photo deleted from memory)
// Public (visitor's phone on the same network):
//   GET    /u/:id               -> the upload page
//   POST   /u/:id  { photo }    -> 200 { ok } | 404 | 409 already sent | 410 expired | 413 too large | 422 not a photo
//
// Rajath can replace this whole file by implementing the same endpoints in his backend
// (see DOCUMENTATION.md, "Phone upload — contract"). Photos live only in memory, never on disk.

import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import { networkInterfaces } from "node:os";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Read ../.env.local (this relay runs outside Next.js, which only loads it for itself).
// Values already set in the environment win.
try {
  for (const line of readFileSync(fileURLToPath(new URL("../.env.local", import.meta.url)), "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/i);
    if (m && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/^(["'])(.*)\1$/, "$2");
  }
} catch { /* no .env.local: use defaults */ }

const PORT = Number(process.env.UPLOAD_PORT || 3100);
const HOST = process.env.UPLOAD_HOST || "0.0.0.0";
const TTL_MS = Number(process.env.UPLOAD_TTL_SECONDS || 300) * 1000; // QR valid for 5 minutes
const MAX_BYTES = 8 * 1024 * 1024;
const sessions = new Map();
const here = (p) => fileURLToPath(new URL(p, import.meta.url));
let font = null;
try { font = readFileSync(here("../public/kiosk/fonts/KatteDisplay-Black.ttf")); } catch { /* optional */ }

// Pick the address visitors' phones can reach: prefer Wi-Fi (wlan0 on the Pi), skip VPN / container /
// link-local addresses, then prefer ordinary home/office ranges. Override with KIOSK_UPLOAD_PUBLIC_URL.
function lanAddress() {
  const virtual = /^(docker|br-|veth|virbr|tailscale|wt\d|tun|tap|wg|zt|utun|vEthernet)/i;
  const candidates = [];
  for (const [name, list] of Object.entries(networkInterfaces())) {
    for (const a of list || []) {
      if (a.family !== "IPv4" || a.internal || virtual.test(name)) continue;
      const [x, y] = a.address.split(".").map(Number);
      if (x === 169 && y === 254) continue; // link-local: no network
      if (x === 100 && y >= 64 && y <= 127) continue; // VPN range (Tailscale etc.)
      const privateRange = x === 192 && y === 168 || x === 10 || x === 172 && y >= 16 && y <= 31;
      const wifi = /^(wlan|wlp|wi-?fi|wireless)/i.test(name);
      candidates.push({ address: a.address, score: (wifi ? 2 : 0) + (privateRange ? 1 : 0) });
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  return candidates[0]?.address || null; // null: no network a phone could reach
}
// Address printed in the QR, worked out again for every new code so a Wi-Fi switch is picked up.
// Set KIOSK_UPLOAD_PUBLIC_URL (e.g. http://192.168.1.50:3100) to pin it; a pinned address does NOT follow
// Wi-Fi changes. Returns null when the kiosk has no LAN address (never a loopback URL a phone can't open).
function publicBase() {
  if (process.env.KIOSK_UPLOAD_PUBLIC_URL) return process.env.KIOSK_UPLOAD_PUBLIC_URL.replace(/\/$/, "");
  const address = lanAddress();
  return address ? `http://${address}:${PORT}` : null;
}

const isLocal = (req) => ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress)
  && /^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(req.headers.host || "");
// The session id is in the URL, so never leak it via Referer; never let the page be framed or sniffed.
const SAFE = { "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY" };
const json = (res, status, body, extra = {}) => {
  if (res.headersSent) return res.end();
  res.writeHead(status, { ...SAFE, "Content-Type": "application/json", "Cache-Control": "no-store", ...extra });
  res.end(body === undefined ? "" : JSON.stringify(body));
};
// The photo must really be a JPEG, PNG or WebP, not just claim to be one.
const PHOTO = /^data:image\/(jpeg|png|webp);base64,([A-Za-z0-9+/]+={0,2})$/;
function isPhoto(dataUrl) {
  const m = typeof dataUrl === "string" && PHOTO.exec(dataUrl);
  if (!m) return false;
  const head = Buffer.from(m[2].slice(0, 24), "base64");
  if (m[1] === "jpeg") return head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff;
  if (m[1] === "png") return head.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
  return head.subarray(0, 4).toString("latin1") === "RIFF" && head.subarray(8, 12).toString("latin1") === "WEBP";
}
function expire(s) {
  if (s.state === "waiting" && Date.now() > s.expires) { s.state = "expired"; s.photo = null; }
  return s;
}
function readBody(req) {
  return new Promise((resolve, reject) => {
    const tooLarge = () => Object.assign(new Error("too large"), { status: 413 });
    if (Number(req.headers["content-length"]) > MAX_BYTES) return reject(tooLarge());
    let size = 0; const chunks = [];
    req.on("data", (c) => {
      size += c.length;
      // Stop keeping bytes but let the request finish, so the phone still gets the 413 message.
      if (size > MAX_BYTES) { chunks.length = 0; req.removeAllListeners("data"); req.resume(); reject(tooLarge()); }
      else chunks.push(c);
    });
    req.on("end", () => { try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}")); } catch { reject(Object.assign(new Error("bad json"), { status: 400 })); } });
    req.on("error", reject);
  });
}
// Clean up finished sessions every minute.
setInterval(() => { for (const [id, s] of sessions) if (Date.now() > s.expires + 60_000) sessions.delete(id); }, 60_000).unref();

const EXPIRED = "This code has expired. Tap Upload photo on the kiosk for a new one.";
const MISSING = "This code isn't valid. Scan the code on the kiosk again.";
const ALREADY = "A photo was already sent with this code.";

const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, "http://x");
    const parts = url.pathname.split("/").filter(Boolean);
    // ---- kiosk-only
    if (parts[0] === "sessions") {
      if (!isLocal(req)) return json(res, 403, { detail: "Kiosk only." });
      if (req.method === "POST" && parts.length === 1) {
        const base = publicBase();
        if (!base) return json(res, 503, { detail: "The kiosk isn't on Wi-Fi yet, so phones can't reach it. Connect to Wi-Fi and try again." });
        for (const s of sessions.values()) { s.state = "expired"; s.photo = null; } // one kiosk, one live code
        const id = randomBytes(9).toString("base64url");
        const s = { id, state: "waiting", photo: null, expires: Date.now() + TTL_MS };
        sessions.set(id, s);
        return json(res, 201, { id, upload_url: `${base}/u/${id}`, expires_at: new Date(s.expires).toISOString() });
      }
      if (parts.length !== 2) return json(res, 404, { detail: "Not found." });
      const s = sessions.get(parts[1]);
      if (!s) return json(res, 404, { detail: "Unknown session." });
      if (req.method === "GET") { expire(s); return json(res, 200, { id: s.id, state: s.state, expires_at: new Date(s.expires).toISOString(), photo: s.photo }); }
      if (req.method === "DELETE") { s.photo = null; sessions.delete(s.id); return json(res, 204); }
      return json(res, 405, { detail: "Method not allowed." });
    }
    // ---- public: phone
    if (parts[0] === "u" && parts.length === 2 && parts[1] === "font.ttf" && font && req.method === "GET") {
      res.writeHead(200, { ...SAFE, "Content-Type": "font/ttf", "Cache-Control": "max-age=86400" }); return res.end(font);
    }
    if (parts[0] === "u" && parts.length === 2) {
      const s = sessions.get(parts[1]);
      if (req.method === "GET") {
        res.writeHead(200, { ...SAFE, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" });
        return res.end(page(s ? expire(s).state : "missing"));
      }
      if (req.method === "POST") {
        if (!s) return json(res, 404, { detail: MISSING });
        expire(s);
        if (s.state === "expired") return json(res, 410, { detail: EXPIRED });
        if (s.state !== "waiting") return json(res, 409, { detail: ALREADY });
        const body = await readBody(req);
        // Check again: the code may have expired, been replaced or been used while the photo was arriving.
        if (sessions.get(s.id) !== s) return json(res, 410, { detail: EXPIRED });
        expire(s);
        if (s.state === "expired") return json(res, 410, { detail: EXPIRED });
        if (s.state !== "waiting") return json(res, 409, { detail: ALREADY });
        if (!isPhoto(body?.photo)) return json(res, 422, { detail: "Please send a photo (JPEG, PNG or WebP)." });
        s.photo = body.photo; s.state = "received";
        return json(res, 200, { ok: true });
      }
      return json(res, 405, { detail: "Method not allowed." });
    }
    if (url.pathname === "/health") return json(res, 200, { ok: true });
    return json(res, 404, { detail: "Not found." });
  } catch (error) {
    const status = error.status || 500;
    return json(res, status, { detail: status === 413 ? "That photo is too large." : status === 400 ? "Couldn't read that upload. Try again." : "Something went wrong." },
      status === 413 ? { Connection: "close" } : {});
  }
});
server.listen(PORT, HOST, () => console.log(`Phone upload ready: ${publicBase() || "(no Wi-Fi address yet)"}/u/<session>  (kiosk API on 127.0.0.1:${PORT})`));

// ---------------- the page the visitor's phone opens ----------------
function page(state) {
  const closed = state !== "waiting";
  const message = { missing: MISSING, expired: EXPIRED, received: ALREADY }[state] || "";
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<meta name="referrer" content="no-referrer">
<title>Send your photo · Custom Katte</title>
<style>
@font-face{font-family:Katte;src:url(/u/font.ttf) format("truetype");font-display:swap}
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:#E7DBC3;color:#000;font:17px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;display:flex;flex-direction:column;align-items:center;padding:28px 20px 40px}
h1{font-family:Katte,system-ui,sans-serif;font-weight:900;text-transform:uppercase;color:#06308C;font-size:34px;line-height:1;text-align:center;margin:8px 0 6px}
.sub{margin:0 0 22px;text-align:center;color:#333}
.card{width:100%;max-width:420px;background:#F8F8F6;border:3px solid #000;border-radius:22px;box-shadow:8px 8px 0 #000;padding:18px;display:flex;flex-direction:column;gap:14px;align-items:center}
.frame{width:100%;height:42vh;border-radius:14px;background:#ddd5c4 center/cover no-repeat;display:grid;place-items:center;color:#555;font-weight:600;text-align:center;padding:16px}
button,label.btn{display:block;width:100%;text-align:center;font:800 20px system-ui,sans-serif;padding:16px;border:3px solid #000;border-radius:18px;box-shadow:5px 5px 0 #000;cursor:pointer}
label.btn{background:#F8F8F6}button{background:#FACA02}button:disabled{opacity:.45}
.msg{min-height:24px;font-weight:700;text-align:center}.msg.ok{color:#0b6b2b}.msg.err{color:#b3261e}
.note{font-size:13px;color:#444;text-align:center;max-width:420px;margin-top:18px}
input{display:none}
</style></head><body>
<h1>Send your photo<br>to the kiosk</h1>
<p class="sub">Pick one photo. It appears on the kiosk screen.</p>
<div class="card">
  <div class="frame" id="frame">${closed ? message : "No photo yet"}</div>
  ${closed ? "" : `<label class="btn" for="file">Pick a photo</label><input id="file" type="file" accept="image/*">
  <button id="send" disabled>Send to kiosk</button>`}
  <div class="msg" id="msg"></div>
</div>
<p class="note">Your photo goes only to this kiosk to draw your portrait and is deleted afterwards.</p>
${closed ? "" : `<script>
const file=document.getElementById("file"),send=document.getElementById("send"),frame=document.getElementById("frame"),msg=document.getElementById("msg");
let data=null;
file.onchange=()=>{const f=file.files[0];if(!f)return;msg.textContent="";msg.className="msg";
 const img=new Image();img.onload=()=>{const max=1600,s=Math.min(1,max/Math.max(img.naturalWidth,img.naturalHeight));
  const c=document.createElement("canvas");c.width=Math.round(img.naturalWidth*s);c.height=Math.round(img.naturalHeight*s);
  c.getContext("2d").drawImage(img,0,0,c.width,c.height);data=c.toDataURL("image/jpeg",0.88);
  frame.textContent="";frame.style.backgroundImage="url("+data+")";send.disabled=false;URL.revokeObjectURL(img.src)};
 img.onerror=()=>{msg.textContent="That file isn't a photo we can read. Try another.";msg.className="msg err"};
 img.src=URL.createObjectURL(f)};
send.onclick=async()=>{if(!data)return;send.disabled=true;send.textContent="Sending…";
 try{const r=await fetch(location.pathname,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({photo:data})});
  const j=await r.json().catch(()=>({}));
  if(r.ok){msg.textContent="Sent! Look at the kiosk screen.";msg.className="msg ok";send.textContent="Sent";document.querySelector("label.btn").style.display="none"}
  else{msg.textContent=j.detail||"Couldn't send. Try again.";msg.className="msg err";send.textContent="Send to kiosk";send.disabled=r.status===409||r.status===410||r.status===404}}
 catch{msg.textContent="Couldn't reach the kiosk. Is your phone on the same Wi-Fi as the kiosk?";msg.className="msg err";send.textContent="Send to kiosk";send.disabled=false}};
</script>`}
</body></html>`;
}
