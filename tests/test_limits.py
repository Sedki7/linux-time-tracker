import pytest

from linux_time_tracker.db import Session, Store
from linux_time_tracker.limits import next_reminder, parse_duration


def test_parse_duration():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("1h 30m") == 5400
    assert parse_duration("45m") == 2700
    assert parse_duration("45min") == 2700
    assert parse_duration("2h") == 7200
    assert parse_duration("90") == 5400
    with pytest.raises(ValueError):
        parse_duration("soon")


def test_reminder_stages():
    limit = 3600
    assert next_reminder("Discord", 1000, limit, None, 0, now=0) is None
    warn = next_reminder("Discord", 3360, limit, None, 0, now=0)
    assert warn.stage == "warn" and "4m left" in warn.title
    assert next_reminder("Discord", 3400, limit, "warn", 0, now=10) is None
    reached = next_reminder("Discord", 3600, limit, "warn", 0, now=20)
    assert reached.stage == "reached"
    assert next_reminder("Discord", 3700, limit, "reached", 20, now=120) is None
    over = next_reminder("Discord", 4300, limit, "reached", 20, now=20 + 600)
    assert over.stage == "over" and "11m over" in over.body


def test_short_limits_skip_the_early_warning():
    assert next_reminder("Game", 500, 600, None, 0, now=0) is None
    assert next_reminder("Game", 600, 600, None, 0, now=0).stage == "reached"


def test_limits_storage_and_app_seconds():
    store = Store(":memory:")
    store.set_limit("a.desktop", "Alpha", 1800)
    store.set_limit("a.desktop", "Alpha", 2700)
    assert store.limits() == {"a.desktop": ("Alpha", 2700)}
    store.add_sessions([Session("a.desktop", "Alpha", 0, 100), Session("a.desktop", "Alpha", 150, 300),
                        Session("b.desktop", "Beta", 0, 500)])
    assert store.app_seconds_between("a.desktop", 50, 200) == 100
    store.remove_limit("a.desktop")
    assert store.limits() == {}
