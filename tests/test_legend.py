import xml.etree.ElementTree as ET

import pytest

from residue_painter.dataset import Dataset
from residue_painter.legend import (KeyState, LegendSettings, format_labels, key_command, key_entries,
                                    label_values, summary_text, svg_text, title_position)
from residue_painter.palettes import Palette

BWR = Palette("bwr", [(0.0, "#0000ff"), (0.5, "#ffffff"), (1.0, "#ff0000")])
UNEVEN = Palette("uneven", [(0.0, "#000000"), (0.2, "#ff0000"), (1.0, "#ffffff")])


def test_color_at_blends_between_stops():
    assert BWR.color_at(0.0) == "#0000ff"
    assert BWR.color_at(0.25) == "#8080ff"
    assert BWR.color_at(1.0) == "#ff0000"
    assert BWR.color_at(2.0) == "#ff0000"
    assert UNEVEN.color_at(0.2) == "#ff0000"


@pytest.mark.parametrize("vmin, vmax, n, expected", [
    (0.0, 20.0, 5, ["0", "5", "10", "15", "20"]),
    (0.5, 2.5, 5, ["0.5", "1.0", "1.5", "2.0", "2.5"]),
    (0.0, 2.7, 4, ["0.0", "0.9", "1.8", "2.7"]),
    (-1.0, 1.0, 3, ["-1", "0", "1"]),
    (-1.0, 1.0, 5, ["-1.0", "-0.5", "0.0", "0.5", "1.0"]),
    (0.0, 0.01, 3, ["0.000", "0.005", "0.010"]),
])
def test_auto_decimals(vmin, vmax, n, expected):
    assert format_labels(label_values(vmin, vmax, n)) == expected


def test_fixed_decimals_and_no_negative_zero():
    assert format_labels([-0.001, 1.0], 1) == ["0.0", "1.0"]
    assert format_labels([1.0, 2.0], 3) == ["1.000", "2.000"]


@pytest.mark.parametrize("n", [2, 3, 5, 6, 11])
def test_key_entries_labels_evenly_spaced(n):
    entries = key_entries(UNEVEN, 0.0, 10.0, LegendSettings(num_labels=n))
    labeled = [i for i, (_, label) in enumerate(entries) if label]
    assert len(labeled) == n
    assert labeled[0] == 0 and labeled[-1] == len(entries) - 1
    steps = {b - a for a, b in zip(labeled, labeled[1:])}
    assert len(steps) == 1
    assert len(entries) >= 33
    assert entries[0][0] == "#000000" and entries[-1][0] == "#ffffff"


def test_key_command():
    s = LegendSettings(font_size=18, bold=True, label_side="left/top")
    cmd = key_command([("#000000", "0"), ("#808080", None), ("#ffffff", "1")], s)
    assert cmd.startswith("key #000000:0 #808080: #ffffff:1 pos 0.05,0.08 size 0.4,0.04")
    assert "fontSize 18 bold true labelSide left/top numericLabelSpacing equal" in cmd


def _state(**kw):
    entries = [("#0000ff", "-1"), ("#ffffff", None), ("#ff0000", "1")]
    return KeyState(**{"pos": (0.1, 0.1), "size": (0.4, 0.05), "window": (1000, 800), "entries": entries, **kw})


def test_title_sits_above_labels_on_top():
    below = title_position(_state())
    above = title_position(_state(label_side="left/top"))
    assert above[1] > below[1] > 0.15
    assert below[0] < 0.1


def test_orientation_follows_pixel_shape():
    assert not _state().vertical
    assert _state(size=(0.05, 0.4)).vertical


@pytest.mark.parametrize("kw", [{}, {"size": (0.05, 0.4)}, {"label_side": "left/top", "ticks": True},
                                {"size": (0.05, 0.4), "label_side": "left/top", "blended": False}])
def test_svg_is_valid_and_has_labels(kw):
    text = svg_text(_state(**kw), "My <title>")
    root = ET.fromstring(text.split("?>", 1)[1])
    assert root.tag.endswith("svg")
    texts = [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]
    assert texts == ["-1", "1", "My <title>"]
    x0, y0, w, h = map(float, root.get("viewBox").split())
    assert w > 0 and h > 0


def test_svg_vertical_gradient_runs_bottom_to_top():
    assert 'x1="0" y1="1" x2="0" y2="0"' in svg_text(_state(size=(0.05, 0.4)))
    assert 'x1="0" y1="0" x2="1" y2="0"' in svg_text(_state())


def test_summary_text():
    ds = Dataset(name="rmsf", attr_name="rp_rmsf", values={("A", 1): 0.0, ("A", 2): 4.0}, source_path="/d/x.csv")
    text = summary_text(ds, BWR, LegendSettings(num_labels=3), "#808080", "1abc (#1)")
    assert "Dataset:        rmsf" in text and "Source file:    /d/x.csv" in text
    assert "Mapping range:  0 to 4" in text
    assert "2.00  #ffffff" in text
    assert "Legend labels:  0, 2, 4" in text
    assert "No-data color:  #808080" in text
