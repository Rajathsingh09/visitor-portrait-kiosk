// Phone photo upload relay: sessions, checks and HTTP handling. No dependencies; Node 20+.
//
// One relay, three modes (see docs/PHONE-UPLOAD-RELAY.md):
//   local   (default) The Pi serves the upload page on its Wi-Fi address. The phone must be on the same Wi-Fi.
//   hosted  A public HTTPS host serves the upload page. The kiosk creates and collects sessions with a bearer
//           token whose SHA-256 is the only copy the host keeps. Phones use mobile data or any Wi-Fi.
//   bridge  On the Pi: kiosk calls stay on loopback and are forwarded outbound over HTTPS to the hosted relay.
//           Nothing on the Pi is exposed for this. If the hosted relay is unreachable, a local code is issued.
//
// Kiosk contract (unchanged; Next.js forwards /api/upload/* here):
//   POST   /sessions          -> 201 { id, upload_url, expires_at, network: "internet" | "local" } | 503
//   GET    /sessions/:id      -> 200 { id, state: waiting|received|expired, expires_at, photo? }  (repeatable)
//   DELETE /sessions/:id      -> 204  (erases the photo; the kiosk calls it on Use photo, Try another and Cancel)
// Phone (one-time grant in the QR link, unrelated to the kiosk's session id):
//   GET    /u/:grant          -> upload page
//   POST   /u/:grant {photo}  -> 200 | 404 | 409 already sent | 410 expired | 413 too large | 415 | 422 | 429
//
// Photos live only in memory. A photo is erased by the kiosk's DELETE, by a new code, or at the hard expiry time. Nothing a client sends (photos, grants, ids, headers) is ever written to a log.

import { createHash, randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import { networkInterfaces } from "node:os";

export const LIMITS = Object.freeze({
  requestBytes: 8 * 1024 * 1024, // JSON body
  imageBytes: 6 * 1024 * 1024, // decoded image
  minSide: 64,
  maxSide: 4096,
  liveSessions: 200,
});
const SWEEP_MS = 5000;
const GRACE_MS = 60_000; // keep an expired record briefly so the phone sees "expired" rather than "invalid"
const RELAY_TIMEOUT_MS = 8000;
const TOKEN = /^[A-Za-z0-9_-]{22}$/; // 128-bit base64url
const newToken = () => randomBytes(16).toString("base64url");
const digest = (value) => createHash("sha256").update(value).digest();

// ---------------------------------------------------------------- configuration

function seconds(value, fallback, min, max) {
  const n = value === undefined || value === "" ? fallback : Number(value);
  if (!Number.isInteger(n) || n < min || n > max) throw new Error(`UPLOAD_TTL_SECONDS must be ${min}-${max}.`);
  return n;
}

// A relay origin must be https. Plain http is accepted only for loopback, and only when tests ask for it.
export function trustedOrigin(value, name, allowLoopbackHttp = false) {
  let url;
  try { url = new URL(value); } catch { throw new Error(`${name} must be an https:// origin.`); }
  const loopback = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
  if (!(url.protocol === "https:" || (allowLoopbackHttp && loopback && url.protocol === "http:"))) {
    throw new Error(`${name} must use https://.`);
  }
  if (url.username || url.password || url.search || url.hash || url.pathname !== "/") {
    throw new Error(`${name} must be an origin such as https://upload.example.org, with no path.`);
  }
  return new URL(url.origin);
}

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "::1", "localhost"]);

