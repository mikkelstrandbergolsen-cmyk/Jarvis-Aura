#!/usr/bin/env bash
# Installerer Jarvis-klienten på Macen og starter den automatisk når du logger inn (launchd).
# Kjør fra client-mappen:   chmod +x install_mac.sh && ./install_mac.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
LABEL="no.jarvis.client"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

command -v python3 >/dev/null || { echo "Python 3 mangler. Installer fra python.org eller med: xcode-select --install"; exit 1; }
[ -d .venv ] || python3 -m venv .venv
./.venv/bin/python -m pip install --quiet --upgrade pip websockets psutil

if [ ! -f .env ]; then
  cat > .env <<ENV
JARVIS_URL=wss://DIN-APP.onrender.com
JARVIS_DEVICE_TOKEN=lim-inn-JARVIS_DEVICE_TOKEN-her
JARVIS_DEVICE_NAME=mac
# true = Jarvis kan åpne alle installerte apper ved navn (open -a). false = bare apper i apps.json
JARVIS_ALLOW_ANY_APP=true
ENV
  chmod 600 .env
  echo "Opprettet .env – fyll inn URL og token, og kjør skriptet igjen."
  open -e .env
  exit 0
fi
chmod 600 .env   # bare du kan lese tokenet
[ -f apps.json ] || { cp apps.mac.example.json apps.json; echo "Opprettet apps.json fra Mac-eksempelet."; }

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$HERE/.venv/bin/python</string><string>$HERE/jarvis_client.py</string></array>
  <key>WorkingDirectory</key><string>$HERE</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HERE/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$HERE/launchd.err.log</string>
</dict>
</plist>
PL
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Jarvis-klienten kjører nå og starter automatisk ved innlogging. Logg: $HERE/jarvis_client.log"
echo "Stopp:  launchctl bootout gui/\$(id -u) $PLIST"
