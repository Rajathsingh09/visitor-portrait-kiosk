#!/bin/sh
# Full-screen Chromium for the visitor kiosk. Started by custom-katte-kiosk-browser.service.
# Waits for the local frontend and API so visitors never see a connection error page.
set -u
KIOSK_HOME="${KIOSK_HOME:-$HOME/.local/share/custom-katte-kiosk}"
KIOSK_URL="${KIOSK_URL:-http://127.0.0.1:8800/?kiosk}"
PROFILE="$KIOSK_HOME/browser"
READY_TIMEOUT="${KIOSK_READY_TIMEOUT:-300}"

log() { echo "kiosk-browser: $*"; }

# 1. Wait for the Wayland compositor socket from the auto-login desktop session.
i=0
while [ ! -S "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/${WAYLAND_DISPLAY:-wayland-0}" ] && [ "$i" -lt 120 ]; do
  sleep 1; i=$((i + 1))
done

# 2. Wait for the frontend page and the API config endpoint, both loopback only.
i=0
until curl -fsS -o /dev/null --max-time 3 "http://127.0.0.1:8800/" &&
      curl -fsS -o /dev/null --max-time 3 "http://127.0.0.1:8801/api/kiosk/config"; do
  i=$((i + 2))
  if [ "$i" -ge "$READY_TIMEOUT" ]; then
    log "app not ready after ${READY_TIMEOUT}s; opening anyway"
    break
  fi
  sleep 2
done
log "app ready check finished after ${i}s"

# 3. A previous power cut marks the profile as crashed; clear it so no restore bubble appears.
PREFS="$PROFILE/Default/Preferences"
if [ -f "$PREFS" ]; then
  sed -i 's/"exit_type":"Crashed"/"exit_type":"Normal"/; s/"exited_cleanly":false/"exited_cleanly":true/' "$PREFS"
fi

exec /usr/bin/chromium \
  --ozone-platform=wayland \
  --kiosk \
  --user-data-dir="$PROFILE" \
  --no-first-run \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-features=Translate \
  --password-store=basic \
  --check-for-update-interval=31536000 \
  --autoplay-policy=no-user-gesture-required \
  "$KIOSK_URL"
