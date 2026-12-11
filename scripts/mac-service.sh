#!/bin/bash
# Runs Crosspost Admin as a macOS background service: starts at login, restarts if it stops,
# keeps the Mac from idle-sleeping while it runs. Usage: scripts/mac-service.sh install|uninstall|restart|status
set -euo pipefail

LABEL="com.crosspost-admin"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PORT="${PORT:-8000}"
DOMAIN="gui/$(id -u)"

install() {
  [ -x "$REPO/.venv/bin/uvicorn" ] || { echo "Run first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
  [ -f "$REPO/.env" ] || cp "$REPO/.env.example" "$REPO/.env"
  mkdir -p "$REPO/data" "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-is</string>
    <string>$REPO/.venv/bin/uvicorn</string><string>app.main:app</string>
    <string>--host</string><string>127.0.0.1</string><string>--port</string><string>$PORT</string>
    <string>--env-file</string><string>$REPO/.env</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$REPO/data/server.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/server.log</string>
</dict>
</plist>
PLIST
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  launchctl bootstrap "$DOMAIN" "$PLIST"
  echo "Running on http://127.0.0.1:$PORT (log: data/server.log)"
}

case "${1:-}" in
  install) install ;;
  uninstall) launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true; rm -f "$PLIST"; echo "Removed." ;;
  restart) launchctl kickstart -k "$DOMAIN/$LABEL" && echo "Restarted." ;;
  status) launchctl print "$DOMAIN/$LABEL" | grep -E "state =|pid =" || echo "Not installed." ;;
  *) echo "usage: $0 install|uninstall|restart|status"; exit 1 ;;
esac
