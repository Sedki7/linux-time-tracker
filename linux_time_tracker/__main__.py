"""Command line entry point: ``linux-time-tracker [gui|daemon|report|status|autostart]``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta

from . import __version__, autostart, paths
from .daemon import DEFAULT_INTERVAL, is_running
from .tracker import DEFAULT_IDLE_THRESHOLD


def _cmd_daemon(args) -> int:
    from . import daemon

    return daemon.main(args.interval, args.idle_threshold, args.db)


def _cmd_gui(args) -> int:
    from . import gui

    return gui.main(args.db)


def _cmd_report(args) -> int:
    from .db import Store
    from .report import daily_seconds, format_duration, totals_for_day, totals_for_days, week_days

    store = Store(args.db or paths.default_db_path())
    day = date.fromisoformat(args.date) if args.date else date.today()
    if args.week:
        days = week_days(day)
        totals = totals_for_days(store, days)
        title = f"Week of {days[0].isoformat()}"
    else:
        days = [day]
        totals = totals_for_day(store, day)
        title = day.isoformat()

    if args.json:
        print(json.dumps({
            "days": [d.isoformat() for d in days],
            "apps": [{"app_id": t.app_id, "name": t.app_name, "seconds": round(t.seconds)} for t in totals],
            "daily_seconds": {d.isoformat(): round(s) for d, s in daily_seconds(store, days).items()},
        }, indent=2))
        return 0

    total = sum(t.seconds for t in totals)
    print(f"{title}: {format_duration(total)} tracked")
    width = max((len(t.app_name) for t in totals), default=0)
    for t in totals:
        share = t.seconds / total if total else 0
        bar = "#" * max(1, round(share * 30))
        print(f"  {t.app_name:<{width}}  {format_duration(t.seconds):>8}  {bar}")
    if not totals:
        print("  Nothing recorded yet.")
    return 0


def _cmd_status(args) -> int:
    from .backends import detect_backend
    from .db import Store

    backend, why = detect_backend()
    print(f"Backend: {backend.description if backend else 'none'} ({why})")
    print(f"Tracker running: {'yes' if is_running() else 'no'}")
    print(f"Start at login: {'yes' if autostart.is_enabled() else 'no'}")
    from pathlib import Path

    db_path = Path(args.db) if args.db else paths.default_db_path()
    print(f"Database: {db_path}")
    if backend is not None:
        try:
            obs = backend.observe()
            app = obs.sample.app_name if obs.sample else "nothing"
            print(f"Focused now: {app} (idle {obs.idle_seconds:.0f}s, locked: {obs.locked})")
        except Exception as exc:
            print(f"Could not read the focused app: {exc}")
    if db_path.exists():
        store = Store(db_path)
        print(f"Paused: {'yes' if store.get_meta('paused') == '1' else 'no'}")
    return 0


def _cmd_autostart(args) -> int:
    if args.action == "enable":
        print(f"Enabled: {autostart.enable()}")
    elif args.action == "disable":
        autostart.disable()
        print("Disabled")
    else:
        print("enabled" if autostart.is_enabled() else "disabled")
    return 0


def _cmd_pause(args, value: str) -> int:
    from .db import Store

    Store(args.db or paths.default_db_path()).set_meta("paused", value)
    print("Tracking paused" if value == "1" else "Tracking resumed")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="linux-time-tracker",
                                description="Track how long you spend in each app.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--db", help="path to the usage database (default: %(default)s)",
                   default=None)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("gui", help="open the dashboard (default)")

    d = sub.add_parser("daemon", help="run the background tracker")
    d.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                   help="seconds between checks (default: %(default)s)")
    d.add_argument("--idle-threshold", type=float, default=DEFAULT_IDLE_THRESHOLD,
                   help="seconds without input before time stops counting (default: %(default)s)")

    r = sub.add_parser("report", help="print time per app")
    r.add_argument("--date", help="YYYY-MM-DD (default: today)")
    r.add_argument("--yesterday", action="store_true")
    r.add_argument("--week", action="store_true", help="the whole week containing the date")
    r.add_argument("--json", action="store_true")

    sub.add_parser("status", help="show which backend works here and whether tracking runs")
    sub.add_parser("pause", help="pause tracking")
    sub.add_parser("resume", help="resume tracking")

    a = sub.add_parser("autostart", help="start tracking when you log in")
    a.add_argument("action", choices=["enable", "disable", "status"])
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cmd = args.command or "gui"
    if cmd == "report" and args.yesterday:
        args.date = (date.today() - timedelta(days=1)).isoformat()
    handlers = {
        "gui": _cmd_gui,
        "daemon": _cmd_daemon,
        "report": _cmd_report,
        "status": _cmd_status,
        "autostart": _cmd_autostart,
        "pause": lambda a: _cmd_pause(a, "1"),
        "resume": lambda a: _cmd_pause(a, "0"),
    }
    return handlers[cmd](args)


if __name__ == "__main__":
    sys.exit(main())
