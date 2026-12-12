import xml.etree.ElementTree as ET

import pytest

from residue_painter.dataset import Dataset
from residue_painter.legend import KeyState, LegendSettings, svg_text, title_position
from residue_painter.mapping import SizeChannel, _size_mapping
from residue_painter.palettes import Palette
from residue_painter.size_key import (MIN_DIAMETER, NEUTRAL_FILL, SizeRow, anchor_position, layout_rows,
                                      radius_at, row_from_dict, size_range, size_row, summary_text)

BWR = Palette("bwr", [(0.0, "#0000ff"), (0.5, "#ffffff"), (1.0, "#ff0000")])


def _dataset(lo=0.5, hi=3.2, **kw):
    return Dataset(name="rmsf", attr_name="rp_rmsf", values={("A", 1): lo, ("A", 2): hi}, **kw)


def _width(text):
    return 10.0 * len(text)


def test_size_range_linear_magnitude_and_flat():
    assert size_range(_dataset(), "linear") == (0.5, 3.2)
    assert size_range(_dataset(-4.0, 2.0), "magnitude") == (0.0, 4.0)
    assert size_range(_dataset(2.0, 2.0), "linear") == (1.5, 2.5)
    assert size_range(_dataset(0.0, 0.0), "magnitude") == (0.0, 1.0)


def test_size_mapping_uses_the_same_range():
    ds = _dataset(-4.0, 2.0)
    assert _size_mapping(ds, SizeChannel(mode="magnitude")) == ("rp_rmsf_abs", 0.0, 4.0)
    assert _size_mapping(ds, SizeChannel()) == ("rp_rmsf", -4.0, 2.0)


def test_radius_is_linear_and_clamped():
    assert radius_at(0.5, 0.5, 3.2, 0.1, 2.0) == pytest.approx(0.1)
    assert radius_at(1.85, 0.5, 3.2, 0.1, 2.0) == pytest.approx(1.05)
    assert radius_at(3.2, 0.5, 3.2, 0.1, 2.0) == pytest.approx(2.0)
    assert radius_at(9.0, 0.5, 3.2, 0.1, 2.0) == pytest.approx(2.0)
    assert radius_at(-9.0, 0.5, 3.2, 0.1, 2.0) == pytest.approx(0.1)


def test_size_row_values_labels_and_palette():
    row = size_row("worm", _dataset(0.0, 4.0), SizeChannel(min_size=0.1, max_size=2.1),
                   LegendSettings(num_labels=5), BWR)
    assert row.title == "Worm: rmsf"
    assert row.labels == ["0", "1", "2", "3", "4"]
    assert row.radii == pytest.approx([0.1, 0.6, 1.1, 1.6, 2.1])
    assert row.fills[0] == "#0000ff" and row.fills[2] == "#ffffff" and row.fills[-1] == "#ff0000"
    assert row.mapping == [(0.0, 0.1), (4.0, 2.1)]


def test_size_row_is_grey_without_palette_or_in_magnitude_mode():
    ds = _dataset(-4.0, 2.0)
    plain = size_row("atoms", ds, SizeChannel(), LegendSettings(num_labels=3))
    assert plain.fills == [NEUTRAL_FILL] * 3 and plain.title == "Atoms: rmsf"
    mag = size_row("worm", ds, SizeChannel(mode="magnitude"), LegendSettings(num_labels=3), BWR)
    assert mag.fills == [NEUTRAL_FILL] * 3
    assert mag.title == "Worm: |rmsf|"
    assert mag.labels == ["0", "2", "4"]


def test_row_survives_a_session_round_trip():
    from dataclasses import asdict
    row = size_row("worm", _dataset(), SizeChannel(), LegendSettings(), BWR)
    d = asdict(row)
    d["mapping"] = [list(p) for p in d["mapping"]]      # as a session may give it back
    d["future_field"] = 1
    assert row_from_dict(d) == row


def test_layout_circle_sizes_follow_the_scale():
    row = SizeRow("Worm: x", [0, 1], ["0", "1"], [0.5, 2.0], ["#000000", "#ffffff"])
    small = layout_rows([row], px_per_angstrom=10, font_size=20, text_width=_width)
    big = layout_rows([row], px_per_angstrom=20, font_size=20, text_width=_width)
    assert [c.d for c in small.circles] == [10, 40]
    assert [c.d for c in big.circles] == [20, 80]
    assert big.height > small.height
    # The circles share a center line, and each label is centered under its circle.
    assert small.circles[0].cy == small.circles[1].cy
    labels = [t for t in small.texts if t.anchor == "middle"]
    assert [t.x for t in labels] == [c.cx for c in small.circles]
    assert small.px_per_angstrom == 10


def test_layout_tiny_circles_still_show_and_columns_fit_labels():
    row = SizeRow("t", [0, 1], ["long label", "1"], [0.001, 0.001], ["#000000"] * 2)
    lay = layout_rows([row], px_per_angstrom=1, font_size=10, text_width=_width)
    assert all(c.d == MIN_DIAMETER for c in lay.circles)
    # The first column is as wide as its 100-pixel label.
    assert lay.circles[0].cx == pytest.approx(50)
    assert lay.width >= 100


