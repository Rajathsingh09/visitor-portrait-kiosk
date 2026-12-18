# Phone upload: one HTTPS QR code (hosted relay)

Status: built and tested locally on 18 Dec 2026. **Not deployed.** External deployment is pending a hosting target.

## What it does

The kiosk QR code opens an HTTPS upload page for **this visitor's session only**. It works on mobile data or any Wi-Fi, so visitors do not need to join the kiosk's network. The Pi only makes outbound HTTPS calls. Nothing on the Pi (kiosk API, LAN, NetBird SSH) is exposed for this.

```
phone ──HTTPS──▶ hosted relay ◀──HTTPS (outbound only)── Pi bridge (127.0.0.1:3100) ◀── kiosk screen (/api/upload)
```

The same file, `frontend/upload-server/server.mjs` (logic in `relay.mjs`), runs in one of three modes:

| Mode | Where it runs | Phone needs | Selected by |
|---|---|---|---|
| `local` (default, unchanged path) | Pi, Wi-Fi address | The same Wi-Fi as the kiosk | No relay settings |
| `bridge` | Pi, loopback kiosk API | Nothing (link points at the hosted relay) | `RELAY_URL` set |
| `hosted` | Approved HTTPS host | Internet | `UPLOAD_MODE=hosted` |

The kiosk contract (`POST/GET/DELETE /sessions`) and the screen flow are unchanged. The dialog's hint reads "Works on mobile data or any Wi-Fi" for hosted codes and keeps "Your phone must be on the same Wi-Fi" for local codes. Photo screening, styles and Gemini prompts are untouched: the photo still enters the kiosk through the same "Use this photo?" step.

## Security design

- **Separate permissions.**
  - The kiosk creates, polls and deletes sessions with a bearer token. On the Pi, the raw token lives in a relay-only file (`RELAY_KIOSK_TOKEN_FILE`, mode 600; looser permissions are refused). The hosted relay keeps only the token's SHA-256 and compares it in constant time.
  - Each session has two unrelated random 128-bit values: the kiosk's session id, which collects, and the phone's one-time grant in the QR link, which uploads only. The relay stores the grant only as a hash.
  - A grant cannot collect, and a session id cannot upload.
- **Single submission.** The first upload request claims the code before its body is read, so simultaneous uploads get 409. A phone that drops mid-upload releases the claim.
- **Size and type checks.**
  - The request body is capped at 8 MB, refused by `Content-Length` or while streaming.
  - The decoded image must be 6 MB or less.
  - The header must really be JPEG, PNG or WebP, with each side between 64 and 4096 px.
  - Uploads must be `application/json` from the relay's own page. In hosted mode the `Origin` must equal the relay origin.
- **Lifetime.**
  - A hard 5-minute expiry wipes the photo, swept every 5 s, even if nobody asks.
  - Kiosk polls can repeat, so a lost response or overlapping poll does not strand a valid upload.
  - The photo is erased by the kiosk's authenticated `DELETE` (sent on Use photo, Try another and Cancel), by a new code, or at expiry.
  - One live code at a time.
- **No logs of client input.** The relay never logs photos, grants, session ids or headers. Unexpected errors log only the error class.
- **Browser hardening.**
  - `Cache-Control: no-store` on every response (except the brand font).
  - CSP `default-src 'none'`, with nonce-only inline script and style on the upload page.
  - No third-party scripts, fonts or hosts.
  - `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `nosniff`, and HSTS on HTTPS.
- **Rate limits (per client address, per minute).**
  - Page views: 60. Uploads: 12.
  - Failed kiosk authentication: 10, then 429.
  - Kiosk calls: 600. New codes across the relay: 60.
  - At most 200 live session records.
- **Trusted host and scheme.**
  - The hosted relay answers only for the host in `RELAY_PUBLIC_URL` (421 otherwise).
  - It requires HTTPS: either direct TLS (`RELAY_TLS_CERT`/`RELAY_TLS_KEY`), or a proxy with `RELAY_TRUST_PROXY=1`.
  - Behind a proxy, it listens on loopback by default and believes `X-Forwarded-Proto`/`X-Forwarded-For` only from loopback or from `RELAY_TRUSTED_PROXY_PEERS` (exact IPs or private IPv4 ranges). A raw public peer claiming `https` gets 421.
  - The Pi bridge accepts only an `https://` `RELAY_URL`. It verifies TLS (Node's default), refuses redirects, and shows a QR link only if it begins with the configured relay origin.
  - Plain `http://` is allowed only for loopback, and only with `RELAY_ALLOW_LOOPBACK_HTTP=1` (tests and simulation).
- **The kiosk keeps running.**
  - If the hosted relay cannot be reached, the bridge issues a local Wi-Fi code (default), or answers 503 with `UPLOAD_LOCAL_FALLBACK=0`.
  - An invalid bridge setting never stops the relay process, which would stop the kiosk through `run.py`. It falls back to local mode, or to a loopback-only "disabled" mode that offers no code when `UPLOAD_LOCAL_FALLBACK=0`.
  - `run.py` gives the relay secrets only to the relay process. Next.js and the API get `RELAY_KIOSK_TOKEN` and `RELAY_KIOSK_TOKEN_FILE` set to empty on purpose, because the API re-reads the project `.env` at import with `setdefault` and an empty value stops a token from coming back (tested in `tests/test_upload_relay.py`). Keep the token out of the project `.env` anyway; use the file.