// A trusted proxy peer: an exact IPv4/IPv6 address or a private IPv4 CIDR such as 10.8.0.0/24.
function parsePeer(value) {
  const [address, bits] = value.split("/");
  if (bits === undefined) {
    if (!/^[0-9a-f:.]+$/i.test(address)) throw new Error(`RELAY_TRUSTED_PROXY_PEERS entry ${JSON.stringify(value)} is not an IP address.`);
    return { exact: address.toLowerCase() };
  }
  const octets = address.split(".").map(Number), n = Number(bits);
  const valid = octets.length === 4 && octets.every((o) => Number.isInteger(o) && o >= 0 && o <= 255) && Number.isInteger(n) && n >= 8 && n <= 32;
  const privateRange = octets[0] === 10 || (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31) || (octets[0] === 192 && octets[1] === 168);
  if (!valid || !privateRange) throw new Error(`RELAY_TRUSTED_PROXY_PEERS entry ${JSON.stringify(value)} must be a private IPv4 range.`);
  const mask = n === 32 ? 0xffffffff : (~(0xffffffff >>> n)) >>> 0;
  return { network: (ipv4(octets) & mask) >>> 0, mask };
}
const ipv4 = (o) => ((o[0] << 24) | (o[1] << 16) | (o[2] << 8) | o[3]) >>> 0;
export function peerTrusted(remote, peers) {
  const address = String(remote || "").toLowerCase().replace(/^::ffff:/, "");
  if (address === "127.0.0.1" || address === "::1") return true;
  const octets = address.split(".").map(Number);
  const v4 = octets.length === 4 && octets.every((o) => Number.isInteger(o) && o >= 0 && o <= 255) ? ipv4(octets) : null;
  return peers.some((p) => (p.exact ? p.exact === address : v4 !== null && ((v4 & p.mask) >>> 0) === p.network));
}

// The Pi's kiosk token lives in a relay-only file (mode 600), not in the project .env that the API also loads.
function readTokenFile(path) {
  let stat, token;
  try { stat = statSync(path); token = readFileSync(path, "utf8").trim(); } catch { throw new Error("RELAY_KIOSK_TOKEN_FILE could not be read."); }
  if (process.platform !== "win32" && (stat.mode & 0o077)) throw new Error("RELAY_KIOSK_TOKEN_FILE must be private to its owner (chmod 600).");
  return token;
}

export function loadConfig(env = process.env) {
  const mode = (env.UPLOAD_MODE || (env.RELAY_URL ? "bridge" : "local")).trim().toLowerCase();
  if (!["local", "bridge", "hosted", "disabled"].includes(mode)) throw new Error("UPLOAD_MODE must be local, bridge or hosted.");
  const loopbackHttp = env.RELAY_ALLOW_LOOPBACK_HTTP === "1";
  const config = {
    mode,
    ttlMs: seconds(env.UPLOAD_TTL_SECONDS, 300, 30, 900) * 1000,
    port: Number((mode === "hosted" && env.PORT) || env.UPLOAD_PORT || 3100),
    host: env.UPLOAD_HOST || "0.0.0.0",
    localPublicUrl: (env.KIOSK_UPLOAD_PUBLIC_URL || "").replace(/\/$/, ""),
    fallback: env.UPLOAD_LOCAL_FALLBACK !== "0",
  };
  if (!Number.isInteger(config.port) || config.port < 1 || config.port > 65535) throw new Error("The relay port must be 1-65535.");
  if (mode === "disabled") config.host = "127.0.0.1"; // kiosk keeps running; phones are offered nothing
  if (mode === "hosted") {
    config.publicUrl = trustedOrigin(env.RELAY_PUBLIC_URL, "RELAY_PUBLIC_URL", loopbackHttp);
    const hash = (env.RELAY_KIOSK_TOKEN_SHA256 || "").trim().toLowerCase();
    if (!/^[0-9a-f]{64}$/.test(hash)) throw new Error("RELAY_KIOSK_TOKEN_SHA256 must be the 64-character SHA-256 hex of the kiosk token.");
    config.kioskTokenHash = Buffer.from(hash, "hex");
    config.trustProxy = env.RELAY_TRUST_PROXY === "1";
    config.tls = env.RELAY_TLS_CERT && env.RELAY_TLS_KEY ? { cert: env.RELAY_TLS_CERT, key: env.RELAY_TLS_KEY } : null;
    if (config.publicUrl.protocol === "https:" && !config.trustProxy && !config.tls) {
      throw new Error("A hosted relay needs RELAY_TRUST_PROXY=1 behind an HTTPS proxy, or RELAY_TLS_CERT and RELAY_TLS_KEY.");
    }
    if (config.trustProxy && config.tls) throw new Error("Use either RELAY_TRUST_PROXY or RELAY_TLS_CERT/KEY, not both.");
    // Forwarded headers are believed only from the proxy itself: loopback by default, or listed private peers.
    config.proxyPeers = (env.RELAY_TRUSTED_PROXY_PEERS || "").split(",").map((v) => v.trim()).filter(Boolean).map(parsePeer);
    if (config.trustProxy) {
      if (!env.UPLOAD_HOST) config.host = "127.0.0.1";
      if (!LOOPBACK_HOSTS.has(config.host) && !config.proxyPeers.length) {
        throw new Error("RELAY_TRUST_PROXY=1 on a non-loopback listener needs RELAY_TRUSTED_PROXY_PEERS (the proxy's private address).");
      }
    }
  }
  if (mode === "bridge") {
    config.relayUrl = trustedOrigin(env.RELAY_URL, "RELAY_URL", loopbackHttp);
    config.kioskToken = env.RELAY_KIOSK_TOKEN_FILE ? readTokenFile(env.RELAY_KIOSK_TOKEN_FILE) : env.RELAY_KIOSK_TOKEN || "";
    if (config.kioskToken.length < 32) throw new Error("The kiosk token (RELAY_KIOSK_TOKEN_FILE) must be at least 32 characters.");
    if (!config.fallback && !env.UPLOAD_HOST) config.host = "127.0.0.1"; // nothing for phones to reach locally
  }
  return config;
}

