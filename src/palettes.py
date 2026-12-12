"""Color palettes: the built-in palettes plus the user's own, saved in ChimeraX preferences.

A palette is a list of color stops at positions from 0 to 1. When a dataset is colored,
the stops are stretched across the dataset's mapping range.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class Palette:
    """An ordered list of color stops.

    Attributes:
        name: The name shown in the palette menu.
        stops: (position, color) pairs. Positions run from 0 to 1 and are stretched across
            the dataset's mapping range. Colors are '#rrggbb' strings, so they work in
            ChimeraX commands and in JSON files. The stops are sorted and checked when the
            palette is created.
        builtin: True for the palettes that ship with the tool. Users can't overwrite them.

    Raises:
        ValueError: On creation, if the stops are invalid (see validate_stops).
    """

    name: str
    stops: list[tuple[float, str]]
    builtin: bool = False

    def __post_init__(self):
        """Sort the stops by position, lowercase the colors, and check the stops.

        Raises:
            ValueError: If the stops are not valid; see validate_stops.
        """
        self.stops = sorted(((float(p), c.lower()) for p, c in self.stops), key=lambda s: s[0])
        validate_stops(self.stops)

    def color_spec(self, vmin: float, vmax: float) -> str:
        """Build the palette argument for ChimeraX's 'color byattribute' command.

        The stops are given as absolute data values ('value,color:value,color:...'), so
        the command needs no range option. Values outside the range get the end colors.

        Args:
            vmin: The value for the palette's first stop.
            vmax: The value for the last stop. The two are swapped if given in the wrong
                order.

        Returns:
            The palette string.
        """
        if vmax < vmin:
            vmin, vmax = vmax, vmin
        if vmax == vmin:
            # A zero-width range would give every stop the same value, which ChimeraX
            # rejects, so widen it slightly.
            vmin, vmax = vmin - 0.5, vmax + 0.5
        return ":".join(f"{vmin + p * (vmax - vmin):.6g},{c}" for p, c in self.stops)

    def color_at(self, t: float) -> str:
        """Return the palette's color at a position, blending linearly between stops.

        Args:
            t: The position, from 0 to 1. Values outside that range are clamped.

        Returns:
            The color as '#rrggbb'.
        """
        t = min(max(t, 0.0), 1.0)
        for (p1, c1), (p2, c2) in zip(self.stops, self.stops[1:]):
            if t <= p2:
                f = 0.0 if p2 == p1 else (t - p1) / (p2 - p1)   # two stops can share a position
                a, b = _rgb(c1), _rgb(c2)
                return "#" + "".join(f"{round(x + f * (y - x)):02x}" for x, y in zip(a, b))
        return self.stops[-1][1]

    def to_dict(self) -> dict:
        """Convert the palette to plain data for preferences and palette files.

        Returns:
            {"name": ..., "stops": [[position, color], ...]}. The builtin flag is not
            saved; palettes read back from files are always the user's own.
        """
        return {"name": self.name, "stops": [[p, c] for p, c in self.stops]}

    @classmethod
    def from_dict(cls, data: dict) -> Palette:
        """Rebuild a palette saved by to_dict.

        Args:
            data: The dictionary to read.

        Returns:
            The palette.

        Raises:
            ValueError: If the data is missing fields or the stops are invalid.
        """
        try:
            return cls(str(data["name"]), [(p, c) for p, c in data["stops"]])
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"not a valid palette: {e}") from None


def _rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert '#rrggbb' to (red, green, blue), each from 0 to 255."""
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def validate_stops(stops: list[tuple[float, str]]) -> None:
    """Check that palette stops are usable.

    Args:
        stops: Sorted (position, color) pairs.

    Raises:
        ValueError: If there are fewer than 2 stops, a position is outside 0 to 1, a color
            isn't '#rrggbb', or the stops don't start at 0 and end at 1.
    """
    if len(stops) < 2:
        raise ValueError("a palette needs at least 2 color stops")
    for p, c in stops:
        if not 0.0 <= p <= 1.0:
            raise ValueError(f"stop position {p} is outside 0-1")
        if not _HEX.match(c):
            raise ValueError(f"color {c!r} is not a #rrggbb hex color")
    if stops[0][0] != 0.0 or stops[-1][0] != 1.0:
        raise ValueError("the first stop must be at 0 and the last at 1")


