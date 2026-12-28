"""Aggregation of stored sessions into per-app and per-day totals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable

from .db import Session, Store


@dataclass(frozen=True)
class AppTotal:
    app_id: str
    app_name: str
    seconds: float


def day_bounds(day: date) -> tuple[float, float]:
    """Unix timestamps for local midnight at the start and end of ``day``."""
    start = datetime.combine(day, time.min).astimezone()
    end = datetime.combine(day + timedelta(days=1), time.min).astimezone()
    return start.timestamp(), end.timestamp()


def week_days(any_day: date, week_start: int = 0) -> list[date]:
    """The 7 days of the week containing ``any_day`` (Monday first by default)."""
    offset = (any_day.weekday() - week_start) % 7
    first = any_day - timedelta(days=offset)
    return [first + timedelta(days=i) for i in range(7)]


def week_heading(days: list[date], today: date) -> str:
    """'This week (week 53), 28 Dec to 3 Jan 2027' or 'Week 51, 14 to 20 Dec'."""
    first, last = days[0], days[-1]
    number = first.isocalendar()[1]
    if first <= today <= last:
        label = f"This week (week {number})"
    elif first <= today - timedelta(days=7) <= last:
        label = f"Last week (week {number})"
    else:
        label = f"Week {number}"
    if first.year != last.year:
        span = f"{first.day} {first.strftime('%b %Y')} to {last.day} {last.strftime('%b %Y')}"
    else:
        if first.month == last.month:
            span = f"{first.day} to {last.day} {last.strftime('%b')}"
        else:
            span = f"{first.day} {first.strftime('%b')} to {last.day} {last.strftime('%b')}"
        if first.year != today.year:
            span += f" {first.year}"
    return f"{label}, {span}"


def clip(session: Session, t0: float, t1: float) -> float:
    return max(0.0, min(session.end, t1) - max(session.start, t0))


def app_totals(sessions: Iterable[Session], t0: float, t1: float) -> list[AppTotal]:
    """Seconds per app inside [t0, t1), largest first.

    The display name is taken from the app's latest session, so a renamed app
    shows its current name.
    """
    seconds: dict[str, float] = {}
    names: dict[str, tuple[float, str]] = {}
    for s in sessions:
        part = clip(s, t0, t1)
        if part <= 0:
            continue
        seconds[s.app_id] = seconds.get(s.app_id, 0.0) + part
        if s.app_id not in names or s.start >= names[s.app_id][0]:
            names[s.app_id] = (s.start, s.app_name)
    totals = [AppTotal(app, names[app][1], secs) for app, secs in seconds.items()]
    totals.sort(key=lambda t: (-t.seconds, t.app_name.lower()))
    return totals


def totals_for_day(store: Store, day: date) -> list[AppTotal]:
    t0, t1 = day_bounds(day)
    return app_totals(store.sessions_between(t0, t1), t0, t1)


def totals_for_days(store: Store, days: list[date]) -> list[AppTotal]:
    t0, _ = day_bounds(min(days))
    _, t1 = day_bounds(max(days))
    return app_totals(store.sessions_between(t0, t1), t0, t1)


def daily_seconds(store: Store, days: list[date]) -> dict[date, float]:
    """Total tracked seconds for each day."""
    t0, _ = day_bounds(min(days))
    _, t1 = day_bounds(max(days))
    sessions = store.sessions_between(t0, t1)
    out = {}
    for day in days:
        d0, d1 = day_bounds(day)
        out[day] = sum(clip(s, d0, d1) for s in sessions)
    return out


@dataclass(frozen=True)
class SiteTotal:
    site: str
    seconds: float


@dataclass(frozen=True)
class BrowserSites:
    app_id: str
    app_name: str
    seconds: float  # time on websites in this browser
    sites: list[SiteTotal]


def site_totals(sessions: Iterable[Session], t0: float, t1: float) -> list[BrowserSites]:
    """Time per website inside [t0, t1), grouped by browser, busiest first."""
    per: dict[str, dict[str, float]] = {}
    names: dict[str, tuple[float, str]] = {}
    for s in sessions:
        if not s.site:
            continue
        part = clip(s, t0, t1)
        if part <= 0:
            continue
        per.setdefault(s.app_id, {})
        per[s.app_id][s.site] = per[s.app_id].get(s.site, 0.0) + part
        if s.app_id not in names or s.start >= names[s.app_id][0]:
            names[s.app_id] = (s.start, s.app_name)
    out = []
    for app_id, sites in per.items():
        items = sorted((SiteTotal(k, v) for k, v in sites.items()), key=lambda x: (-x.seconds, x.site))
        out.append(BrowserSites(app_id, names[app_id][1], sum(sites.values()), items))
    out.sort(key=lambda b: -b.seconds)
    return out


def sites_for_days(store: Store, days: list[date]) -> list[BrowserSites]:
    t0, _ = day_bounds(min(days))
    _, t1 = day_bounds(max(days))
    return site_totals(store.sessions_between(t0, t1), t0, t1)


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"
