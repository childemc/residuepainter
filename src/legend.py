"""The color key (legend): building it from a palette, keeping its title next to it, and
exporting it as a plain-text summary or an SVG image.

ChimeraX draws the key itself (the 'key' command and its ColorKeyModel). This module
decides what goes in it, adds a title as a 2D label, and reads the key's layout back for
the SVG export.

How ChimeraX lays out the key:

* 'pos' is the lower-left corner of the colored bar, and 'size' is the bar's width and
  height, both as fractions of the graphics window. Labels, ticks and the border are
  drawn outside that box.
* A bar that is wider than it is tall (in pixels) is horizontal, with the first color at
  the left. Otherwise it is vertical, with the first color at the bottom.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from .dataset import Dataset
from .palettes import Palette

LEGEND_TITLE = "rp_legend_title"    # the name of the 2D label used as the legend's title

# The label-side menu's text, and the matching value of the key command's labelSide.
LABEL_SIDES = {"below / right": "right/bottom", "above / left": "left/top"}

# The least number of color samples along the key, so it follows the palette closely.
MIN_SEGMENTS = 32

# The window size assumed when ChimeraX reports none (for example, without a GUI).
FALLBACK_WINDOW = (800, 600)

# The gap in pixels between the key (or its labels) and the title.
TITLE_GAP = 4

# ChimeraX picks label and border colors that contrast with the background unless the
# user sets them. The SVG export uses this color for those, since figures are usually on
# white.
AUTO_COLOR = "#000000"


@dataclass
class LegendSettings:
    """The legend options the user sets in the Legend options dialog.

    Attributes:
        title: The title above the key. An empty title uses the dataset's name.
        num_labels: The number of evenly spaced value labels, including both ends.
        decimals: The number of decimal places in the labels, or -1 to choose
            automatically (see label_decimals).
        font_size: The font size for the labels and title, in pixels.
        bold: Whether the labels and title are bold.
        label_side: The key command's labelSide value: "right/bottom" puts labels below a
            horizontal key or right of a vertical one, and "left/top" the other side.
        pos: The bar's lower-left corner, as fractions of the window. It is updated from
            the key when the key is moved with the mouse.
        size: The bar's width and height, as fractions of the window.
        worm_key: Whether to show a size key for an applied Worm row.
        atom_key: Whether to show a size key for an applied Atoms row.
    """

    title: str = ""
    num_labels: int = 5
    decimals: int = -1
    font_size: int = 24
    bold: bool = False
    label_side: str = "right/bottom"
    pos: tuple = (0.05, 0.08)
    size: tuple = (0.4, 0.04)
    worm_key: bool = True
    atom_key: bool = True


# ---- labels and colors -------------------------------------------------------

def label_values(vmin: float, vmax: float, n: int) -> list[float]:
    """Return evenly spaced label values across a range.

    Args:
        vmin: The first value.
        vmax: The last value.
        n: The number of values. At least 2 are always returned.

    Returns:
        The values, from vmin to vmax.
    """
    n = max(2, n)
    return [vmin + i * (vmax - vmin) / (n - 1) for i in range(n)]


def label_decimals(values: list[float], decimals: int = -1) -> int:
    """Choose how many decimal places the labels show.

    Automatic mode starts from the decimals that the label spacing needs (for example, 1
    for a spacing of 0.5) and adds more until every label is within 5% of the spacing of
    its true value. For example, labels at 0.5, 1.175, 1.85, 2.525 and 3.2 (spaced 0.675
    apart) get 2 decimals, because one decimal would show 1.85 as 1.8 or 1.9, which is
    off by more than 5% of the spacing.

    Args:
        values: The label values, evenly spaced.
        decimals: A fixed number of decimals, or -1 to choose automatically.

    Returns:
        The number of decimals: ``decimals`` if it is 0 or more, otherwise the automatic
        choice (at most 6).
    """
    if decimals >= 0:
        return decimals
    step = abs(values[1] - values[0]) if len(values) > 1 else 0.0
    if step == 0:
        return 2
    d = max(0, -math.floor(math.log10(step)))
    while d < 6 and any(abs(round(v, d) - v) > step * 0.05 for v in values):
        d += 1
    return d


def format_labels(values: list[float], decimals: int = -1) -> list[str]:
    """Format label values with the same number of decimals.

    Args:
        values: The label values.
        decimals: A fixed number of decimals, or -1 to choose automatically.

    Returns:
        The labels as text. A value that rounds to zero is shown without a minus sign.
    """
    d = label_decimals(values, decimals)
    labels = []
    for v in values:
        text = f"{v:.{d}f}"
        if text.startswith("-") and float(text) == 0:
            text = text[1:]          # show "0.0", not "-0.0"
        labels.append(text)
    return labels


def key_entries(palette: Palette, vmin: float, vmax: float,
                settings: LegendSettings) -> list[tuple[str, str | None]]:
    """Make the (color, label) entries for the key, evenly spaced from vmin to vmax.

    ChimeraX places a label at each entry and blends colors between entries. To put labels
    at even values whatever the palette's stops are, the palette is sampled at many even
    steps (at least MIN_SEGMENTS), and only the entries where a label falls have text.
    The number of steps is a multiple of the label spacing, so every label lands exactly
    on an entry.

    Args:
        palette: The palette to sample.
        vmin: The value at the start of the key.
        vmax: The value at the end of the key.
        settings: The legend settings (number of labels and decimals).

    Returns:
        The entries, from vmin to vmax. Entries without a label have None.
    """
    n = max(2, settings.num_labels)
    k = max(1, math.ceil(MIN_SEGMENTS / (n - 1)))     # color steps between neighboring labels
    segments = (n - 1) * k
    labels = format_labels(label_values(vmin, vmax, n), settings.decimals)
    return [(palette.color_at(i / segments), labels[i // k] if i % k == 0 else None)
            for i in range(segments + 1)]


def key_command(entries: list[tuple[str, str | None]], settings: LegendSettings) -> str:
    """Build the ChimeraX 'key' command that draws the entries.

    An entry without a label is written as 'color:' with nothing after the colon, which
    the key command accepts as "no label". Equal label spacing is set explicitly, because
    ChimeraX's default spaces entries by their numeric labels, which fails with blank
    labels.

    Args:
        entries: The (color, label) entries from key_entries.
        settings: The legend settings (position, size, font and label side).

    Returns:
        The command.
    """
    pairs = " ".join(f"{color}:{label or ''}" for color, label in entries)
    (x, y), (w, h) = settings.pos, settings.size
    return (f"key {pairs} pos {x:.4g},{y:.4g} size {w:.4g},{h:.4g} fontSize {settings.font_size}"
            f" bold {str(bool(settings.bold)).lower()} labelSide {settings.label_side}"
            f" numericLabelSpacing equal colorTreatment blended")


# ---- the key's layout --------------------------------------------------------

@dataclass
class KeyState:
    """The on-screen key's layout, as read from ChimeraX by key_state.

    The pixel measurements below follow ChimeraX's own drawing code
    (chimerax.color_key.model), so the title and the SVG export line up with the key on
    screen.

    Attributes:
        pos: The bar's lower-left corner, as fractions of the window.
        size: The bar's width and height, as fractions of the window.
        window: The graphics window's width and height in pixels.
        entries: The key's (color, label) entries. Colors are '#rrggbb'; a missing label
            is None.
        label_side: "right/bottom" or "left/top" (see LegendSettings).
        font: The font family.
        font_size: The font size in pixels.
        bold: Whether labels are bold.
        italic: Whether labels are italic.
        label_color: The label color, or AUTO_COLOR if ChimeraX chooses it.
        border: Whether a border is drawn around the bar.
        border_color: The border and tick color, or AUTO_COLOR if ChimeraX chooses it.
        border_width: The border's width in pixels.
        ticks: Whether tick marks are drawn at the labels.
        tick_length: The tick length in pixels.
        tick_thickness: The tick thickness in pixels.
        label_offset: Extra space in pixels between the bar and its labels.
        blended: True if colors blend smoothly; False if each entry is a separate block.
    """

    pos: tuple
    size: tuple
    window: tuple
    entries: list = field(default_factory=list)
    label_side: str = "right/bottom"
    font: str = "Arial"
    font_size: int = 24
    bold: bool = False
    italic: bool = False
    label_color: str = AUTO_COLOR
    border: bool = True
    border_color: str = AUTO_COLOR
    border_width: float = 2
    ticks: bool = False
    tick_length: float = 10
    tick_thickness: float = 4
    label_offset: float = 0
    blended: bool = True

    @property
    def bar_px(self) -> tuple[float, float]:
        """The bar's width and height in pixels."""
        return self.size[0] * self.window[0], self.size[1] * self.window[1]

    @property
    def vertical(self) -> bool:
        """True if the bar is vertical: not wider than it is tall, as ChimeraX decides."""
        w, h = self.bar_px
        return not w > h

    @property
    def border_px(self) -> float:
        """The border's width in pixels, or 0 if there is no border."""
        return self.border_width if self.border else 0

    @property
    def tick_px(self) -> float:
        """The tick length in pixels, or 0 if there are no ticks."""
        return self.tick_length if self.ticks else 0

    @property
    def label_gap(self) -> float:
        """The distance in pixels from the bar's edge to its labels.

        ChimeraX adds a fixed 5 pixels to the label offset, border and ticks.
        """
        return self.label_offset + 5 + self.border_px + self.tick_px

    @property
    def labels_before(self) -> bool:
        """True if labels are above a horizontal bar or left of a vertical one."""
        return self.label_side == "left/top"


