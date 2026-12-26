// Phone upload relay tests. Run: node --test frontend/upload-server/relay.test.mjs  (no dependencies, loopback only)
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer, request as httpRequest } from "node:http";
import { connect } from "node:net";
import { spawn } from "node:child_process";
import { Readable } from "node:stream";
import { createHash } from "node:crypto";
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkPhoto, createRelay, loadConfig, peerTrusted } from "./relay.mjs";

const TOKEN = "k".repeat(40);
const TOKEN_HASH = createHash("sha256").update(TOKEN).digest("hex");

// ---- tiny but real image headers
function png(w, h) {
  const b = Buffer.alloc(64);
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).copy(b, 0);
  b.writeUInt32BE(13, 8); b.write("IHDR", 12, "latin1"); b.writeUInt32BE(w, 16); b.writeUInt32BE(h, 20);
  return b;
}
function jpeg(w, h) {
  const app0 = Buffer.from([0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0]);
  const sof = Buffer.from([0xff, 0xc0, 0x00, 0x11, 0x08, h >> 8, h & 255, w >> 8, w & 255, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1]);
  return Buffer.concat([Buffer.from([0xff, 0xd8]), app0, sof, Buffer.alloc(32), Buffer.from([0xff, 0xd9])]);
}
function webp(w, h) {
  const b = Buffer.alloc(40);
  b.write("RIFF", 0, "latin1"); b.writeUInt32LE(32, 4); b.write("WEBP", 8, "latin1"); b.write("VP8X", 12, "latin1");
  b.writeUIntLE(w - 1, 24, 3); b.writeUIntLE(h - 1, 27, 3);
  return b;
}
const dataUrl = (type, buffer) => `data:image/${type};base64,${buffer.toString("base64")}`;
const PHOTO = dataUrl("jpeg", jpeg(1200, 1600));

// ---- loopback HTTP helper that can set Host and Origin like a phone or proxy would
function call(port, method, path, { headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const payload = body === undefined ? undefined : typeof body === "string" ? body : JSON.stringify(body);
    const req = httpRequest({ host: "127.0.0.1", port, method, path, headers: {
      ...(payload !== undefined ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) } : {}), ...headers } }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        const text = Buffer.concat(chunks).toString("utf8");
        let json = null; try { json = JSON.parse(text); } catch { /* html or empty */ }
        resolve({ status: res.statusCode, headers: res.headers, text, json });
      });
    });
    req.on("error", reject);
    if (payload !== undefined) req.write(payload);
    req.end();
  });
}

async function start(envFor, deps = {}) {
  let relay;
  const server = createServer((req, res) => relay.handle(req, res, null));
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  relay = createRelay(loadConfig(envFor(port)), deps);
  return { port, relay, origin: `http://127.0.0.1:${port}`, close: () => { relay.close(); server.close(); } };
}
const local = (deps) => start((port) => ({ UPLOAD_MODE: "local", UPLOAD_PORT: String(port), KIOSK_UPLOAD_PUBLIC_URL: `http://127.0.0.1:${port}` }), deps);
const hosted = (deps, extra = {}) => start((port) => ({ UPLOAD_MODE: "hosted", PORT: String(port), RELAY_PUBLIC_URL: `http://127.0.0.1:${port}`,
  RELAY_ALLOW_LOOPBACK_HTTP: "1", RELAY_KIOSK_TOKEN_SHA256: TOKEN_HASH, ...extra }), deps);
const kioskAuth = { Authorization: `Bearer ${TOKEN}` };
const grantPath = (uploadUrl) => new URL(uploadUrl).pathname;

// ---------------------------------------------------------------- configuration

