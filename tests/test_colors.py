import re

from linux_time_tracker.colors import PALETTE, assign_colors, color_for, color_index, share_columns


def test_colors_are_stable_hex():
    assert color_for("firefox.desktop") == color_for("firefox.desktop")
    assert re.fullmatch(r"#[0-9a-f]{6}", color_for("code.desktop"))
    assert 0 <= color_index("anything") < len(PALETTE)


def test_share_columns_add_up_and_merge_small_apps():
    cells = share_columns([600, 300, 90, 5, 5])
    assert sum(cells) == 100
    assert len(cells) == 4  # three kept apps + the merged rest
    assert cells[0] == 60 and cells[1] == 30 and cells[2] == 9 and cells[3] == 1


def test_share_columns_empty():
    assert share_columns([]) == [0]
    assert share_columns([0, 0]) == [0, 0, 0]


def test_assign_colors_avoids_clashes_on_screen():
    apps = [f"app{i}.desktop" for i in range(10)]
    colors = assign_colors(apps)
    assert len(set(colors.values())) == 10
    # The most-used app always keeps its own stable color.
    assert colors[apps[0]] == color_index(apps[0])