def title_offset(state: KeyState) -> tuple[float, float]:
    """Work out where the title goes relative to the bar.

    The title sits above the bar's top-left corner. It is raised further when labels are
    above a horizontal bar, and by half a line for a vertical bar, whose top label is
    centered on the bar's top edge.

    Args:
        state: The key's layout.

    Returns:
        (dx, dy): pixels from the bar's top-left corner to the title's lower-left corner,
        with y pointing up.
    """
    b = state.border_px
    if state.vertical:
        return -b, b + state.font_size * 0.5 + TITLE_GAP
    above = state.label_gap + state.font_size if state.labels_before else b
    return -b, above + TITLE_GAP


def title_position(state: KeyState) -> tuple[float, float]:
    """Return the title's lower-left corner as window fractions (a 2D label's xpos and ypos).

    Args:
        state: The key's layout.

    Returns:
        (xpos, ypos).
    """
    dx, dy = title_offset(state)
    w, h = state.window
    return state.pos[0] + dx / w, state.pos[1] + state.size[1] + dy / h


# ---- ChimeraX ------------------------------------------------------------------

def window_size(session) -> tuple[int, int]:
    """Return the graphics window's size in pixels.

    Args:
        session: The ChimeraX session.

    Returns:
        (width, height), or FALLBACK_WINDOW if ChimeraX reports a zero size (as it can
        without a GUI).
    """
    w, h = session.main_view.window_size
    return (w, h) if w > 0 and h > 0 else FALLBACK_WINDOW


