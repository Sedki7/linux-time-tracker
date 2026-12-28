"""GTK 4 dashboard: time per app for a day or a week.

The window is a frosted-glass layer over a soft, blurred glow. The glow is
painted in the colors of the apps you used most in the period on screen, so
the background itself shows how the day went.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, __version__, autostart, browsers, paths, updater  # noqa: E402
from .colors import PALETTE, assign_colors, share_columns  # noqa: E402
from .daemon import is_running  # noqa: E402
from .db import Store  # noqa: E402
from .report import (  # noqa: E402
    AppTotal,
    BrowserSites,
    daily_seconds,
    sites_for_days,
    format_duration,
    totals_for_day,
    totals_for_days,
    week_days,
    week_heading,
)

REFRESH_SECONDS = 5
UPDATE_CHECK_SECONDS = 6 * 3600
BAR_HEIGHT = 120
SITES_SHOWN = 6
WEBSITES_HELP = "https://github.com/Sedki7/linux-time-tracker#websites"


def _palette_css() -> str:
    rules = []
    for i, hex_color in enumerate(PALETTE):
        rules.append(f".c{i} progress, .seg.c{i}, .avatar.c{i} {{ background-color: {hex_color}; }}")
        rules.append(
            f".blob.c{i} {{ background-image: radial-gradient(circle closest-side, "
            f"alpha({hex_color}, 0.85), alpha({hex_color}, 0.0)); }}"
        )
    return "\n".join(rules)


CSS = """
/* ---- base & glow ------------------------------------------------- */
window.ltt { background-color: #eef1f6; border-radius: 18px; }
window.ltt.dark { background-color: #171a22; }
window.ltt.maximized, window.ltt.fullscreen { border-radius: 0; }
.aurora { background-color: #eef1f6; }
window.ltt.dark .aurora { background-color: #171a22; }
.blob { filter: blur(36px); opacity: 1; }
window.ltt.dark .blob { opacity: 0.8; }
.blob.idle { background-image: radial-gradient(circle closest-side, alpha(#7c8cf8, 0.6), alpha(#7c8cf8, 0)); }

/* ---- header ------------------------------------------------------ */
headerbar.glass-header { background: none; box-shadow: none; border: none; min-height: 56px; padding: 8px 12px 0 12px; }
headerbar.glass-header button.round, headerbar.glass-header menubutton.round > button {
  border-radius: 999px; min-width: 34px; min-height: 34px; padding: 0;
  background-color: alpha(white, 0.55); border: 1px solid alpha(white, 0.7);
  box-shadow: 0 2px 8px alpha(#1b2340, 0.08);
}
window.ltt.dark headerbar.glass-header button.round, window.ltt.dark headerbar.glass-header menubutton.round > button {
  background-color: alpha(#262b3a, 0.6); border-color: alpha(white, 0.08);
}
headerbar.glass-header button.round:disabled { opacity: 0.4; }
headerbar.glass-header button.pill { border-radius: 999px; padding: 4px 14px; }
.switcher {
  border-radius: 999px; padding: 3px;
  background-color: alpha(white, 0.45); border: 1px solid alpha(white, 0.65);
}
window.ltt.dark .switcher { background-color: alpha(#262b3a, 0.55); border-color: alpha(white, 0.08); }
.switcher button {
  border-radius: 999px; padding: 4px 18px; min-height: 26px;
  background: none; border: none; box-shadow: none; font-weight: 600;
}
.switcher button:checked { background-color: alpha(white, 0.95); box-shadow: 0 2px 6px alpha(#1b2340, 0.12); }
window.ltt.dark .switcher button:checked { background-color: alpha(white, 0.14); }

/* ---- glass cards ------------------------------------------------- */
.glass {
  background-color: alpha(white, 0.46);
  border: 1px solid alpha(white, 0.75);
  border-radius: 24px;
  box-shadow: 0 12px 32px alpha(#1b2340, 0.10), inset 0 1px alpha(white, 0.9);
}
window.ltt.dark .glass {
  background-color: alpha(#20242f, 0.62);
  border-color: alpha(white, 0.07);
  box-shadow: 0 12px 32px alpha(black, 0.35), inset 0 1px alpha(white, 0.05);
}
.hero { padding: 20px 22px 22px 22px; }
.card { padding: 8px; }
.chart-card { padding: 14px 10px 10px 10px; }

/* ---- type -------------------------------------------------------- */
.ink { color: #1e2430; }
window.ltt.dark .ink { color: #e9ecf2; }
.muted { color: alpha(#1e2430, 0.62); }
window.ltt.dark .muted { color: alpha(#e9ecf2, 0.62); }
.date-label { font-size: 14px; font-weight: 600; }
.big-total { font-size: 46px; font-weight: 800; letter-spacing: -1px; font-feature-settings: "tnum"; }
.summary { font-size: 14px; }
.app-name { font-size: 15px; font-weight: 600; }
.duration { font-size: 15px; font-weight: 700; font-feature-settings: "tnum"; }
.share { font-size: 12px; font-feature-settings: "tnum"; }
.chart-value { font-size: 11px; font-feature-settings: "tnum"; }
.day-name { font-size: 13px; }
.day-name.selected { font-weight: 800; }

/* ---- stacked composition bar ------------------------------------ */
.stack { border-radius: 999px; min-height: 10px; background-color: alpha(#1e2430, 0.06); }
.seg { min-height: 10px; }
.seg.first { border-top-left-radius: 999px; border-bottom-left-radius: 999px; }
.seg.last { border-top-right-radius: 999px; border-bottom-right-radius: 999px; }
.seg.rest { background-color: #9aa3b2; }

/* ---- app rows ---------------------------------------------------- */
list.apps { background: none; }
list.apps row { border-radius: 16px; padding: 10px 12px; background: none; }
list.apps row:hover { background-color: alpha(white, 0.55); }
window.ltt.dark list.apps row:hover { background-color: alpha(white, 0.05); }
progressbar.usage trough { margin: 0; padding: 0; min-width: 0; min-height: 6px; border-radius: 999px; background-color: alpha(#1e2430, 0.07); border: none; }
window.ltt.dark progressbar.usage trough { background-color: alpha(white, 0.08); }
progressbar.usage progress { margin: 0; min-width: 0; min-height: 6px; border-radius: 999px; border: none; }

/* ---- week chart -------------------------------------------------- */
button.day-column { border-radius: 16px; padding: 6px 0; background: none; border: none; box-shadow: none; }
button.day-column:hover { background-color: alpha(white, 0.45); }
window.ltt.dark button.day-column:hover { background-color: alpha(white, 0.05); }
.day-trough { background-color: alpha(#1e2430, 0.07); border-radius: 999px; }
window.ltt.dark .day-trough { background-color: alpha(white, 0.07); }
.day-fill { background-color: #5b8def; border-radius: 999px; opacity: 0.45; }
.day-fill.selected { opacity: 1; }

/* ---- status pill ------------------------------------------------- */
.status-pill { border-radius: 999px; padding: 6px 8px 6px 14px; min-height: 30px; }
.status-pill label { font-size: 13px; }
.dot { min-width: 8px; min-height: 8px; border-radius: 999px; background-color: #36b37e; }
.dot.paused { background-color: #e5b931; }
.dot.problem { background-color: #ef5d5d; }
.dot.waiting { background-color: #9aa3b2; }
button.pill-action { border-radius: 999px; padding: 2px 14px; min-height: 26px; font-weight: 600; }

.empty { padding: 28px 24px; }

/* ---- limits ------------------------------------------------------ */
.limit-note { font-size: 12px; font-feature-settings: "tnum"; }
.over { color: #e0484d; }
window.ltt.dark .over { color: #ff7a7e; }
progressbar.usage.over-bar progress { background-color: #e0484d; }
popover.limit-popover > contents { border-radius: 20px; padding: 14px; }
.popover-title { font-size: 15px; font-weight: 700; }
spinbutton { border-radius: 12px; }
button.soft { border-radius: 999px; padding: 4px 16px; }

/* ---- websites ---------------------------------------------------- */
.section-title { font-size: 14px; font-weight: 700; padding: 8px 12px 2px 12px; }
.browser-head { padding: 10px 12px 4px 12px; }
.browser-name { font-size: 14px; font-weight: 700; }
.site-row { padding: 6px 12px; border-radius: 14px; }
.site-name { font-size: 14px; }
.avatar { min-width: 28px; min-height: 28px; border-radius: 9px; color: white;
          font-weight: 800; font-size: 13px; }
progressbar.site-bar trough { margin: 0; padding: 0; min-width: 0; min-height: 4px; border-radius: 999px;
                              background-color: alpha(#1e2430, 0.06); border: none; }
window.ltt.dark progressbar.site-bar trough { background-color: alpha(white, 0.07); }
progressbar.site-bar progress { margin: 0; min-width: 0; min-height: 4px; border-radius: 999px; border: none; }
button.more { border-radius: 999px; margin: 4px 8px 6px 8px; }
.hint { padding: 16px 18px; }

/* ---- update card ------------------------------------------------- */
.update-card { padding: 16px 18px; }
.update-title { font-size: 15px; font-weight: 700; }
""" + _palette_css()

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


def prefers_dark(saved: str = "") -> bool:
    """Dark or light: LINUX_TIME_TRACKER_THEME wins, then the choice made with the
    header button (``saved``), then GNOME's own light/dark setting."""
    forced = os.environ.get("LINUX_TIME_TRACKER_THEME", "").lower()
    if forced in ("dark", "light"):
        return forced == "dark"
    if saved in ("dark", "light"):
        return saved == "dark"
    return system_prefers_dark()


def system_prefers_dark() -> bool:
    try:
        source = Gio.SettingsSchemaSource.get_default()
        if source and source.lookup("org.gnome.desktop.interface", True):
            settings = Gio.Settings.new("org.gnome.desktop.interface")
            keys = settings.props.settings_schema.list_keys()
            if "color-scheme" in keys and settings.get_string("color-scheme") == "prefer-dark":
                return True
            if "gtk-theme" in keys and settings.get_string("gtk-theme").lower().endswith("dark"):
                return True
    except GLib.Error:
        pass
    return False


def _clear(container: Gtk.Widget) -> None:
    child = container.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        container.remove(child)
        child = nxt


def _label(text: str = "", *classes: str, xalign: float = 0) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=xalign)
    for cls in classes:
        label.add_css_class(cls)
    return label


def app_row(total: AppTotal, top_seconds: float, all_seconds: float, color: int,
            limit: Optional[float] = None) -> Gtk.Widget:
    """One app: icon, name, a bar and its time. With a daily limit (day view),
    the bar fills towards the limit and the line under the time says how much
    of it is used."""
    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
    image = Gtk.Image.new_from_gicon(icon_for(total.app_id))
    image.set_pixel_size(36)
    row.append(image)

    middle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, hexpand=True,
                     valign=Gtk.Align.CENTER)
    name = _label(total.app_name, "app-name", "ink")
    name.set_ellipsize(Pango.EllipsizeMode.END)
    middle.append(name)
    over = limit is not None and total.seconds >= limit
    if limit:
        fraction = min(1.0, total.seconds / limit)
    else:
        fraction = total.seconds / top_seconds if top_seconds else 0
    bar = Gtk.ProgressBar(fraction=fraction)
    bar.add_css_class("usage")
    bar.add_css_class(f"c{color}")
    if over:
        bar.add_css_class("over-bar")
    middle.append(bar)
    row.append(middle)

    right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
    right.set_size_request(92, -1)
    duration = _label(format_duration(total.seconds), "duration", "ink", xalign=1)
    right.append(duration)
    if limit:
        if over:
            note = _label(f"{format_duration(total.seconds - limit)} over", "limit-note", "over", xalign=1)
            duration.add_css_class("over")
        else:
            note = _label(f"of {format_duration(limit)} limit", "limit-note", "muted", xalign=1)
        right.append(note)
        tip = f"{total.app_name}: {format_duration(total.seconds)} of a {format_duration(limit)} daily limit"
    else:
        pct = (total.seconds / all_seconds * 100) if all_seconds else 0
        right.append(_label(f"{pct:.0f}%", "share", "muted", xalign=1))
        tip = f"{total.app_name}: {format_duration(total.seconds)}. Click to set a daily limit."
    row.append(right)
    row.set_tooltip_text(tip)
    return row


class LimitPopover(Gtk.Popover):
    """Set or remove one app's daily limit."""

    def __init__(self, app_name: str, current: Optional[float], on_save, on_remove):
        super().__init__()
        self.add_css_class("limit-popover")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(_label(f"Daily limit for {app_name}", "popover-title"))
        secs = int(current or 3600)
        spin_row = Gtk.Box(spacing=8)
        self.hours = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.hours.set_value(secs // 3600)
        self.minutes = Gtk.SpinButton.new_with_range(0, 55, 5)
        self.minutes.set_value((secs % 3600) // 60 // 5 * 5)
        for spin, unit in ((self.hours, "h"), (self.minutes, "min")):
            spin.set_numeric(True)
            spin_row.append(spin)
            spin_row.append(_label(unit, "muted"))
        box.append(spin_row)
        hint = _label("You'll get a reminder 5 minutes before the limit, and when you reach it.", "muted")
        hint.set_wrap(True)
        hint.set_max_width_chars(34)
        box.append(hint)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        if current:
            remove = Gtk.Button(label="Remove limit")
            remove.add_css_class("soft")
            remove.connect("clicked", lambda *_: (on_remove(), self.popdown()))
            buttons.append(remove)
        save = Gtk.Button(label="Save limit")
        save.add_css_class("soft")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._save, on_save)
        buttons.append(save)
        box.append(buttons)
        self.set_child(box)
        self.set_default_widget(save)

    def _save(self, _button, on_save):
        seconds = int(self.hours.get_value()) * 3600 + int(self.minutes.get_value()) * 60
        if seconds > 0:
            on_save(seconds)
        self.popdown()


def site_row(site: str, seconds: float, top: float, color: int) -> Gtk.Widget:
    row = Gtk.Box(spacing=12)
    row.add_css_class("site-row")
    avatar = _label(site[:1].upper(), "avatar", f"c{color}", xalign=0.5)
    avatar.set_valign(Gtk.Align.CENTER)
    row.append(avatar)
    middle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True,
                     valign=Gtk.Align.CENTER)
    name = _label(site, "site-name", "ink")
    name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    middle.append(name)
    bar = Gtk.ProgressBar(fraction=seconds / top if top else 0)
    bar.add_css_class("site-bar")
    bar.add_css_class(f"c{color}")
    middle.append(bar)
    row.append(middle)
    duration = _label(format_duration(seconds), "duration", "ink", xalign=1)
    duration.set_size_request(92, -1)
    row.append(duration)
    return row


class WebsitesCard(Gtk.Box):
    """Time per website, one group per browser."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("glass")
        self.add_css_class("card")
        self.expanded: set[str] = set()

    def show(self, groups: list[BrowserSites], browsers_used: list[AppTotal]) -> None:
        _clear(self)
        if not groups:
            if not browsers_used:
                self.set_visible(False)
                return
            self._hint(browsers_used[0].app_name)
            self.set_visible(True)
            return
        self.append(_label("Websites", "section-title", "ink"))
        for group in groups:
            head = Gtk.Box(spacing=10)
            head.add_css_class("browser-head")
            icon = Gtk.Image.new_from_gicon(icon_for(group.app_id))
            icon.set_pixel_size(20)
            head.append(icon)
            name = _label(group.app_name, "browser-name", "ink")
            name.set_hexpand(True)
            head.append(name)
            head.append(_label(format_duration(group.seconds), "duration", "muted", xalign=1))
            self.append(head)
            colors = assign_colors([x.site for x in group.sites])
            top = group.sites[0].seconds if group.sites else 0
            open_all = group.app_id in self.expanded
            shown = group.sites if open_all else group.sites[:SITES_SHOWN]
            for item in shown:
                self.append(site_row(item.site, item.seconds, top, colors[item.site]))
            hidden = len(group.sites) - SITES_SHOWN
            if hidden > 0:
                label = "Show fewer sites" if open_all else f"Show {hidden} more site{'s' if hidden != 1 else ''}"
                more = Gtk.Button(label=label, halign=Gtk.Align.START)
                more.add_css_class("flat")
                more.add_css_class("more")
                more.connect("clicked", self._toggle, group)
                self.append(more)
        self.set_visible(True)

    def _toggle(self, _button, group: BrowserSites):
        if group.app_id in self.expanded:
            self.expanded.discard(group.app_id)
        else:
            self.expanded.add(group.app_id)
        self._last_toggle = group.app_id
        if self.on_toggle:
            self.on_toggle()

    on_toggle = None

    def _hint(self, browser_name: str) -> None:
        box = Gtk.Box(spacing=14)
        box.add_css_class("hint")
        icon = Gtk.Image.new_from_icon_name("web-browser-symbolic")
        icon.set_pixel_size(28)
        box.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        text.append(_label("See time per website", "browser-name", "ink"))
        detail = _label(f"Add the Time Tracker extension to {browser_name} to see which sites "
                        "your browsing time goes to.", "muted")
        detail.set_wrap(True)
        text.append(detail)
        box.append(text)
        button = Gtk.Button(label="Show me how", valign=Gtk.Align.CENTER)
        button.add_css_class("soft")
        button.connect("clicked", self._open_help)
        box.append(button)
        self.append(box)

    def _open_help(self, button):
        window = button.get_root()
        if hasattr(Gtk, "UriLauncher"):
            Gtk.UriLauncher.new(WEBSITES_HELP).launch(window, None, None, None)
        else:
            Gtk.show_uri(window, WEBSITES_HELP, Gdk.CURRENT_TIME)


class StackedBar(Gtk.Grid):
    """One rounded bar split into each app's share, in the app's color."""

    def __init__(self):
        super().__init__(column_homogeneous=True, hexpand=True)
        self.add_css_class("stack")
        self.set_overflow(Gtk.Overflow.HIDDEN)

    def set_totals(self, totals: list[AppTotal], colors: dict[str, int]) -> None:
        _clear(self)
        cells = share_columns([t.seconds for t in totals])
        total = sum(t.seconds for t in totals)
        # share_columns keeps the same apps, in the same order, as this filter.
        kept = [t for t in totals if total and t.seconds / total >= 0.02]
        parts = []
        for t, width in zip(kept, cells):
            parts.append((f"c{colors[t.app_id]}", width, t.app_name))
        if cells and cells[-1] > 0:
            parts.append(("rest", cells[-1], "Other apps"))
        col = 0
        for i, (cls, width, name) in enumerate(parts):
            if width <= 0:
                continue
            seg = Gtk.Box()
            seg.add_css_class("seg")
            seg.add_css_class(cls)
            if i == 0:
                seg.add_css_class("first")
            if i == len(parts) - 1:
                seg.add_css_class("last")
            seg.set_tooltip_text(name)
            self.attach(seg, col, 0, width, 1)
            col += width
        self.set_visible(bool(parts))


class WeekChart(Gtk.Box):
    """Seven rounded bars, one per day. Click a bar to open that day."""

    def __init__(self, on_pick):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=2, homogeneous=True)
        self.set_hexpand(True)
        self._on_pick = on_pick
        self._columns = []
        for _ in range(7):
            button = Gtk.Button()
            button.add_css_class("day-column")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            value = _label("", "chart-value", "muted", xalign=0.5)
            bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER)
            bar.add_css_class("day-trough")
            bar.set_size_request(22, BAR_HEIGHT)
            bar.set_overflow(Gtk.Overflow.HIDDEN)
            bar.append(Gtk.Box(vexpand=True))
            fill = Gtk.Box()
            fill.add_css_class("day-fill")
            bar.append(fill)
            name = _label("", "day-name", "ink", xalign=0.5)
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
            future = day > today
            bar.set_opacity(0.35 if future else 1.0)
            fill.set_size_request(22, max(10, round(BAR_HEIGHT * secs / top)) if secs else 0)
            fill.set_visible(secs > 0)
            value.set_label(format_duration(secs) if secs else "")
            name.set_label(day.strftime("%a"))
            for widget in (fill, name):
                if day == selected:
                    widget.add_css_class("selected")
                else:
                    widget.remove_css_class("selected")
            button.set_tooltip_text(day.strftime("%A %d %B"))
            button.set_can_target(not future)

    def _clicked(self, button):
        if button.day <= date.today():
            self._on_pick(button.day)


class Aurora(Gtk.Fixed):
    """Three soft, blurred blobs behind the glass, tinted by the top apps."""

    SPOTS = [(-90, 20, 400), (260, 220, 380), (-60, 470, 420)]

    def __init__(self):
        super().__init__()
        self.add_css_class("aurora")
        self.set_can_target(False)
        self._blobs = []
        for x, y, size in self.SPOTS:
            blob = Gtk.Box()
            blob.add_css_class("blob")
            blob.add_css_class("idle")
            blob.set_size_request(size, size)
            self.put(blob, x, y)
            self._blobs.append(blob)
        self._classes: list[str] = ["idle"] * 3

    def set_apps(self, app_ids: list[str], colors: dict[str, int]) -> None:
        classes = [f"c{colors[a]}" for a in app_ids[:3]]
        while len(classes) < 3:
            classes.append("idle")
        if classes == self._classes:
            return
        for blob, old, new in zip(self._blobs, self._classes, classes):
            blob.remove_css_class(old)
            blob.add_css_class(new)
        self._classes = classes


class Window(Gtk.ApplicationWindow):
    def __init__(self, app: "TrackerApp"):
        super().__init__(application=app, title="Time Tracker")
        self.app = app
        self.store = app.store
        self.day = date.today()
        self.set_default_size(560, 780)
        self.add_css_class("ltt")
        self.connect("notify::maximized", self._on_state)
        self.connect("notify::fullscreened", self._on_state)

        # The header lives inside the content so the glow shows behind it too.
        self.set_titlebar(Gtk.Box(visible=False))
        header = Gtk.HeaderBar()
        header.add_css_class("glass-header")
        self.prev_btn = self._round_button("go-previous-symbolic", "Earlier (Alt+Left)", lambda *_: self.move(-1))
        self.next_btn = self._round_button("go-next-symbolic", "Later (Alt+Right)", lambda *_: self.move(1))
        nav = Gtk.Box(spacing=6)
        nav.append(self.prev_btn)
        nav.append(self.next_btn)
        header.pack_start(nav)
        self.today_btn = Gtk.Button(label="Today", tooltip_text="Back to today (Alt+Home)")
        self.today_btn.add_css_class("round")
        self.today_btn.add_css_class("pill")
        self.today_btn.connect("clicked", lambda *_: self.go_to(date.today()))
        header.pack_start(self.today_btn)

        switcher = Gtk.Box(spacing=2)
        switcher.add_css_class("switcher")
        self.day_toggle = Gtk.ToggleButton(label="Day", active=True)
        self.week_toggle = Gtk.ToggleButton(label="Week", group=self.day_toggle)
        # Listen on both buttons and act on the one that turns on: the other one
        # turns off first, before the new mode is set.
        self.day_toggle.connect("toggled", self._on_mode)
        self.week_toggle.connect("toggled", self._on_mode)
        switcher.append(self.day_toggle)
        switcher.append(self.week_toggle)
        header.set_title_widget(switcher)

        menu = Gio.Menu()
        menu.append("Pause tracking", "app.pause")
        menu.append("Start tracking at login", "app.autostart")
        menu.append("Match system style", "win.follow-system")
        menu.append("Check for updates", "app.check-updates")
        menu.append("About Time Tracker", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu")
        menu_btn.add_css_class("round")
        header.pack_end(menu_btn)
        self.theme_btn = self._round_button("weather-clear-night-symbolic", "Switch to dark mode",
                                            lambda *_: self.toggle_theme())
        header.pack_end(self.theme_btn)
        follow = Gio.SimpleAction.new("follow-system", None)
        follow.connect("activate", lambda *_: self.follow_system())
        self.add_action(follow)
        self.apply_theme(prefers_dark(self.store.get_meta("theme", "") or ""))

        # Content: hero card, chart (week), app list, status pill.
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       margin_top=6, margin_bottom=18, margin_start=18, margin_end=18)

        self.update_card = UpdateCard(app)
        body.append(self.update_card)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hero.add_css_class("glass")
        hero.add_css_class("hero")
        self.date_label = _label("", "date-label", "muted")
        self.total_label = _label("", "big-total", "ink")
        self.summary_label = _label("", "summary", "muted")
        self.summary_label.set_wrap(True)
        self.stack_bar = StackedBar()
        self.stack_bar.set_margin_top(10)
        for widget in (self.date_label, self.total_label, self.summary_label, self.stack_bar):
            hero.append(widget)
        body.append(hero)

        self.chart_card = Gtk.Box()
        self.chart_card.add_css_class("glass")
        self.chart_card.add_css_class("chart-card")
        self.chart = WeekChart(self._pick_day)
        self.chart_card.append(self.chart)
        body.append(self.chart_card)

        list_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_card.add_css_class("glass")
        list_card.add_css_class("card")
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("apps")
        self.listbox.connect("row-activated", self._on_row_activated)
        list_card.append(self.listbox)
        self.empty_label = _label("", "empty", "muted", xalign=0.5)
        self.empty_label.set_wrap(True)
        self.empty_label.set_justify(Gtk.Justification.CENTER)
        list_card.append(self.empty_label)
        body.append(list_card)

        self.websites = WebsitesCard()
        self.websites.on_toggle = lambda: GLib.idle_add(self._refresh_idle)
        body.append(self.websites)
        self._popover: Optional[LimitPopover] = None

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(body)
        self.scroller = scroller
        self._shown_key = None

        self.status_dot = Gtk.Box(valign=Gtk.Align.CENTER)
        self.status_dot.add_css_class("dot")
        self.status_label = _label("", "ink")
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_hexpand(True)
        self.status_action = Gtk.Button(label="Resume")
        self.status_action.add_css_class("pill-action")
        self.status_action.add_css_class("suggested-action")
        self.status_action.connect("clicked", self._on_status_action)
        pill = Gtk.Box(spacing=10, margin_start=18, margin_end=18, margin_bottom=16)
        pill.add_css_class("glass")
        pill.add_css_class("status-pill")
        pill.append(self.status_dot)
        pill.append(self.status_label)
        pill.append(self.status_action)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(header)
        content.append(scroller)
        content.append(pill)

        self.aurora = Aurora()
        overlay = Gtk.Overlay()
        overlay.set_child(Gtk.Box())
        overlay.add_overlay(self.aurora)
        overlay.set_clip_overlay(self.aurora, True)
        overlay.add_overlay(content)
        overlay.set_measure_overlay(content, True)
        overlay.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_child(overlay)

        keys = Gtk.ShortcutController()
        for accel, step in (("<Alt>Left", -1), ("<Alt>Right", 1)):
            keys.add_shortcut(Gtk.Shortcut.new(
                Gtk.ShortcutTrigger.parse_string(accel),
                Gtk.CallbackAction.new(lambda *_a, s=step: self._shortcut_move(s))))
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control><Shift>l"),
            Gtk.CallbackAction.new(lambda *_a: self.toggle_theme())))
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Alt>Home"),
            Gtk.CallbackAction.new(lambda *_a: self._shortcut_today())))
        self.add_controller(keys)

        self.refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)
        self.connect("close-request", self._on_close)

    @staticmethod
    def _round_button(icon: str, tooltip: str, callback) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon, tooltip_text=tooltip)
        button.add_css_class("round")
        button.connect("clicked", callback)
        return button

    # --- light / dark --------------------------------------------------
    def apply_theme(self, dark: bool) -> None:
        self.dark = dark
        if dark:
            self.add_css_class("dark")
        else:
            self.remove_css_class("dark")
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)
        # The icon shows the mode you'd switch to.
        self.theme_btn.set_icon_name("weather-clear-symbolic" if dark else "weather-clear-night-symbolic")
        self.theme_btn.set_tooltip_text("Switch to light mode (Ctrl+Shift+L)" if dark
                                        else "Switch to dark mode (Ctrl+Shift+L)")
        self.theme_btn.update_property([Gtk.AccessibleProperty.LABEL],
                                       ["Switch to light mode" if dark else "Switch to dark mode"])

    def toggle_theme(self) -> bool:
        dark = not self.dark
        self.store.set_meta("theme", "dark" if dark else "light")
        self.apply_theme(dark)
        return True

    def follow_system(self) -> None:
        self.store.set_meta("theme", "")
        self.apply_theme(prefers_dark(""))

    def _shortcut_move(self, step: int) -> bool:
        self.move(step)
        return True

    def _shortcut_today(self) -> bool:
        self.go_to(date.today())
        return True

    def _on_state(self, *_):
        for prop, cls in (("maximized", "maximized"), ("fullscreened", "fullscreen")):
            if self.get_property(prop):
                self.add_css_class(cls)
            else:
                self.remove_css_class(cls)

    # --- navigation ---------------------------------------------------
    def _week_mode(self) -> bool:
        return self.week_toggle.get_active()

    def _on_mode(self, button):
        if button.get_active():
            self.refresh()

    def move(self, direction: int) -> None:
        step = 7 if self._week_mode() else 1
        self.go_to(min(date.today(), self.day + timedelta(days=direction * step)))

    def go_to(self, day: date) -> None:
        self.day = day
        self.refresh()

    def _pick_day(self, day: date) -> None:
        self.day = day
        self.day_toggle.set_active(True)
        self.refresh()

    # --- data ---------------------------------------------------------
    def _fill(self, totals: list[AppTotal], empty_text: str, days: list[date]) -> None:
        limits = self.store.limits() if len(days) == 1 else {}
        sites = sites_for_days(self.store, days)
        # Rebuild only when something visible changed: rebuilding resets
        # hover and focus, and would make the list flicker every few seconds.
        key = (tuple(days), tuple((t.app_id, t.app_name, round(t.seconds / 60)) for t in totals),
               tuple(sorted(limits.items())),
               tuple((b.app_id, tuple((x.site, round(x.seconds / 60)) for x in b.sites)) for b in sites),
               tuple(sorted(self.websites.expanded)))
        if key == self._shown_key:
            return
        self._shown_key = key
        adjustment = self.scroller.get_vadjustment()
        position = adjustment.get_value()
        _clear(self.listbox)
        all_seconds = sum(t.seconds for t in totals)
        top = totals[0].seconds if totals else 0
        colors = assign_colors([t.app_id for t in totals])
        for t in totals:
            limit = limits.get(t.app_id, (None, None))[1]
            row = Gtk.ListBoxRow(activatable=True)
            row.set_child(app_row(t, top, all_seconds, colors[t.app_id], limit))
            row.app_total = t
            self.listbox.append(row)
        browsers_used = [t for t in totals if browsers.browser_key_for_app(t.app_id, t.app_name)]
        self.websites.show(sites, browsers_used)
        # Same period: keep the scroll position. New period: start at the top.
        target = position if key[0] == getattr(self, "_last_days", None) else 0
        GLib.idle_add(lambda: (adjustment.set_value(target), GLib.SOURCE_REMOVE)[1])
        self._last_days = key[0]
        self.listbox.set_visible(bool(totals))
        self.empty_label.set_label(empty_text)
        self.empty_label.set_visible(not totals)
        self.total_label.set_label(format_duration(all_seconds) if totals else "0m")
        self.stack_bar.set_totals(totals, colors)
        self.aurora.set_apps([t.app_id for t in totals], colors)

    def refresh(self) -> None:
        today = date.today()
        week = self._week_mode()
        self.chart_card.set_visible(week)
        if week:
            days = week_days(self.day)
            totals = totals_for_days(self.store, days)
            first, last = days[0], days[-1]
            self.date_label.set_label(week_heading(days, today))
            self._fill(totals, "No time recorded this week.", days)
            per_day = daily_seconds(self.store, days)
            tracked_days = [d for d in days if d <= today and per_day.get(d)]
            avg = sum(per_day.values()) / len(tracked_days) if tracked_days else 0
            if totals:
                n = len(tracked_days)
                self.summary_label.set_label(
                    f"About {format_duration(avg)} a day over {n} day{'s' if n != 1 else ''}")
            else:
                self.summary_label.set_label("")
            self.chart.set_data(days, per_day, self.day)
            self.next_btn.set_sensitive(days[-1] < today)
        else:
            totals = totals_for_day(self.store, self.day)
            if self.day == today:
                label = "Today"
            elif self.day == today - timedelta(days=1):
                label = "Yesterday"
            else:
                label = self.day.strftime("%A")
            self.date_label.set_label(f"{label}, {self.day.strftime('%d %B')}")
            empty = ("Nothing recorded yet today. Your apps appear here a few seconds "
                     "after you start using them." if self.day == today
                     else "No time recorded on this day.")
            self._fill(totals, empty, [self.day])
            if totals:
                n = len(totals)
                self.summary_label.set_label(
                    f"{n} app{'s' if n != 1 else ''}, most of it in {totals[0].app_name}")
            else:
                self.summary_label.set_label("")
            self.next_btn.set_sensitive(self.day < today)
        self.summary_label.set_visible(bool(self.summary_label.get_label()))
        self.today_btn.set_sensitive(self.day != today)
        self._show_status()

    def _show_status(self) -> None:
        text, kind, action = self.app.status()
        self.status_label.set_label(text)
        for cls in ("paused", "problem", "waiting"):
            self.status_dot.remove_css_class(cls)
        if kind != "ok":
            self.status_dot.add_css_class(kind)
        self.status_action.set_visible(action is not None)
        if action:
            self.status_action.set_label(action)

    def _on_status_action(self, *_):
        action = self.app.lookup_action("pause")
        if action and action.get_state().get_boolean():
            action.change_state(GLib.Variant.new_boolean(False))
        else:
            self.app.ensure_daemon(force=True)
        self.refresh()

    def _refresh_idle(self) -> bool:
        self.refresh()
        return GLib.SOURCE_REMOVE

    def _tick(self) -> bool:
        self.app.ensure_daemon()
        if self._popover is None:  # don't rebuild the list under an open editor
            self.refresh()
        return GLib.SOURCE_CONTINUE

    # --- daily limits -------------------------------------------------
    def _on_row_activated(self, _listbox, row):
        total: AppTotal = getattr(row, "app_total", None)
        if total is None:
            return
        current = self.store.limits().get(total.app_id, (None, None))[1]

        def save(seconds: int):
            self.store.set_limit(total.app_id, total.app_name, seconds)

        def remove():
            self.store.remove_limit(total.app_id)

        popover = LimitPopover(total.app_name, current, save, remove)
        popover.set_parent(row)
        popover.connect("closed", self._on_popover_closed)
        self._popover = popover
        popover.popup()

    def _on_popover_closed(self, popover):
        def cleanup():
            popover.unparent()
            if self._popover is popover:
                self._popover = None
            self.refresh()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(cleanup)

    def _on_close(self, *_):
        GLib.source_remove(self._timer)
        return False


class UpdateCard(Gtk.Box):
    """Shows up when a new version is waiting on GitHub."""

    def __init__(self, app: "TrackerApp"):
        super().__init__(spacing=14)
        self.app = app
        self.add_css_class("glass")
        self.add_css_class("update-card")
        icon = Gtk.Image.new_from_icon_name("software-update-available-symbolic")
        icon.set_pixel_size(28)
        icon.set_valign(Gtk.Align.CENTER)
        self.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        self.title = _label("", "update-title", "ink")
        self.title.set_wrap(True)
        self.detail = _label("", "muted")
        self.detail.set_wrap(True)
        text.append(self.title)
        text.append(self.detail)
        self.append(text)
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        self.action = Gtk.Button(label="Update now")
        self.action.add_css_class("soft")
        self.action.add_css_class("suggested-action")
        self.action.connect("clicked", self._on_action)
        self.later = Gtk.Button(label="Later")
        self.later.add_css_class("soft")
        self.later.add_css_class("flat")
        self.later.connect("clicked", lambda *_: self.set_visible(False))
        buttons.append(self.action)
        buttons.append(self.later)
        self.append(buttons)
        self.mode = "hidden"
        self.set_visible(False)

    def show_info(self, info: "updater.UpdateInfo", manual: bool) -> None:
        if info.available:
            n = info.behind
            self.title.set_label("A new version of Time Tracker is ready")
            changes = info.changes[:3]
            extra = f" and {n - len(changes)} more" if n > len(changes) else ""
            self.detail.set_label("What's new: " + "; ".join(changes) + extra if changes else
                                  f"{n} change{'s' if n != 1 else ''} since your version.")
            self.action.set_label("Update now")
            self.action.set_sensitive(True)
            self.action.set_visible(True)
            self.later.set_visible(True)
            self.mode = "available"
            self.set_visible(True)
        elif manual:
            self.title.set_label("You have the latest version" if not info.error else "Couldn't check for updates")
            self.detail.set_label(info.error or f"Time Tracker {__version__} is up to date.")
            self.action.set_visible(False)
            self.later.set_label("OK")
            self.later.set_visible(True)
            self.mode = "message"
            self.set_visible(True)

    def _on_action(self, *_):
        self.action.set_sensitive(False)
        self.action.set_label("Updating…")
        self.later.set_visible(False)
        self.detail.set_label("Downloading and installing. This takes a few seconds.")

        def work():
            ok, message = updater.apply()
            GLib.idle_add(self._done, ok, message)

        threading.Thread(target=work, daemon=True).start()

    def _done(self, ok: bool, message: str) -> bool:
        if ok:
            self.title.set_label("Updated")
            self.detail.set_label("Restarting Time Tracker with the new version…")
            self.action.set_visible(False)
            GLib.timeout_add(1200, self.app.restart)
        else:
            self.title.set_label("The update didn't finish")
            self.detail.set_label(message)
            self.action.set_label("Try again")
            self.action.set_sensitive(True)
            self.later.set_label("Close")
            self.later.set_visible(True)
        return GLib.SOURCE_REMOVE


class TrackerApp(Gtk.Application):
    def __init__(self, db_path: Optional[str] = None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.db_path = db_path
        self.store = Store(db_path or paths.default_db_path())
        self._spawned_at = 0.0
        self.restart_requested = False
        self._checking = False

    # --- tracker process ----------------------------------------------
    def daemon_command(self) -> list[str]:
        cmd = autostart.tracker_command()[:-1]
        if self.db_path:
            cmd += ["--db", str(Path(self.db_path).resolve())]
        return cmd + ["daemon"]

    def ensure_daemon(self, force: bool = False) -> None:
        if self.store.get_meta("paused") == "1" or is_running():
            return
        if not force and time.time() - self._spawned_at < 30:
            return
        self._spawned_at = time.time()
        try:
            subprocess.Popen(self.daemon_command(), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL)
        except OSError as exc:
            print(f"could not start the tracker: {exc}", file=sys.stderr)

    def status(self) -> tuple[str, str, Optional[str]]:
        """(text, kind, action button label) for the status pill."""
        if self.store.get_meta("paused") == "1":
            return "Tracking is paused", "paused", "Resume"
        if not is_running():
            return "The tracker isn't running", "waiting", "Start it"
        status = self.store.get_meta("status", "")
        if status and status not in ("tracking", "stopped"):
            return status, "problem", None
        current = self.store.get_meta("current_app", "")
        site = self.store.get_meta("current_site", "")
        if current and site:
            return f"Recording time in {current}, on {site}", "ok", None
        if current:
            return f"Recording time in {current}", "ok", None
        return "Recording, waiting for you to use an app", "ok", None

    # --- actions ------------------------------------------------------
    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        data = CSS.encode()
        if hasattr(provider, "load_from_bytes"):
            provider.load_from_bytes(GLib.Bytes.new(data))
        else:
            provider.load_from_data(data)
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

        check = Gio.SimpleAction.new("check-updates", None)
        check.connect("activate", lambda *_: self.check_updates(manual=True))
        self.add_action(check)
        if updater.source_dir() is not None:
            GLib.timeout_add_seconds(5, lambda: (self.check_updates(False), GLib.SOURCE_REMOVE)[1])
            GLib.timeout_add_seconds(UPDATE_CHECK_SECONDS, lambda: (self.check_updates(False), True)[1])

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Ctrl>q"])
        self.set_accels_for_action("window.close", ["<Ctrl>w"])

    # --- updates --------------------------------------------------------
    def check_updates(self, manual: bool) -> None:
        if self._checking:
            return
        self._checking = True

        def work():
            info = updater.check()
            GLib.idle_add(self._show_update, info, manual)

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, info, manual: bool) -> bool:
        self._checking = False
        win = self.get_active_window()
        if win is not None:
            win.update_card.show_info(info, manual)
        return GLib.SOURCE_REMOVE

    def restart(self) -> bool:
        self.restart_requested = True
        self.quit()
        return GLib.SOURCE_REMOVE

    def restart_command(self) -> list[str]:
        launcher = os.environ.get("LINUX_TIME_TRACKER_LAUNCHER")
        cmd = [launcher] if launcher and os.access(launcher, os.X_OK) else [sys.executable, "-m", "linux_time_tracker"]
        if self.db_path:
            cmd += ["--db", str(Path(self.db_path).resolve())]
        return cmd + ["gui"]

    def do_activate(self):
        self.ensure_daemon()
        win = self.get_active_window() or Window(self)
        win.present()

    def _on_pause(self, action, value):
        action.set_state(value)
        self.store.set_meta("paused", "1" if value.get_boolean() else "0")
        if not value.get_boolean():
            self.ensure_daemon(force=True)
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
    status = app.run([sys.argv[0]])
    if app.restart_requested:
        cmd = app.restart_command()
        os.execv(cmd[0], cmd)
    return status