test("configuration refuses untrusted relay origins and weak secrets", () => {
  assert.equal(loadConfig({}).mode, "local");
  const base = { UPLOAD_MODE: "hosted", RELAY_KIOSK_TOKEN_SHA256: TOKEN_HASH, RELAY_TRUST_PROXY: "1" };
  assert.throws(() => loadConfig({ ...base, RELAY_PUBLIC_URL: "http://upload.example.org" }), /https/);
  assert.throws(() => loadConfig({ ...base, RELAY_PUBLIC_URL: "http://127.0.0.1:9" }), /https/); // loopback http needs the test flag
  assert.throws(() => loadConfig({ ...base, RELAY_PUBLIC_URL: "https://upload.example.org/path" }), /no path/);
  assert.throws(() => loadConfig({ ...base, RELAY_PUBLIC_URL: "https://upload.example.org", RELAY_KIOSK_TOKEN_SHA256: "abc" }), /SHA-256/);
  assert.throws(() => loadConfig({ ...base, RELAY_TRUST_PROXY: "", RELAY_PUBLIC_URL: "https://upload.example.org" }), /PROXY|TLS/);
  assert.equal(loadConfig({ ...base, RELAY_PUBLIC_URL: "https://upload.example.org" }).publicUrl.origin, "https://upload.example.org");
  assert.throws(() => loadConfig({ RELAY_URL: "http://relay.example.org", RELAY_KIOSK_TOKEN: TOKEN }), /https/);
  assert.throws(() => loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN: "short" }), /32/);
  const bridge = loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN: TOKEN });
  assert.equal(bridge.mode, "bridge");
  assert.equal(loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN: TOKEN, UPLOAD_LOCAL_FALLBACK: "0" }).host, "127.0.0.1");
});

test("photo checks use the decoded bytes, header dimensions and size limits", () => {
  assert.ok(checkPhoto(dataUrl("png", png(800, 600))).ok);
  assert.ok(checkPhoto(PHOTO).ok);
  assert.ok(checkPhoto(dataUrl("webp", webp(640, 480))).ok);
  assert.equal(checkPhoto(dataUrl("jpeg", png(800, 600))).status, 422); // claims JPEG, is PNG
  assert.equal(checkPhoto(dataUrl("png", png(32, 600))).status, 422); // too small
  assert.equal(checkPhoto(dataUrl("png", png(5000, 600))).status, 413); // too large
  assert.equal(checkPhoto(dataUrl("jpeg", Buffer.concat([jpeg(800, 600), Buffer.alloc(7 * 1024 * 1024)]))).status, 413);
  assert.equal(checkPhoto("data:image/svg+xml;base64,PHN2Zy8+").status, 422);
  assert.equal(checkPhoto({ not: "a photo" }).status, 422);
});

// ---------------------------------------------------------------- local Wi-Fi mode (existing path)