def _hex(rgba) -> str:
    """Convert a ChimeraX color (red, green, blue, alpha, each 0 to 1) to '#rrggbb'."""
    return "#" + "".join(f"{round(255 * float(c)):02x}" for c in list(rgba)[:3])


def key_state(session) -> KeyState | None:
    """Read the current color key's layout from ChimeraX.

    Args:
        session: The ChimeraX session.

    Returns:
        The layout, or None if no key is shown.
    """
    from chimerax.color_key.model import get_model
    key = get_model(session, create=False)
    if key is None:
        return None
    return KeyState(
        pos=tuple(key.pos), size=tuple(key.size), window=window_size(session),
        entries=[(_hex(rgba), label) for rgba, label in key.rgbas_and_labels],
        label_side=key.label_side, font=key.font, font_size=key.font_size,
        bold=key.bold, italic=key.italic,
        label_color=AUTO_COLOR if key.label_rgba is None else _hex(key.label_rgba),
        border=key.border, border_width=key.border_width,
        border_color=AUTO_COLOR if key.border_rgba is None else _hex(key.border_rgba),
        ticks=key.ticks, tick_length=key.tick_length, tick_thickness=key.tick_thickness,
        label_offset=key.label_offset, blended=key.color_treatment == key.CT_BLENDED)


def show_legend(session, dataset: Dataset, palette: Palette, settings: LegendSettings) -> None:
    """Show the color key and its title, or update them if they are already shown.

    An existing key keeps its place and size, because the user may have moved it with the
    mouse. Its position is copied into ``settings`` first, so the key command doesn't move
    it back.

    Args:
        session: The ChimeraX session.
        dataset: The dataset the Color row paints. Its mapping range sets the labels.
        palette: The palette the Color row uses.
        settings: The legend settings. Its pos and size are updated from an existing key.
    """
    existing = key_state(session)
    if existing is not None:
        settings.pos, settings.size = existing.pos, existing.size
    vmin, vmax = dataset.mapping_range()
    _run(session, key_command(key_entries(palette, vmin, vmax, settings), settings))
    # Re-create the title rather than changing it, so the 2D label gets every option.
    remove_title(session)
    x, y = title_position(key_state(session))
    _run(session, f"2dlabels create {LEGEND_TITLE} text {_quote(legend_title(dataset, settings))}"
                  f" xpos {x:.4g} ypos {y:.4g} size {settings.font_size}"
                  f" bold {str(bool(settings.bold)).lower()}")