Known limits:
- In-memory sessions mean the hosted relay must run as a **single instance**. A restart forgets live codes; the kiosk then offers "New code".
- Platform access logs may record request paths, which contain one-time grants. Grants are single-use and expire in 5 minutes. Keep access logs short-lived, or disable them.

## Privacy notice on the upload page

The page shows one of two notices, depending on the code:

- Hosted (`internet`) codes: "Your photo goes through this kiosk's secure upload link to this kiosk only, to draw your portrait. The upload link keeps it only until the kiosk takes it, and never longer than this code lasts."
- Local codes, unchanged: "Your photo goes only to this kiosk to draw your portrait and is deleted afterwards."

Update the hosted notice if the operator or retention changes.

## Tests and local simulation (loopback only, no real secrets)

```sh
node --test frontend/upload-server/relay.test.mjs          # focused relay tests
python -m unittest tests.test_upload_relay                 # runs them, plus the run.py token-isolation test
node frontend/upload-server/simulate-hosted.mjs            # simulated hosted relay on 127.0.0.1:3201
```

The simulation starts only the hosted relay. It writes a random throwaway token to a private temp file, prints three settings (`RELAY_URL`, `RELAY_ALLOW_LOOPBACK_HTTP=1`, `RELAY_KIOSK_TOKEN_FILE`), and deletes the token when stopped.

1. Set those three settings in a second terminal and start the kiosk as usual (`python run.py`). The kiosk's own relay on `:3100` becomes the bridge, so there is only one `:3100` listener.
2. Tap **Upload photo**. The QR link points at `http://127.0.0.1:3201/u/<grant>`, which only this computer can open, and the hint reads "Works on mobile data or any Wi-Fi".
3. The demo build's "Test without a phone" link sends a file through the same path.

To test without the kiosk, `--bridge` also starts a standalone bridge on `127.0.0.1:3290` for curl.

## Deploy (pending a hosting target; not done)

1. **Make the kiosk token on an operator machine.** Do not paste it into chat, Git or tickets:
   ```sh
   node -e "const c=require('crypto');const t=c.randomBytes(32).toString('base64url');console.log('RELAY_KIOSK_TOKEN='+t);console.log('RELAY_KIOSK_TOKEN_SHA256='+c.createHash('sha256').update(t).digest('hex'))"
   ```
2. **Hosted relay** (Node 20+, one instance, HTTPS on a dedicated subdomain). Run `node frontend/upload-server/server.mjs`. It needs only `relay.mjs`, `server.mjs` and the optional font. Set:
   ```
   UPLOAD_MODE=hosted
   RELAY_PUBLIC_URL=https://upload.<domain>
   RELAY_KIOSK_TOKEN_SHA256=<hash from step 1>
   RELAY_TRUST_PROXY=1            # platform terminates TLS; listener stays on loopback
   # RELAY_TRUSTED_PROXY_PEERS=10.x.x.x/24 and UPLOAD_HOST=0.0.0.0 only if the platform proxy reaches the app over a private network
   # or instead: RELAY_TLS_CERT=/path/fullchain.pem  RELAY_TLS_KEY=/path/privkey.pem  (direct TLS)
   # PORT=<platform port>   UPLOAD_TTL_SECONDS=300
   ```
   Check: `curl -s https://upload.<domain>/health` returns `{"ok":true}`, and `curl -s -X POST https://upload.<domain>/sessions` returns 401.
3. **Pi bridge.**
   - Put the raw token in a relay-only file, for example `~/.config/custom-katte-kiosk/relay-token`. Do this with `umask 077`, so the file is mode 600, and never in the project `.env`.
   - Add these settings to the Pi's `.env`. They are not secret by themselves:
     ```
     RELAY_URL=https://upload.<domain>
     RELAY_KIOSK_TOKEN_FILE=/home/admin/.config/custom-katte-kiosk/relay-token
     # UPLOAD_LOCAL_FALLBACK=0   to never offer a local Wi-Fi code
     ```
   - Restart the kiosk service only when the queue is idle.
   No inbound port, router change or Wi-Fi change is needed. The frontend build stays the same (`KIOSK_UPLOAD_ORIGIN` remains `http://127.0.0.1:3100`).
4. **Smoke test.**
   - Tap Upload photo. The hint should read "Works on mobile data or any Wi-Fi".
   - Scan the code with a phone on mobile data, send a photo, then tap Use photo.
   - Confirm the relay then reports 404 for that session.
5. **Rollback.** Remove `RELAY_URL` and `RELAY_KIOSK_TOKEN_FILE` from the Pi's `.env` and restart: back to the local Wi-Fi relay. To revoke a leaked token, change `RELAY_KIOSK_TOKEN_SHA256` on the relay.