test("local mode: one-time grant is separate from the kiosk id; polls repeat until the kiosk deletes", async (t) => {
  const r = await local(); t.after(r.close);
  const created = await call(r.port, "POST", "/sessions");
  assert.equal(created.status, 201);
  assert.equal(created.json.network, "local");
  const grant = grantPath(created.json.upload_url).split("/")[2];
  assert.notEqual(grant, created.json.id);
  assert.match(grant, /^[A-Za-z0-9_-]{22}$/);

  const pageView = await call(r.port, "GET", `/u/${grant}`);
  assert.equal(pageView.status, 200);
  assert.match(pageView.text, /removes the local photo once the artwork is saved/);
  assert.match(pageView.text, /Google Gemini/);
  assert.doesNotMatch(pageView.text, /deleted afterwards|only to this kiosk/i);
  assert.equal(pageView.headers["cache-control"], "no-store");
  assert.match(pageView.headers["content-security-policy"], /script-src 'nonce-/);
  assert.doesNotMatch(pageView.text, /<script[^>]+src=|https?:\/\/(?!127\.0\.0\.1)/); // no third-party scripts or hosts

  assert.equal((await call(r.port, "POST", `/u/${grant}`, { body: { photo: PHOTO } })).status, 200);
  assert.equal((await call(r.port, "POST", `/u/${grant}`, { body: { photo: PHOTO } })).status, 409);
  const first = await call(r.port, "GET", `/sessions/${created.json.id}`);
  assert.equal(first.json.state, "received");
  assert.equal(first.json.photo, PHOTO);
  const repeat = await call(r.port, "GET", `/sessions/${created.json.id}`); // lost response or overlapping poll
  assert.deepEqual([repeat.json.state, repeat.json.photo], ["received", PHOTO]);
  assert.equal((await call(r.port, "GET", `/sessions/${grant}`)).status, 404); // a grant cannot collect
  assert.equal((await call(r.port, "DELETE", `/sessions/${created.json.id}`)).status, 204); // erased on explicit delete
  assert.equal((await call(r.port, "GET", `/sessions/${created.json.id}`)).status, 404);
  assert.equal((await call(r.port, "GET", `/u/${grant}`)).text.includes("This code isn't valid"), true);
  assert.equal((await call(r.port, "POST", `/u/${created.json.id}`, { body: { photo: PHOTO } })).status, 404); // an id cannot upload
});

test("local mode: kiosk routes are loopback-only, phone input is checked", async (t) => {
  const r = await local(); t.after(r.close);
  assert.equal((await call(r.port, "POST", "/sessions", { headers: { Host: "192.168.1.20:3100" } })).status, 403);
  const created = await call(r.port, "POST", "/sessions");
  const path = grantPath(created.json.upload_url);
  assert.equal((await call(r.port, "POST", path, { body: "photo=x", headers: { "Content-Type": "text/plain" } })).status, 415);
  assert.equal((await call(r.port, "POST", path, { body: { photo: dataUrl("jpeg", png(10, 10)) } })).status, 422);
  assert.equal((await call(r.port, "POST", "/u/AAAAAAAAAAAAAAAAAAAAAA", { body: { photo: PHOTO } })).status, 404);
  // Declared over the 8 MB request limit: refused before the body is read (the relay then closes the connection).
  assert.equal((await call(r.port, "POST", path, { body: "{}", headers: { "Content-Length": String(9 * 1024 * 1024) } })).status, 413);
  assert.equal((await call(r.port, "POST", path, { body: { photo: PHOTO } })).status, 200); // still usable after rejects
});

test("local mode: a phone that drops mid-upload releases the code", async (t) => {
  const r = await local(); t.after(r.close);
  const created = await call(r.port, "POST", "/sessions");
  const path = grantPath(created.json.upload_url);
  await new Promise((resolve) => {
    const socket = connect(r.port, "127.0.0.1", () => {
      socket.write(`POST ${path} HTTP/1.1\r\nHost: 127.0.0.1:${r.port}\r\nContent-Type: application/json\r\nContent-Length: 100000\r\n\r\n{"photo":"data:image/jpeg;base64,`);
      setTimeout(() => { socket.destroy(); setTimeout(resolve, 100); }, 100);
    });
  });
  assert.equal((await call(r.port, "POST", path, { body: { photo: PHOTO } })).status, 200); // not stuck as "already sent"
});

test("local mode: only one of several simultaneous uploads wins", async (t) => {
  const r = await local(); t.after(r.close);
  const created = await call(r.port, "POST", "/sessions");
  const path = grantPath(created.json.upload_url);
  const results = await Promise.all(Array.from({ length: 6 }, () => call(r.port, "POST", path, { body: { photo: PHOTO } })));
  assert.deepEqual(results.map((x) => x.status).sort(), [200, 409, 409, 409, 409, 409]);
});

test("local mode: hard expiry refuses uploads and wipes an uncollected photo", async (t) => {
  let clock = 1_000_000;
  const r = await local({ now: () => clock }); t.after(r.close);
  const first = await call(r.port, "POST", "/sessions");
  await call(r.port, "POST", grantPath(first.json.upload_url), { body: { photo: PHOTO } });
  assert.equal((await call(r.port, "GET", `/sessions/${first.json.id}`)).json.photo, PHOTO);
  clock += 301_000;
  r.relay.store.sweep();
  const stale = await call(r.port, "GET", `/sessions/${first.json.id}`); // never collected: wiped at expiry
  assert.deepEqual([stale.json.state, stale.json.photo], ["expired", null]);
  const second = await call(r.port, "POST", "/sessions");
  clock += 301_000;
  assert.equal((await call(r.port, "POST", grantPath(second.json.upload_url), { body: { photo: PHOTO } })).status, 410);
  clock += 61_000; r.relay.store.sweep();
  assert.equal(r.relay.store.byId.size, 0); // records gone after the grace period
});

test("a new code ends the previous one (one kiosk, one live code)", async (t) => {
  const r = await local(); t.after(r.close);
  const a = await call(r.port, "POST", "/sessions");
  await call(r.port, "POST", grantPath(a.json.upload_url), { body: { photo: PHOTO } });
  await call(r.port, "POST", "/sessions");
  const old = await call(r.port, "GET", `/sessions/${a.json.id}`);
  assert.deepEqual([old.json.state, old.json.photo], ["expired", null]); // a new code erases the old photo
});

// ---------------------------------------------------------------- hosted HTTPS relay

test("hosted mode: kiosk token required, failures rate limited, grant cannot collect", async (t) => {
  const r = await hosted(); t.after(r.close);
  assert.equal((await call(r.port, "POST", "/sessions")).status, 401);
  assert.equal((await call(r.port, "POST", "/sessions", { headers: { Authorization: "Bearer wrong" } })).status, 401);
  const created = await call(r.port, "POST", "/sessions", { headers: kioskAuth });
  assert.equal(created.status, 201);
  assert.equal(created.json.network, "internet");
  assert.ok(created.json.upload_url.startsWith(`${r.origin}/u/`));
  const path = grantPath(created.json.upload_url);
  assert.equal((await call(r.port, "POST", path, { body: { photo: PHOTO } })).status, 403); // no Origin: not the upload page
  assert.equal((await call(r.port, "POST", path, { body: { photo: PHOTO }, headers: { Origin: "https://evil.example" } })).status, 403);
  assert.equal((await call(r.port, "POST", path, { body: { photo: PHOTO }, headers: { Origin: r.origin } })).status, 200);
  assert.equal((await call(r.port, "GET", `/sessions/${created.json.id}`)).status, 401); // collecting needs the kiosk token
  assert.equal((await call(r.port, "GET", `/sessions/${created.json.id}`, { headers: kioskAuth })).json.photo, PHOTO);
  for (let i = 0; i < 9; i += 1) await call(r.port, "GET", "/sessions/x", { headers: { Authorization: "Bearer nope" } });
  assert.equal((await call(r.port, "GET", "/sessions/x", { headers: { Authorization: "Bearer nope" } })).status, 429);
});

test("hosted mode: answers only its configured host and HTTPS scheme", async (t) => {
  const r = await hosted(); t.after(r.close);
  assert.equal((await call(r.port, "POST", "/sessions", { headers: { ...kioskAuth, Host: "evil.example" } })).status, 421);
  const proxied = await start((port) => ({ UPLOAD_MODE: "hosted", PORT: String(port), RELAY_PUBLIC_URL: "https://upload.example.test",
    RELAY_TRUST_PROXY: "1", RELAY_KIOSK_TOKEN_SHA256: TOKEN_HASH }));
  t.after(proxied.close);
  const host = { Host: "upload.example.test" };
  assert.equal((await call(proxied.port, "GET", "/u/AAAAAAAAAAAAAAAAAAAAAA", { headers: { ...host, "X-Forwarded-Proto": "http" } })).status, 421);
  const ok = await call(proxied.port, "GET", "/u/AAAAAAAAAAAAAAAAAAAAAA", { headers: { ...host, "X-Forwarded-Proto": "https" } });
  assert.equal(ok.status, 200);
  assert.match(ok.headers["strict-transport-security"], /max-age/);
  const created = await call(proxied.port, "POST", "/sessions", { headers: { ...host, ...kioskAuth, "X-Forwarded-Proto": "https" } });
  assert.ok(created.json.upload_url.startsWith("https://upload.example.test/u/"));
});

test("hosted mode: forwarded headers are believed only from the configured proxy", () => {
  const base = { UPLOAD_MODE: "hosted", RELAY_PUBLIC_URL: "https://upload.example.test", RELAY_TRUST_PROXY: "1", RELAY_KIOSK_TOKEN_SHA256: TOKEN_HASH };
  assert.equal(loadConfig(base).host, "127.0.0.1"); // behind a proxy, listen on loopback by default
  assert.throws(() => loadConfig({ ...base, UPLOAD_HOST: "0.0.0.0" }), /TRUSTED_PROXY_PEERS/);
  assert.throws(() => loadConfig({ ...base, UPLOAD_HOST: "0.0.0.0", RELAY_TRUSTED_PROXY_PEERS: "8.8.8.0/24" }), /private/);
  const peers = loadConfig({ ...base, UPLOAD_HOST: "0.0.0.0", RELAY_TRUSTED_PROXY_PEERS: "10.8.0.0/24, 172.20.0.5" }).proxyPeers;
  assert.ok(peerTrusted("10.8.0.9", peers) && peerTrusted("::ffff:172.20.0.5", peers) && peerTrusted("127.0.0.1", peers));
  assert.ok(!peerTrusted("10.8.1.9", peers) && !peerTrusted("203.0.113.7", peers));
  assert.throws(() => loadConfig({ ...base, RELAY_TLS_CERT: "c", RELAY_TLS_KEY: "k" }), /either/);
});

test("hosted mode: a spoofed X-Forwarded-Proto from a raw public peer is refused", async () => {
  const relay = createRelay(loadConfig({ UPLOAD_MODE: "hosted", RELAY_PUBLIC_URL: "https://upload.example.test", RELAY_TRUST_PROXY: "1",
    UPLOAD_HOST: "0.0.0.0", RELAY_TRUSTED_PROXY_PEERS: "10.8.0.0/24", RELAY_KIOSK_TOKEN_SHA256: TOKEN_HASH }));
  const ask = (remoteAddress) => new Promise((resolve) => {
    const req = Object.assign(Readable.from([]), { method: "POST", url: "/sessions", socket: { remoteAddress },
      headers: { host: "upload.example.test", "x-forwarded-proto": "https", "x-forwarded-for": "198.51.100.1", authorization: `Bearer ${TOKEN}` } });
    const res = { headersSent: false, writeHead(status) { this.status = status; this.headersSent = true; }, end() { resolve(this.status); } };
    relay.handle(req, res, null);
  });
  assert.equal(await ask("203.0.113.7"), 421); // public peer claiming HTTPS
  assert.equal(await ask("10.8.0.4"), 201); // the configured private proxy
  relay.close();
});

test("hosted mode: phone uploads are rate limited per address", async (t) => {
  const r = await hosted(); t.after(r.close);
  const statuses = [];
  for (let i = 0; i < 13; i += 1) statuses.push((await call(r.port, "POST", "/u/AAAAAAAAAAAAAAAAAAAAAA", { body: { photo: PHOTO }, headers: { Origin: r.origin } })).status);
  assert.deepEqual([statuses[0], statuses[12]], [404, 429]);
});

// ---------------------------------------------------------------- Pi bridge (outbound only)

test("bridge: kiosk calls go outbound to the trusted relay and the photo is collected once", async (t) => {
  const relay = await hosted(); t.after(relay.close);
  const pi = await start((port) => ({ UPLOAD_PORT: String(port), RELAY_URL: relay.origin, RELAY_ALLOW_LOOPBACK_HTTP: "1",
    RELAY_KIOSK_TOKEN: TOKEN, KIOSK_UPLOAD_PUBLIC_URL: `http://127.0.0.1:${port}` }));
  t.after(pi.close);
  const created = await call(pi.port, "POST", "/sessions");
  assert.equal(created.status, 201);
  assert.equal(created.json.network, "internet");
  assert.ok(created.json.upload_url.startsWith(`${relay.origin}/u/`));
  assert.equal((await call(relay.port, "POST", grantPath(created.json.upload_url), { body: { photo: PHOTO }, headers: { Origin: relay.origin } })).status, 200);
  const first = await call(pi.port, "GET", `/sessions/${created.json.id}`);
  assert.deepEqual([first.json.state, first.json.photo], ["received", PHOTO]);
  assert.equal((await call(pi.port, "GET", `/sessions/${created.json.id}`)).json.photo, PHOTO); // repeatable
  assert.equal((await call(pi.port, "DELETE", `/sessions/${created.json.id}`)).status, 204);
  assert.equal((await call(pi.port, "GET", `/sessions/${created.json.id}`)).status, 404);
  assert.equal((await call(relay.port, "GET", `/sessions/${created.json.id}`, { headers: kioskAuth })).status, 404); // erased on the relay
  assert.equal((await call(pi.port, "POST", "/sessions", { headers: { Host: "192.168.1.20:3100" } })).status, 403);
});

test("bridge: the kiosk's test link reaches a hosted code through loopback", async (t) => {
  const relay = await hosted(); t.after(relay.close);
  const pi = await start((port) => ({ UPLOAD_PORT: String(port), RELAY_URL: relay.origin, RELAY_ALLOW_LOOPBACK_HTTP: "1", RELAY_KIOSK_TOKEN: TOKEN }));
  t.after(pi.close);
  const created = await call(pi.port, "POST", "/sessions");
  assert.equal((await call(pi.port, "POST", grantPath(created.json.upload_url), { body: { photo: PHOTO } })).status, 200);
  assert.equal((await call(pi.port, "GET", `/sessions/${created.json.id}`)).json.photo, PHOTO);
});

test("bridge: an untrusted link from the relay or a relay outage falls back to a local code", async (t) => {
  const fake = createServer((req, res) => {
    res.writeHead(201, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ id: "A".repeat(22), upload_url: `https://evil.example/u/${"B".repeat(22)}`, expires_at: new Date(Date.now() + 300000).toISOString() }));
  });
  await new Promise((resolve) => fake.listen(0, "127.0.0.1", resolve));
  t.after(() => fake.close());
  const fakeOrigin = `http://127.0.0.1:${fake.address().port}`;
  const pi = await start((port) => ({ UPLOAD_PORT: String(port), RELAY_URL: fakeOrigin, RELAY_ALLOW_LOOPBACK_HTTP: "1", RELAY_KIOSK_TOKEN: TOKEN,
    KIOSK_UPLOAD_PUBLIC_URL: `http://127.0.0.1:${port}` }));
  t.after(pi.close);
  const created = await call(pi.port, "POST", "/sessions");
  assert.equal(created.json.network, "local");
  assert.ok(!created.json.upload_url.includes("evil.example"));

  const down = await start((port) => ({ UPLOAD_PORT: String(port), RELAY_URL: "http://127.0.0.1:9", RELAY_ALLOW_LOOPBACK_HTTP: "1", RELAY_KIOSK_TOKEN: TOKEN,
    KIOSK_UPLOAD_PUBLIC_URL: `http://127.0.0.1:${port}` }));
  t.after(down.close);
  assert.equal((await call(down.port, "POST", "/sessions")).json.network, "local");

  const strict = await start((port) => ({ UPLOAD_PORT: String(port), RELAY_URL: "http://127.0.0.1:9", RELAY_ALLOW_LOOPBACK_HTTP: "1", RELAY_KIOSK_TOKEN: TOKEN,
    UPLOAD_LOCAL_FALLBACK: "0" }));
  t.after(strict.close);
  assert.equal((await call(strict.port, "POST", "/sessions")).status, 503);
});

