// Visitor Portrait — phone photo upload relay. No dependencies; Node 20+.
//
// The kiosk shows a QR code. The visitor's phone opens /u/<one-time grant>, picks a photo and sends it.
// The kiosk (and only the kiosk) creates sessions and collects the photo. Modes, contract and checks:
// ./relay.mjs and docs/PHONE-UPLOAD-RELAY.md. Default is the local Wi-Fi relay, as before.
//
// Rajath can replace this whole file by implementing the same endpoints in his backend
// (see DOCUMENTATION.md, "Phone upload — contract"). Photos live only in memory, never on disk.

import { createServer } from "node:http";
import { createServer as createHttpsServer } from "node:https";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createRelay, lanAddress, loadConfig } from "./relay.mjs";

// Read ../.env.local (this relay runs outside Next.js, which only loads it for itself).
// Values already set in the environment win.
try {
  for (const line of readFileSync(fileURLToPath(new URL("../.env.local", import.meta.url)), "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/i);
    if (m && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/^(["'])(.*)\1$/, "$2");
  }
} catch { /* no .env.local: use defaults */ }

let config;
try {
  config = loadConfig();
} catch (error) {
  if ((process.env.UPLOAD_MODE || (process.env.RELAY_URL ? "bridge" : "")).toLowerCase() !== "bridge") {
    console.error(`Phone upload relay not started: ${error.message}`);
    process.exit(1);
  }
  // A kiosk must keep working. A bad bridge setting falls back to the local Wi-Fi relay, or, when
  // UPLOAD_LOCAL_FALLBACK=0, to a loopback-only relay that offers no code at all (the kiosk shows its message).
  const fallback = process.env.UPLOAD_LOCAL_FALLBACK !== "0";
  console.error(`Phone upload bridge disabled (${error.message}). ${fallback ? "Using the local Wi-Fi relay." : "Phone upload is off."}`);
  config = loadConfig({ ...process.env, UPLOAD_MODE: fallback ? "local" : "disabled", RELAY_URL: "", UPLOAD_HOST: fallback ? process.env.UPLOAD_HOST : "" });
}

let font = null;
try { font = readFileSync(fileURLToPath(new URL("../public/kiosk/fonts/KatteDisplay-Black.ttf", import.meta.url))); } catch { /* optional */ }

const relay = createRelay(config);
const handler = (req, res) => relay.handle(req, res, font);
const server = config.tls
  ? createHttpsServer({ cert: readFileSync(config.tls.cert), key: readFileSync(config.tls.key) }, handler)
  : createServer(handler);
server.requestTimeout = 60_000;
server.headersTimeout = 15_000;

server.listen(config.port, config.host, () => {
  const where = config.mode === "disabled" ? "off" : config.mode === "hosted" ? config.publicUrl.origin
    : config.mode === "bridge" ? `relay ${config.relayUrl.origin}${config.fallback ? ", local Wi-Fi fallback" : ""}`
      : (config.localPublicUrl || (lanAddress() ? `http://${lanAddress()}:${config.port}` : "(no Wi-Fi address yet)"));
  console.log(`Phone upload ready (${config.mode}): ${where}  (kiosk API on 127.0.0.1:${config.port})`);
});
