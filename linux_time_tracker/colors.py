"""A stable color for each app, used for its bar and for the glow behind the window."""

from __future__ import annotations

import hashlib

# Ten hues that stay readable behind frosted glass in light and dark mode, and far
# enough apart that the color key under the day bar can tell every app apart.
PALETTE = [
    "#5b8def",  # blue
    "#9b6cf2",  # violet
    "#ec6a9c",  # pink
    "#f2994a",  # orange
    "#36b37e",  # green
    "#14b8c4",  # teal
    "#e5b931",  # gold
    "#ef5d5d",  # red
    "#a47b5f",  # brown
    "#97c23c",  # lime
]


def color_index(app_id: str) -> int:
    """The same app always gets the same color, on every day and every run."""
    digest = hashlib.md5(app_id.encode("utf-8")).digest()
    return digest[0] % len(PALETTE)


def color_for(app_id: str) -> str:
    return PALETTE[color_index(app_id)]


def share_columns(seconds: list[float], columns: int = 100, min_share: float = 0.02) -> list[int]:
    """Split ``columns`` grid cells between values for a stacked bar.

    Values under ``min_share`` of the total are merged into one last cell group
    ("everything else"). Returns the cell count per kept value, plus the count
    for the merged rest as the final item (0 if nothing was merged).
    """
    total = sum(seconds)
    if total <= 0:
        return [0] * len(seconds) + [0]
    kept = [s for s in seconds if s / total >= min_share]
    rest = total - sum(kept)
    shares = [s / total for s in kept] + [rest / total]
    cells = [max(1, round(share * columns)) if share > 0 else 0 for share in shares]
    # Make the cells add up exactly, adjusting the largest group.
    diff = columns - sum(cells)
    if cells:
        biggest = max(range(len(cells)), key=lambda i: cells[i])
        cells[biggest] += diff
    return cells


def assign_colors(app_ids: list[str]) -> dict[str, int]:
    """Palette index for each app, most-used first.

    Each app keeps its own stable color unless an app above it in the list
    already has that color; then it takes the next free one, so the apps on
    screen never share a color (up to the palette size).
    """
    taken: set[int] = set()
    out: dict[str, int] = {}
    for app_id in app_ids:
        idx = color_index(app_id)
        if len(taken) < len(PALETTE):
            while idx in taken:
                idx = (idx + 1) % len(PALETTE)
        taken.add(idx)
        out[app_id] = idx
    return out
