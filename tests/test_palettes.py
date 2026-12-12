import pytest

from residue_painter.palettes import (DEFAULT_PALETTE_NAME, DEFAULT_PALETTES, GREY_MID, OKABE_ITO_PALETTES,
                                     WHITE_MID, Palette, export_palette, import_palette)


def test_color_spec_scales_stops_to_range():
    p = Palette("p", [(0.0, "#0000ff"), (0.5, "#ffffff"), (1.0, "#FF0000")])
    assert p.color_spec(-2.0, 2.0) == "-2,#0000ff:0,#ffffff:2,#ff0000"


def test_color_spec_zero_width_range():
    p = Palette("p", [(0.0, "#000000"), (1.0, "#ffffff")])
    assert p.color_spec(3.0, 3.0) == "2.5,#000000:3.5,#ffffff"


def test_stops_sorted():
    p = Palette("p", [(1.0, "#ffffff"), (0.0, "#000000")])
    assert p.stops[0] == (0.0, "#000000")


@pytest.mark.parametrize("stops", [
    [(0.0, "#000000")],
    [(0.0, "#000000"), (1.5, "#ffffff")],
    [(0.1, "#000000"), (1.0, "#ffffff")],
    [(0.0, "black"), (1.0, "#ffffff")],
])
def test_invalid_palettes(stops):
    with pytest.raises(ValueError):
        Palette("bad", stops)


def test_defaults_valid_and_unique():
    names = [p.name for p in DEFAULT_PALETTES]
    assert len(names) == len(set(names))
    assert DEFAULT_PALETTE_NAME in names


OKABE_ITO = {"#e69f00", "#56b4e9", "#009e73", "#f0e442", "#0072b2", "#d55e00", "#cc79a7", "#000000"}


def test_all_defaults_are_builtin():
    assert all(p.builtin for p in DEFAULT_PALETTES)


def test_okabe_ito_group_uses_only_okabe_ito_and_neutral_middles():
    for p in OKABE_ITO_PALETTES:
        assert {c for _, c in p.stops} <= OKABE_ITO | {WHITE_MID, GREY_MID}, p.name


def test_white_to_color_palette_for_every_okabe_ito_color():
    ends = {p.stops[-1][1] for p in OKABE_ITO_PALETTES if p.stops[0][1] == WHITE_MID and len(p.stops) == 2}
    assert ends == OKABE_ITO


def test_each_okabe_ito_diverging_palette_has_grey_middle_version():
    names = {p.name for p in OKABE_ITO_PALETTES}
    diverging = [p for p in OKABE_ITO_PALETTES if any(c == WHITE_MID for pos, c in p.stops if pos == 0.5)]
    assert len(diverging) == 2
    for p in diverging:
        grey = f"{p.name} (grey middle)"
        assert grey in names
        assert dict(next(q for q in OKABE_ITO_PALETTES if q.name == grey).stops)[0.5] == GREY_MID


def _luminance(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("name", ["OI Heat", "OI Deep Blue", "OI Orange", "OI Sky Blue", "OI Green", "OI Yellow",
                                  "OI Blue", "OI Vermillion", "OI Purple", "OI Black", "Grayscale"])
def test_light_to_dark_palettes_get_steadily_darker(name):
    p = next(q for q in DEFAULT_PALETTES if q.name == name)
    lum = [_luminance(c) for _, c in p.stops]
    assert lum == sorted(lum, reverse=True)


@pytest.mark.parametrize("name", ["Viridis", "Inferno", "Cividis"])
def test_dark_to_light_palettes_get_steadily_lighter(name):
    p = next(q for q in DEFAULT_PALETTES if q.name == name)
    lum = [_luminance(c) for _, c in p.stops]
    assert lum == sorted(lum)


def test_export_import_round_trip(tmp_path):
    p = Palette("Mine", [(0.0, "#123456"), (0.3, "#abcdef"), (1.0, "#000000")])
    path = tmp_path / "mine.json"
    export_palette(p, path)
    assert import_palette(path) == p
