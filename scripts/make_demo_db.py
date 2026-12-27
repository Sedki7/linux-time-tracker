"""Fill a separate database with a week of made-up usage, for screenshots.

    python3 scripts/make_demo_db.py /tmp/demo.db
    linux-time-tracker --db /tmp/demo.db gui
"""

import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from linux_time_tracker.db import Session, Store  # noqa: E402
from linux_time_tracker.report import week_days  # noqa: E402

APPS = [
    ("code.desktop", "Visual Studio Code", 3.0),
    ("firefox_firefox.desktop", "Firefox", 2.2),
    ("org.gnome.Terminal.desktop", "Terminal", 1.2),
    ("org.gnome.Nautilus.desktop", "Files", 0.4),
    ("spotify_spotify.desktop", "Spotify", 0.3),
    ("org.gnome.TextEditor.desktop", "Text Editor", 0.3),
    ("discord_discord.desktop", "Discord", 0.5),
    ("google-chrome.desktop", "Google Chrome", 0.6),
]


SITES = {
    "firefox_firefox.desktop": [("github.com", 4), ("stackoverflow.com", 3), ("youtube.com", 3),
                                ("docs.python.org", 2), ("mail.google.com", 2), ("reddit.com", 1),
                                ("linkedin.com", 1), ("news.ycombinator.com", 1)],
    "google-chrome.desktop": [("figma.com", 3), ("meet.google.com", 2), ("notion.so", 1)],
}


def main(path: str) -> None:
    store = Store(path)
    store.set_meta("paused", "1")  # don't let a tracker write real data into the demo
    rng = random.Random(7)
    today = date.today()
    sessions = []
    for day in week_days(today):
        if day > today:
            break
        t = datetime(day.year, day.month, day.day, 9).timestamp()
        end_of_day = t + rng.uniform(5, 9) * 3600
        weights = [w for _, _, w in APPS]
        while t < end_of_day:
            app_id, name, _ = rng.choices(APPS, weights)[0]
            length = rng.uniform(2, 25) * 60
            site = None
            if app_id in SITES:
                options = SITES[app_id]
                site = rng.choices([o[0] for o in options], [o[1] for o in options])[0]
            sessions.append(Session(app_id, name, t, t + length, site))
            t += length + rng.uniform(0, 3) * 60
    store.add_sessions(sessions)
    store.set_limit("discord_discord.desktop", "Discord", 30 * 60)
    store.set_limit("firefox_firefox.desktop", "Firefox", 2 * 3600)
    print(f"wrote {len(sessions)} sessions to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/linux-time-tracker-demo.db")
