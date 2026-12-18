// Local simulation of the hosted HTTPS relay, on loopback only (plain http is allowed only because it is loopback).
// It starts the "hosted" relay on 127.0.0.1:3201 and writes a random throwaway kiosk token to a private temp file.
// The kiosk's own relay (started by run.py on :3100) then acts as the Pi bridge, so there is only one :3100 listener:
//
//   node frontend/upload-server/simulate-hosted.mjs
//   # in a second terminal, with the three lines it prints set in the environment:
//   python run.py
//
// Add --bridge to also start a standalone bridge on 127.0.0.1:3290 (SIM_BRIDGE_PORT) for curl tests without the kiosk.
import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const server = fileURLToPath(new URL("./server.mjs", import.meta.url));
const relayPort = Number(process.env.SIM_RELAY_PORT || 3201);
const bridgePort = Number(process.env.SIM_BRIDGE_PORT || 3290);
const folder = mkdtempSync(join(tmpdir(), "kiosk-relay-sim-"));
const tokenFile = join(folder, "kiosk-token");
const token = randomBytes(32).toString("base64url");
writeFileSync(tokenFile, token, { mode: 0o600 });

const base = { ...process.env, RELAY_ALLOW_LOOPBACK_HTTP: "1" };
for (const key of ["RELAY_URL", "RELAY_KIOSK_TOKEN", "RELAY_KIOSK_TOKEN_FILE", "KIOSK_UPLOAD_PUBLIC_URL", "UPLOAD_MODE"]) delete base[key];
const relayUrl = `http://127.0.0.1:${relayPort}`;
const children = [spawn(process.execPath, [server], { stdio: "inherit", env: { ...base, UPLOAD_MODE: "hosted", PORT: String(relayPort),
  UPLOAD_HOST: "127.0.0.1", RELAY_PUBLIC_URL: relayUrl, RELAY_KIOSK_TOKEN_SHA256: createHash("sha256").update(token).digest("hex") } })];
if (process.argv.includes("--bridge")) {
  children.push(spawn(process.execPath, [server], { stdio: "inherit", env: { ...base, UPLOAD_MODE: "bridge", UPLOAD_PORT: String(bridgePort),
    UPLOAD_HOST: "127.0.0.1", RELAY_URL: relayUrl, RELAY_KIOSK_TOKEN_FILE: tokenFile } }));
}
console.log(`Simulated hosted relay: ${relayUrl}. For the kiosk (python run.py), set:
  RELAY_URL=${relayUrl}
  RELAY_ALLOW_LOOPBACK_HTTP=1
  RELAY_KIOSK_TOKEN_FILE=${tokenFile}
Ctrl+C stops the simulation and deletes the throwaway token.`);
const cleanup = () => { for (const child of children) child.kill(); rmSync(folder, { recursive: true, force: true }); };
const stop = () => { cleanup(); process.exit(0); };
process.on("SIGINT", stop); process.on("SIGTERM", stop); process.on("SIGBREAK", stop);
process.on("exit", cleanup); // a hard kill cannot run this; the token is throwaway and only valid for this run
for (const child of children) child.on("exit", (code) => { if (code) { console.error("A relay process stopped."); stop(); } });
