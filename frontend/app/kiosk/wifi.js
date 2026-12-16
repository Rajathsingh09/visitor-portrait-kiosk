// Operator Wi-Fi settings — the ONLY file that knows how the kiosk changes networks.
// The Raspberry Pi calls the loopback kiosk API. The desktop preview uses sample networks.
//
// Deliberately independent of /api/kiosk, the plotter and the phone-upload relay, so the operator can
// open the preview with the plotter unplugged or the drawing backend offline.
//
// Credentials travel in the loopback request body to NetworkManager. The browser does not persist them
// or include them in URLs, storage, logs, or error messages.

import { wifiRequest } from "./api";
export const WIFI_PASSWORD_MAX = 63; // WPA2/WPA3 personal passphrase limit
export const WIFI_PASSWORD_MIN = 8;
export const SIMULATED_PASSWORD = "kattekiosk"; // accepted by every secured network in the simulation

export class WifiError extends Error {
  // code: wrong_password | not_found | timeout | scan_failed | unavailable
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const MESSAGES = {
  wrong_password: "That password didn't work. Check it and try again.",
  not_found: "That network is out of range. Move closer or pick another one.",
  timeout: "The kiosk couldn't join that network. Try again.",
  scan_failed: "The kiosk couldn't look for networks. Try again.",
  unavailable: "Wi-Fi settings aren't available on this kiosk yet.",
};
const fail = (code) => { throw new WifiError(code, MESSAGES[code]); };

// ---------------------------------------------------------------- simulation
// Placeholder venue networks and TEST-NET addresses (RFC 5737); no real networks or devices.
const NETWORKS = [
  { ssid: "Katte-Kiosk", signal: 82, secure: true, address: "192.0.2.24" },
  { ssid: "PARSEC-Guest", signal: 68, secure: true, address: "198.51.100.41" },
  { ssid: "Makers-Adda", signal: 47, secure: true, address: "198.51.100.77" },
  { ssid: "Venue-Open", signal: 55, secure: false, address: "203.0.113.19" },
  { ssid: "Hall-B-Far", signal: 12, secure: true, address: null }, // always out of range: failure path
];
const sim = { current: "Katte-Kiosk" };

// ?wifi=scan-error makes every scan fail; ?wifi=offline starts with no connection.
function scenario() {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("wifi");
}
if (scenario() === "offline") sim.current = null;

function wait(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => { clearTimeout(t); reject(new DOMException("Aborted", "AbortError")); }, { once: true });
  });
}

function simulatedStatus() {
  const net = NETWORKS.find((n) => n.ssid === sim.current);
  return net ? { connected: true, ssid: net.ssid, signal: net.signal, address: net.address } : { connected: false, ssid: null, signal: null, address: null };
}

// ---------------------------------------------------------------- public API
// -> { connected, ssid, signal (0–100), address }
export async function getWifiStatus(signal, mode) {
  if (mode === "networkmanager") return wifiRequest("status", { signal });
  await wait(250, signal);
  return simulatedStatus();
}

// -> [{ ssid, signal (0–100), secure, current }], strongest first
export async function scanWifi(signal, mode) {
  if (mode === "networkmanager") return wifiRequest("scan", { signal });
  await wait(900, signal);
  if (scenario() === "scan-error") fail("scan_failed");
  return NETWORKS.map(({ ssid, signal: strength, secure }) => ({ ssid, signal: strength, secure, current: ssid === sim.current }))
    .sort((a, b) => b.signal - a.signal);
}

// -> new status after joining. Throws WifiError on failure; the previous connection stays in place.
export async function connectWifi({ ssid, password }, signal, mode) {
  if (mode === "networkmanager") return wifiRequest("connect", { signal, body: { ssid, password } });
  await wait(1800, signal);
  const net = NETWORKS.find((n) => n.ssid === ssid);
  if (!net || !net.address) fail("not_found");
  if (net.secure && password !== SIMULATED_PASSWORD) fail("wrong_password");
  sim.current = net.ssid;
  return getWifiStatus(signal, mode);
}
