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
    from .report import (
        daily_seconds,
        format_duration,
        sites_for_days,
        totals_for_day,
        totals_for_days,
        week_days,
    )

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

    sites = sites_for_days(store, days)
    limits = store.limits()
    if args.json:
        print(json.dumps({
            "days": [d.isoformat() for d in days],
            "apps": [{"app_id": t.app_id, "name": t.app_name, "seconds": round(t.seconds),
                      "daily_limit_seconds": round(limits[t.app_id][1]) if t.app_id in limits else None}
                     for t in totals],
            "daily_seconds": {d.isoformat(): round(s) for d, s in daily_seconds(store, days).items()},
            "sites": [{"browser_app_id": b.app_id, "browser": b.app_name,
                       "sites": [{"site": x.site, "seconds": round(x.seconds)} for x in b.sites]}
                      for b in sites],
        }, indent=2))
        return 0

    total = sum(t.seconds for t in totals)
    print(f"{title}: {format_duration(total)} tracked")
    width = max((len(t.app_name) for t in totals), default=0)
    for t in totals:
        share = t.seconds / total if total else 0
        bar = "#" * max(1, round(share * 30))
        note = ""
        if t.app_id in limits and not args.week:
            lim = limits[t.app_id][1]
            note = f"  (limit {format_duration(lim)}{', over' if t.seconds >= lim else ''})"
        print(f"  {t.app_name:<{width}}  {format_duration(t.seconds):>8}  {bar}{note}")
    if not totals:
        print("  Nothing recorded yet.")
    for browser in sites:
        print(f"\n{browser.app_name} websites:")
        w = max(len(x.site) for x in browser.sites)
        for x in browser.sites[: args.top]:
            print(f"  {x.site:<{w}}  {format_duration(x.seconds):>8}")
        if len(browser.sites) > args.top:
            print(f"  ...and {len(browser.sites) - args.top} more")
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


def _cmd_limit(args) -> int:
    from .db import Store
    from .limits import parse_duration
    from .report import format_duration

    store = Store(args.db or paths.default_db_path())
    if args.action == "list":
        limits = store.limits()
        if not limits:
            print("No daily limits set.")
        for app_id, (name, secs) in sorted(limits.items(), key=lambda kv: kv[1][0].lower()):
            print(f"  {name:<30} {format_duration(secs):>8}   ({app_id})")
        return 0
    if not args.app:
        print("Name the app, for example: linux-time-tracker limit set firefox 1h", file=sys.stderr)
        return 2
    import time as _time

    matches = [(a, n) for a, n in store.known_apps(_time.time() - 90 * 86400)
               if args.app.lower() in (a.lower(), n.lower()) or args.app.lower() in a.lower()
               or args.app.lower() in n.lower()]
    exact = [m for m in matches if args.app.lower() in (m[0].lower(), m[1].lower())]
    matches = exact or matches
    if args.action == "remove":
        targets = [a for a in store.limits() if a == args.app] or [a for a, _ in matches if a in store.limits()]
        if not targets:
            print(f"No limit found for {args.app}.", file=sys.stderr)
            return 1
        for a in targets:
            store.remove_limit(a)
        print("Limit removed.")
        return 0
    if len(matches) != 1:
        if not matches:
            print(f"No app matching {args.app!r} has been used in the last 90 days.", file=sys.stderr)
        else:
            print(f"{args.app!r} matches several apps; use one of these ids:", file=sys.stderr)
            for a, n in matches:
                print(f"  {a}  ({n})", file=sys.stderr)
        return 1
    if not args.duration:
        print("Give a duration, for example 1h30m or 45m.", file=sys.stderr)
        return 2
    seconds = parse_duration(args.duration)
    app_id, name = matches[0]
    store.set_limit(app_id, name, seconds)
    print(f"Daily limit for {name}: {format_duration(seconds)}")
    return 0


def _cmd_browser_setup(args) -> int:
    from . import browsers

    if args.remove:
        for path in browsers.remove_native_host():
            print(f"Removed {path}")
        return 0
    host = args.host
    if not host:
        print("Pass --host with the path of the native-host launcher (install.sh does this).",
              file=sys.stderr)
        return 2
    written = browsers.install_native_host(host)
    for path in written:
        print(f"Registered with {path.parent.parent}")
    if not written:
        print("No Firefox, Chrome, Chromium, Brave, Edge or Vivaldi profile found yet. "
              "Open your browser once, then run ./install.sh again.")
    return 0


def _cmd_update(args) -> int:
    from . import updater

    info = updater.check()
    if info.error:
        print(info.error, file=sys.stderr)
        return 1
    if not info.available:
        print(f"You have the latest version ({__version__}).")
        return 0
    print(f"{info.behind} new change{'s' if info.behind != 1 else ''}:")
    for line in info.changes:
        print(f"  - {line}")
    if args.check:
        return 0
    ok, message = updater.apply()
    print(message)
    return 0 if ok else 1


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
    r.add_argument("--top", type=int, default=10, help="websites to list per browser (default: 10)")

    sub.add_parser("status", help="show which backend works here and whether tracking runs")
    sub.add_parser("pause", help="pause tracking")
    sub.add_parser("resume", help="resume tracking")

    up = sub.add_parser("update", help="download and install a new version, if there is one")
    up.add_argument("--check", action="store_true", help="only say whether one is ready")

    lim = sub.add_parser("limit", help="daily time limits per app")
    lim.add_argument("action", choices=["set", "remove", "list"])
    lim.add_argument("app", nargs="?", help="app name or id, e.g. firefox")
    lim.add_argument("duration", nargs="?", help="e.g. 1h30m, 45m")

    sub.add_parser("native-host", help="(started by the browser extension)")
    bs = sub.add_parser("browser-setup", help="let the browser extension talk to the tracker")
    bs.add_argument("--host", help="absolute path of the native-host launcher")
    bs.add_argument("--remove", action="store_true")

    a = sub.add_parser("autostart", help="start tracking when you log in")
    a.add_argument("action", choices=["enable", "disable", "status"])
    return p


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["native-host"]:
        # Browsers add their own arguments (the extension's origin); ignore them.
        from .browsers import run_native_host

        return run_native_host()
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
        "limit": _cmd_limit,
        "update": _cmd_update,
        "browser-setup": _cmd_browser_setup,
        "pause": lambda a: _cmd_pause(a, "1"),
        "resume": lambda a: _cmd_pause(a, "0"),
    }
    return handlers[cmd](args)


if __name__ == "__main__":
    sys.exit(main())
