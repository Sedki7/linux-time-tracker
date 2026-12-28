from datetime import date, datetime, timedelta

from linux_time_tracker.db import Session, Store
from linux_time_tracker.report import (
    app_totals,
    daily_seconds,
    day_bounds,
    format_duration,
    totals_for_day,
    totals_for_days,
    week_days,
)


def ts(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute).astimezone().timestamp()


D = date(2026, 12, 23)


def test_app_totals_sorted_and_summed():
    sessions = [
        Session("a", "Alpha", 0, 100),
        Session("b", "Beta", 100, 400),
        Session("a", "Alpha", 400, 500),
    ]
    totals = app_totals(sessions, 0, 1000)
    assert [(t.app_id, t.seconds) for t in totals] == [("b", 300), ("a", 200)]


def test_latest_name_wins():
    sessions = [Session("a", "Old name", 0, 10), Session("a", "New name", 20, 30)]
    assert app_totals(sessions, 0, 100)[0].app_name == "New name"


def test_session_across_midnight_is_split_between_days():
    store = Store(":memory:")
    store.add_sessions([Session("a", "Alpha", ts(D, 23, 30), ts(D + timedelta(days=1), 0, 45))])
    assert totals_for_day(store, D)[0].seconds == 30 * 60
    assert totals_for_day(store, D + timedelta(days=1))[0].seconds == 45 * 60
    per_day = daily_seconds(store, [D, D + timedelta(days=1)])
    assert per_day == {D: 1800, D + timedelta(days=1): 2700}


def test_totals_for_days_covers_whole_range():
    store = Store(":memory:")
    store.add_sessions([
        Session("a", "Alpha", ts(D, 9), ts(D, 10)),
        Session("a", "Alpha", ts(D + timedelta(days=2), 9), ts(D + timedelta(days=2), 9, 30)),
        Session("b", "Beta", ts(D + timedelta(days=9), 9), ts(D + timedelta(days=9), 10)),
    ])
    totals = totals_for_days(store, [D + timedelta(days=i) for i in range(3)])
    assert [(t.app_id, t.seconds) for t in totals] == [("a", 5400)]


def test_week_days_starts_on_monday():
    days = week_days(date(2026, 12, 25))  # a Friday
    assert days[0] == date(2026, 12, 21) and days[-1] == date(2026, 12, 27)
    assert len(days) == 7


def test_day_bounds_are_local_midnights():
    t0, t1 = day_bounds(D)
    assert datetime.fromtimestamp(t0).hour == 0
    assert datetime.fromtimestamp(t1).date() == D + timedelta(days=1)


def test_format_duration():
    assert format_duration(42) == "42s"
    assert format_duration(60 * 12 + 10) == "12m"
    assert format_duration(3600 * 2 + 60 * 5) == "2h 05m"


def test_site_totals_group_by_browser():
    from linux_time_tracker.report import site_totals

    sessions = [
        Session("ff", "Firefox", 0, 100, "github.com"),
        Session("ff", "Firefox", 100, 160, "youtube.com"),
        Session("ff", "Firefox", 160, 200, "github.com"),
        Session("ff", "Firefox", 200, 260, None),  # new tab page: not a website
        Session("gc", "Google Chrome", 0, 30, "figma.com"),
        Session("code", "Code", 0, 500, None),
    ]
    groups = site_totals(sessions, 0, 1000)
    assert [g.app_id for g in groups] == ["ff", "gc"]
    assert groups[0].seconds == 200
    assert [(x.site, x.seconds) for x in groups[0].sites] == [("github.com", 140), ("youtube.com", 60)]


def test_old_database_gets_site_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE sessions (id INTEGER PRIMARY KEY, app_id TEXT NOT NULL, "
                       "app_name TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL);"
                       "INSERT INTO sessions(app_id, app_name, start, end) VALUES ('a', 'A', 0, 10);")
    conn.commit()
    conn.close()
    store = Store(path)
    assert store.sessions_between(0, 100) == [Session("a", "A", 0, 10, None)]


def test_week_heading():
    from linux_time_tracker.report import week_heading

    today = date(2026, 12, 28)
    assert week_heading(week_days(today), today) == "This week (week 53), 28 Dec 2026 to 3 Jan 2027"
    assert week_heading(week_days(date(2026, 12, 21)), today) == "Last week (week 52), 21 to 27 Dec"
    assert week_heading(week_days(date(2026, 11, 30)), today) == "Week 49, 30 Nov to 6 Dec"
    assert week_heading(week_days(date(2025, 6, 4)), today) == "Week 23, 2 to 8 Jun 2025"
