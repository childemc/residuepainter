"""Store dataset values as residue attributes, and run ChimeraX commands to display them.

Each dataset's values are stored on the structure's residues as a float attribute
(rp_<name>). Residues without a value get None, which ChimeraX's "byattribute" commands
treat as "no value". The display functions then run ordinary ChimeraX commands, so every
change appears in the Log and could be repeated by hand.

Careful points about ChimeraX atom specs:

* Commands work on the whole model (such as '#1'), or on the model plus a residue
  attribute test (such as '#1::rp_label_text'). They never name residues by chain:
  ChimeraX writes a blank chain ID as '/?', which is ambiguous.
* A bare attribute test ('#1::rp_rmsf') tests whether the value is true, so a value of
  0.0 counts as false. Use a comparison or do the test in Python instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .dataset import Dataset, ResidueKey
from .legend import clear_legend
from .palettes import DEFAULT_PALETTE_NAME, Palette
from .size_key import size_range

REGISTERER = "Residue Painter"      # shown by ChimeraX as the owner of the attributes
ATTR_PREFIX = "rp_"                 # prefix of every attribute this tool registers
ABS_SUFFIX = "_abs"                 # attribute with |value|, for the "magnitude" size mode
FILTER_SUFFIX = "_flt"              # copy of a dataset's values with filtered-out residues set to None
LABEL_ATTR = "rp_label_text"        # per-residue label text for the Labels row


@dataclass
class ColorChannel:
    """Settings for the Color row.

    Attributes:
        enabled: Whether the row is checked.
        dataset_name: The dataset to color by, or None.
        palette_name: The palette to color with.
        no_value_color: The color ('#rrggbb') for residues without a value.
        color_ribbons: Whether to color ribbons.
        color_atoms: Whether to color atoms.
        color_surface: Whether to color the molecular surface (which is created if needed).
    """

    enabled: bool = False
    dataset_name: str | None = None
    palette_name: str = DEFAULT_PALETTE_NAME
    no_value_color: str = "#808080"
    color_ribbons: bool = True
    color_atoms: bool = True
    color_surface: bool = False


@dataclass
class SizeChannel:
    """Settings for the Worm row (ribbon thickness) or the Atoms row (atom size).

    Attributes:
        enabled: Whether the row is checked.
        dataset_name: The dataset to size by, or None.
        min_size: The radius (in Å) for the low end of the mapping range.
        max_size: The radius for the high end.
        no_value_size: The radius for residues without a value.
        mode: "linear" sizes by value from the low end to the high end of the range.
            "magnitude" sizes by the absolute value from 0 to the largest absolute value,
            for signed data where large changes of either sign matter.
        style: Atoms row only. "ball" draws ball and stick (bonds stay visible); "sphere"
            draws space-filling spheres.
    """

    enabled: bool = False
    dataset_name: str | None = None
    min_size: float = 0.1
    max_size: float = 2.0
    no_value_size: float = 0.1
    mode: str = "linear"
    style: str = "ball"


@dataclass
class FilterSettings:
    """Settings for the Filter row, which applies to every other display row.

    Only residues whose value in the filter dataset is from ``low`` to ``high`` (both
    included) are painted. The other residues, including those without a value in the
    filter dataset, are painted as having no data.

    Attributes:
        enabled: Whether the row is checked.
        dataset_name: The dataset whose values decide which residues pass, or None.
        low: The lowest value kept, or None for no lower limit.
        high: The highest value kept, or None for no upper limit.
    """

    enabled: bool = False
    dataset_name: str | None = None
    low: float | None = None
    high: float | None = None

    def passes(self, value: float | None) -> bool:
        """Return True if a residue with this filter-dataset value should be painted.

        Args:
            value: The residue's value in the filter dataset, or None if it has none.

        Returns:
            True if the value is within the bounds. A missing value never passes.
        """
        if value is None:
            return False
        return (self.low is None or value >= self.low) and (self.high is None or value <= self.high)

    def describe(self) -> str:
        """Describe the bounds for log messages, such as "1 to 2" or ">= 1.5"."""
        if self.low is not None and self.high is not None:
            return f"{self.low:g} to {self.high:g}"
        if self.low is not None:
            return f">= {self.low:g}"
        return f"<= {self.high:g}" if self.high is not None else "has data"


@dataclass
class LabelSettings:
    """Settings for the Labels row.

    Attributes:
        enabled: Whether the row is checked.
        dataset_name: The dataset whose values are shown, or None.
        decimals: The number of decimal places in each label.
        top_n: Label only this many residues, those with the largest absolute values.
            None labels every residue with a value.
    """

    enabled: bool = False
    dataset_name: str | None = None
    decimals: int = 2
    top_n: int | None = None


def settings_from_dict(cls, data: dict):
    """Rebuild a settings dataclass from a dictionary saved in a session.

    Keys the class doesn't have (from older or newer versions of the tool) are ignored,
    and missing keys get the class's defaults, so old sessions still open.

    Args:
        cls: The dataclass to create, such as ColorChannel.
        data: The saved dictionary.

    Returns:
        A new instance of ``cls``.
    """
    known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
    return cls(**known)


def derived_attr_names(attr_name: str) -> set[str]:
    """Return every residue attribute that a dataset uses.

    Args:
        attr_name: The dataset's attribute name.

    Returns:
        The attribute itself, its absolute-value copy, and the filtered copies of both.
    """
    return {attr_name, attr_name + ABS_SUFFIX, attr_name + FILTER_SUFFIX, attr_name + FILTER_SUFFIX + ABS_SUFFIX}


def make_attr_name(dataset_name: str, existing: set[str]) -> str:
    """Make a residue attribute name for a new dataset.

    The name is "rp_" plus the dataset name in lower case, with anything other than
    letters, digits and underscores replaced. A number is added if any attribute it would
    use (see derived_attr_names) is already used by another dataset. For example, a
    dataset named "rmsf flt" must not get "rp_rmsf_flt", which is the filtered copy of an
    existing "rp_rmsf".

    Args:
        dataset_name: The dataset's name.
        existing: The attribute names of the datasets already loaded.

    Returns:
        The new attribute name.
    """
    base = re.sub(r"\W+", "_", dataset_name.strip().lower()).strip("_") or "data"
    if base[0].isdigit():
        base = "d" + base          # attribute names can't start with a digit
    base = ATTR_PREFIX + base
    taken = set().union(*(derived_attr_names(a) for a in existing))
    name, n = base, 2
    while derived_attr_names(name) & taken:
        name = f"{base}_{n}"
        n += 1
    return name


def _register(session, attr_name: str, attr_type=float) -> None:
    """Register a residue attribute with ChimeraX.

    Registered attributes are saved in sessions and can be used in commands. Registering
    the same name again is harmless.

    Args:
        session: The ChimeraX session.
        attr_name: The attribute's name.
        attr_type: The attribute's type (float for values, str for label text).
    """
    from chimerax.atomic import Residue
    Residue.register_attr(session, attr_name, REGISTERER, attr_type=attr_type, can_return_none=True)


def store_dataset(session, structure, dataset: Dataset, residues: dict[ResidueKey, object]) -> None:
    """Store a dataset's values on the structure's residues.

    The values go in the float attribute dataset.attr_name, and their absolute values in
    attr_name + '_abs' (for the "magnitude" size mode). Every other residue gets None.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure to store values on.
        dataset: The dataset.
        residues: The matched Residue for each key, from match_to_structure.
    """
    abs_name = dataset.attr_name + ABS_SUFFIX
    _register(session, dataset.attr_name)
    _register(session, abs_name)
    # Look residues up by id(), since the keys are residue objects matched earlier.
    matched = {id(r): key for key, r in residues.items()}
    for r in structure.residues:
        key = matched.get(id(r))
        value = None if key is None else dataset.values[key]
        setattr(r, dataset.attr_name, value)
        setattr(r, abs_name, None if value is None else abs(value))


def remove_dataset(structure, dataset: Dataset) -> None:
    """Clear a dataset's values, and its filtered copies, from the structure's residues.

    Args:
        structure: The AtomicStructure.
        dataset: The dataset being removed.
    """
    names = derived_attr_names(dataset.attr_name)
    for r in structure.residues:
        for name in names:
            if getattr(r, name, None) is not None:
                setattr(r, name, None)


def residues_with_data(structure, attr_name: str):
    """Return the residues that have a value for an attribute.

    Args:
        structure: The AtomicStructure.
        attr_name: The residue attribute.

    Returns:
        A chimerax.atomic.Residues collection.
    """
    from chimerax.atomic import Residues
    return Residues([r for r in structure.residues if getattr(r, attr_name, None) is not None])


# ---- filter ------------------------------------------------------------------

def filtered_attr(session, structure, dataset: Dataset, flt: FilterSettings | None = None,
                  filter_dataset: Dataset | None = None) -> str:
    """Choose the attribute to paint a dataset with, applying the filter if it is on.

    With the filter on, the dataset's values are copied to attr_name + '_flt' (and its
    '_abs'), with None for every residue whose filter_dataset value fails the filter.
    Painting from the copy makes every display row treat those residues as having no
    data, while the dataset's own values stay unchanged.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        dataset: The dataset a display row paints with.
        flt: The filter settings, or None.
        filter_dataset: The dataset the filter tests, or None.

    Returns:
        The dataset's own attribute if the filter is off, otherwise the filtered copy.
    """
    if flt is None or not flt.enabled or filter_dataset is None:
        return dataset.attr_name
    name = dataset.attr_name + FILTER_SUFFIX
    _register(session, name)
    _register(session, name + ABS_SUFFIX)
    with_data = kept = 0
    for r in structure.residues:
        value = getattr(r, dataset.attr_name, None)
        if value is not None:
            with_data += 1
            if flt.passes(getattr(r, filter_dataset.attr_name, None)):
                kept += 1
            else:
                value = None
        setattr(r, name, value)
        setattr(r, name + ABS_SUFFIX, None if value is None else abs(value))
    session.logger.info(f"Filter {filter_dataset.name} {flt.describe()}: painting {kept} of {with_data}"
                        f" residues with {dataset.name} data in {structure.atomspec}")
    return name


# ---- color -------------------------------------------------------------------

def apply_color(session, structure, dataset: Dataset, channel: ColorChannel, palette: Palette,
                attr: str | None = None) -> None:
    """Color the structure by value with 'color byattribute'.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure to color.
        dataset: The dataset to color by. Its mapping range stretches the palette.
        channel: The Color row's settings (targets and no-data color).
        palette: The palette to use.
        attr: The attribute to color by. It defaults to the dataset's own attribute; pass
            the result of filtered_attr to apply the filter.
    """
    attr = attr or dataset.attr_name
    target = ""                     # 'a' atoms, 'c' cartoon (ribbons), 's' surfaces
    if channel.color_atoms:
        target += "a"
    if channel.color_ribbons:
        target += "c"
    if channel.color_surface:
        target += "s"
        if not _has_surface(structure):
            _run(session, f"surface {structure.atomspec}")
    if not target:
        return
    vmin, vmax = dataset.mapping_range()
    _run(session, f"color byattribute r:{attr} {structure.atomspec} target {target}"
                  f" palette {palette.color_spec(vmin, vmax)} noValueColor {channel.no_value_color}")


def reset_color(session, structure) -> None:
    """Return the structure to ChimeraX's default colors (by chain, with element colors for heteroatoms).

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
    """
    _run(session, f"color {structure.atomspec} bypolymer")
    _run(session, f"color {structure.atomspec} byhetero")


# The color key (legend) is in legend.py.


# ---- worm and atom size ------------------------------------------------------

def apply_worm(session, structure, dataset: Dataset, channel: SizeChannel, attr: str | None = None) -> None:
    """Show the ribbon as a worm whose thickness follows the value ('cartoon byattribute').

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        dataset: The dataset to size by.
        channel: The Worm row's settings.
        attr: The attribute to size by, as for apply_color.
    """
    attr, lo, hi = _size_mapping(dataset, channel, attr)
    _run(session, f"cartoon {structure.atomspec}")       # the worm needs the cartoon shown
    _run(session, f"cartoon byattribute r:{attr} {structure.atomspec}"
                  f" {lo:.6g}:{channel.min_size:.6g} {hi:.6g}:{channel.max_size:.6g}"
                  f" noValueRadius {channel.no_value_size:.6g}")


def hide_worm(session, structure) -> None:
    """Turn the worm off and return to the normal ribbon.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
    """
    _run(session, f"cartoon byattribute off {structure.atomspec}")


def apply_atom_size(session, structure, dataset: Dataset, channel: SizeChannel, attr: str | None = None) -> None:
    """Show atoms sized by value ('size byattribute'), as ball and stick or spheres.

    The heavy atoms of residues with data are shown first. Solvent, ions and hydrogens
    without data are not shown, so they don't crowd the view.

    Ball-and-stick style draws each ball at its atom radius times the structure's ball
    scale (0.25 by default). To make the balls the sizes the user chose, the ball scale is
    set to 1. The caller must remember the old ball scale and restore it with
    set_ball_scale when the Atoms row is undone.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        dataset: The dataset to size by.
        channel: The Atoms row's settings.
        attr: The attribute to size by, as for apply_color.
    """
    # Choose which atoms to show by the (possibly filtered) attribute before
    # _size_mapping swaps in the '_abs' attribute for magnitude mode.
    atoms = residues_with_data(structure, attr or dataset.attr_name).atoms
    attr, lo, hi = _size_mapping(dataset, channel, attr)
    atoms = atoms.filter(atoms.element_names != "H")
    atoms.displays = True
    session.logger.info(f"Showing {len(atoms)} heavy atoms of residues with {dataset.name} data")
    style = "ball" if channel.style == "ball" else "sphere"
    if style == "ball" and structure.ball_scale != 1.0:
        set_ball_scale(session, structure, 1.0)
    _run(session, f"size byattribute r:{attr} {structure.atomspec}"
                  f" {lo:.6g}:{channel.min_size:.6g} {hi:.6g}:{channel.max_size:.6g}"
                  f" noValueRadius {channel.no_value_size:.6g} style {style}")


def set_ball_scale(session, structure, scale: float) -> None:
    """Set the structure's ball scale (the ball size in ball-and-stick, as a fraction of the atom radius).

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        scale: The new ball scale.
    """
    _run(session, f"size {structure.atomspec} ballScale {scale:.6g}")


def reset_atom_size(session, structure) -> None:
    """Return every atom to its default radius and to stick style.

    This does not restore the ball scale; see apply_atom_size.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
    """
    _run(session, f"size {structure.atomspec} atomRadius default")
    _run(session, f"style {structure.atomspec} stick")


def _size_mapping(dataset: Dataset, channel: SizeChannel, attr: str | None = None) -> tuple[str, float, float]:
    """Work out what to size by and which values get the smallest and largest sizes.

    Args:
        dataset: The dataset to size by.
        channel: The row's settings.
        attr: The attribute to size by, or None for the dataset's own.

    Returns:
        (attribute, value given min_size, value given max_size). In "magnitude" mode the
        attribute is the '_abs' copy, sized from 0 to the largest absolute value in the
        mapping range.
    """
    attr = attr or dataset.attr_name
    # The size key uses the same range, so the circles match what is drawn.
    lo, hi = size_range(dataset, channel.mode)
    return (attr + ABS_SUFFIX if channel.mode == "magnitude" else attr), lo, hi


# ---- labels ------------------------------------------------------------------

def apply_labels(session, structure, dataset: Dataset, settings: LabelSettings, attr: str | None = None) -> None:
    """Label residues with their values: all of them, or only the top N by absolute value.

    The formatted text is stored in a string residue attribute. One 'label ... attribute'
    command then labels exactly the residues that have text, which avoids naming residues
    by chain (see the module notes).

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        dataset: The dataset whose values are shown.
        settings: The Labels row's settings.
        attr: The attribute to read values from, as for apply_color.
    """
    attr = attr or dataset.attr_name
    clear_labels(session, structure)
    _register(session, LABEL_ATTR, str)
    with_values = [(r, getattr(r, attr, None)) for r in structure.residues]
    with_values = [(r, v) for r, v in with_values if v is not None]
    if settings.top_n:
        with_values.sort(key=lambda rv: abs(rv[1]), reverse=True)
        with_values = with_values[:settings.top_n]
    for r, v in with_values:
        setattr(r, LABEL_ATTR, f"{v:.{settings.decimals}f}")
    if with_values:
        _run(session, f"label {structure.atomspec}::{LABEL_ATTR} residues attribute {LABEL_ATTR}")


def clear_labels(session, structure) -> None:
    """Remove the labels this tool made, leaving the user's own labels alone.

    The tool's labels are on the residues that have label text, so only those are
    deleted, and their text is cleared.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
    """
    if not any(getattr(r, LABEL_ATTR, None) for r in structure.residues):
        return
    _run(session, f"label delete {structure.atomspec}::{LABEL_ATTR} residues")
    for r in structure.residues:
        if getattr(r, LABEL_ATTR, None) is not None:
            setattr(r, LABEL_ATTR, None)


# ---- B-factor ----------------------------------------------------------------

def write_bfactor(session, structure, dataset: Dataset, no_value: float = 0.0) -> None:
    """Copy a dataset's values into the B-factors of each residue's atoms.

    B-factors are kept when the structure is saved as PDB or mmCIF, so the values travel
    with the file. This overwrites the existing B-factors; the tool asks the user first.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
        dataset: The dataset to write.
        no_value: The B-factor given to residues without a value.
    """
    count = 0
    for r in structure.residues:
        value = getattr(r, dataset.attr_name, None)
        if value is not None:
            count += 1
        r.atoms.bfactors = no_value if value is None else value
    session.logger.info(f"Wrote {dataset.name} values to B-factors of {count} residues"
                        f" in {structure.atomspec} (residues without data set to {no_value:g})")


# ---- reset -------------------------------------------------------------------

def reset_display(session, structure) -> None:
    """Undo everything the display rows did.

    This gives default colors, turns the worm off, returns atoms to their default size
    and stick style, shows every residue's cartoon, and removes the tool's labels and the
    legend. It does not restore the ball scale; see apply_atom_size.

    Args:
        session: The ChimeraX session.
        structure: The AtomicStructure.
    """
    hide_worm(session, structure)
    reset_color(session, structure)
    reset_atom_size(session, structure)
    _run(session, f"show {structure.atomspec} target c")
    clear_labels(session, structure)
    clear_legend(session)


def _has_surface(structure) -> bool:
    """Return True if the structure already has a molecular surface."""
    from chimerax.atomic import MolecularSurface
    return any(isinstance(m, MolecularSurface) for m in structure.child_models())


def _run(session, command: str) -> None:
    """Run a ChimeraX command, which also records it in the Log."""
    from chimerax.core.commands import run
    run(session, command)
