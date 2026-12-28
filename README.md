# Linux Time Tracker

See how long you spend in each app on Linux. A small background tracker records which
application has focus, and a GTK 4 dashboard shows your time per app for any day or week.
Everything stays on your computer in a local SQLite file.

<p align="center">
  <img src="docs/screenshot-day.png" width="300" alt="Day view in light mode: total time, time per app, and Firefox opened to show its websites">
  <img src="docs/screenshot-week.png" width="300" alt="Week view: a bar per day and time per app">
  <img src="docs/screenshot-dark.png" width="300" alt="Day view in dark mode">
</p>
<p align="center"><sub>Screenshots use made-up demo data (<code>scripts/make_demo_db.py</code>).</sub></p>

## Features

- A frosted-glass window with soft rounded corners, over a blurred glow drawn in the colors of
  the apps you used most, so the background itself shows how your day went. It follows
  GNOME's light or dark style, or the sun and moon button in the header
- A **Settings** page (the gear in the header) for daily limits, light or dark style, pausing,
  starting at login and updates
- Time per app for today, any past day, or a whole week, with a bar per day and one bar that
  shows how the time was split between apps, with a color key under it naming each app
- **Time per website, for each browser** (Firefox, Chrome, Brave, Edge, Chromium, Vivaldi) with a
  small browser extension: click a browser in the list to see its websites. See [Websites](#websites)
- **Daily time limits per app**: set them in Settings, or click an app to set one. You get a reminder 5 minutes before the
  limit, another when you reach it, and one every 10 minutes while you keep going. See
  [Daily limits](#daily-limits)
- Works on **GNOME (Wayland and X11)**, **any X11 desktop**, **Sway** and **Hyprland**
- **Idle detection**: after 5 minutes without keyboard or mouse input, time stops counting,
  and the idle minutes are taken back off the app
- The locked screen and suspend don't count
- **Start at login** from Settings, plus **Pause tracking** when you want a break from it
- App names and icons come from your installed `.desktop` files (Snap and Flatpak included)
- **Updates from inside the app**: an **Update now** button appears when a new version is out.
  See [Updating](#updating)
- A command line report, with JSON output for your own scripts
- Only app names, website names and times are stored: no window titles, page addresses or
  screenshots, and nothing is sent anywhere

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
| `linux-time-tracker report --week --json` | The whole week as JSON, websites and limits included |
| `linux-time-tracker limit set discord 30m` | Set a daily limit (also `limit list`, `limit remove`) |
| `linux-time-tracker update` | Install a new version, if there is one (`--check` to only look) |
| `linux-time-tracker status` | Which backend works here, and what has focus right now |
| `linux-time-tracker pause` / `resume` | Pause or resume tracking |
| `linux-time-tracker autostart enable` / `disable` | Start the tracker at login, or stop doing so |
| `linux-time-tracker daemon --interval 5 --idle-threshold 300` | Run the tracker by hand |

In the dashboard, use the arrows (or Alt+Left and Alt+Right) to move between days or weeks,
**Day / Week** to switch views, and click a day's bar in the week view to open that day. Alt+Home
goes back to today. Click a browser in the list to open its websites underneath it, and click it
again to close them. The moon (or sun) button switches between light and dark mode
(Ctrl+Shift+L) and remembers your choice. The pill at the bottom shows whether tracking is
running, with a **Resume** button when it's paused.

The gear button (Ctrl+,) opens **Settings**, and **Back** or Escape closes it:

<p align="center"><img src="docs/screenshot-settings.png" width="300" alt="Settings page: tracking switches, light, dark or system style, and daily limits per app"></p>

- **Tracking**: pause tracking, and start tracking at login
- **Appearance**: Light, Dark, or System to follow GNOME
- **Daily limits**: every app you used in the last 30 days, with **Set limit** or **Change**
- **Websites**: how to add the browser extension
- **Updates**: the version you have and **Check for updates**. When a new version is ready, the
  button turns into **Update now** and installs it from there

`LINUX_TIME_TRACKER_THEME=dark` (or `light`) forces one mode, whatever the button says.

Your history lives in `~/.local/share/linux-time-tracker/usage.db`.

## Websites

The app can't see inside a browser on its own, so a small extension tells it which site the active
tab is on. It only shares the site's name (like `github.com`), never the full address or the page
title, and only with the tracker on your computer. Private and incognito windows are never reported.

`install.sh` copies the extension to `~/.local/share/linux-time-tracker/browser-extension` (for
Chrome-based browsers) and `~/.local/share/linux-time-tracker/browser-extension-firefox` (for
Firefox; the two need different manifests) and registers the tracker with every browser that has a profile on your computer. If you install a
browser later, open it once and run `./install.sh` again. Then add the extension:

**Chrome, Brave, Edge, Chromium, Vivaldi**

1. Open the extensions page (`chrome://extensions`, `brave://extensions`, `edge://extensions`).
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and pick `~/.local/share/linux-time-tracker/browser-extension`
   (press Ctrl+H in the file picker to see the hidden `.local` folder).

**Firefox**

Firefox only keeps extensions signed by Mozilla after a restart. To try it now, open
`about:debugging#/runtime/this-firefox`, click **Load Temporary Add-on** and pick `manifest.json`
in the `browser-extension-firefox` folder; it stays until you close Firefox. To keep it for good, either sign it for yourself
on [addons.mozilla.org](https://addons.mozilla.org/developers/) as an unlisted add-on (free, and it
isn't published), or use Firefox Developer Edition or Nightly with `xpinstall.signatures.required`
set to `false` in `about:config`.

In the dashboard, a browser with websites has a small arrow next to its time: click the browser
to see its websites underneath it, with the time on each. In the terminal,
`linux-time-tracker report` lists them too. Time on a browser's own pages (new tab, settings)
counts for the browser but not for any website.

Chromium installed as a Snap, and browsers installed as Flatpaks, don't allow extensions to talk to
other programs, so websites aren't tracked there.

## Daily limits

Open **Settings** (the gear in the header) and use **Set limit** next to an app, or **Change**
to edit or remove one. You can also click an app in the dashboard. The list in Settings shows
every app you used in the last 30 days, with the limit and how much of it you've used today. The app's bar then fills up
towards the limit, and the line under its time says how much of the limit you've used, or how far
over it you are. Limits reset at midnight.

The tracker sends desktop notifications: one 5 minutes before the limit (for limits over 10
minutes), one when you reach it, and another every 10 minutes while you keep using the app. It
reminds you; it never closes the app.

From the terminal:

```bash
linux-time-tracker limit set discord 30m
linux-time-tracker limit set firefox 1h30m
linux-time-tracker limit list
linux-time-tracker limit remove discord
```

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
- **Websites**: the extension sends the active tab's site to `linux-time-tracker native-host`, a
  small process the browser starts through native messaging. It writes one state file per browser
  in your runtime folder; when that browser has focus, the tracker adds the site to the session.
  Switching tabs starts a new session for the same browser, so app totals stay exact.
- **Limits** are kept in the same database. On every check, the tracker adds up today's time for the
  focused app and sends a notification (`notify-send`, or D-Bus if that's missing) when it crosses
  a reminder point. It remembers which reminders it already sent today.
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
node tests/extension.test.mjs   # the browser extension, against a fake browser API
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
| `linux_time_tracker/browsers.py` | Website tracking: native messaging host and browser matching |
| `linux_time_tracker/limits.py` | Daily limits and reminders |
| `linux_time_tracker/updater.py` | Checking for and installing new versions |
| `browser-extension/` | The browser extension (Firefox and Chrome-based browsers) |
| `gnome-extension*/` | The GNOME Shell companion extension |

## Updating

**From the app:** when a new version is on GitHub, a card at the top of the window says
"A new version of Time Tracker is ready", with what changed. Click **Update now**: the app
downloads it, reinstalls itself and restarts, keeping your history, limits and settings. It checks
when it opens and every 6 hours. **Check for updates** in Settings checks right away, and turns
into **Update now** when there's a new version, so you can install it from Settings too.

**From the terminal**, in the folder you cloned:

```bash
git pull
./install.sh --update
```

or simply `linux-time-tracker update` (add `--check` to only see what's new).

A few things to know:

- The app updates from the folder you ran `install.sh` in, so keep that folder. If you move it,
  run `./install.sh` again from its new place.
- The repository is private, so git needs to be able to sign in to GitHub without asking you a
  question: clone with SSH, or run `gh auth setup-git` once if you use the GitHub CLI. If it can't,
  the app says it couldn't reach GitHub and changes nothing.
- If you've edited files in that folder, the app won't update over your changes; it tells you to
  commit or undo them first.
- Installed before the update button existed? Run `git pull` and `./install.sh --update` once by
  hand; after that the button takes care of it.
- A new browser extension version needs a click on the reload icon on your browser's extensions
  page. A new GNOME extension version loads the next time you log in.

## Uninstall

```bash
./uninstall.sh          # keeps your history
./uninstall.sh --purge  # also deletes it
```

## Not supported yet

KDE Plasma on Wayland and other Wayland desktops without a focus API. On those, log in to an X11
session, or open an issue.
