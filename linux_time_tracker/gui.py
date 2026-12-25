"""GTK 4 dashboard: time per app for a day or a week."""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, __version__, autostart, paths  # noqa: E402
from .daemon import is_running  # noqa: E402
from .db import Store  # noqa: E402
from .report import (  # noqa: E402
    AppTotal,
    daily_seconds,
    format_duration,
    totals_for_day,
    totals_for_days,
    week_days,
)

REFRESH_SECONDS = 5
BAR_HEIGHT = 120

CSS = b"""
.big-total { font-size: 34px; font-weight: 800; }
.heading { font-size: 15px; font-weight: 700; }
.dim { opacity: 0.65; }
.usage-list { border-radius: 12px; }
.usage-list row { padding: 10px 12px; }
.app-name { font-weight: 600; }
.duration { font-feature-settings: "tnum"; font-weight: 600; }
progressbar.usage trough, progressbar.usage progress { min-height: 6px; border-radius: 3px; }
.status-bar { padding: 8px 14px; font-size: 12px; }
.empty { padding: 40px; }
.chart-value { font-size: 11px; }
.day-column { padding: 4px 0; }
.day-trough { background: rgba(127, 127, 127, 0.16); border-radius: 6px; }
.day-fill { background: #3584e4; border-radius: 6px; opacity: 0.55; }
.day-fill.selected { opacity: 1; }
"""

_icon_cache: dict[str, Gio.Icon] = {}


def icon_for(app_id: str) -> Gio.Icon:
    if app_id in _icon_cache:
        return _icon_cache[app_id]
    icon: Optional[Gio.Icon] = None
    if app_id.startswith("wm:"):
        name = app_id[3:]
        icon = Gio.ThemedIcon.new_from_names([name, name.replace(" ", "-"), "application-x-executable"])
    else:
        for candidate in (app_id, app_id + ".desktop"):
            try:
                info = Gio.DesktopAppInfo.new(candidate)
            except TypeError:
                info = None
            if info is not None and info.get_icon() is not None:
                icon = info.get_icon()
                break
    if icon is None:
        icon = Gio.ThemedIcon.new("application-x-executable")
    _icon_cache[app_id] = icon
    return icon


def _clear(container: Gtk.Widget) -> None:
    child = container.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        container.remove(child)
        child = nxt


def app_row(total: AppTotal, top_seconds: float, all_seconds: float) -> Gtk.Widget:
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    image = Gtk.Image.new_from_gicon(icon_for(total.app_id))
    image.set_pixel_size(32)
    row.append(image)

    middle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
    name = Gtk.Label(label=total.app_name, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    name.add_css_class("app-name")
    middle.append(name)
    bar = Gtk.ProgressBar(fraction=total.seconds / top_seconds if top_seconds else 0)
    bar.add_css_class("usage")
    middle.append(bar)
    row.append(middle)

    right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
    right.set_size_request(76, -1)
    duration = Gtk.Label(label=format_duration(total.seconds), xalign=1)
    duration.add_css_class("duration")
    right.append(duration)
    share = Gtk.Label(label=f"{(total.seconds / all_seconds * 100) if all_seconds else 0:.0f}%", xalign=1)
    share.add_css_class("dim")
    right.append(share)
    row.append(right)
    row.set_tooltip_text(total.app_id)
    return row


class WeekChart(Gtk.Box):
    """Seven bars, one per day; click a bar to open that day.

    Built from plain GTK widgets so it needs no cairo bindings.
    """

    def __init__(self, on_pick):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, homogeneous=True)
        self.set_hexpand(True)
        self._on_pick = on_pick
        self._columns = []
        for _ in range(7):
            button = Gtk.Button()
            button.add_css_class("flat")
            button.add_css_class("day-column")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            value = Gtk.Label()
            value.add_css_class("dim")
            value.add_css_class("chart-value")
            bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER)
            bar.add_css_class("day-trough")
            bar.set_size_request(22, BAR_HEIGHT)
            bar.append(Gtk.Box(vexpand=True))
            fill = Gtk.Box()
            fill.add_css_class("day-fill")
            bar.append(fill)
            name = Gtk.Label()
            col.append(value)
            col.append(bar)
            col.append(name)
            button.set_child(col)
            button.connect("clicked", self._clicked)
            self.append(button)
            self._columns.append((button, value, bar, fill, name))

    def set_data(self, days: list[date], values: dict[date, float], selected: date) -> None:
        top = max(values.values(), default=0) or 1
        today = date.today()
        for (button, value, bar, fill, name), day in zip(self._columns, days):
            secs = values.get(day, 0)
            button.day = day
            bar.set_opacity(1.0 if day <= today else 0.35)
            fill.set_size_request(22, round(BAR_HEIGHT * secs / top))
            fill.set_visible(secs > 0)
            value.set_label(format_duration(secs) if secs else "")
            name.set_label(day.strftime("%a"))
            if day == selected:
                fill.add_css_class("selected")
                name.add_css_class("heading")
            else:
                fill.remove_css_class("selected")
                name.remove_css_class("heading")
            button.set_tooltip_text(day.strftime("%A %d %B"))

    def _clicked(self, button):
        if button.day <= date.today():
            self._on_pick(button.day)