# The Okabe-Ito colors, which stay distinguishable for people with color-vision
# deficiencies (Okabe & Ito, "Color Universal Design").
OI_ORANGE = "#e69f00"
OI_SKY_BLUE = "#56b4e9"
OI_BLUISH_GREEN = "#009e73"
OI_YELLOW = "#f0e442"
OI_BLUE = "#0072b2"
OI_VERMILLION = "#d55e00"
OI_REDDISH_PURPLE = "#cc79a7"
OI_BLACK = "#000000"
WHITE_MID = "#f7f7f7"   # the near-white middle of diverging palettes
GREY_MID = "#dddddd"    # a light-grey middle, which stands out better on white backgrounds

# Group labels in the palette menu.
COLORBLIND_GROUP = "Colorblind-safe (Okabe-Ito)"
TRADITIONAL_GROUP = "Traditional"
USER_GROUP = "My palettes"


def _even(name: str, colors: list[str]) -> Palette:
    """Make a built-in palette with its colors spread evenly from 0 to 1.

    Args:
        name: The palette's name.
        colors: The colors, from the low end to the high end.

    Returns:
        The palette.
    """
    n = len(colors) - 1
    return Palette(name, [(i / n, c) for i, c in enumerate(colors)], builtin=True)


def _diverging_pair(name: str, low: str, high: str) -> list[Palette]:
    """Make a diverging palette with a near-white middle, plus a grey-middle version.

    Args:
        name: The name of the near-white version. The grey version adds "(grey middle)".
        low: The color for the low end.
        high: The color for the high end.

    Returns:
        The two palettes.
    """
    return [_even(name, [low, WHITE_MID, high]),
            _even(f"{name} (grey middle)", [low, GREY_MID, high])]


OKABE_ITO_PALETTES: list[Palette] = [
    # Diverging palettes, for signed data such as differences between simulations.
    *_diverging_pair("OI Blue-Vermillion", OI_BLUE, OI_VERMILLION),
    *_diverging_pair("OI Green-Purple", OI_BLUISH_GREEN, OI_REDDISH_PURPLE),
    # Sequential palettes, for all-positive data such as RMSF. Each gets steadily darker,
    # so they also read correctly in grayscale.
    _even("OI Heat", [OI_YELLOW, OI_ORANGE, OI_VERMILLION]),
    _even("OI Deep Blue", [OI_SKY_BLUE, OI_BLUE, OI_BLACK]),
    *(_even(f"OI {name}", [WHITE_MID, color]) for name, color in [
        ("Orange", OI_ORANGE), ("Sky Blue", OI_SKY_BLUE), ("Green", OI_BLUISH_GREEN),
        ("Yellow", OI_YELLOW), ("Blue", OI_BLUE), ("Vermillion", OI_VERMILLION),
        ("Purple", OI_REDDISH_PURPLE), ("Black", OI_BLACK)]),
]