test("nothing a client sends is logged", async (t) => {
  const lines = [];
  const original = { log: console.log, error: console.error, warn: console.warn };
  for (const name of Object.keys(original)) console[name] = (...args) => lines.push(args.join(" "));
  t.after(() => Object.assign(console, original));
  const relay = await hosted(); t.after(relay.close);
  const created = await call(relay.port, "POST", "/sessions", { headers: kioskAuth });
  const path = grantPath(created.json.upload_url);
  await call(relay.port, "POST", path, { body: { photo: PHOTO }, headers: { Origin: relay.origin } });
  await call(relay.port, "POST", path, { body: "{broken", headers: { Origin: relay.origin } });
  await call(relay.port, "GET", `/sessions/${created.json.id}`, { headers: kioskAuth });
  const text = lines.join("\n");
  for (const secret of [TOKEN, path.split("/")[2], created.json.id, PHOTO.slice(30, 60)]) assert.ok(!text.includes(secret));
});

test("disabled mode and an invalid bridge with UPLOAD_LOCAL_FALLBACK=0 keep the kiosk up with no LAN code", async (t) => {
  const off = loadConfig({ UPLOAD_MODE: "disabled", UPLOAD_HOST: "0.0.0.0" });
  assert.equal(off.host, "127.0.0.1");
  const r = await start((port) => ({ UPLOAD_MODE: "disabled", UPLOAD_PORT: String(port) })); t.after(r.close);
  assert.equal((await call(r.port, "POST", "/sessions")).status, 503);
  assert.equal((await call(r.port, "POST", "/u/AAAAAAAAAAAAAAAAAAAAAA", { body: { photo: PHOTO } })).status, 404);

  const port = 34000 + Math.floor(Math.random() * 2000);
  const child = spawn(process.execPath, [fileURLToPath(new URL("./server.mjs", import.meta.url))], {
    env: { ...process.env, UPLOAD_PORT: String(port), RELAY_URL: "http://relay.example.org", RELAY_KIOSK_TOKEN: "short", UPLOAD_LOCAL_FALLBACK: "0",
      UPLOAD_MODE: "", RELAY_ALLOW_LOOPBACK_HTTP: "", KIOSK_UPLOAD_PUBLIC_URL: "" }, stdio: ["ignore", "pipe", "pipe"] });
  t.after(() => child.kill());
  let output = "";
  child.stdout.on("data", (d) => { output += d; }); child.stderr.on("data", (d) => { output += d; });
  for (let i = 0; i < 50 && !output.includes("ready"); i += 1) await new Promise((done) => setTimeout(done, 100));
  assert.match(output, /Phone upload is off/);
  assert.match(output, /ready \(disabled\)/);
  assert.equal(child.exitCode, null); // still running, so run.py keeps the kiosk up
  assert.equal((await call(port, "POST", "/sessions")).status, 503);
  assert.doesNotMatch(output, /short/); // the bad token value is never echoed
});

test("bridge reads its kiosk token from a private relay-only file", (t) => {
  const folder = mkdtempSync(join(tmpdir(), "relay-token-"));
  t.after(() => rmSync(folder, { recursive: true, force: true }));
  const file = join(folder, "kiosk-token");
  writeFileSync(file, `${TOKEN}\n`, { mode: 0o600 });
  const config = loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN_FILE: file, RELAY_KIOSK_TOKEN: "" });
  assert.equal(config.kioskToken, TOKEN);
  assert.throws(() => loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN_FILE: join(folder, "missing") }), /could not be read/);
  if (process.platform !== "win32") {
    chmodSync(file, 0o644);
    assert.throws(() => loadConfig({ RELAY_URL: "https://relay.example.org", RELAY_KIOSK_TOKEN_FILE: file }), /chmod 600/);
  }
});
