"""Size keys: circles that show the worm and atom sizes at the current zoom.

Each key is a row of circles. A circle's diameter is the worm's (or ball's) diameter at
one value, drawn at the scale the structure is shown at. The values are the same as the
color key's labels, and are written under the circles.

A structure is 3D and the key is 2D, so the key can match only one depth. Like
ChimeraX's own scale bar, the key uses the size of a pixel at the center of rotation
(view.pixel_size()), and is redrawn whenever that or the window size changes. With an
orthographic camera ('camera ortho') every depth has the same scale, so the key is exact
everywhere. With perspective, worm nearer the viewer looks bigger than the key, and worm
farther away smaller.

The layout (where each circle and label goes) is worked out by a plain function,
layout_rows, which both the on-screen drawing and the SVG export use. The rest of the
module is the ChimeraX overlay model that draws the key, and the code that places it
above the color key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from .dataset import Dataset
from .legend import (AUTO_COLOR, KeyState, LegendSettings, _text_width, format_labels,
                     label_values, title_position)
from .palettes import Palette

# The overlay model's name, as shown in the Model Panel.
MODEL_NAME = "Size key"

# The circles' fill when they can't show the palette's colors.
NEUTRAL_FILL = "#a0a0a0"

# Spacing, as fractions of the font size: between circles, between a row's title and its
# circles, between circles and their labels, and between rows.
COLUMN_GAP = 0.6
LINE_GAP = 0.25
ROW_GAP = 0.7

# The gap in pixels between the color key's title (or a vertical key's labels) and the
# size key.
KEY_GAP = 12

# The smallest circle drawn, in pixels, so a very thin worm still shows as a dot.
MIN_DIAMETER = 1.0

# The largest image drawn, in pixels. When zoomed in far enough that the circles would be
# bigger than this, the key is not drawn, as ChimeraX does with a key too small to draw.
MAX_IMAGE = 8192


@dataclass
class SizeRow:
    """One size key: a title and a row of circles.

    Attributes:
        title: The row's title, for example "Worm: RMSF".
        values: The value at each circle.
        labels: Each value as text, written under its circle.
        radii: The worm or ball radius at each value, in Å.
        fills: Each circle's fill color, as '#rrggbb'.
        kind: "worm" or "atoms".
        dataset_name: The dataset the row sizes by.
        mode: The row's size mode, "linear" or "magnitude".
        mapping: The (value, radius) pairs at the ends of the mapping: the value given the
            smallest radius and the value given the largest.
        no_value_radius: The radius of residues without data, in Å.
    """

    title: str
    values: list[float]
    labels: list[str]
    radii: list[float]
    fills: list[str]
    kind: str = "worm"
    dataset_name: str = ""
    mode: str = "linear"
    mapping: list = field(default_factory=list)
    no_value_radius: float = 0.0


# ---- values and sizes ----------------------------------------------------------

def size_range(dataset: Dataset, mode: str) -> tuple[float, float]:
    """Return the values that get the smallest and the largest size.

    Args:
        dataset: The dataset to size by.
        mode: "linear" sizes from the low end of the mapping range to the high end.
            "magnitude" sizes by absolute value, from 0 to the largest absolute value in
            the mapping range.

    Returns:
        (low, high). The two are never equal: a zero-width linear range is widened by 0.5
        on each side, because ChimeraX needs two different values, and a magnitude range
        of 0 becomes 0 to 1.
    """
    vmin, vmax = dataset.mapping_range()
    if mode == "magnitude":
        hi = max(abs(vmin), abs(vmax))
        return 0.0, hi if hi > 0 else 1.0
    if vmax == vmin:
        return vmin - 0.5, vmax + 0.5
    return vmin, vmax


def radius_at(value: float, low: float, high: float, min_radius: float, max_radius: float) -> float:
    """Return the radius ChimeraX gives a value, sizing linearly from low to high.

    Values outside the range get the end radii, as in ChimeraX.

    Args:
        value: The value.
        low: The value given min_radius.
        high: The value given max_radius.
        min_radius: The smallest radius, in Å.
        max_radius: The largest radius, in Å.

    Returns:
        The radius, in Å.
    """
    t = (value - low) / (high - low)
    t = min(1.0, max(0.0, t))
    return min_radius + t * (max_radius - min_radius)


def size_row(kind: str, dataset: Dataset, channel, settings: LegendSettings,
             palette: Palette | None = None) -> SizeRow:
    """Build the size key for a Worm or Atoms row.

    Args:
        kind: "worm" or "atoms".
        dataset: The dataset the row sizes by.
        channel: The row's SizeChannel settings (sizes and mode).
        settings: The legend settings, which give the number of circles and the decimals.
        palette: The palette to fill the circles with, or None for NEUTRAL_FILL. It is
            used only in linear mode: in magnitude mode a circle stands for both +v and -v,
            which have different colors.

    Returns:
        The row.
    """
    low, high = size_range(dataset, channel.mode)
    values = label_values(low, high, settings.num_labels)
    radii = [radius_at(v, low, high, channel.min_size, channel.max_size) for v in values]
    if palette is not None and channel.mode == "linear":
        # Color the way the Color row does: by position in the dataset's mapping range.
        vmin, vmax = dataset.mapping_range()
        span = (vmax - vmin) or 1.0
        fills = [palette.color_at(min(1.0, max(0.0, (v - vmin) / span))) for v in values]
    else:
        fills = [NEUTRAL_FILL] * len(values)
    name = f"|{dataset.name}|" if channel.mode == "magnitude" else dataset.name
    return SizeRow(title=f"{'Worm' if kind == 'worm' else 'Atoms'}: {name}", values=values,
                   labels=format_labels(values, settings.decimals), radii=radii, fills=fills,
                   kind=kind, dataset_name=dataset.name, mode=channel.mode,
                   mapping=[(low, channel.min_size), (high, channel.max_size)],
                   no_value_radius=channel.no_value_size)


def row_from_dict(d: dict) -> SizeRow:
    """Make a SizeRow from a dict saved in a session, ignoring keys it doesn't know.

    Args:
        d: The dict, from dataclasses.asdict.

    Returns:
        The row.
    """
    known = SizeRow.__dataclass_fields__
    row = SizeRow(**{k: v for k, v in d.items() if k in known})
    row.mapping = [tuple(pair) for pair in row.mapping]     # sessions may give lists back
    return row


# ---- layout ----------------------------------------------------------------------

@dataclass
class Circle:
    """A circle in a size key's layout, in pixels.

    Attributes:
        cx: The center's x.
        cy: The center's y, measured down from the top.
        d: The diameter.
        fill: The fill color, as '#rrggbb'.
    """

    cx: float
    cy: float
    d: float
    fill: str


@dataclass
class Text:
    """A line of text in a size key's layout, in pixels.

    Attributes:
        x: The x of the text's left edge ("start") or center ("middle").
        y: The baseline's y, measured down from the top.
        text: The text.
        anchor: "start" or "middle", as in SVG's text-anchor.
    """

    x: float
    y: float
    text: str
    anchor: str = "start"


@dataclass
class Layout:
    """Where everything in a size key goes.

    Coordinates are in pixels, with the origin at the top-left and y pointing down, as in
    both Qt and SVG.

    Attributes:
        width: The width of the whole key.
        height: The height of the whole key.
        circles: The circles.
        texts: The titles and value labels.
        px_per_angstrom: The scale the circles were drawn at, in pixels per Å.
    """

    width: float = 0.0
    height: float = 0.0
    circles: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    px_per_angstrom: float = 0.0


def layout_rows(rows: list[SizeRow], px_per_angstrom: float, font_size: float, text_width,
                ascent: float | None = None, descent: float | None = None) -> Layout:
    """Lay out size keys, one above another, in the order given.

    Each row is a title, then the circles side by side with their centers on one line,
    then each circle's value centered under it. Each circle gets a column as wide as the
    circle or its label, whichever is wider.

    Args:
        rows: The size keys.
        px_per_angstrom: How many pixels one Å spans at the reference depth.
        font_size: The font size in pixels, which also sets the spacing.
        text_width: A function giving a text's width in pixels.
        ascent: The font's height above the baseline. The default is 0.75 × font_size.
        descent: The font's depth below the baseline. The default is 0.25 × font_size.

    Returns:
        The layout.
    """
    ascent = 0.75 * font_size if ascent is None else ascent
    descent = 0.25 * font_size if descent is None else descent
    out = Layout(px_per_angstrom=px_per_angstrom)
    y = 0.0
    for i, row in enumerate(rows):
        if i:
            y += ROW_GAP * font_size
        out.texts.append(Text(0.0, y + ascent, row.title))
        width = text_width(row.title)
        y += ascent + descent + LINE_GAP * font_size

        diameters = [max(MIN_DIAMETER, 2 * r * px_per_angstrom) for r in row.radii]
        tallest = max(diameters, default=0.0)
        center_y = y + tallest / 2
        label_y = y + tallest + LINE_GAP * font_size + ascent
        x = 0.0
        for j, (d, label, fill) in enumerate(zip(diameters, row.labels, row.fills)):
            if j:
                x += COLUMN_GAP * font_size
            column = max(d, text_width(label))
            out.circles.append(Circle(x + column / 2, center_y, d, fill))
            out.texts.append(Text(x + column / 2, label_y, label, "middle"))
            x += column
        width = max(width, x)
        y = label_y + descent
        out.width = max(out.width, width)
    out.height = y
    return out


def anchor_position(state: KeyState | None, settings: LegendSettings, window: tuple[float, float],
                    key_size: tuple[float, float] = (0.0, 0.0), text_width=None,
                    line_height: float | None = None) -> tuple[float, float]:
    """Work out where the size key's lower-left corner goes, as fractions of the window.

    Above a horizontal color key: the size key sits above the key's title, lined up with
    the title's left edge. If it would go off the top of the window, it goes below the
    key and its labels instead.

    Beside a vertical color key: the size key sits level with the bar's bottom, to the
    right of the key and its labels. If it would go off the right edge, it goes to the
    left instead (vertical keys are often at the right edge).

    Without a color key, the size key goes where the color key would.

    Args:
        state: The color key's layout, or None if no color key is shown.
        settings: The legend settings, for the default place and the font size.
        window: The window's width and height in pixels.
        key_size: The size key's width and height, as fractions of the window.
        text_width: A function giving the width in pixels of one of the color key's
            labels. The default estimates it from the font size.
        line_height: The height in pixels of one line of the color key's text (its title
            or labels). The default is 1.25 × the font size.

    Returns:
        (x, y) as fractions of the window.
    """
    w, h = window
    kw, kh = key_size[0] * w, key_size[1] * h            # the size key, in pixels
    if state is None:
        return tuple(settings.pos)
    if text_width is None:
        def text_width(t):
            return _text_width(t, state.font_size, state.bold)
    if line_height is None:
        line_height = 1.25 * state.font_size
    b = state.border_px
    bar_x, bar_y = state.pos[0] * w, state.pos[1] * h      # the bar's lower-left, in pixels
    bar_w, bar_h = state.bar_px
    if state.vertical:
        widest = max((text_width(label) for _, label in state.entries if label), default=0.0)
        labels = state.label_gap - b + widest              # from the border's edge to the labels' far edge
        right = bar_x + bar_w + b + (0 if state.labels_before else labels) + KEY_GAP
        left = bar_x - b - (labels if state.labels_before else 0) - KEY_GAP - kw
        x = right if right + kw <= w or left < 0 else left
        return x / w, (bar_y - b) / h
    tx, ty = title_position(state)
    above = ty * h + line_height + KEY_GAP
    if above + kh <= h:
        return tx, above / h
    # Below the bar, and below its labels if they are on that side.
    below = bar_y - b - (0 if state.labels_before else state.label_gap - b + line_height) - KEY_GAP - kh
    return tx, below / h


# ---- export ----------------------------------------------------------------------

def summary_text(rows: list[SizeRow]) -> str:
    """Describe size keys in plain text: the mapping and each circle's value and radius.

    Args:
        rows: The size keys.

    Returns:
        The text, with one section per row. It is empty if there are no rows.
    """
    sections = []
    for row in rows:
        what = "Worm (ribbon) radius" if row.kind == "worm" else "Atom radius"
        lines = [f"Residue Painter size key: {row.title}", "",
                 f"Sizes:          {what}",
                 f"Dataset:        {row.dataset_name}",
                 f"Mode:           {row.mode}" + (" (sized by |value|)" if row.mode == "magnitude" else "")]
        if len(row.mapping) == 2:
            (lo, rlo), (hi, rhi) = row.mapping
            lines.append(f"Mapping:        {lo:g} -> {rlo:g} Å, {hi:g} -> {rhi:g} Å"
                         " (values outside get the end sizes)")
        lines += [f"No-data radius: {row.no_value_radius:g} Å", "",
                  "Circles (value, radius in Å, diameter in Å):"]
        width = max((len(label) for label in row.labels), default=0)
        for label, r in zip(row.labels, row.radii):
            lines.append(f"  {label:>{max(width, 8)}}  {r:8.3f}  {2 * r:8.3f}")
        lines.append("")
        sections.append("\n".join(lines))
    return "\n".join(sections)


def svg_elements(lay: Layout, dx: float, dy: float, text_color: str = AUTO_COLOR,
                 outline: str = AUTO_COLOR) -> tuple[list[str], tuple[float, float, float, float]]:
    """Draw a size key's layout as SVG elements.

    Args:
        lay: The layout, from layout_rows.
        dx: Where the layout's left edge goes, in the SVG's coordinates.
        dy: Where the layout's top edge goes, in the SVG's coordinates.
        text_color: The text color.
        outline: The circles' outline color.

    Returns:
        (elements, extent): the SVG elements, and the box (x1, y1, x2, y2) they cover.
    """
    out = []
    for c in lay.circles:
        out.append(f'<circle cx="{c.cx + dx:.2f}" cy="{c.cy + dy:.2f}" r="{c.d / 2:.3f}"'
                   f' fill="{c.fill}" stroke="{outline}" stroke-width="1"/>')
    for t in lay.texts:
        anchor = ' text-anchor="middle"' if t.anchor == "middle" else ""
        out.append(f'<text x="{t.x + dx:.2f}" y="{t.y + dy:.2f}"{anchor}'
                   f' fill="{text_color}">{escape(t.text)}</text>')
    return out, (dx, dy, dx + lay.width, dy + lay.height)


# ---- ChimeraX --------------------------------------------------------------------

def _model_class():
    """Define the overlay model class.

    The class is defined inside a function so that this module can be imported without
    ChimeraX, for the unit tests. It is made once and kept.
    """
    global _SizeKeyModel
    if _SizeKeyModel is not None:
        return _SizeKeyModel
    from chimerax.core.models import Model

    class SizeKeyModel(Model):
        """A 2D overlay that draws size keys, redrawn whenever the zoom or window changes.

        Attributes:
            rows: The size keys, drawn top to bottom.
            settings: The legend settings, for the font and the default place.
        """

        pickable = False
        casts_shadows = False
        has_scene_bounds = False
        # Not saved in sessions: the tool saves the rows and draws the key again.
        SESSION_SAVE = False

        def __init__(self, session):
            super().__init__(MODEL_NAME, session)
            self.rows: list[SizeRow] = []
            self.settings = LegendSettings()
            self._drawn_for = None       # what the current image was drawn for; see _update
            self._hidden = True          # True when there is nothing to draw
            self._position = None        # where the image was last placed; see placement
            session.main_view.add_overlay(self)

        def delete(self):
            """Remove the overlay from the view, then delete the model."""
            self.session.main_view.remove_overlays([self], delete=False)
            super().delete()

        def set_rows(self, rows: list[SizeRow], settings: LegendSettings) -> None:
            """Change what the key shows, and draw it again.

            Args:
                rows: The size keys.
                settings: The legend settings.
            """
            self.rows = list(rows)
            self.settings = settings
            self._drawn_for = None
            self.redraw_needed()

        def draw(self, renderer, draw_pass):
            """Update the image if the scale or window changed, then draw it."""
            self._update(renderer)
            if self._hidden:
                return
            super().draw(renderer, draw_pass)

        def placement(self) -> tuple[float, float]:
            """Return the key's lower-left corner as fractions of the window.

            This is where the key was last drawn. Before it has been drawn (as without a
            GUI), the place is worked out from estimated text sizes.
            """
            if self._position is not None:
                return self._position
            from .legend import key_state, window_size
            return anchor_position(key_state(self.session), self.settings, window_size(self.session))

        def angstroms_per_pixel(self) -> float:
            """Return the size of a screen pixel in Å at the center of rotation, or 0 if unknown."""
            return self.session.main_view.pixel_size()

        def _place(self, key_size: tuple[float, float]) -> tuple[float, float]:
            """Work out where the key goes, measuring the color key's text as ChimeraX draws it.

            Args:
                key_size: The size key's width and height, as fractions of the window.

            Returns:
                The key's lower-left corner, as fractions of the window.
            """
            from Qt.QtGui import QFont
            from .legend import key_state, window_size
            state = key_state(self.session)
            text_width = line_height = None
            if state is not None:
                # The color key's font, at screen size.
                metrics = _metrics(QFont(state.font, state.font_size,
                                         QFont.Weight.Bold if state.bold else QFont.Weight.Normal, state.italic))

                def text_width(t):
                    return metrics.horizontalAdvance(t) + 6     # ChimeraX pads labels 3 pixels each side
                line_height = metrics.height()
            return anchor_position(state, self.settings, window_size(self.session), key_size,
                                   text_width, line_height)

        def _update(self, renderer) -> None:
            """Draw a new image if anything it depends on has changed.

            The image is redrawn when the pixel size changes (zooming), when the render
            size changes (resizing the window, or saving an image at another size), when
            the color key changes or moves, or when the background color changes the text
            color.
            """
            rw, rh = renderer.render_size()
            sw, sh = self.session.main_view.window_size
            if getattr(renderer, "image_save", False):
                # Saving an image at a size other than the window's: draw the key at the
                # same fraction of the image as it takes of the window, as ChimeraX's
                # color key does.
                scale = rw / sw if sw > 0 else 1.0
                aspect = (rw * sh) / (rh * sw) if rh * sw > 0 else 1.0
            else:
                scale = renderer.pixel_scale()      # 2 on high-resolution (Retina) screens
                aspect = 1.0
            psize = self.angstroms_per_pixel()
            from .legend import key_state
            drawn_for = (rw, rh, scale, aspect, psize, key_state(self.session), contrast_color(self.session))
            if drawn_for == self._drawn_for:
                return
            self._drawn_for = drawn_for
            if not self.rows or psize <= 0 or rw <= 0 or rh <= 0:
                self._hidden = True
                return
            # pixel_size is per screen pixel; the image is drawn in render pixels.
            rgba = self._image(px_per_angstrom=scale / psize, scale=scale)
            if rgba is None:
                self._hidden = True
                return
            self._hidden = False
            th, tw = rgba.shape[:2]
            # The place depends on the key's size, so it is worked out after drawing.
            pos = self._position = self._place((tw / rw, th / rh))
            x, y = -1 + 2 * pos[0], (-1 + 2 * pos[1]) * aspect   # window fractions to -1..1
            from chimerax.graphics.drawing import rgba_drawing
            rgba_drawing(self, rgba, (x, y), (2 * tw / rw, 2 * th / rh), opaque=False)

        def _image(self, px_per_angstrom: float, scale: float):
            """Paint the key with Qt.

            Args:
                px_per_angstrom: Render pixels per Å.
                scale: Render pixels per screen pixel, for the font size.

            Returns:
                The image as an RGBA array, or None if it would be too big to draw.
            """
            from Qt.QtCore import QPointF, Qt
            from Qt.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen
            s = self.settings
            # The same font as ChimeraX's color key, so the two keys match.
            font = QFont("Arial", max(1, int(s.font_size * scale)),
                         QFont.Weight.Bold if s.bold else QFont.Weight.Normal)
            metrics = _metrics(font)
            lay = layout_rows(self.rows, px_per_angstrom, font.pointSize(), metrics.horizontalAdvance,
                              metrics.ascent(), metrics.descent())
            pad = 2 * scale                       # room for the circles' outlines
            w, h = int(lay.width + 2 * pad + 1), int(lay.height + 2 * pad + 1)
            if w > MAX_IMAGE or h > MAX_IMAGE:
                return None
            ink = QColor(self._drawn_for[-1])      # the contrast color _update just read
            image = QImage(w, h, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            p = QPainter(image)
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setFont(font)
                p.setPen(QPen(ink, max(1.0, scale)))
                for c in lay.circles:
                    p.setBrush(QBrush(QColor(c.fill)))
                    p.drawEllipse(QPointF(c.cx + pad, c.cy + pad), c.d / 2, c.d / 2)
                for t in lay.texts:
                    x = t.x - metrics.horizontalAdvance(t.text) / 2 if t.anchor == "middle" else t.x
                    p.drawText(QPointF(x + pad, t.y + pad), t.text)
            finally:
                p.end()
            from chimerax.graphics.drawing import qimage_to_numpy
            return qimage_to_numpy(image)

    _SizeKeyModel = SizeKeyModel
    return SizeKeyModel


_SizeKeyModel = None


def _metrics(font):
    """Measure a font as it is drawn into an image.

    Text sizes depend on the device's resolution, and ChimeraX draws its color key into a
    QImage, so the font is measured against an image too, not the screen.

    Args:
        font: The QFont.

    Returns:
        A QFontMetricsF.
    """
    from Qt.QtGui import QFontMetricsF, QImage
    return QFontMetricsF(font, QImage(1, 1, QImage.Format.Format_ARGB32))


def contrast_color(session) -> str:
    """Return black or white, whichever stands out on the graphics background.

    Args:
        session: The ChimeraX session.

    Returns:
        '#000000' or '#ffffff'.
    """
    from chimerax.core.colors import contrast_with
    bg = session.main_view.background_color
    return "#000000" if contrast_with(list(bg)[:3])[0] == 0.0 else "#ffffff"


def get_size_key(session):
    """Return the size key model, or None if it isn't shown.

    Args:
        session: The ChimeraX session.
    """
    cls = _model_class()
    for m in session.models.list(type=cls):
        if not m.deleted:
            return m
    return None


def show_size_key(session, rows: list[SizeRow], settings: LegendSettings) -> None:
    """Show size keys, or update them if they are shown. With no rows, remove the key.

    Args:
        session: The ChimeraX session.
        rows: The size keys, drawn top to bottom.
        settings: The legend settings, for the font, the number of labels and the default
            place.
    """
    if not rows:
        remove_size_key(session)
        return
    key = get_size_key(session)
    if key is None:
        key = _model_class()(session)
        session.models.add([key], root_model=True)
    key.set_rows(rows, settings)


def remove_size_key(session) -> None:
    """Remove the size key, if it is shown.

    Args:
        session: The ChimeraX session.
    """
    key = get_size_key(session)
    if key is not None:
        session.models.close([key])


def svg_layout(session, font_size: float, bold: bool = False) -> tuple[Layout, tuple[float, float]] | None:
    """Lay out the shown size key for the SVG export, in screen pixels.

    Args:
        session: The ChimeraX session.
        font_size: The font size in pixels.
        bold: Whether the text is bold, for estimating text widths.

    Returns:
        (layout, (x, y)): the layout, and its top-left corner in window pixels measured
        from the window's top-left. None if no size key is shown or its scale is unknown.
    """
    from .legend import window_size
    key = get_size_key(session)
    if key is None or not key.rows:
        return None
    psize = key.angstroms_per_pixel()
    if psize <= 0:
        return None
    lay = layout_rows(key.rows, 1.0 / psize, font_size, lambda t: _text_width(t, font_size, bold))
    w, h = window_size(session)
    x, y = key.placement()
    return lay, (x * w, (1 - y) * h - lay.height)
