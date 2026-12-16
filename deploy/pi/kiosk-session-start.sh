#!/bin/sh
# Run from the desktop session's XDG autostart (LightDM auto-login -> labwc -> lxsession-xdg-autostart).
# Hands the Wayland session details to the systemd user manager and starts the kiosk browser unit.
# Maintenance: create ~/.config/custom-katte-kiosk/maintenance to boot to the normal desktop instead.
if [ -e "$HOME/.config/custom-katte-kiosk/maintenance" ]; then
  echo "custom-katte-kiosk: maintenance flag present, kiosk browser not started"
  exit 0
fi
systemctl --user import-environment WAYLAND_DISPLAY DISPLAY XDG_RUNTIME_DIR XDG_SESSION_TYPE XDG_CURRENT_DESKTOP
systemctl --user start custom-katte-kiosk.service
exec systemctl --user start --no-block custom-katte-kiosk-browser.service