// ---------------------------------------------------------------- photo checks

const PHOTO = /^data:image\/(jpeg|png|webp);base64,([A-Za-z0-9+/]+={0,2})$/;
const JPEG_FRAMES = new Set([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf]);

// Width and height from the image header, or null when the header is not a real image of that type.
export function imageSize(type, b) {
  if (type === "png") {
    if (b.length < 24 || !b.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))
      || b.toString("latin1", 12, 16) !== "IHDR") return null;
    return [b.readUInt32BE(16), b.readUInt32BE(20)];
  }
  if (type === "webp") {
    if (b.length < 30 || b.toString("latin1", 0, 4) !== "RIFF" || b.toString("latin1", 8, 12) !== "WEBP") return null;
    const chunk = b.toString("latin1", 12, 16);
    if (chunk === "VP8 ") return [b.readUInt16LE(26) & 0x3fff, b.readUInt16LE(28) & 0x3fff];
    if (chunk === "VP8L" && b[20] === 0x2f) { const v = b.readUInt32LE(21); return [(v & 0x3fff) + 1, ((v >>> 14) & 0x3fff) + 1]; }
    if (chunk === "VP8X") return [1 + b.readUIntLE(24, 3), 1 + b.readUIntLE(27, 3)];
    return null;
  }
  if (b.length < 4 || b[0] !== 0xff || b[1] !== 0xd8 || b[2] !== 0xff) return null;
  for (let i = 2; i + 9 < b.length;) {
    if (b[i] !== 0xff) return null;
    const marker = b[i + 1];
    if (marker === 0xff) { i += 1; continue; }
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) { i += 2; continue; }
    if (marker === 0xd9 || marker === 0xda) return null; // image data before any frame header
    const length = b.readUInt16BE(i + 2);
    if (length < 2) return null;
    if (JPEG_FRAMES.has(marker)) return [b.readUInt16BE(i + 7), b.readUInt16BE(i + 5)];
    i += 2 + length;
  }
  return null;
}