def test_layout_stacks_rows_top_to_bottom():
    a = SizeRow("Atoms: x", [0], ["0"], [1.0], ["#000000"])
    w = SizeRow("Worm: x", [0], ["0"], [1.0], ["#000000"])
    lay = layout_rows([a, w], px_per_angstrom=10, font_size=20, text_width=_width)
    titles = [t for t in lay.texts if t.anchor == "start"]
    assert [t.text for t in titles] == ["Atoms: x", "Worm: x"]
    assert titles[0].y < titles[1].y < lay.height
    assert lay.circles[0].cy < lay.circles[1].cy


def _state(**kw):
    entries = [("#0000ff", "-1"), ("#ffffff", None), ("#ff0000", "1")]
    return KeyState(**{"pos": (0.1, 0.1), "size": (0.4, 0.05), "window": (1000, 800), "entries": entries, **kw})


def test_anchor_sits_above_the_title_of_a_horizontal_key():
    state = _state()
    x, y = anchor_position(state, LegendSettings(font_size=24), state.window)
    tx, ty = title_position(state)
    assert x == pytest.approx(tx)
    assert y > ty


def test_anchor_sits_right_of_a_vertical_key_and_its_labels():
    vertical = _state(size=(0.04, 0.4))
    x_right, y = anchor_position(vertical, LegendSettings(), vertical.window)
    x_left, _ = anchor_position(_state(size=(0.04, 0.4), label_side="left/top"), LegendSettings(),
                                vertical.window)
    assert x_left > 0.14                  # right of the bar
    assert x_right > x_left               # labels on the right push it further
    assert y < 0.1                        # level with the bar's bottom, below its border


def test_anchor_moves_left_of_a_vertical_key_at_the_right_edge():
    state = _state(pos=(0.9, 0.3), size=(0.04, 0.4))
    x, _ = anchor_position(state, LegendSettings(), state.window, key_size=(0.2, 0.1))
    assert x + 0.2 < 0.9                  # entirely left of the bar


def test_anchor_drops_below_a_horizontal_key_at_the_top():
    state = _state(pos=(0.1, 0.85))
    x, y = anchor_position(state, LegendSettings(), state.window, key_size=(0.3, 0.2))
    assert y + 0.2 < 0.85                 # entirely below the bar and its labels
    assert x == pytest.approx(title_position(state)[0])


def test_anchor_uses_measured_text():
    vertical = _state(size=(0.04, 0.4))
    narrow, _ = anchor_position(vertical, LegendSettings(), vertical.window, text_width=lambda t: 10)
    wide, _ = anchor_position(vertical, LegendSettings(), vertical.window, text_width=lambda t: 110)
    assert wide - narrow == pytest.approx(100 / 1000)


def test_anchor_without_a_color_key_uses_the_default_place():
    assert anchor_position(None, LegendSettings(pos=(0.2, 0.3)), (1000, 800)) == (0.2, 0.3)


def test_summary_lists_mapping_and_each_circle():
    row = size_row("worm", _dataset(0.0, 4.0), SizeChannel(min_size=0.1, max_size=2.1, no_value_size=0.05),
                   LegendSettings(num_labels=3))
    text = summary_text([row])
    assert "Worm (ribbon) radius" in text
    assert "0 -> 0.1 Å, 4 -> 2.1 Å" in text
    assert "No-data radius: 0.05 Å" in text
    assert "2.100" in text and "4.200" in text        # radius and diameter of the last circle
    assert summary_text([]) == ""


def test_svg_includes_size_key_placed_relative_to_the_color_key():
    row = SizeRow("Worm: x", [0, 1], ["0", "1"], [0.5, 1.0], ["#123456", "#abcdef"])
    lay = layout_rows([row], px_per_angstrom=10, font_size=24, text_width=_width)
    state = _state()
    # Put the size key's top-left 100 pixels above the bar's top-left.
    bar_top = (1 - 0.1 - 0.05) * 800
    text = svg_text(state, "Title", (lay, (100.0, bar_top - 100.0)))
    root = ET.fromstring(text)
    ns = "{http://www.w3.org/2000/svg}"
    circles = root.findall(f".//{ns}circle")
    assert [c.get("fill") for c in circles] == ["#123456", "#abcdef"]
    assert float(circles[0].get("cy")) < 0                     # above the bar
    assert "10 pixels per Å" in text


def test_svg_with_only_a_size_key():
    row = SizeRow("Worm: x", [0], ["0"], [1.0], ["#123456"])
    lay = layout_rows([row], px_per_angstrom=10, font_size=24, text_width=_width)
    root = ET.fromstring(svg_text(None, "", (lay, (5.0, 5.0)), font_size=18, bold=True))
    ns = "{http://www.w3.org/2000/svg}"
    assert len(root.findall(f".//{ns}circle")) == 1
    assert not root.findall(f".//{ns}rect")
    group = root.find(f"{ns}g")
    assert group.get("font-size") == "18" and group.get("font-weight") == "bold"
