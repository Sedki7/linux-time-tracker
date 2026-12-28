#!/usr/bin/env bash
# Removes Linux Time Tracker. Your usage history is kept unless you pass --purge.
set -euo pipefail
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
EXT_UUID="linux-time-tracker@sedki7.github.io"

pkill -f "linux_time_tracker daemon" 2>/dev/null || true
"$HOME/.local/bin/linux-time-tracker" browser-setup --remove 2>/dev/null || true
gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
rm -rf "$DATA_HOME/gnome-shell/extensions/$EXT_UUID" \
       "$DATA_HOME/linux-time-tracker/app" \
       "$DATA_HOME/linux-time-tracker/native-host" \
       "$DATA_HOME/linux-time-tracker/browser-extension" \
       "$DATA_HOME/linux-time-tracker/browser-extension-firefox" \
       "$HOME/.local/bin/linux-time-tracker" \
       "$DATA_HOME/applications/io.github.sedki7.LinuxTimeTracker.desktop" \
       "$DATA_HOME/icons/hicolor/scalable/apps/io.github.sedki7.LinuxTimeTracker.svg" \
       "$CONFIG_HOME/autostart/linux-time-tracker.desktop"
if [ "${1:-}" = "--purge" ]; then
  rm -rf "$DATA_HOME/linux-time-tracker"
  echo "Removed the app and your usage history."
else
  echo "Removed the app. Your history is still in $DATA_HOME/linux-time-tracker/usage.db"
  echo "(run ./uninstall.sh --purge to delete it too)."
fi