// -> { ok: true } or { ok: false, status, detail }. Checks the decoded bytes, not just the claimed type.
export function checkPhoto(dataUrl, limits = LIMITS) {
  const bad = (status, detail) => ({ ok: false, status, detail });
  const match = typeof dataUrl === "string" && PHOTO.exec(dataUrl);
  if (!match) return bad(422, "Please send a photo (JPEG, PNG or WebP).");
  if (Math.floor(match[2].length * 3 / 4) > limits.imageBytes + 2) return bad(413, "That photo is too large.");
  const bytes = Buffer.from(match[2], "base64");
  if (bytes.length > limits.imageBytes) return bad(413, "That photo is too large.");
  const size = imageSize(match[1], bytes);
  if (!size) return bad(422, "Please send a photo (JPEG, PNG or WebP).");
  const [width, height] = size;
  if (Math.min(width, height) < limits.minSide) return bad(422, "That photo is too small.");
  if (Math.max(width, height) > limits.maxSide) return bad(413, "That photo is too large.");
  return { ok: true };
}

// ---------------------------------------------------------------- sessions and rate limits

export class Sessions {
  constructor(ttlMs, now = Date.now) {
    this.ttlMs = ttlMs; this.now = now;
    this.byId = new Map(); this.byGrant = new Map();
  }
  // One kiosk, one live code: a new session ends every other one.
  create() {
    this.expireAll();
    if (this.byId.size >= LIMITS.liveSessions) this.sweep(true);
    const id = newToken(), grant = newToken();
    const session = { id, grantKey: digest(grant).toString("hex"), state: "waiting", photo: null, claimed: false,
      expires: this.now() + this.ttlMs };
    this.byId.set(id, session); this.byGrant.set(session.grantKey, session);
    return { session, grant };
  }
  find(id) { return typeof id === "string" && TOKEN.test(id) ? this.refresh(this.byId.get(id)) : null; }
  findGrant(grant) { return typeof grant === "string" && TOKEN.test(grant) ? this.refresh(this.byGrant.get(digest(grant).toString("hex"))) : null; }
  refresh(session) {
    if (session && session.state !== "expired" && this.now() > session.expires) { session.state = "expired"; session.photo = null; }
    return session || null;
  }
  remove(session) { session.photo = null; this.byId.delete(session.id); this.byGrant.delete(session.grantKey); }
  expireAll() { for (const s of this.byId.values()) if (s.state === "waiting" || s.state === "received") { s.state = "expired"; s.photo = null; } }
  sweep(force = false) {
    const t = this.now();
    for (const s of this.byId.values()) {
      this.refresh(s);
      if (force ? s.state !== "waiting" : t > s.expires + GRACE_MS) this.remove(s);
    }
  }
}

export function rateLimiter(now = Date.now) {
  const hits = new Map();
  return {
    allow(key, max, windowMs) {
      const t = now();
      let entry = hits.get(key);
      if (!entry || t >= entry.reset) {
        if (hits.size > 10_000) hits.clear(); // bounded memory under a flood
        entry = { count: 0, reset: t + windowMs };
        hits.set(key, entry);
      }
      entry.count += 1;
      return entry.count <= max;
    },
    sweep() { const t = now(); for (const [key, entry] of hits) if (t >= entry.reset) hits.delete(key); },
  };
}

// ---------------------------------------------------------------- local network address (local mode)

// Prefer Wi-Fi; skip VPN, NetBird, container and link-local addresses. KIOSK_UPLOAD_PUBLIC_URL pins it.
export function lanAddress(interfaces = networkInterfaces()) {
  const virtual = /^(docker|br-|veth|virbr|tailscale|wt\d|tun|tap|wg|zt|utun|vEthernet)/i;
  const candidates = [];
  for (const [name, list] of Object.entries(interfaces)) {
    for (const a of list || []) {
      if (a.family !== "IPv4" || a.internal || virtual.test(name)) continue;
      const [x, y] = a.address.split(".").map(Number);
      if (x === 169 && y === 254) continue;
      if (x === 100 && y >= 64 && y <= 127) continue;
      const privateRange = x === 192 && y === 168 || x === 10 || x === 172 && y >= 16 && y <= 31;
      const wifi = /^(wlan|wlp|wi-?fi|wireless)/i.test(name);
      candidates.push({ address: a.address, score: (wifi ? 2 : 0) + (privateRange ? 1 : 0) });
    }
  }
  candidates.sort((a, b) => b.score - a.score);
  return candidates[0]?.address || null;
}