class Window(Gtk.ApplicationWindow):
    def __init__(self, app: "TrackerApp"):
        super().__init__(application=app, title="Time Tracker")
        self.app = app
        self.store = app.store
        self.day = date.today()
        self.set_default_size(560, 720)

        header = Gtk.HeaderBar()
        nav = Gtk.Box(spacing=0)
        nav.add_css_class("linked")
        self.prev_btn = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Earlier")
        self.next_btn = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="Later")
        self.prev_btn.connect("clicked", lambda *_: self.move(-1))
        self.next_btn.connect("clicked", lambda *_: self.move(1))
        nav.append(self.prev_btn)
        nav.append(self.next_btn)
        header.pack_start(nav)
        self.today_btn = Gtk.Button(label="Today")
        self.today_btn.connect("clicked", lambda *_: self.go_to(date.today()))
        header.pack_start(self.today_btn)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        switcher = Gtk.StackSwitcher(stack=self.stack)
        header.set_title_widget(switcher)

        menu = Gio.Menu()
        menu.append("Pause tracking", "app.pause")
        menu.append("Start tracking at login", "app.autostart")
        menu.append("About Time Tracker", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu")
        header.pack_end(menu_btn)
        self.set_titlebar(header)

        self.day_page = self._page()
        self.week_page = self._page(with_chart=True)
        self.stack.add_titled(self.day_page["root"], "day", "Day")
        self.stack.add_titled(self.week_page["root"], "week", "Week")
        self.stack.connect("notify::visible-child-name", lambda *_: self.refresh())

        self.status = Gtk.Label(xalign=0, wrap=True)
        self.status.add_css_class("status-bar")
        self.status.add_css_class("dim")

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(self.stack)
        outer.append(Gtk.Separator())
        outer.append(self.status)
        self.set_child(outer)

        self.refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)
        self.connect("close-request", self._on_close)

    def _page(self, with_chart: bool = False) -> dict:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        heading = Gtk.Label(xalign=0)
        heading.add_css_class("heading")
        total = Gtk.Label(xalign=0)
        total.add_css_class("big-total")
        sub = Gtk.Label(xalign=0)
        sub.add_css_class("dim")
        box.append(heading)
        box.append(total)
        box.append(sub)
        chart = None
        if with_chart:
            chart = WeekChart(self._pick_day)
            chart.set_margin_top(8)
            chart.set_margin_bottom(8)
            box.append(chart)
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        listbox.add_css_class("usage-list")
        listbox.add_css_class("frame")
        box.append(listbox)
        empty = Gtk.Label(label="Nothing recorded for this period yet.", justify=Gtk.Justification.CENTER)
        empty.add_css_class("dim")
        empty.add_css_class("empty")
        box.append(empty)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(box)
        return {"root": scroller, "heading": heading, "total": total, "sub": sub,
                "chart": chart, "list": listbox, "empty": empty}

    # --- navigation ---------------------------------------------------
    def _week_mode(self) -> bool:
        return self.stack.get_visible_child_name() == "week"

    def move(self, direction: int) -> None:
        step = 7 if self._week_mode() else 1
        self.go_to(min(date.today(), self.day + timedelta(days=direction * step)))

    def go_to(self, day: date) -> None:
        self.day = day
        self.refresh()

    def _pick_day(self, day: date) -> None:
        self.day = day
        self.stack.set_visible_child_name("day")
        self.refresh()

    # --- data ---------------------------------------------------------
    def _fill(self, page: dict, totals: list[AppTotal]) -> float:
        _clear(page["list"])
        all_seconds = sum(t.seconds for t in totals)
        top = totals[0].seconds if totals else 0
        for t in totals:
            page["list"].append(app_row(t, top, all_seconds))
        page["list"].set_visible(bool(totals))
        page["empty"].set_visible(not totals)
        page["total"].set_label(format_duration(all_seconds))
        return all_seconds

    def refresh(self) -> None:
        today = date.today()
        if self._week_mode():
            days = week_days(self.day)
            totals = totals_for_days(self.store, days)
            page = self.week_page
            first, last = days[0], days[-1]
            page["heading"].set_label(f"{first.strftime('%d %b')} – {last.strftime('%d %b %Y')}")
            self._fill(page, totals)
            per_day = daily_seconds(self.store, days)
            tracked_days = [d for d in days if d <= today and per_day.get(d)]
            avg = sum(per_day.values()) / len(tracked_days) if tracked_days else 0
            page["sub"].set_label(f"{len(totals)} apps · {format_duration(avg)} a day on average"
                                  if totals else "")
            page["chart"].set_data(days, per_day, self.day)
            self.next_btn.set_sensitive(days[-1] < today)
        else:
            totals = totals_for_day(self.store, self.day)
            page = self.day_page
            if self.day == today:
                label = "Today"
            elif self.day == today - timedelta(days=1):
                label = "Yesterday"
            else:
                label = self.day.strftime("%A")
            page["heading"].set_label(f"{label}, {self.day.strftime('%d %B %Y')}")
            self._fill(page, totals)
            page["sub"].set_label(f"{len(totals)} apps used" if totals else "")
            self.next_btn.set_sensitive(self.day < today)
        self.today_btn.set_sensitive(self.day != today)
        self.status.set_label(self.app.status_text())

    def _tick(self) -> bool:
        self.app.ensure_daemon()
        self.refresh()
        return GLib.SOURCE_CONTINUE

    def _on_close(self, *_):
        GLib.source_remove(self._timer)
        return False