TRADITIONAL_PALETTES: list[Palette] = [
    # Diverging: ColorBrewer RdBu and PuOr, and the colors of the original Chimera script.
    _even("Blue-White-Red (RdBu)", ["#0571b0", "#92c5de", WHITE_MID, "#f4a582", "#ca0020"]),
    _even("Blue-Grey-Red", ["#004ab5", "#808080", "#db1200"]),
    _even("Orange-Purple (PuOr)", ["#e66101", "#fdb863", WHITE_MID, "#b2abd2", "#5e3c99"]),
    # Sequential: matplotlib colormaps sampled at even steps, and grayscale.
    _even("Viridis", ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"]),
    _even("Inferno", ["#000004", "#56106e", "#bb3754", "#f98c0a", "#fcffa4"]),
    _even("Cividis", ["#00224e", "#35456c", "#666970", "#948e77", "#c8b866", "#fee838"]),
    _even("Grayscale", [WHITE_MID, "#252525"]),
]

DEFAULT_PALETTES: list[Palette] = OKABE_ITO_PALETTES + TRADITIONAL_PALETTES
DEFAULT_PALETTE_NAME = "OI Blue-Vermillion"

# The preferences name for user palettes, and earlier names of this tool whose saved
# palettes are copied over once.
SETTINGS_NAME = "Residue Painter"
OLD_SETTINGS_NAMES = ["Residue Data Mapper"]

_settings_cache = {}


def _settings_class():
    """Define the Settings class on first use.

    The class is defined inside a function so this module can be imported (by the tests)
    without ChimeraX.

    Returns:
        A chimerax.core.settings.Settings subclass.
    """
    from chimerax.core.settings import Settings

    class _PainterSettings(Settings):
        """The user's saved palettes, and whether old palettes have been migrated."""
        # ChimeraX saves these to disk whenever a new value is assigned. Changing a list in
        # place is not noticed, so callers always assign a new list.
        AUTO_SAVE = {"user_palettes": [], "migrated": False}

    return _PainterSettings


def _settings(session):
    """Return the ChimeraX Settings object that holds the user's palettes.

    The first time this runs for a user, palettes saved under the tool's old names are
    copied over, unless a palette of the same name already exists.

    Args:
        session: The ChimeraX session.

    Returns:
        The settings object. It is created once per session.
    """
    s = _settings_cache.get(session)
    if s is None:
        cls = _settings_class()
        s = _settings_cache[session] = cls(session, SETTINGS_NAME)
        if not s.migrated:
            names = {d.get("name") for d in s.user_palettes}
            copied = list(s.user_palettes)
            for old_name in OLD_SETTINGS_NAMES:
                for data in cls(session, old_name).user_palettes:
                    if data.get("name") not in names:
                        copied.append(data)
                        names.add(data.get("name"))
            s.user_palettes = copied
            s.migrated = True
    return s


def grouped_palettes(session) -> list[tuple[str, list[Palette]]]:
    """Return the palettes for the palette menu, in labeled groups.

    Args:
        session: The ChimeraX session.

    Returns:
        (label, palettes) pairs: the Okabe-Ito palettes, the traditional palettes, then the
        user's own. Empty groups are left out.
    """
    palettes = available_palettes(session)
    groups = [(COLORBLIND_GROUP, OKABE_ITO_PALETTES),
              (TRADITIONAL_GROUP, TRADITIONAL_PALETTES),
              (USER_GROUP, [p for p in palettes if not p.builtin])]
    return [(label, members) for label, members in groups if members]


def available_palettes(session) -> list[Palette]:
    """Return every palette the user can choose.

    Saved palettes that can't be read, or that have a built-in palette's name, are
    skipped.

    Args:
        session: The ChimeraX session.

    Returns:
        The built-in palettes followed by the user's saved palettes.
    """
    palettes = list(DEFAULT_PALETTES)
    builtin_names = {p.name for p in DEFAULT_PALETTES}
    for data in _settings(session).user_palettes:
        try:
            p = Palette.from_dict(data)
        except ValueError:
            continue
        if p.name not in builtin_names:
            palettes.append(p)
    return palettes


def get_palette(session, name: str) -> Palette:
    """Find a palette by name.

    Args:
        session: The ChimeraX session.
        name: The palette's name.

    Returns:
        The palette, or the default palette if none has that name (for example, a user
        palette that was deleted after a session was saved).
    """
    for p in available_palettes(session):
        if p.name == name:
            return p
    return next(p for p in DEFAULT_PALETTES if p.name == DEFAULT_PALETTE_NAME)


def save_user_palette(session, palette: Palette) -> None:
    """Add a user palette to preferences, replacing any with the same name.

    Args:
        session: The ChimeraX session.
        palette: The palette to save.

    Raises:
        ValueError: If the palette has a built-in palette's name.
    """
    if palette.name in {p.name for p in DEFAULT_PALETTES}:
        raise ValueError(f"{palette.name!r} is a built-in palette; choose another name")
    s = _settings(session)
    others = [d for d in s.user_palettes if d.get("name") != palette.name]
    s.user_palettes = others + [palette.to_dict()]   # a new list, so ChimeraX saves it


def delete_user_palette(session, name: str) -> None:
    """Remove a user palette from preferences. Nothing happens if there is none by that name.

    Args:
        session: The ChimeraX session.
        name: The palette's name.
    """
    s = _settings(session)
    s.user_palettes = [d for d in s.user_palettes if d.get("name") != name]


def import_palette(path: str) -> Palette:
    """Read a palette file (JSON), for example one shared by a colleague.

    Args:
        path: The file to read.

    Returns:
        The palette.

    Raises:
        ValueError: If the file can't be read or isn't a valid palette.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"could not read palette file: {e}") from None
    return Palette.from_dict(data)


def export_palette(palette: Palette, path: str) -> None:
    """Write a palette to a JSON file that import_palette can read.

    Args:
        palette: The palette to write.
        path: The file to write.

    Raises:
        OSError: If the file can't be written.
    """
    with open(path, "w", encoding="utf-8") as f:
        json.dump(palette.to_dict(), f, indent=2)
