from linux_time_tracker.db import Store
from linux_time_tracker.tracker import Observation, Sample, Tracker

FIREFOX = Sample("firefox.desktop", "Firefox")
CODE = Sample("code.desktop", "Visual Studio Code")


def make(idle=300, max_gap=30):
    store = Store(":memory:")
    return store, Tracker(store, idle_threshold=idle, max_gap=max_gap)


def spans(store):
    return [(s.app_id, s.start, s.end) for s in store.sessions_between(0, 1e12)]


def test_one_app_extends_single_session():
    store, t = make()
    for now in range(100, 131, 5):
        t.tick(now, Observation(FIREFOX))
    assert spans(store) == [("firefox.desktop", 100, 130)]


def test_switch_starts_new_session_without_gap():
    store, t = make()
    for now in (0, 5, 10):
        t.tick(now, Observation(FIREFOX))
    for now in (15, 20):
        t.tick(now, Observation(CODE))
    assert spans(store) == [("firefox.desktop", 0, 10), ("code.desktop", 10, 20)]


def test_idle_trims_time_back_to_last_input():
    store, t = make(idle=60)
    for now in range(0, 121, 5):
        idle = max(0, now - 50)  # last input at t=50
        t.tick(now, Observation(FIREFOX, idle_seconds=idle))
    # Idle crossed 60s at t=110, so the session ends at 110 - 60 = 50.
    assert spans(store) == [("firefox.desktop", 0, 50)]
    assert t.current is None


def test_back_from_idle_starts_fresh():
    store, t = make(idle=60)
    t.tick(0, Observation(FIREFOX))
    t.tick(5, Observation(FIREFOX))
    t.tick(200, Observation(FIREFOX, idle_seconds=195))
    t.tick(205, Observation(FIREFOX))
    t.tick(210, Observation(FIREFOX))
    assert spans(store) == [("firefox.desktop", 0, 5), ("firefox.desktop", 205, 210)]


def test_lock_screen_stops_counting():
    store, t = make()
    t.tick(0, Observation(CODE))
    t.tick(5, Observation(CODE))
    t.tick(10, Observation(CODE, locked=True))
    t.tick(15, Observation(CODE, locked=True))
    assert spans(store) == [("code.desktop", 0, 5)]


def test_sleep_gap_is_not_counted():
    store, t = make(max_gap=30)
    t.tick(0, Observation(CODE))
    t.tick(5, Observation(CODE))
    t.tick(3605, Observation(CODE))  # laptop was suspended for an hour
    t.tick(3610, Observation(CODE))
    assert spans(store) == [("code.desktop", 0, 5), ("code.desktop", 3605, 3610)]


def test_clock_going_backwards_starts_new_session():
    store, t = make()
    t.tick(100, Observation(CODE))
    t.tick(105, Observation(CODE))
    t.tick(50, Observation(CODE))
    t.tick(55, Observation(CODE))
    assert spans(store) == [("code.desktop", 50, 55), ("code.desktop", 100, 105)]


def test_single_heartbeat_sessions_are_dropped():
    store, t = make()
    t.tick(0, Observation(CODE))
    t.tick(5, Observation(None))
    assert spans(store) == []


def test_close_keeps_finished_session():
    store, t = make()
    t.tick(0, Observation(CODE))
    t.tick(5, Observation(CODE))
    t.close()
    assert spans(store) == [("code.desktop", 0, 5)]


def test_changing_tab_site_starts_new_session_in_same_app():
    store, t = make()
    gh = Sample("firefox.desktop", "Firefox", "github.com")
    yt = Sample("firefox.desktop", "Firefox", "youtube.com")
    for now in (0, 5, 10):
        t.tick(now, Observation(gh))
    for now in (15, 20):
        t.tick(now, Observation(yt))
    rows = [(s.site, s.start, s.end) for s in store.sessions_between(0, 100)]
    assert rows == [("github.com", 0, 10), ("youtube.com", 10, 20)]
