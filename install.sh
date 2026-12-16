#!/bin/sh
# Installs remind-everywhere for the current user: copies remind.py, puts `remind` on PATH,
# creates a starter config (never overwrites yours) and loads a launchd job that ticks every 5 minutes.
# Override with: LABEL=com.example.remind  BIN_DIR=~/bin  ./install.sh
set -eu
LABEL="${LABEL:-dev.remind-everywhere}"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
APP_DIR="$HOME/Library/Application Support/remind-everywhere-bin"
CONF_DIR="$HOME/.config/remind-everywhere"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$APP_DIR" "$BIN_DIR" "$CONF_DIR" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cp "$HERE/remind.py" "$APP_DIR/remind.py"
cat > "$BIN_DIR/remind" <<WRAP
#!/bin/sh
exec /usr/bin/python3 "$APP_DIR/remind.py" "\$@"
WRAP
chmod +x "$BIN_DIR/remind"
if [ ! -f "$CONF_DIR/config.json" ]; then
  cp "$HERE/examples/config.example.json" "$CONF_DIR/config.json"
  echo "Wrote a starter config: $CONF_DIR/config.json (edit it before relying on it)"
fi
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>/usr/bin/python3</string><string>$APP_DIR/remind.py</string><string>tick</string></array>
<key>StartInterval</key><integer>300</integer>
<key>RunAtLoad</key><true/>
<key>StandardErrorPath</key><string>$HOME/Library/Logs/remind-everywhere.err</string>
</dict></plist>
P
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed. Job: $LABEL (every 5 min). Command: $BIN_DIR/remind"
case ":$PATH:" in *":$BIN_DIR:"*) ;; *) echo "Add $BIN_DIR to your PATH (e.g. in ~/.zshrc).";; esac
