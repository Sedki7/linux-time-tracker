# Linux Time Tracker

See how long you spend in each app on Linux. A small background tracker records which
application has focus, and a GTK 4 dashboard shows your time per app for any day or week.
Everything stays on your computer in a local SQLite file.

<p align="center">
  <img src="docs/screenshot-day.png" width="300" alt="Day view in light mode: total time, a bar of how the day was split, and time per app">
  <img src="docs/screenshot-week.png" width="300" alt="Week view: a bar per day and time per app">
  <img src="docs/screenshot-dark.png" width="300" alt="Day view in dark mode">
</p>
<p align="center"><sub>Screenshots use made-up demo data (<code>scripts/make_demo_db.py</code>).</sub></p>

## Features

- A frosted-glass window with soft rounded corners, over a blurred glow drawn in the colors of
  the apps you used most, so the background itself shows how your day went. It follows
  GNOME's light or dark style
- Time per app for today, any past day, or a whole week, with a bar per day and one bar that
  shows how the time was split between apps
- Works on **GNOME (Wayland and X11)**, **any X11 desktop**, **Sway** and **Hyprland**
- **Idle detection**: after 5 minutes without keyboard or mouse input, time stops counting,
  and the idle minutes are taken back off the app
- The locked screen and suspend don't count
- **Start at login** from the menu, plus **Pause tracking** when you want a break from it
- App names and icons come from your installed `.desktop` files (Snap and Flatpak included)
- A command line report, with JSON output for your own scripts
- Only app names and times are stored: no window titles, no screenshots, no network access

## Install

On Ubuntu (22.04 or newer) or Debian:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 x11-utils
git clone https://github.com/Sedki7/linux-time-tracker.git
cd linux-time-tracker
./install.sh
```

`install.sh` installs everything for your user only (no sudo): the app in
`~/.local/share/linux-time-tracker`, the `linux-time-tracker` command in `~/.local/bin`,
a "Time Tracker" launcher in your app grid, the GNOME Shell extension, and an autostart entry
so tracking starts when you log in (skip that with `./install.sh --no-autostart`).

**GNOME on Wayland (the Ubuntu default):** GNOME only loads a newly installed extension after
you log out and back in. Do that once, then run:

```bash
gnome-extensions enable linux-time-tracker@sedki7.github.io
```

Then open **Time Tracker** from the app grid. Check that tracking works with:

```bash
linux-time-tracker status
```

On Fedora, install `python3-gobject gtk4 xprop` instead of the apt packages.

## Use

| Command | What it does |
| --- | --- |
| `linux-time-tracker` | Open the dashboard (it starts the tracker if it isn't running) |
| `linux-time-tracker report` | Today's time per app in the terminal |
| `linux-time-tracker report --yesterday` / `--date 2026-12-24` | Another day |
| `linux-time-tracker report --week --json` | The whole week as JSON |
| `linux-time-tracker status` | Which backend works here, and what has focus right now |
| `linux-time-tracker pause` / `resume` | Pause or resume tracking |
| `linux-time-tracker autostart enable` / `disable` | Start the tracker at login, or stop doing so |
| `linux-time-tracker daemon --interval 5 --idle-threshold 300` | Run the tracker by hand |

In the dashboard, use the arrows (or Alt+Left and Alt+Right) to move between days or weeks,
**Day / Week** to switch views, and click a day's bar in the week view to open that day. Alt+Home
goes back to today. The pill at the bottom shows whether tracking is running, with a **Resume**
button when it's paused. The menu has **Pause tracking** and **Start tracking at login**.

To force light or dark mode, start it with `LINUX_TIME_TRACKER_THEME=dark` (or `light`).

Your history lives in `~/.local/share/linux-time-tracker/usage.db`.

## How it works

```
 GNOME Shell extension ──┐
 xprop (X11) ────────────┤   every 5 s   ┌──────────┐      ┌─────────┐      ┌───────────┐
 swaymsg / hyprctl ──────┴──────────────▶│ tracker  │─────▶│ SQLite  │◀─────│ dashboard │
 idle time + lock state ─────────────────▶│ (daemon) │      │ usage.db│      │  (GTK 4)  │
                                          └──────────┘      └─────────┘      └───────────┘
```

- The **tracker** (`linux_time_tracker/daemon.py`) asks the backend every 5 seconds which app has
  focus. While the same app keeps focus it keeps stretching one *session* row (`app_id`, `start`,
  `end`); when focus moves, a new session begins. A gap of more than 30 seconds between checks
  (suspend, crash) starts a fresh session, so that time isn't counted.
- **Wayland** doesn't let ordinary programs see other windows. On GNOME, the bundled extension
  runs inside GNOME Shell and answers one D-Bus call, `io.github.sedki7.TimeTracker.GetFocus`, with
  the focused app, the idle time and the lock state. It stores nothing itself. There's a GNOME 45+
  version in `gnome-extension/` and a GNOME 40-44 version in `gnome-extension-legacy/`;
  `install.sh` picks the right one.
- On **X11** the tracker reads `_NET_ACTIVE_WINDOW` and `WM_CLASS` with `xprop`, and maps the class
  to an installed `.desktop` file for a proper name and icon. Idle time comes from Mutter's
  IdleMonitor on GNOME, or `xprintidle` elsewhere.
- The **dashboard** only reads the database. It splits sessions at midnight so each day gets its
  own share.

Try it without the dashboard:

```bash
gdbus call --session --dest org.gnome.Shell \
  --object-path /io/github/sedki7/TimeTracker \
  --method io.github.sedki7.TimeTracker.GetFocus
```

## Development

The tracker itself only needs the Python standard library; the dashboard needs PyGObject and
GTK 4. Run it straight from the source folder:

```bash
python3 -m linux_time_tracker status
python3 -m linux_time_tracker daemon -v      # in one terminal
python3 -m linux_time_tracker gui            # in another
```

Run the tests (they cover session tracking, idle and sleep handling, per-day aggregation,
the output parsers for every backend, and backend detection):

```bash
pip install pytest
pytest
```

To try the dashboard with a week of fake data:

```bash
python3 scripts/make_demo_db.py /tmp/demo.db
python3 -m linux_time_tracker --db /tmp/demo.db gui
```

| Path | What's in it |
| --- | --- |
| `linux_time_tracker/tracker.py` | Turns focus observations into sessions (idle, lock, sleep gaps) |
| `linux_time_tracker/backends.py` | GNOME extension, X11, Sway and Hyprland backends, and detection |
| `linux_time_tracker/apps.py` | Window class to `.desktop` app lookup |
| `linux_time_tracker/report.py` | Per-app and per-day totals |
| `linux_time_tracker/db.py` | SQLite storage |
| `linux_time_tracker/gui.py` | GTK 4 dashboard (glass styling is the `CSS` block at the top) |
| `linux_time_tracker/colors.py` | Each app's color for its bar and the background glow |
| `gnome-extension*/` | The GNOME Shell companion extension |

## Uninstall

```bash
./uninstall.sh          # keeps your history
./uninstall.sh --purge  # also deletes it
```

## Not supported yet

KDE Plasma on Wayland and other Wayland desktops without a focus API. On those, log in to an X11
session, or open an issue.