def legend_title(dataset: Dataset, settings: LegendSettings) -> str:
    """Return the legend's title: the user's title, or the dataset's name if none is set."""
    return settings.title.strip() or dataset.name


def place_title(session) -> None:
    """Move the title next to the key, after the key has moved or changed.

    The label is moved directly rather than with a command, because this runs on every
    step of a mouse drag and commands would fill the Log.

    Args:
        session: The ChimeraX session.
    """
    state = key_state(session)
    title = _title_label(session)
    if state is None or title is None:
        return
    title.xpos, title.ypos = title_position(state)
    title.update_drawing()


def watch_key(session, on_change, on_close) -> list:
    """Watch the color key so callers can react when it changes or is deleted.

    Args:
        session: The ChimeraX session.
        on_change: Called with no arguments whenever the key changes (moved, resized,
            restyled).
        on_close: Called with no arguments when the key is deleted.

    Returns:
        The trigger handlers. Call remove() on each to stop watching. The list is empty if
        no key is shown. The handlers go away with the key, so they need no removal after
        on_close has been called.
    """
    from chimerax.color_key.model import get_model
    key = get_model(session, create=False)
    if key is None:
        return []
    return [key.triggers.add_handler("key changed", lambda name, what: on_change()),
            key.triggers.add_handler("key closed", lambda name, data: on_close())]


def clear_legend(session) -> None:
    """Remove the color key, its title, and the size keys.

    Args:
        session: The ChimeraX session.
    """
    from .size_key import remove_size_key      # imported here: size_key imports this module
    remove_size_key(session)
    remove_title(session)
    from chimerax.color_key.model import get_model
    if get_model(session, create=False) is not None:
        _run(session, "key delete")


def _title_label(session):
    """Return the title's 2D label, or None if there is none."""
    from chimerax.label.label2d import session_labels
    labels = session_labels(session)       # None once the last 2D label has been deleted
    return labels.named_label(LEGEND_TITLE) if labels else None


def remove_title(session) -> None:
    """Delete the legend's title, if it is shown.

    This uses the label object, because the '2dlabels delete' command doesn't accept label
    names in ChimeraX 1.12.

    Args:
        session: The ChimeraX session.
    """
    title = _title_label(session)
    if title is not None:
        title.delete()


def _quote(text: str) -> str:
    """Quote text for a command. Double quotes inside it become single quotes."""
    return '"' + text.replace('"', "'") + '"'


def _run(session, command: str) -> None:
    """Run a ChimeraX command, which also records it in the Log."""
    from chimerax.core.commands import run
    run(session, command)


# ---- export ------------------------------------------------------------------

def summary_text(dataset: Dataset, palette: Palette, settings: LegendSettings,
                 no_value_color: str, structure_name: str | None = None) -> str:
    """Describe the legend in plain text, for example for a figure's methods section.

    Args:
        dataset: The dataset the Color row paints.
        palette: The palette the Color row uses.
        settings: The legend settings.
        no_value_color: The Color row's no-data color.
        structure_name: The structure's name and model number, if one is chosen.

    Returns:
        The text: the title, dataset, source file, structure, mapping range, palette,
        no-data color, the value and color of each palette stop, and the legend's labels.
    """
    vmin, vmax = dataset.mapping_range()
    d = label_decimals(label_values(vmin, vmax, settings.num_labels), settings.decimals)
    lines = ["Residue Painter color legend", "",
             f"Title:          {legend_title(dataset, settings)}",
             f"Dataset:        {dataset.name}"]
    if dataset.source_path:
        lines.append(f"Source file:    {dataset.source_path}")
    if structure_name:
        lines.append(f"Structure:      {structure_name}")
    lines += [f"Mapping range:  {vmin:g} to {vmax:g} (values outside get the end colors)",
              f"Palette:        {palette.name}",
              f"No-data color:  {no_value_color}",
              "", "Palette stops (value, color):"]
    for p, c in palette.stops:
        value = vmin + p * (vmax - vmin)
        # Stops can fall between labels, so show at least 2 decimals.
        lines.append(f"  {value:>12.{max(d, 2)}f}  {c}")
    labels = format_labels(label_values(vmin, vmax, settings.num_labels), settings.decimals)
    lines += ["", "Legend labels:  " + ", ".join(labels), ""]
    return "\n".join(lines)


