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
    day_bounds,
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
        rules.append(f".c{i} progress, .seg.c{i}, .avatar.c{i}, .key-dot.c{i} {{ background-color: {hex_color}; }}")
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
/* The space around the header is set in code (margins), which no theme can change. */
headerbar.glass-header { background: none; box-shadow: none; border: none; min-height: 0;
                         padding: 0; margin: 0; }
.pill-group, .switcher {
  border-radius: 999px; padding: 5px;
  background-color: alpha(white, 0.55);
  border: 1px solid alpha(white, 0.8);
  box-shadow: 0 4px 14px alpha(#1b2340, 0.08), inset 0 1px alpha(white, 0.9);
}
window.ltt.dark .pill-group, window.ltt.dark .switcher {
  background-color: alpha(#262b3a, 0.62);
  border-color: alpha(white, 0.08);
  box-shadow: 0 4px 14px alpha(black, 0.3), inset 0 1px alpha(white, 0.05);
}
.pill-group button.seg-btn, .switcher button {
  border-radius: 999px; min-height: 32px; min-width: 38px; padding: 0 10px; margin: 0 1px;
  background: none; border: none; box-shadow: none;
  color: #1e2430;
  transition: background-color 150ms ease;
}
window.ltt.dark .pill-group button.seg-btn, window.ltt.dark .switcher button { color: #e9ecf2; }
/* Icons in full ink, a little larger, so they read clearly on the frosted glass. */
.pill-group button.seg-btn image { color: inherit; -gtk-icon-size: 18px; opacity: 1; }
.pill-group button.seg-btn.text { padding: 0 16px; font-weight: 600; }
.switcher button { padding: 0 20px; font-weight: 600; }
.pill-group button.seg-btn:hover, .switcher button:hover:not(:checked) { background-color: alpha(white, 0.7); }
window.ltt.dark .pill-group button.seg-btn:hover,
window.ltt.dark .switcher button:hover:not(:checked) { background-color: alpha(white, 0.08); }
.pill-group button.seg-btn:active { background-color: alpha(white, 0.95); }
window.ltt.dark .pill-group button.seg-btn:active { background-color: alpha(white, 0.14); }
.pill-group button.seg-btn:disabled { opacity: 0.38; background: none; }
/* Keyboard focus shows as a thin ring, never as a filled button, so it can't look selected. */
.pill-group button.seg-btn:focus-visible, .switcher button:focus-visible {
  outline: 2px solid alpha(#5b8def, 0.55); outline-offset: -2px;
}
.switcher button:focus:not(:checked) { background-color: transparent; box-shadow: none; }
.switcher button, .pill-group button.seg-btn { background-image: none; }
.switcher button:checked { background-color: white; box-shadow: 0 2px 8px alpha(#1b2340, 0.14); }
window.ltt.dark .switcher button:checked { background-color: alpha(white, 0.16); box-shadow: none; }
.page-title { font-size: 15px; font-weight: 800; }
headerbar.glass-header windowcontrols button {
  border-radius: 999px; min-width: 28px; min-height: 28px; padding: 4px; margin: 0 3px;
  background-color: alpha(white, 0.6); border: none; box-shadow: none; color: #1e2430;
}
window.ltt.dark headerbar.glass-header windowcontrols button { color: #e9ecf2; }
window.ltt.dark headerbar.glass-header windowcontrols button { background-color: alpha(white, 0.07); }
headerbar.glass-header windowcontrols button:hover { background-color: alpha(white, 0.85); }
window.ltt.dark headerbar.glass-header windowcontrols button:hover { background-color: alpha(white, 0.15); }

/* ---- settings ---------------------------------------------------- */
.section-heading { font-size: 13px; font-weight: 700; margin: 6px 6px -6px 6px; opacity: 0.75; }
.settings-card { padding: 6px; }
.settings-row { padding: 10px 12px; border-radius: 16px; min-height: 36px; }
.row-title { font-size: 14px; font-weight: 600; }
.row-subtitle { font-size: 12px; }
.section-intro { padding: 10px 12px 4px 12px; font-size: 12px; }
switch { border-radius: 999px; }
switch slider { border-radius: 999px; }

/* ---- websites under a browser ------------------------------------ */
.sites-under { margin: 6px 0 2px 50px; padding-left: 10px;
               border-left: 2px solid alpha(#1e2430, 0.08); }
window.ltt.dark .sites-under { border-left-color: alpha(white, 0.08); }
.chevron { margin-left: -4px; }

/* ---- glass cards ------------------------------------------------- */
.glass {
  background-color: alpha(white, 0.46);
  border: 1px solid alpha(white, 0.75);
  border-radius: 24px;
  /* Kept small so the soft shadow ends before the window edge (18px away). */
  box-shadow: 0 6px 14px alpha(#1b2340, 0.08), inset 0 1px alpha(white, 0.9);
}
window.ltt.dark .glass {
  background-color: alpha(#20242f, 0.62);
  border-color: alpha(white, 0.07);
  box-shadow: 0 6px 14px alpha(black, 0.30), inset 0 1px alpha(white, 0.05);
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
.seg.rest, .key-dot.rest { background-color: #9aa3b2; }
.color-key { margin-top: 4px; }
.key-dot { min-width: 10px; min-height: 10px; border-radius: 999px; }
.key-name { font-size: 12px; }
.key-share { font-size: 12px; }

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
button.soft {
  border-radius: 999px; padding: 4px 16px; background-image: none; box-shadow: 0 1px 2px alpha(#1b2340, 0.06);
  background-color: alpha(white, 0.8); color: #1e2430; border: 1px solid alpha(#1e2430, 0.12);
}
button.soft:hover { background-color: white; }
button.soft:active { background-color: alpha(#1e2430, 0.06); }
window.ltt.dark button.soft { background-color: alpha(white, 0.08); color: #e9ecf2; border-color: alpha(white, 0.1); box-shadow: none; }
window.ltt.dark button.soft:hover { background-color: alpha(white, 0.14); }
button.soft.suggested-action, window.ltt.dark button.soft.suggested-action,
button.pill-action.suggested-action, window.ltt.dark button.pill-action.suggested-action {
  background-image: none;
  background-color: #3b7cf0; color: white; border-color: transparent;
}
button.soft.suggested-action:hover, window.ltt.dark button.soft.suggested-action:hover,
button.pill-action.suggested-action:hover { background-color: #2f6ad8; }
button.soft:disabled { opacity: 0.55; }
button.soft.flat { background-color: transparent; border-color: transparent; box-shadow: none; }
window.ltt switch { background-image: none; }
window.ltt switch:checked { background-color: #3b7cf0; }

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
            limit: Optional[float] = None, expanded: Optional[bool] = None) -> Gtk.Widget:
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
    if expanded is not None:  # a browser: its row opens the list of websites
        chevron = Gtk.Image.new_from_icon_name("pan-down-symbolic" if expanded else "pan-end-symbolic")
        chevron.add_css_class("chevron")
        chevron.add_css_class("muted")
        row.append(chevron)
        row.chevron = chevron
        tip = f"{total.app_name}: {format_duration(total.seconds)}. Click to see websites."
    else:  # keep the bars of all rows lined up
        spacer = Gtk.Box()
        spacer.set_size_request(16, -1)
        row.append(spacer)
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


def open_help(widget: Gtk.Widget, uri: str = WEBSITES_HELP) -> None:
    window = widget.get_root()
    if hasattr(Gtk, "UriLauncher"):
        Gtk.UriLauncher.new(uri).launch(window, None, None, None)
    else:
        Gtk.show_uri(window, uri, Gdk.CURRENT_TIME)


def extension_hint(browser_name: str) -> Gtk.Widget:
    box = Gtk.Box(spacing=12)
    box.add_css_class("hint")
    icon = Gtk.Image.new_from_icon_name("web-browser-symbolic")
    icon.set_pixel_size(22)
    box.append(icon)
    detail = _label(f"Add the Time Tracker extension to {browser_name} to see which "
                    "websites this time went to.", "muted")
    detail.set_wrap(True)
    detail.set_hexpand(True)
    box.append(detail)
    button = Gtk.Button(label="Show me how", valign=Gtk.Align.CENTER)
    button.add_css_class("soft")
    button.connect("clicked", lambda b: open_help(b))
    box.append(button)
    return box


class SitesList(Gtk.Box):
    """The websites under one browser row."""

    def __init__(self, browser_name: str, group: Optional[BrowserSites], show_all: bool, on_more):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.add_css_class("sites-under")
        if group is None or not group.sites:
            self.append(extension_hint(browser_name))
            return
        colors = assign_colors([x.site for x in group.sites])
        top = group.sites[0].seconds
        shown = group.sites if show_all else group.sites[:SITES_SHOWN]
        for item in shown:
            self.append(site_row(item.site, item.seconds, top, colors[item.site]))
        hidden = len(group.sites) - SITES_SHOWN
        if hidden > 0:
            label = "Show fewer websites" if show_all else f"Show {hidden} more website{'s' if hidden != 1 else ''}"
            more = Gtk.Button(label=label, halign=Gtk.Align.START)
            more.add_css_class("flat")
            more.add_css_class("more")
            more.connect("clicked", lambda *_: on_more(group.app_id))
            self.append(more)


class StackedBar(Gtk.Grid):
    """One rounded bar split into each app's share, in the app's color."""

    def __init__(self):
        super().__init__(column_homogeneous=True, hexpand=True)
        self.add_css_class("stack")
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.parts: list[tuple[str, str]] = []
        self.shares: dict[str, float] = {}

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
        self.parts = [(cls, name) for cls, width, name in parts if width > 0]
        self.shares = {}
        for t in kept:
            self.shares[t.app_name] = t.seconds / total
        if total:
            rest = total - sum(t.seconds for t in kept)
            if rest > 0:
                self.shares["Other apps"] = rest / total


class ColorKey(Gtk.FlowBox):
    """Names the color of each part of the stacked bar, in the same order."""

    def __init__(self):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, column_spacing=14, row_spacing=6,
                         max_children_per_line=4, min_children_per_line=2, homogeneous=False)
        self.add_css_class("color-key")
        self.set_can_target(False)

    def set_parts(self, parts: list[tuple[str, str]], shares: dict[str, float]) -> None:
        _clear(self)
        for cls, name in parts:
            item = Gtk.Box(spacing=6)
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("key-dot")
            dot.add_css_class(cls)
            item.append(dot)
            label = _label(name, "key-name", "ink")
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(16)
            item.append(label)
            share = shares.get(name)
            if share is not None:
                item.append(_label(f"{round(share * 100)}%", "key-share", "muted"))
            self.append(item)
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
        header = Gtk.HeaderBar(margin_top=20, margin_bottom=8, margin_start=20, margin_end=20)
        header.add_css_class("glass-header")

        # Left: one pill holding earlier / Today / later.
        self.nav_group = Gtk.Box()
        self.nav_group.add_css_class("pill-group")
        self.prev_btn = self._seg_button("go-previous-symbolic", "Earlier (Alt+Left)", lambda *_: self.move(-1))
        self.today_btn = Gtk.Button(label="Today", tooltip_text="Back to today (Alt+Home)")
        self.today_btn.add_css_class("seg-btn")
        self.today_btn.add_css_class("text")
        self.today_btn.connect("clicked", lambda *_: self.go_to(date.today()))
        self.next_btn = self._seg_button("go-next-symbolic", "Later (Alt+Right)", lambda *_: self.move(1))
        for widget in (self.prev_btn, self.today_btn, self.next_btn):
            self.nav_group.append(widget)
        header.pack_start(self.nav_group)

        # In Settings the left side is a Back button instead.
        self.back_btn = Gtk.Button(tooltip_text="Back to your time (Esc)")
        back_inner = Gtk.Box(spacing=6)
        back_inner.append(Gtk.Image.new_from_icon_name("go-previous-symbolic"))
        back_inner.append(Gtk.Label(label="Back"))
        self.back_btn.set_child(back_inner)
        self.back_btn.add_css_class("seg-btn")
        self.back_btn.add_css_class("text")
        self.back_btn.connect("clicked", lambda *_: self.close_settings())
        self.back_group = Gtk.Box(visible=False)
        self.back_group.add_css_class("pill-group")
        self.back_group.append(self.back_btn)
        header.pack_start(self.back_group)

        # Middle: Day / Week, or the page title in Settings.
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
        self.title_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.title_stack.add_named(switcher, "switcher")
        self.title_stack.add_named(_label("Settings", "page-title", "ink", xalign=0.5), "settings")
        header.set_title_widget(self.title_stack)

        # Right: light/dark and Settings, in one pill.
        right = Gtk.Box()
        right.add_css_class("pill-group")
        self.theme_btn = self._seg_button("weather-clear-night-symbolic", "Switch to dark mode",
                                          lambda *_: self.toggle_theme())
        self.settings_btn = self._seg_button("emblem-system-symbolic", "Settings (Ctrl+,)",
                                             lambda *_: self.open_settings())
        right.append(self.theme_btn)
        right.append(self.settings_btn)
        header.pack_end(right)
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
        self.color_key = ColorKey()
        for widget in (self.date_label, self.total_label, self.summary_label, self.stack_bar, self.color_key):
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

        self._popover: Optional[LimitPopover] = None
        self.expanded_browsers: set[str] = set()
        self.all_sites: set[str] = set()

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

        dashboard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        dashboard.append(scroller)
        dashboard.append(pill)
        self.settings_page = SettingsPage(self)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=220, vexpand=True)
        self.pages.add_named(dashboard, "dashboard")
        self.pages.add_named(self.settings_page, "settings")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(header)
        content.append(self.pages)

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
            Gtk.ShortcutTrigger.parse_string("<Control>comma"),
            Gtk.CallbackAction.new(lambda *_a: (self.open_settings(), True)[1])))
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("Escape"),
            Gtk.CallbackAction.new(lambda *_a: self.close_settings())))
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Alt>Home"),
            Gtk.CallbackAction.new(lambda *_a: self._shortcut_today())))
        self.add_controller(keys)

        self.refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)
        self.connect("close-request", self._on_close)

    @staticmethod
    def _seg_button(icon: str, tooltip: str, callback) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon, tooltip_text=tooltip)
        button.add_css_class("seg-btn")
        button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip.split(" (")[0]])
        button.connect("clicked", callback)
        return button

    # --- settings page --------------------------------------------------
    def open_settings(self) -> None:
        self.settings_page.reload()
        self.pages.set_visible_child_name("settings")
        self.title_stack.set_visible_child_name("settings")
        self.nav_group.set_visible(False)
        self.back_group.set_visible(True)
        self.settings_btn.set_sensitive(False)
        self.back_btn.grab_focus()

    def close_settings(self) -> bool:
        if self.pages.get_visible_child_name() != "settings":
            return False
        self.pages.set_visible_child_name("dashboard")
        self.title_stack.set_visible_child_name("switcher")
        self.back_group.set_visible(False)
        self.nav_group.set_visible(True)
        self.settings_btn.set_sensitive(True)
        # Give focus back to the gear button. Otherwise GTK moves it to the first
        # button it finds, Day, which then looks selected next to the real choice.
        self.settings_btn.grab_focus()
        self._shown_key = None  # limits may have changed
        self.refresh()
        return True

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
               tuple(sorted(self.all_sites)))
        if key == self._shown_key:
            return
        self._shown_key = key
        adjustment = self.scroller.get_vadjustment()
        position = adjustment.get_value()
        _clear(self.listbox)
        all_seconds = sum(t.seconds for t in totals)
        top = totals[0].seconds if totals else 0
        colors = assign_colors([t.app_id for t in totals])
        site_groups = {b.app_id: b for b in sites}
        for t in totals:
            limit = limits.get(t.app_id, (None, None))[1]
            row = Gtk.ListBoxRow(activatable=True)
            row.app_total = t
            is_browser = (t.app_id in site_groups
                          or browsers.browser_key_for_app(t.app_id, t.app_name) is not None)
            if is_browser:
                open_ = t.app_id in self.expanded_browsers
                inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                line = app_row(t, top, all_seconds, colors[t.app_id], limit, expanded=open_)
                inner.append(line)
                revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                        transition_duration=180, reveal_child=open_)
                revealer.set_child(SitesList(t.app_name, site_groups.get(t.app_id),
                                             t.app_id in self.all_sites, self._toggle_all_sites))
                inner.append(revealer)
                row.set_child(inner)
                row.revealer = revealer
                row.chevron = line.chevron
                # Only the browser's own line opens and closes the list, so
                # clicks on the websites under it don't fold it away.
                row.set_activatable(False)
                click = Gtk.GestureClick()
                click.connect("released", lambda *_a, r=row: self._toggle_browser(r))
                line.add_controller(click)
                line.set_cursor_from_name("pointer")
            else:
                row.set_child(app_row(t, top, all_seconds, colors[t.app_id], limit))
            self.listbox.append(row)
        # Same period: keep the scroll position. New period: start at the top.
        target = position if key[0] == getattr(self, "_last_days", None) else 0
        GLib.idle_add(lambda: (adjustment.set_value(target), GLib.SOURCE_REMOVE)[1])
        self._last_days = key[0]
        self.listbox.set_visible(bool(totals))
        self.empty_label.set_label(empty_text)
        self.empty_label.set_visible(not totals)
        self.total_label.set_label(format_duration(all_seconds) if totals else "0m")
        self.stack_bar.set_totals(totals, colors)
        self.color_key.set_parts(self.stack_bar.parts, self.stack_bar.shares)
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
    def _toggle_browser(self, row) -> None:
        """Show or hide a browser's websites under its row."""
        open_ = not row.revealer.get_reveal_child()
        row.revealer.set_reveal_child(open_)
        row.chevron.set_from_icon_name("pan-down-symbolic" if open_ else "pan-end-symbolic")
        if open_:
            self.expanded_browsers.add(row.app_total.app_id)
        else:
            self.expanded_browsers.discard(row.app_total.app_id)

    def _toggle_all_sites(self, app_id: str) -> None:
        if app_id in self.all_sites:
            self.all_sites.discard(app_id)
        else:
            self.all_sites.add(app_id)
        GLib.idle_add(self._refresh_idle)

    def _on_row_activated(self, _listbox, row):
        total: AppTotal = getattr(row, "app_total", None)
        if total is None:
            return
        if getattr(row, "revealer", None) is not None:
            self._toggle_browser(row)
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


class SettingsPage(Gtk.ScrolledWindow):
    """Tracking, appearance, daily limits, websites and updates."""

    def __init__(self, window: "Window"):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.window = window
        self.store = window.store
        self.app = window.app
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                            margin_top=6, margin_bottom=18, margin_start=18, margin_end=18)
        self.set_child(self.body)

        # Tracking
        tracking = self._section("Tracking")
        tracking.append(self._switch_row("Pause tracking", "Stop recording until you turn this off.",
                                         "app.pause"))
        tracking.append(self._switch_row("Start tracking at login",
                                         "Record your time from the moment you log in.", "app.autostart"))

        # Appearance
        appearance = self._section("Appearance")
        row = self._row("Style", "Light, dark, or the same as GNOME.")
        modes = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        modes.add_css_class("switcher")
        self.mode_buttons = {}
        first = None
        for key, label in (("light", "Light"), ("dark", "Dark"), ("", "System")):
            button = Gtk.ToggleButton(label=label, group=first)
            first = first or button
            button.connect("toggled", self._on_style, key)
            modes.append(button)
            self.mode_buttons[key] = button
        row.append(modes)
        appearance.append(row)

        # Daily limits
        self.limits_box = self._section("Daily limits")
        self.limits_intro = _label("Set how long you want to spend in an app each day. You get a "
                                   "reminder 5 minutes before the limit and when you reach it.",
                                   "muted", "section-intro")
        self.limits_intro.set_wrap(True)
        self.limits_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        # Websites
        websites = self._section("Websites")
        row = self._row("Browser extension",
                        "Add it to each browser to see time per website under that browser.")
        help_btn = Gtk.Button(label="Show me how", valign=Gtk.Align.CENTER)
        help_btn.add_css_class("soft")
        help_btn.connect("clicked", lambda b: open_help(b))
        row.append(help_btn)
        websites.append(row)

        # Updates and about
        updates = self._section("Updates")
        row = self._row(f"Time Tracker {__version__}", "")
        self.update_note = row.subtitle
        self.check_btn = Gtk.Button(label="Check for updates", valign=Gtk.Align.CENTER)
        self.check_btn.add_css_class("soft")
        self.check_btn.connect("clicked", self._on_update_button)
        self.update_mode = "check"  # check -> install (a new version is ready) -> busy
        row.append(self.check_btn)
        updates.append(row)
        row = self._row("Source code", "github.com/Sedki7/linux-time-tracker")
        gh = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        gh.add_css_class("soft")
        gh.connect("clicked", lambda b: open_help(b, "https://github.com/Sedki7/linux-time-tracker"))
        row.append(gh)
        updates.append(row)

    # --- building blocks ------------------------------------------------
    def _section(self, title: str) -> Gtk.Box:
        self.body.append(_label(title, "section-heading", "ink"))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("glass")
        card.add_css_class("settings-card")
        self.body.append(card)
        return card

    def _row(self, title: str, subtitle: str) -> Gtk.Box:
        row = Gtk.Box(spacing=12)
        row.add_css_class("settings-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                       valign=Gtk.Align.CENTER)
        text.append(_label(title, "row-title", "ink"))
        sub = _label(subtitle, "row-subtitle", "muted")
        sub.set_wrap(True)
        sub.set_visible(bool(subtitle))
        text.append(sub)
        row.append(text)
        row.subtitle = sub
        return row

    def _switch_row(self, title: str, subtitle: str, action: str) -> Gtk.Box:
        row = self._row(title, subtitle)
        switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        switch.set_action_name(action)
        row.append(switch)
        return row

    # --- behaviour --------------------------------------------------------
    def reload(self) -> None:
        saved = self.store.get_meta("theme", "") or ""
        self._loading = True
        self.mode_buttons.get(saved, self.mode_buttons[""]).set_active(True)
        self._loading = False
        self._fill_limits()
        info = self.app.last_update
        if info is not None and info.available and self.update_mode == "check":
            self._offer_update(info)

    def _on_style(self, button, key: str) -> None:
        if not button.get_active() or getattr(self, "_loading", False):
            return
        if key:
            self.store.set_meta("theme", key)
            self.window.apply_theme(key == "dark")
        else:
            self.window.follow_system()

    def _fill_limits(self) -> None:
        _clear(self.limits_box)
        self.limits_box.append(self.limits_intro)
        limits = self.store.limits()
        apps = self.store.known_apps(time.time() - 30 * 86400)
        known = {a for a, _ in apps}
        # Apps with a limit come first, then everything used in the last 30 days.
        rows = [(a, limits[a][0]) for a in limits if a not in known] + apps
        rows.sort(key=lambda r: (r[0] not in limits,))
        if not rows:
            self.limits_box.append(_label("Apps you use show up here.", "muted", "settings-row"))
            return
        today_t0, today_t1 = day_bounds(date.today())
        for app_id, name in rows:
            limit = limits.get(app_id, (None, None))[1]
            row = Gtk.Box(spacing=12)
            row.add_css_class("settings-row")
            icon = Gtk.Image.new_from_gicon(icon_for(app_id))
            icon.set_pixel_size(28)
            row.append(icon)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                           valign=Gtk.Align.CENTER)
            title = _label(name, "row-title", "ink")
            title.set_ellipsize(Pango.EllipsizeMode.END)
            text.append(title)
            used = self.store.app_seconds_between(app_id, today_t0, today_t1)
            if limit:
                note = f"{format_duration(limit)} a day, {format_duration(used)} used today"
                sub = _label(note, "row-subtitle", "over" if used >= limit else "muted")
            else:
                sub = _label("No limit", "row-subtitle", "muted")
            text.append(sub)
            row.append(text)
            button = Gtk.Button(label="Change" if limit else "Set limit", valign=Gtk.Align.CENTER)
            button.add_css_class("soft")
            button.connect("clicked", self._edit_limit, app_id, name, limit)
            row.append(button)
            self.limits_box.append(row)

    def _edit_limit(self, button, app_id: str, name: str, limit: Optional[float]) -> None:
        def save(seconds: int):
            self.store.set_limit(app_id, name, seconds)

        def remove():
            self.store.remove_limit(app_id)

        popover = LimitPopover(name, limit, save, remove)
        popover.set_parent(button)

        def closed(p):
            def later():
                p.unparent()
                self._fill_limits()
                return GLib.SOURCE_REMOVE
            GLib.idle_add(later)

        popover.connect("closed", closed)
        popover.popup()

    # --- updates --------------------------------------------------------
    def _on_update_button(self, *_):
        if self.update_mode == "install":
            self._install_update()
        elif self.update_mode == "check":
            self._check()

    def _check(self) -> None:
        self.check_btn.set_sensitive(False)
        self.update_note.set_label("Checking…")
        self.update_note.set_visible(True)

        def done(info):
            self.check_btn.set_sensitive(True)
            if info.available:
                self._offer_update(info)
            else:
                self.update_note.set_label(info.error or "You have the latest version.")

        self.app.check_updates(manual=False, callback=done)

    def _offer_update(self, info) -> None:
        n = info.behind
        changes = info.changes[:2]
        extra = f" and {n - len(changes)} more" if n > len(changes) else ""
        what = ("What's new: " + "; ".join(changes) + extra) if changes else \
            f"{n} change{'s' if n != 1 else ''} since your version."
        self.update_note.set_label(f"A new version is ready. {what}")
        self.update_note.set_visible(True)
        self.check_btn.set_label("Update now")
        self.check_btn.add_css_class("suggested-action")
        self.check_btn.set_sensitive(True)
        self.update_mode = "install"

    def _install_update(self) -> None:
        self.update_mode = "busy"
        self.check_btn.set_sensitive(False)
        self.check_btn.set_label("Updating…")
        self.update_note.set_label("Downloading and installing. This takes a few seconds.")
        self.window.update_card.set_visible(False)

        def work():
            ok, message = updater.apply()
            GLib.idle_add(self._install_done, ok, message)

        threading.Thread(target=work, daemon=True).start()

    def _install_done(self, ok: bool, message: str) -> bool:
        if ok:
            self.check_btn.set_label("Restarting…")
            self.update_note.set_label("Updated. Restarting Time Tracker with the new version…")
            GLib.timeout_add(1200, self.app.restart)
        else:
            self.update_note.set_label(f"The update didn't finish: {message}")
            self.check_btn.set_label("Try again")
            self.check_btn.set_sensitive(True)
            self.update_mode = "install"
        return GLib.SOURCE_REMOVE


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
        self.last_update: Optional["updater.UpdateInfo"] = None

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
        # Above the user's own gtk.css (which tools like accent-color and theme apps
        # write to ~/.config/gtk-4.0), so it can't squeeze the header against the
        # window edge or recolor the Day / Week switch.
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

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
    def check_updates(self, manual: bool, callback=None) -> None:
        if self._checking and callback is None:
            return
        self._checking = True

        def work():
            info = updater.check()
            GLib.idle_add(self._show_update, info, manual, callback)

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, info, manual: bool, callback=None) -> bool:
        self._checking = False
        self.last_update = info
        win = self.get_active_window()
        if win is not None:
            win.update_card.show_info(info, manual)
        if callback is not None:
            callback(info)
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
