#!/bin/sh
# Install the boot-to-kiosk pieces on Raspberry Pi OS Bookworm (LightDM auto-login + labwc).
# Run as the kiosk user from this folder: sh install-kiosk-boot.sh
# Uses sudo only for the Chromium camera policy. Idempotent.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
KIOSK_HOME="$HOME/.local/share/custom-katte-kiosk"
mkdir -p "$KIOSK_HOME/bin" "$HOME/.config/systemd/user" "$HOME/.config/autostart" "$HOME/.config/custom-katte-kiosk"

install -m 0755 "$HERE/kiosk-browser.sh" "$KIOSK_HOME/bin/kiosk-browser.sh"
install -m 0755 "$HERE/kiosk-session-start.sh" "$KIOSK_HOME/bin/kiosk-session-start.sh"
install -m 0644 "$HERE/custom-katte-kiosk-browser.service" "$HOME/.config/systemd/user/custom-katte-kiosk-browser.service"
sed "s#/home/admin#$HOME#g" "$HERE/custom-katte-kiosk-autostart.desktop" > "$HOME/.config/autostart/custom-katte-kiosk.desktop"
chmod 0644 "$HOME/.config/autostart/custom-katte-kiosk.desktop"

sudo install -d -m 0755 /etc/chromium/policies/managed
sudo install -m 0644 "$HERE/chromium-kiosk-policy.json" /etc/chromium/policies/managed/custom-katte-kiosk.json

systemctl --user daemon-reload
python3 "$HERE/install-kiosk-exit.py"
echo "Installed. Reboot to verify, or run: $KIOSK_HOME/bin/kiosk-session-start.sh"
echo "Maintenance boot to desktop: touch ~/.config/custom-katte-kiosk/maintenance"
echo "Leave kiosk from the physical keyboard: Ctrl+Alt+Q"
echo "Leave kiosk now (over SSH): systemctl --user stop custom-katte-kiosk-browser.service"