// ---------------------------------------------------------------- HTTP

const BASE_HEADERS = {
  "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
  "Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin",
  "Permissions-Policy": "geolocation=(), microphone=()",
};
const EXPIRED = "This code has expired. Tap Upload photo on the kiosk for a new one.";
const MISSING = "This code isn't valid. Scan the code on the kiosk again.";
const ALREADY = "A photo was already sent with this code.";
const UNAVAILABLE = "Phone upload isn't available right now.";

const isLoopback = (req) => ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress);
const isLocal = (req) => isLoopback(req) && /^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/i.test(req.headers.host || "");

function readBody(req, limit) {
  return new Promise((resolve, reject) => {
    const tooLarge = () => Object.assign(new Error("too large"), { status: 413 });
    if (Number(req.headers["content-length"]) > limit) { req.resume(); return reject(tooLarge()); }
    let size = 0; const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) { chunks.length = 0; req.removeAllListeners("data"); req.resume(); reject(tooLarge()); }
      else chunks.push(chunk);
    });
    req.on("end", () => {
      try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}")); }
      catch { reject(Object.assign(new Error("bad json"), { status: 400 })); }
    });
    // A phone that drops mid-upload must release its claim on the code.
    const dropped = () => reject(Object.assign(new Error("closed"), { status: 400 }));
    req.on("error", dropped);
    req.on("aborted", dropped);
    req.on("close", () => { if (!req.complete) dropped(); });
  });
}