# Characters that are narrow in Arial, for estimating text widths.
_NARROW = set(".,:;!|il'")


def _text_width(text: str, size: float, bold: bool = False) -> float:
    """Estimate the width of text in Arial, for laying out the SVG.

    SVG has no way to measure text before it is drawn, so widths are estimated from
    typical Arial character widths (in fractions of the font size).

    Args:
        text: The text.
        size: The font size in pixels.
        bold: Whether the text is bold, which makes it slightly wider.

    Returns:
        The estimated width in pixels.
    """
    em = 0.0
    for ch in text:
        if ch in _NARROW:
            em += 0.28
        elif ch == "-":
            em += 0.33
        elif ch.isdigit() or ch.islower():
            em += 0.56
        else:
            em += 0.67
    return em * size * (1.06 if bold else 1.0)


def svg_text(state: KeyState | None, title: str = "", size_key=None, font_size: float = 24,
             bold: bool = False) -> str:
    """Draw the legend as an SVG image laid out like the legend on screen.

    The color key has the same proportions, orientation, label side, font, border and
    ticks as on screen. Text and border colors that ChimeraX chooses to contrast with the
    background are drawn black (AUTO_COLOR), for figures on white. The size keys, if
    given, are placed where they are on screen relative to the color key.

    The drawing is built in pixel coordinates with the origin at the bar's top-left corner
    (or the size key's, if there is no color key) and y pointing down. Every element's
    extent is recorded, and the viewBox is fitted around them at the end.

    Args:
        state: The color key's layout, from key_state, or None for no color key.
        title: The title to draw above the color key, or "" for none.
        size_key: The size keys, as (layout, (x, y)) from size_key.svg_layout, or None.
            (x, y) is the layout's top-left corner in window pixels.
        font_size: The font size when there is no color key to take it from.
        bold: Whether text is bold when there is no color key to take it from.

    Returns:
        The SVG document as text.
    """
    xs: list[float] = []
    ys: list[float] = []

    def extent(x1, y1, x2, y2):
        """Record a box that the drawing must fit around."""
        xs.extend((x1, x2))
        ys.extend((y1, y2))

    body: list[str] = []
    defs: list[str] = []
    if state is not None:
        _svg_color_key(state, title, body, defs, extent)
        font_family, font_size, bold, italic = state.font, state.font_size, state.bold, state.italic
    else:
        font_family, italic = "Arial", False

    if size_key is not None:
        from .size_key import svg_elements    # imported here: size_key imports this module
        lay, (sx, sy) = size_key
        dx = dy = 0.0
        if state is not None:
            # Both are placed in the window; shift the size key into the bar's coordinates.
            w, h = state.window
            dx = sx - state.pos[0] * w
            dy = sy - (1 - state.pos[1] - state.size[1]) * h
        elements, box = svg_elements(lay, dx, dy, state.label_color if state else AUTO_COLOR,
                                     state.border_color if state else AUTO_COLOR)
        body.append(f"<!-- Size keys: circles drawn at {size_key_scale(size_key):.4g} pixels per Å,"
                    " the scale at the center of rotation when exported -->")
        body.extend(elements)
        extent(*box)
    if not xs:
        extent(0, 0, 1, 1)

    weight = ' font-weight="bold"' if bold else ""
    style = ' font-style="italic"' if italic else ""
    font = (f'font-family={quoteattr(font_family + ", Helvetica, sans-serif")}'
            f' font-size="{font_size:g}"{weight}{style}')
    pad = 4
    x0, y0 = min(xs) - pad, min(ys) - pad
    w, h = max(xs) - x0 + pad, max(ys) - y0 + pad
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}"'
        f' viewBox="{x0:.2f} {y0:.2f} {w:.2f} {h:.2f}">',
        f"<defs>{''.join(defs)}</defs>" if defs else "",
        f"<g {font}>",
        *body,
        "</g>",
        "</svg>",
        ""])


def size_key_scale(size_key) -> float:
    """Return the pixels per Å that a size key's layout was drawn at.

    Args:
        size_key: (layout, position), as given to svg_text.

    Returns:
        The scale, in pixels per Å.
    """
    return size_key[0].px_per_angstrom


