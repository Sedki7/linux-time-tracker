#!/usr/bin/env bash
# Installs Linux Time Tracker for the current user (no sudo needed).
#   ./install.sh                 install the app, extension and login autostart
#   ./install.sh --no-autostart  same, but don't start tracking at login
#   ./install.sh --update        reinstall after git pull, keeping your settings
set -euo pipefail

AUTOSTART=1
UPDATE=0
for arg in "$@"; do
  case "$arg" in
    --no-autostart) AUTOSTART=0 ;;
    --update) UPDATE=1; AUTOSTART=keep ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA_HOME/linux-time-tracker/app"
BIN="$HOME/.local/bin"
LAUNCHER="$BIN/linux-time-tracker"
EXT_UUID="linux-time-tracker@sedki7.github.io"
EXT_DIR="$DATA_HOME/gnome-shell/extensions/$EXT_UUID"

# --- check dependencies -------------------------------------------------
missing=()
command -v python3 >/dev/null || missing+=(python3)
python3 - <<'PY' 2>/dev/null || missing+=(python3-gi gir1.2-gtk-4.0)
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
PY
if [ "${XDG_SESSION_TYPE:-}" = "x11" ] && ! command -v xprop >/dev/null; then
  missing+=(x11-utils)
fi
if [ ${#missing[@]} -gt 0 ]; then
  echo "Please install these packages first, then run ./install.sh again:"
  echo "  sudo apt install ${missing[*]}"
  echo "(Fedora: sudo dnf install python3-gobject gtk4 xprop)"
  exit 1
fi

# --- app files -----------------------------------------------------------
echo "Installing the app to $PREFIX"
rm -rf "$PREFIX"
mkdir -p "$PREFIX" "$BIN"
cp -r "$SRC/linux_time_tracker" "$PREFIX/"
find "$PREFIX" -name '__pycache__' -type d -prune -exec rm -rf {} +

cat > "$LAUNCHER" <<SH
#!/bin/sh
export LINUX_TIME_TRACKER_LAUNCHER="$LAUNCHER"
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m linux_time_tracker "\$@"
SH
chmod +x "$LAUNCHER"
# Remember where the source is, so the app can update itself from it.
printf '%s\n' "$SRC" > "$DATA_HOME/linux-time-tracker/source"

# Browser extension + native messaging host (time per website).
HOST="$DATA_HOME/linux-time-tracker/native-host"
cat > "$HOST" <<SH
#!/bin/sh
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m linux_time_tracker native-host "\$@"
SH
chmod +x "$HOST"
# Chrome and Firefox need different manifests, so each gets its own folder.
EXT_COPY="$DATA_HOME/linux-time-tracker/browser-extension"
EXT_FIREFOX="$DATA_HOME/linux-time-tracker/browser-extension-firefox"
rm -rf "$EXT_COPY" "$EXT_FIREFOX"
mkdir -p "$EXT_COPY" "$EXT_FIREFOX"
cp "$SRC/browser-extension/background.js" "$SRC/browser-extension/icon-128.png" "$EXT_COPY/"
cp "$SRC/browser-extension/manifest.json" "$EXT_COPY/manifest.json"
cp "$SRC/browser-extension/background.js" "$SRC/browser-extension/icon-128.png" "$EXT_FIREFOX/"
cp "$SRC/browser-extension/manifest.firefox.json" "$EXT_FIREFOX/manifest.json"
"$LAUNCHER" browser-setup --host "$HOST" || true

mkdir -p "$DATA_HOME/applications" "$DATA_HOME/icons/hicolor/scalable/apps"
sed "s|@LAUNCHER@|$LAUNCHER|" "$SRC/data/io.github.sedki7.LinuxTimeTracker.desktop" \
  > "$DATA_HOME/applications/io.github.sedki7.LinuxTimeTracker.desktop"
cp "$SRC/data/io.github.sedki7.LinuxTimeTracker.svg" "$DATA_HOME/icons/hicolor/scalable/apps/"
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA_HOME/applications" || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" || true

# --- GNOME Shell extension ----------------------------------------------
if [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]] || command -v gnome-shell >/dev/null; then
  echo "Installing the GNOME Shell extension to $EXT_DIR"
  EXT_SRC="$SRC/gnome-extension/$EXT_UUID"
  SHELL_MAJOR="$(gnome-shell --version 2>/dev/null | grep -oE '[0-9]+' | head -1 || true)"
  if [ -n "$SHELL_MAJOR" ] && [ "$SHELL_MAJOR" -lt 45 ]; then
    EXT_SRC="$SRC/gnome-extension-legacy/$EXT_UUID"  # GNOME 40-44 (e.g. Ubuntu 22.04)
  fi
  rm -rf "$EXT_DIR"
  mkdir -p "$EXT_DIR"
  cp "$EXT_SRC/"* "$EXT_DIR/"
  gnome-extensions enable "$EXT_UUID" 2>/dev/null || true
  if gdbus call --session --dest org.gnome.Shell --object-path /io/github/sedki7/TimeTracker \
       --method io.github.sedki7.TimeTracker.GetFocus >/dev/null 2>&1; then
    echo "Extension enabled and answering."
  else
    NEED_RELOGIN=1
  fi
fi

# --- autostart -----------------------------------------------------------
if [ "$AUTOSTART" = 1 ]; then
  "$LAUNCHER" autostart enable >/dev/null
  echo "Tracking will start automatically when you log in."
fi

if [ "$UPDATE" = 1 ]; then
  # Restart the tracker so it runs the new code (the dashboard restarts itself).
  if pkill -f "linux_time_tracker daemon" 2>/dev/null; then
    sleep 1
    setsid -f "$LAUNCHER" daemon >/dev/null 2>&1 < /dev/null || true
  fi
  echo "Updated."
  exit 0
fi

echo
echo "Done. Open \"Time Tracker\" from your app grid, or run: linux-time-tracker"
echo
echo "For time per website, add the browser extension (one time, per browser):"
echo "  Chrome, Brave, Edge, Chromium, Vivaldi: open the extensions page, turn on Developer mode,"
echo "    click \"Load unpacked\" and pick $EXT_COPY"
echo "  Firefox: open about:debugging, This Firefox, Load Temporary Add-on, and pick"
echo "    $EXT_FIREFOX/manifest.json (see the README section \"Websites\" to keep it)."
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN is not on your PATH; use $LAUNCHER";; esac
if [ "${NEED_RELOGIN:-0}" = 1 ]; then
  echo
  echo "GNOME needs you to log out and back in once to load the new extension."
  echo "After that, run:  gnome-extensions enable $EXT_UUID"
  echo "(On X11 you can press Alt+F2, type r and press Enter instead of logging out.)"
fi
"$LAUNCHER" status || true