class TrackerApp(Gtk.Application):
    def __init__(self, db_path: Optional[str] = None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.db_path = db_path
        self.store = Store(db_path or paths.default_db_path())
        self._spawned_at = 0.0

    # --- tracker process ----------------------------------------------
    def daemon_command(self) -> list[str]:
        cmd = autostart.tracker_command()[:-1]
        if self.db_path:
            cmd += ["--db", str(Path(self.db_path).resolve())]
        return cmd + ["daemon"]

    def ensure_daemon(self) -> None:
        if self.store.get_meta("paused") == "1" or is_running():
            return
        if time.time() - self._spawned_at < 30:
            return
        self._spawned_at = time.time()
        try:
            subprocess.Popen(self.daemon_command(), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
        except OSError as exc:
            print(f"could not start the tracker: {exc}", file=sys.stderr)

    def status_text(self) -> str:
        if self.store.get_meta("paused") == "1":
            return "Tracking is paused. Open the menu to resume it."
        if not is_running():
            return "The tracker isn't running yet. Starting it…"
        status = self.store.get_meta("status", "")
        if status and status not in ("tracking", "stopped"):
            return status
        backend = self.store.get_meta("backend", "") or "…"
        current = self.store.get_meta("current_app", "")
        now = f" · now in {current}" if current else " · idle"
        return f"Tracking with {backend}{now}"

    # --- actions ------------------------------------------------------
    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS) if not hasattr(provider, "load_from_bytes") else \
            provider.load_from_bytes(GLib.Bytes.new(CSS))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        paused = Gio.SimpleAction.new_stateful(
            "pause", None, GLib.Variant.new_boolean(self.store.get_meta("paused") == "1"))
        paused.connect("change-state", self._on_pause)
        self.add_action(paused)

        auto = Gio.SimpleAction.new_stateful(
            "autostart", None, GLib.Variant.new_boolean(autostart.is_enabled()))
        auto.connect("change-state", self._on_autostart)
        self.add_action(auto)

        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self._on_about)
        self.add_action(about)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Ctrl>q"])
        self.set_accels_for_action("window.close", ["<Ctrl>w"])

    def do_activate(self):
        self.ensure_daemon()
        win = self.get_active_window() or Window(self)
        win.present()

    def _on_pause(self, action, value):
        action.set_state(value)
        self.store.set_meta("paused", "1" if value.get_boolean() else "0")
        if not value.get_boolean():
            self._spawned_at = 0
            self.ensure_daemon()
        win = self.get_active_window()
        if win:
            win.refresh()

    def _on_autostart(self, action, value):
        if value.get_boolean():
            autostart.enable(self.daemon_command())
        else:
            autostart.disable()
        action.set_state(GLib.Variant.new_boolean(autostart.is_enabled()))

    def _on_about(self, *_):
        dialog = Gtk.AboutDialog(
            transient_for=self.get_active_window(), modal=True,
            program_name="Linux Time Tracker", version=__version__,
            comments="See how long you spend in each app. Everything stays on this computer.",
            website="https://github.com/Sedki7/linux-time-tracker",
            logo_icon_name=APP_ID,
            authors=["Sedki7"],
        )
        dialog.present()


def main(db_path: Optional[str] = None) -> int:
    GLib.set_prgname(APP_ID)  # becomes the window class, matching the .desktop file
    GLib.set_application_name("Time Tracker")
    app = TrackerApp(db_path)
    return app.run([sys.argv[0]])