export function createRelay(config, { now = Date.now, fetch: fetchImpl = globalThis.fetch, interfaces } = {}) {
  const store = new Sessions(config.ttlMs, now);
  const limiter = rateLimiter(now);
  const remote = new Map(); // bridge: kiosk session id -> { grant, expires } on the hosted relay
  const hosted = config.mode === "hosted", bridge = config.mode === "bridge";
  const hsts = hosted && config.publicUrl.protocol === "https:" ? { "Strict-Transport-Security": "max-age=31536000" } : {};
  const timer = setInterval(() => {
    store.sweep(); limiter.sweep();
    for (const [id, r] of remote) if (now() > r.expires + GRACE_MS) remote.delete(id);
  }, SWEEP_MS);
  timer.unref?.();

  const send = (res, status, body, extra = {}) => {
    if (res.headersSent) return res.end();
    res.writeHead(status, { ...BASE_HEADERS, ...hsts, "Content-Type": "application/json",
      "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'", ...extra });
    res.end(body === undefined ? "" : JSON.stringify(body));
  };
  const clientIp = (req) => {
    if (hosted && config.trustProxy && peerTrusted(req.socket.remoteAddress, config.proxyPeers)) {
      const hops = String(req.headers["x-forwarded-for"] || "").split(",").map((v) => v.trim()).filter(Boolean);
      if (hops.length) return hops[hops.length - 1]; // the entry our own proxy appended
    }
    return req.socket.remoteAddress || "unknown";
  };
  const localBase = () => {
    if (config.localPublicUrl) return config.localPublicUrl;
    const address = lanAddress(interfaces);
    return address ? `http://${address}:${config.port}` : null;
  };

  function kioskAllowed(req, res) {
    if (!hosted) {
      if (isLocal(req)) return true;
      send(res, 403, { detail: "Kiosk only." }); return false;
    }
    const ip = clientIp(req);
    const header = String(req.headers.authorization || "");
    const presented = header.startsWith("Bearer ") ? header.slice(7) : "";
    if (presented && timingSafeEqual(digest(presented), config.kioskTokenHash)) {
      if (limiter.allow(`kiosk:${ip}`, 600, 60_000)) return true;
      send(res, 429, { detail: "Too many requests." }, { "Retry-After": "60" }); return false;
    }
    if (!limiter.allow(`authfail:${ip}`, 10, 60_000)) { send(res, 429, { detail: "Too many requests." }, { "Retry-After": "60" }); return false; }
    send(res, 401, { detail: "Kiosk token required." }, { "WWW-Authenticate": "Bearer" }); return false;
  }

  function createLocal(res, network) {
    const base = hosted ? config.publicUrl.origin : localBase();
    if (!base) return send(res, 503, { detail: "The kiosk isn't on Wi-Fi yet, so phones can't reach it. Connect to Wi-Fi and try again." });
    const { session, grant } = store.create();
    return send(res, 201, { id: session.id, upload_url: `${base}/u/${grant}`,
      expires_at: new Date(session.expires).toISOString(), network });
  }

  // ---- bridge: the Pi calls out to the hosted relay; it never accepts calls from it
  async function relayCall(method, path, body) {
    const response = await fetchImpl(new URL(path, config.relayUrl), {
      method, redirect: "error", signal: AbortSignal.timeout(RELAY_TIMEOUT_MS),
      headers: { Authorization: `Bearer ${config.kioskToken}`, ...(body ? { "Content-Type": "application/json", Origin: config.relayUrl.origin } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = response.status === 204 ? null : await response.json().catch(() => null);
    return { status: response.status, data };
  }
  async function createRemote() {
    try {
      const { status, data } = await relayCall("POST", "/sessions");
      const prefix = `${config.relayUrl.origin}/u/`;
      const grant = typeof data?.upload_url === "string" && data.upload_url.startsWith(prefix) ? data.upload_url.slice(prefix.length) : "";
      const expires = Date.parse(data?.expires_at);
      // Only ever show phones a link on the configured, trusted relay origin.
      if (status !== 201 || !TOKEN.test(data?.id || "") || !TOKEN.test(grant) || !Number.isFinite(expires)) return null;
      store.expireAll();
      remote.clear();
      remote.set(data.id, { grant, expires });
      return { id: data.id, upload_url: `${prefix}${grant}`, expires_at: new Date(expires).toISOString(), network: "internet" };
    } catch { return null; }
  }
  async function collectRemote(res, id, method) {
    try {
      const { status, data } = await relayCall(method, `/sessions/${id}`);
      if (status === 404) remote.delete(id);
      if (method === "DELETE") { remote.delete(id); return send(res, 204); }
      if (status !== 200) return send(res, status === 404 ? 404 : 502, { detail: status === 404 ? "Unknown session." : UNAVAILABLE });
      const states = ["waiting", "received", "expired"];
      const photo = data?.photo && checkPhoto(data.photo).ok ? data.photo : null;
      return send(res, 200, { id, state: states.includes(data?.state) ? data.state : "expired",
        expires_at: typeof data?.expires_at === "string" ? data.expires_at : new Date(now()).toISOString(), photo });
    } catch {
      if (method === "DELETE") { remote.delete(id); return send(res, 204); }
      return send(res, 502, { detail: UNAVAILABLE }); // the kiosk keeps waiting and asks again
    }
  }

  async function kiosk(req, res, parts) {
    if (!kioskAllowed(req, res)) return;
    if (config.mode === "disabled") return send(res, req.method === "POST" ? 503 : 404, { detail: req.method === "POST" ? UNAVAILABLE : "Unknown session." });
    if (req.method === "POST" && parts.length === 1) {
      if (!hosted && !bridge) return createLocal(res, "local");
      if (hosted) {
        if (!limiter.allow("create", 60, 60_000)) return send(res, 429, { detail: "Too many requests." }, { "Retry-After": "60" });
        return createLocal(res, "internet");
      }
      const created = await createRemote();
      if (created) return send(res, 201, created);
      if (config.fallback) { remote.clear(); return createLocal(res, "local"); }
      return send(res, 503, { detail: UNAVAILABLE });
    }
    if (parts.length !== 2) return send(res, 404, { detail: "Not found." });
    if (bridge && remote.has(parts[1]) && (req.method === "GET" || req.method === "DELETE")) return collectRemote(res, parts[1], req.method);
    const session = store.find(parts[1]);
    if (!session) return send(res, 404, { detail: "Unknown session." });
    if (req.method === "GET") { // repeatable: a lost response or overlapping poll can ask again
      return send(res, 200, { id: session.id, state: session.state, expires_at: new Date(session.expires).toISOString(),
        photo: session.state === "received" ? session.photo : null });
    }
    if (req.method === "DELETE") { store.remove(session); return send(res, 204); }
    return send(res, 405, { detail: "Method not allowed." });
  }

  async function phone(req, res, grant) {
    if (config.mode === "disabled") return send(res, 404, { detail: MISSING });
    const ip = clientIp(req);
    if (req.method === "GET") {
      if (!limiter.allow(`page:${ip}`, 60, 60_000)) return send(res, 429, { detail: "Too many requests." }, { "Retry-After": "60" });
      const session = store.findGrant(grant);
      const state = !session ? "missing" : session.state === "waiting" ? "waiting" : session.state === "expired" ? "expired" : "received";
      const nonce = randomBytes(16).toString("base64");
      res.writeHead(200, { ...BASE_HEADERS, ...hsts, "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; img-src blob: data:; `
          + "font-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'" });
      return res.end(page(state, nonce, hosted ? "internet" : "local"));
    }
    if (req.method !== "POST") return send(res, 405, { detail: "Method not allowed." });
    if (!limiter.allow(`upload:${ip}`, 12, 60_000)) return send(res, 429, { detail: "Too many requests." }, { "Retry-After": "60" });
    if (!String(req.headers["content-type"] || "").toLowerCase().startsWith("application/json")) return send(res, 415, { detail: "Send the photo from the upload page." });

    // The kiosk's own "test without a phone" link, for a code that lives on the hosted relay.
    if (bridge && isLocal(req)) {
      const entry = [...remote.values()].find((r) => r.grant === grant);
      if (entry) {
        const body = await readBody(req, LIMITS.requestBytes);
        try {
          const { status, data } = await relayCall("POST", `/u/${grant}`, { photo: body?.photo });
          return send(res, status, data ?? {});
        } catch { return send(res, 502, { detail: UNAVAILABLE }); }
      }
    }
    const origin = req.headers.origin;
    const expected = hosted ? config.publicUrl.origin : `http://${req.headers.host}`;
    if ((hosted && origin !== expected) || (!hosted && origin && origin !== expected && !isLocal(req))) {
      return send(res, 403, { detail: "Send the photo from the upload page." });
    }
    const session = store.findGrant(grant);
    if (!session) return send(res, 404, { detail: MISSING });
    if (session.state === "expired") return send(res, 410, { detail: EXPIRED });
    if (session.state !== "waiting" || session.claimed) return send(res, 409, { detail: ALREADY });
    session.claimed = true; // atomic: only the first request in may read a body for this code
    let body;
    try { body = await readBody(req, LIMITS.requestBytes); }
    catch (error) { session.claimed = false; throw error; }
    if (store.findGrant(grant) !== session || session.state === "expired") { session.claimed = false; return send(res, 410, { detail: EXPIRED }); }
    const check = checkPhoto(body?.photo);
    if (!check.ok) { session.claimed = false; return send(res, check.status, { detail: check.detail }); }
    session.photo = body.photo; session.state = "received";
    return send(res, 200, { ok: true });
  }

  async function handle(req, res, font) {
    try {
      const url = new URL(req.url, "http://relay.invalid");
      const parts = url.pathname.split("/").filter(Boolean);
      if (url.pathname === "/health" && req.method === "GET") return send(res, 200, { ok: true });
      if (hosted) {
        // Only answer for the configured public host, and only over the configured HTTPS.
        if (String(req.headers.host || "").toLowerCase() !== config.publicUrl.host) return send(res, 421, { detail: "Wrong host." });
        if (config.publicUrl.protocol === "https:" && config.trustProxy) {
          // Never believe X-Forwarded-Proto from anyone but the configured proxy.
          if (!peerTrusted(req.socket.remoteAddress, config.proxyPeers)) return send(res, 421, { detail: "HTTPS only." });
          const proto = String(req.headers["x-forwarded-proto"] || "").split(",")[0].trim().toLowerCase();
          if (proto !== "https") return send(res, 421, { detail: "HTTPS only." });
        }
      }
      if (parts[0] === "sessions") return await kiosk(req, res, parts);
      if (parts[0] === "u" && parts.length === 2 && parts[1] === "font.ttf" && font && req.method === "GET") {
        res.writeHead(200, { ...BASE_HEADERS, ...hsts, "Content-Type": "font/ttf", "Cache-Control": "public, max-age=86400" });
        return res.end(font);
      }
      if (parts[0] === "u" && parts.length === 2) return await phone(req, res, parts[1]);
      return send(res, 404, { detail: "Not found." });
    } catch (error) {
      const status = error.status === 413 || error.status === 400 ? error.status : 500;
      if (status === 500) console.error(`Phone upload relay error (${error?.name || "Error"})`); // never the input
      return send(res, status, { detail: status === 413 ? "That photo is too large." : status === 400 ? "Couldn't read that upload. Try again." : "Something went wrong." },
        status === 413 ? { Connection: "close" } : {});
    }
  }

  return { handle, store, remote, close: () => clearInterval(timer) };
}

// ---------------------------------------------------------------- the page the visitor's phone opens

function page(state, nonce, network) {
  const closed = state !== "waiting";
  const message = { missing: MISSING, expired: EXPIRED, received: ALREADY }[state] || "";
  const offline = network === "internet"
    ? "Couldn't reach the kiosk. Check your phone's internet connection and try again."
    : "Couldn't reach the kiosk. Is your phone on the same Wi-Fi as the kiosk?";
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<meta name="referrer" content="no-referrer">
<title>Send your photo · Custom Katte</title>
<style nonce="${nonce}">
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
<p class="note">${network === "internet"
  ? "This link transfers your photo to the kiosk through an online relay."
  : "This link transfers your photo to the kiosk over local Wi-Fi."}
The upload link expires. For AI portraits, the kiosk sends your photo to Google Gemini. It removes the local photo once the artwork is saved.
Completed artwork is kept for 30 minutes. Failed or interrupted jobs can keep files for 24 hours. Only upload with everyone's permission.</p>
${closed ? "" : `<script nonce="${nonce}">
const file=document.getElementById("file"),send=document.getElementById("send"),frame=document.getElementById("frame"),msg=document.getElementById("msg");
let data=null;
file.onchange=()=>{const f=file.files[0];if(!f)return;msg.textContent="";msg.className="msg";
 const img=new Image();img.onload=()=>{const max=1600,s=Math.min(1,max/Math.max(img.naturalWidth,img.naturalHeight));
  const c=document.createElement("canvas");c.width=Math.round(img.naturalWidth*s);c.height=Math.round(img.naturalHeight*s);
  c.getContext("2d").drawImage(img,0,0,c.width,c.height);data=c.toDataURL("image/jpeg",0.88);
  frame.textContent="";frame.style.backgroundImage="url("+data+")";send.disabled=false;URL.revokeObjectURL(img.src)};
 img.onerror=()=>{msg.textContent="That file isn't a photo we can read. Try another.";msg.className="msg err"};
 img.src=URL.createObjectURL(f)};
send.onclick=async()=>{if(!data)return;send.disabled=true;send.textContent="Sendingâ€¦";
 try{const r=await fetch(location.pathname,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({photo:data}),cache:"no-store"});
  const j=await r.json().catch(()=>({}));
  if(r.ok){msg.textContent="Sent! Look at the kiosk screen.";msg.className="msg ok";send.textContent="Sent";document.querySelector("label.btn").style.display="none"}
  else{msg.textContent=j.detail||"Couldn't send. Try again.";msg.className="msg err";send.textContent="Send to kiosk";send.disabled=r.status===409||r.status===410||r.status===404}}
 catch{msg.textContent=${JSON.stringify(offline)};msg.className="msg err";send.textContent="Send to kiosk";send.disabled=false}};
</script>`}
</body></html>`;
}
