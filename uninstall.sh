#!/bin/sh
# Removes the launchd job, the command and the installed copy. Your config and reminders are kept
# (delete ~/.config/remind-everywhere and ~/Library/Application Support/remind-everywhere yourself to wipe them).
set -eu
LABEL="${LABEL:-dev.remind-everywhere}"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist" "$BIN_DIR/remind"
rm -rf "$HOME/Library/Application Support/remind-everywhere-bin"
echo "Removed job $LABEL and the remind command. Config and reminders were left in place."