def _svg_color_key(state: KeyState, title: str, body: list, defs: list, extent) -> None:
    """Draw the color key and its title as SVG elements, for svg_text.

    Args:
        state: The key's layout, from key_state.
        title: The title to draw above the key, or "" for none.
        body: The list to add the drawing's elements to.
        defs: The list to add definitions (the gradient) to.
        extent: A function to record each element's box, as (x1, y1, x2, y2).
    """
    W, H = state.bar_px
    b, fs = state.border_px, state.font_size
    ascent = 0.75 * fs          # the approximate height of digits and capitals above the baseline
    n = len(state.entries)
    # Each entry's position along the bar, as a fraction from the first color. Blended keys
    # put entries at the ends and evenly between; distinct keys center them in equal blocks.
    if state.blended:
        fracs = [i / (n - 1) for i in range(n)] if n > 1 else [0.5]
    else:
        fracs = [(i + 0.5) / n for i in range(n)]

    if b:
        # As in ChimeraX, the border is a filled box behind the bar, b pixels larger all round.
        body.append(f'<rect x="{-b:g}" y="{-b:g}" width="{W + 2 * b:g}" height="{H + 2 * b:g}"'
                    f' fill="{state.border_color}"/>')
        extent(-b, -b, W + b, H + b)
    if state.blended:
        # A vertical gradient runs from the bottom (y1=1) to the top (y2=0).
        x2, y1, y2 = ("0", "1", "0") if state.vertical else ("1", "0", "0")
        stops = "".join(f'<stop offset="{f:.4f}" stop-color="{c}"/>' for f, (c, _) in zip(fracs, state.entries))
        defs.append(f'<linearGradient id="bar" x1="0" y1="{y1}" x2="{x2}" y2="{y2}">{stops}</linearGradient>')
        body.append(f'<rect x="0" y="0" width="{W:g}" height="{H:g}" fill="url(#bar)"/>')
    else:
        for i, (c, _) in enumerate(state.entries):
            if state.vertical:
                body.append(f'<rect x="0" y="{H - (i + 1) * H / n:.3f}" width="{W:g}" height="{H / n:.3f}"'
                            f' fill="{c}"/>')
            else:
                body.append(f'<rect x="{i * W / n:.3f}" y="0" width="{W / n:.3f}" height="{H:g}" fill="{c}"/>')
    extent(0, 0, W, H)

    labeled = [(f, label) for f, (_, label) in zip(fracs, state.entries) if label]
    widest = max((_text_width(label, fs, state.bold) for _, label in labeled), default=0)
    gap, tl, tt = state.label_gap, state.tick_px, state.tick_thickness
    for f, label in labeled:
        width = _text_width(label, fs, state.bold)
        if state.vertical:
            yc = H - f * H                     # the label's center line
            # ChimeraX aligns vertical labels on the decimal point. All labels have the
            # same number of decimals, so right-aligning them gives the same result.
            if state.labels_before:
                x_end, tick_x = -gap, -b - tl
            else:
                x_end, tick_x = W + gap + widest, W + b
            body.append(f'<text x="{x_end:.2f}" y="{yc + 0.35 * fs:.2f}" text-anchor="end"'
                        f' fill="{state.label_color}">{escape(label)}</text>')
            extent(x_end - width, yc - ascent / 2, x_end, yc + ascent / 2)
            if tl:
                body.append(f'<rect x="{tick_x:.2f}" y="{yc - tt / 2:.2f}" width="{tl:g}" height="{tt:g}"'
                            f' fill="{state.border_color}"/>')
        else:
            xc = f * W                         # the label's center
            if state.labels_before:
                base, tick_y = -gap, -b - tl
            else:
                base, tick_y = H + gap + ascent, H + b
            body.append(f'<text x="{xc:.2f}" y="{base:.2f}" text-anchor="middle"'
                        f' fill="{state.label_color}">{escape(label)}</text>')
            extent(xc - width / 2, base - ascent, xc + width / 2, base + 0.2 * fs)
            if tl:
                body.append(f'<rect x="{xc - tt / 2:.2f}" y="{tick_y:.2f}" width="{tt:g}" height="{tl:g}"'
                            f' fill="{state.border_color}"/>')

    if title:
        dx, dy = title_offset(state)
        base = -dy - 0.2 * fs                  # lift the baseline so descenders clear the key
        body.append(f'<text x="{dx:.2f}" y="{base:.2f}" text-anchor="start"'
                    f' fill="{state.label_color}">{escape(title)}</text>')
        extent(dx, base - ascent, dx + _text_width(title, fs, state.bold), base + 0.2 * fs)
