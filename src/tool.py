"""The Residue Painter tool window.

The window has three parts: a structure dropdown, a table of loaded datasets, and display
rows that paint the structure with those datasets. Apply runs the checked rows. The tool
remembers what it applied, so that unchecking a row and pressing Apply again undoes it.
"""

from __future__ import annotations

import copy
from dataclasses import asdict

from chimerax.core.tools import ToolInstance

from . import legend, mapping, size_key
from .dataset import Dataset, MatchReport, match_to_structure
from .legend import LegendSettings
from .mapping import ColorChannel, FilterSettings, LabelSettings, SizeChannel
from .palettes import DEFAULT_PALETTE_NAME, get_palette, grouped_palettes

# The version of the tool's part of a saved session.
SNAPSHOT_VERSION = 1
# Shown in the dataset dropdowns when no dataset is loaded.
NO_DATASET = "(no datasets loaded)"
# The no-data color buttons beside the color picker: button text to color.
NO_DATA_PRESETS = {"Grey": "#808080", "Black": "#000000"}
# The Atoms row's style menu: menu text to SizeChannel.style.
ATOM_STYLES = {"ball & stick": "ball", "spheres": "sphere"}
# The mouse button used to place the key, and the mode it gets back if its earlier mode
# is unknown.
LEGEND_MOUSE_BUTTON = "right"
DEFAULT_RIGHT_MODE = "translate"

# Dataset table columns. Only Map min and Map max can be edited.
COL_NAME, COL_MATCHED, COL_DATA, COL_MIN, COL_MAX, COL_PROBLEMS = range(6)
TABLE_HEADERS = ["Dataset", "Matched", "Data range", "Map min", "Map max", "Problems"]

ROW_TOOLTIPS = {
    "color": "Color residues by value using the palette. Residues without data get the 'no data' color.",
    "worm": "Show the ribbon as a worm whose thickness follows the value.",
    "atoms": "Show heavy atoms of residues with data as balls (ball & stick) or spheres sized by value.",
    "labels": "Label residues with their values.",
}
# The settings class of each row, for rebuilding settings saved in a session.
SETTINGS_CLASSES = {"color": ColorChannel, "worm": SizeChannel, "atoms": SizeChannel,
                    "labels": LabelSettings, "filter": FilterSettings}
FILTER_TOOLTIP = ("Every row above paints only residues whose value in the filter dataset is in this "
                  "range; the rest (including residues without a filter value) are painted as having "
                  "no data. Leave a bound blank for no limit.")


def _bound(text: str) -> float | None:
    """Read a filter bound from its text box.

    Args:
        text: The text in the box.

    Returns:
        The bound as a number, or None for no limit. Blank text, or text that is not a
        number, means no limit.
    """
    try:
        return float(text) if text.strip() else None
    except ValueError:
        return None


class ResiduePainterTool(ToolInstance):
    """The Residue Painter tool window.

    The window is laid out like this::

        Structure: [model dropdown]
        Datasets table (name, matched, data range, map min/max, problems)
                                [Load...] [Remove] [More: Rename, Problems, Reset range, Write to B-factor]
        [x] Color     by [dataset] palette [  ] [Edit...]  no data [color] [Grey] [Black]
                                   on: [x]ribbon [x]atoms [ ]surface
        [x] Worm      by [dataset] size [min] to [max] [mode]
        [ ] Atoms     by [dataset] size [min] to [max] [mode] [style]
        [ ] Labels    by [dataset] decimals [n] top |value| [all|N]
        [ ] Filter    by [dataset] keep [low] to [high]   (applies to every row; others = no data)
        [Show legend] [Legend options...]   [Reset]  [Apply]

    The settings objects (color, worm, atoms, labels, filter and legend) hold what the
    widgets show. They are copied from the widgets before each action, and back into the
    widgets after a session is restored.

    Attributes:
        structure: The one atomic structure the tool paints, or None.
        datasets: The loaded datasets by name, in load order.
        match_reports: How each dataset matched the structure, by dataset name.
        color: The Color row's settings.
        worm: The Worm row's settings.
        atoms: The Atoms row's settings.
        labels: The Labels row's settings.
        filter: The Filter row's settings.
        legend: The color key's settings.
    """

    SESSION_ENDURING = False
    SESSION_SAVE = True
    help = "help:user/tools/residue_painter.html"

    def __init__(self, session, tool_name):
        """Build the window and choose the first displayed structure.

        Args:
            session: The ChimeraX session.
            tool_name: The tool's name, as given by the bundle.
        """
        super().__init__(session, tool_name)
        self.display_name = "Residue Painter"

        self.structure = None
        self.datasets: dict[str, Dataset] = {}
        self.match_reports: dict[str, MatchReport] = {}
        self.color = ColorChannel()
        self.worm = SizeChannel()
        self.atoms = SizeChannel(min_size=0.3, max_size=2.5, no_value_size=0.3)
        self.labels = LabelSettings()
        self.filter = FilterSettings()
        self.legend = LegendSettings()
        # What Apply last did to self.structure, by row, so that unchecking a row can undo it.
        self._applied: dict[str, object] = {}
        # The structure's ball scale from before ball & stick atoms set it to 1, so that it
        # can be put back. None means the tool has not changed it.
        self._ball_scale_before = None
        self._legend_dialog = None
        # Trigger handlers on the color key, so the title follows the key when it moves.
        self._key_handlers = []
        # The "set mouse mode" handler. It is set only while the key is placed with the mouse.
        self._mouse_handler = None
        # The right button's mode from before mouse placement, to put back afterwards.
        self._prev_mouse_mode = None
        # True while the tool itself changes the mouse mode, so its own change is ignored.
        self._setting_mouse_mode = False

        from chimerax.ui import MainToolWindow
        self.tool_window = MainToolWindow(self)
        self._build_ui()
        self.tool_window.manage("side")
        self._structure_changed()

    # ---- building the window ------------------------------------------------

    def _build_ui(self) -> None:
        """Build the window's widgets and fill them from the current settings."""
        from Qt.QtWidgets import QVBoxLayout
        layout = QVBoxLayout()
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(self._build_model_row())
        layout.addWidget(self._build_dataset_section())
        layout.addWidget(self._build_display_section())
        layout.addLayout(self._build_button_row())
        layout.addStretch(1)
        self.tool_window.ui_area.setLayout(layout)
        self._refresh_dataset_list()
        self._refresh_dataset_menus()
        self._refresh_palette_menu()
        self._write_display_settings()
        self._update_buttons()

    def _build_model_row(self):
        """Build the structure dropdown.

        The dropdown is ChimeraX's ModelMenuButton, limited to atomic structures. It
        starts on the first displayed structure.

        Returns:
            The row's layout.
        """
        from Qt.QtWidgets import QHBoxLayout, QLabel
        from chimerax.atomic import AtomicStructure
        from chimerax.ui.widgets import ModelMenuButton
        row = QHBoxLayout()
        row.addWidget(QLabel("Structure:"))
        self.model_menu = ModelMenuButton(self.session, class_filter=AtomicStructure,
                                          autoselect=ModelMenuButton.AUTOSELECT_FIRST_DISPLAYED,
                                          no_value_button_text="No structure open")
        self.model_menu.value_changed.connect(self._structure_changed)
        row.addWidget(self.model_menu, 1)
        return row

    def _build_dataset_section(self):
        """Build the Datasets box: the dataset table and the Load, Remove and More buttons.

        The Map min and Map max cells of the table can be edited in place.

        Returns:
            The group box.
        """
        from Qt.QtWidgets import (QAbstractItemView, QGroupBox, QHBoxLayout, QHeaderView, QMenu,
                                  QPushButton, QTableWidget, QVBoxLayout)
        box = QGroupBox("Datasets")
        layout = QVBoxLayout(box)
        table = self.dataset_table = QTableWidget(0, len(TABLE_HEADERS))
        table.setHorizontalHeaderLabels(TABLE_HEADERS)
        table.horizontalHeaderItem(COL_MIN).setToolTip("Value mapped to the low end of the palette and "
                                                       "sizes. Double-click to edit.")
        table.horizontalHeaderItem(COL_MAX).setToolTip("Value mapped to the high end. Double-click to edit.")
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                              | QAbstractItemView.EditTrigger.EditKeyPressed)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        table.setMaximumHeight(140)
        table.cellDoubleClicked.connect(self._dataset_double_clicked)
        table.itemChanged.connect(self._dataset_item_changed)
        layout.addWidget(table)

        buttons = QHBoxLayout()
        for text, slot, tip in (("Load...", self._load_clicked, "Load a CSV, tab or space-separated file"),
                                ("Remove", self._remove_clicked, "Remove the selected dataset")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        more = QPushButton("More")
        menu = QMenu(more)
        for text, slot in (("Rename...", self._rename_clicked),
                           ("Show matching problems...", self._problems_clicked),
                           ("Reset range to data", self._reset_range_clicked),
                           ("Write to B-factor...", self._write_bfactor_clicked)):
            menu.addAction(text).triggered.connect(slot)
        more.setMenu(menu)
        buttons.addWidget(more)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return box

    def _build_display_section(self):
        """Build the Display box.

        There is one row each for Color, Worm, Atoms and Labels. Each row has a checkbox, a
        dataset dropdown and its own options. The Filter row comes last; it applies to all
        of the rows above it.

        Returns:
            The group box.
        """
        from Qt.QtGui import QDoubleValidator
        from Qt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox,
                                  QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QWidget)
        from chimerax.ui.widgets import ColorButton

        box = QGroupBox("Display")
        grid = QGridLayout(box)
        self.enable_boxes = {}
        self.dataset_menus = {}

        def options_row(*widgets):
            """Lay widgets out left to right in one widget. A string becomes a label."""
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            for x in widgets:
                h.addWidget(QLabel(x) if isinstance(x, str) else x)
            h.addStretch(1)
            return w

        def size_spin(value):
            """Make a spin box for a size in Å, starting at value."""
            s = QDoubleSpinBox()
            s.setRange(0.01, 20.0)
            s.setSingleStep(0.1)
            s.setDecimals(2)
            s.setValue(value)
            return s

        row = 0
        for key, title in (("color", "Color"), ("worm", "Worm"), ("atoms", "Atoms"), ("labels", "Labels")):
            check = QCheckBox(title)
            check.setToolTip(ROW_TOOLTIPS[key])
            menu = QComboBox()
            menu.setMinimumContentsLength(12)
            menu.setToolTip("The dataset that drives this row")
            self.enable_boxes[key] = check
            self.dataset_menus[key] = menu
            grid.addWidget(check, row, 0)
            grid.addWidget(QLabel("by"), row, 1)
            grid.addWidget(menu, row, 2)
            if key == "color":
                self.palette_menu = QComboBox()
                edit = QPushButton("Edit...")
                edit.clicked.connect(self._edit_palette_clicked)
                self.no_value_color = ColorButton(max_size=(24, 20))
                self.no_value_color.setToolTip("Color for residues without data")
                presets = []
                for text, color in NO_DATA_PRESETS.items():
                    b = QPushButton(text)
                    b.setToolTip(f"No-data color {color}")
                    # c=color binds this loop's color now; a plain closure would see only the
                    # last color. clicked passes a "checked" flag, which takes the first slot.
                    b.clicked.connect(lambda checked=False, c=color: self.no_value_color.set_color(c))
                    presets.append(b)
                grid.addWidget(options_row("palette", self.palette_menu, edit,
                                           "no data", self.no_value_color, *presets), row, 3)
                row += 1        # the color targets get a second grid row of their own
                self.color_targets = {t: QCheckBox(t) for t in ("ribbon", "atoms", "surface")}
                grid.addWidget(options_row("on:", *self.color_targets.values()), row, 3)
            elif key in ("worm", "atoms"):
                lo, hi = size_spin(0.1), size_spin(2.0)
                mode = QComboBox()
                mode.addItems(["linear", "magnitude"])
                mode.setToolTip("magnitude: size by |value|, for signed data")
                # Stored as self.worm_widgets or self.atoms_widgets.
                setattr(self, f"{key}_widgets", (lo, hi, mode))
                extra = []
                if key == "atoms":
                    self.atoms_style = QComboBox()
                    for text, style in ATOM_STYLES.items():
                        self.atoms_style.addItem(text, style)
                    self.atoms_style.setToolTip("ball & stick: balls sized by value, bonds as sticks; "
                                                "spheres: space-filling")
                    extra.append(self.atoms_style)
                grid.addWidget(options_row("size", lo, "to", hi, mode, *extra), row, 3)
            elif key == "labels":
                self.label_decimals = QSpinBox()
                self.label_decimals.setRange(0, 6)
                self.label_top = QSpinBox()
                self.label_top.setRange(0, 100000)
                self.label_top.setSpecialValueText("all")      # shown in place of 0
                grid.addWidget(options_row("decimals", self.label_decimals, "top |value|",
                                           self.label_top), row, 3)
            row += 1

        # The Filter row: one dataset decides which residues every row above paints. Its
        # bounds are text boxes, not spin boxes, so that blank can mean no limit.
        self.filter_box = QCheckBox("Filter")
        self.filter_box.setToolTip(FILTER_TOOLTIP)
        menu = QComboBox()
        menu.setMinimumContentsLength(12)
        menu.setToolTip("The dataset whose values decide which residues are painted")
        self.enable_boxes["filter"] = self.filter_box
        self.dataset_menus["filter"] = menu
        self.filter_low, self.filter_high = QLineEdit(), QLineEdit()
        for edit in (self.filter_low, self.filter_high):
            edit.setValidator(QDoubleValidator())
            edit.setPlaceholderText("no limit")
            edit.setMaximumWidth(90)
            edit.setToolTip(FILTER_TOOLTIP)
        hint = QLabel("others = no data")
        hint.setToolTip(FILTER_TOOLTIP)
        hint.setEnabled(False)       # greyed out, so it reads as a hint
        grid.addWidget(self.filter_box, row, 0)
        grid.addWidget(QLabel("by"), row, 1)
        grid.addWidget(menu, row, 2)
        grid.addWidget(options_row("keep", self.filter_low, "to", self.filter_high, hint), row, 3)
        grid.setColumnStretch(3, 1)
        return box

    def _build_button_row(self):
        """Build the bottom row: Show legend, Legend options, Reset and Apply.

        Returns:
            The row's layout.
        """
        from Qt.QtWidgets import QHBoxLayout, QPushButton
        row = QHBoxLayout()
        self.legend_button = QPushButton("Show legend")
        self.legend_button.setToolTip("Show a color key for the Color row")
        self.legend_button.clicked.connect(self._legend_clicked)
        row.addWidget(self.legend_button)
        options = QPushButton("Legend options...")
        options.setToolTip("Title, labels, font, placing the key with the mouse, and export")
        options.clicked.connect(self._legend_options_clicked)
        row.addWidget(options)
        row.addStretch(1)
        self.reset_button = QPushButton("Reset")
        self.reset_button.setToolTip("Return the structure to default colors and styles")
        self.reset_button.clicked.connect(self._reset_clicked)
        self.apply_button = QPushButton("Apply")
        self.apply_button.setToolTip("Apply the checked rows; unchecked rows applied earlier are undone")
        self.apply_button.clicked.connect(self._apply_clicked)
        self.apply_button.setDefault(True)
        row.addWidget(self.reset_button)
        row.addWidget(self.apply_button)
        return row

    def _update_buttons(self) -> None:
        """Enable the buttons that act on the structure only when a structure is chosen."""
        alive = self._structure_alive()
        for b in (self.apply_button, self.reset_button, self.legend_button):
            b.setEnabled(alive)
        self.apply_button.setToolTip("Apply the checked rows; unchecked rows applied earlier are undone"
                                     if alive else "Open or choose a structure first")

    # ---- helpers -------------------------------------------------------------

    def _status(self, message: str, error: bool = False) -> None:
        """Report a message in the status line and the log.

        Args:
            message: The message.
            error: If True, report it as an error instead.
        """
        if error:
            self.session.logger.error(message)
        else:
            self.session.logger.status(message, log=True)

    def _structure_alive(self) -> bool:
        """Return True if a structure is chosen and has not been closed."""
        return self.structure is not None and not self.structure.deleted

    # ---- model ---------------------------------------------------------------

    def _structure_changed(self) -> None:
        """Switch to the structure chosen in the dropdown.

        Every dataset is matched again and its values are stored on the new structure.
        What was applied to the old structure stays on it, except that its ball scale is
        put back.
        """
        new = self.model_menu.value
        if new is self.structure:
            return
        self._restore_ball_scale()            # on the structure being left
        self.structure = new
        self._applied = {}                    # nothing has been applied to the new structure yet
        self._rematch_all()
        self._update_buttons()

    def _rematch_all(self) -> None:
        """Match every dataset to the current structure and refresh the table."""
        self.match_reports = {}
        if self._structure_alive():
            for ds in self.datasets.values():
                self._match_and_store(ds)
        self._refresh_dataset_list()

    def _match_and_store(self, ds: Dataset) -> None:
        """Match a dataset to the current structure and store its values on the residues.

        Args:
            ds: The dataset.
        """
        residues, report = match_to_structure(ds, self.structure)
        mapping.store_dataset(self.session, self.structure, ds, residues)
        self.match_reports[ds.name] = report

    # ---- datasets ------------------------------------------------------------

    def _load_clicked(self) -> None:
        """Ask for a file, preview it in the import dialog, and add the datasets it makes."""
        from Qt.QtWidgets import QDialog, QFileDialog
        from .import_dialog import ImportDialog
        path, _ = QFileDialog.getOpenFileName(
            self.tool_window.ui_area, "Load residue data", "",
            "Data files (*.csv *.tsv *.tab *.txt *.dat);;All files (*)")
        if not path:
            return
        chain_ids = list(set(self.structure.residues.chain_ids)) if self._structure_alive() else []
        dialog = ImportDialog(self.tool_window.ui_area, path, chain_ids=chain_ids)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.add_datasets(dialog.datasets())

    def add_datasets(self, datasets: list[Dataset]) -> None:
        """Add datasets to the tool.

        Each dataset gets a unique name and residue attribute name, is matched to the
        structure, and is reported in the log. The last one added is selected in the table.
        On the first load, if no row is checked yet, the Color row is turned on with the
        first new dataset, so that a single Apply shows something.

        Args:
            datasets: The datasets to add. Their name and attr_name may be changed.
        """
        first_load = not self.datasets and not any(b.isChecked() for b in self.enable_boxes.values())
        existing_attrs = {d.attr_name for d in self.datasets.values()}
        for ds in datasets:
            ds.name = self._unique_name(ds.name)
            ds.attr_name = mapping.make_attr_name(ds.name, existing_attrs)
            existing_attrs.add(ds.attr_name)
            self.datasets[ds.name] = ds
            if self._structure_alive():
                self._match_and_store(ds)
            report = self.match_reports.get(ds.name)
            summary = f": {report.summary_text()}" if report else ""
            self._status(f"Loaded dataset {ds.name!r} ({len(ds.values)} residues){summary}")
        self._refresh_dataset_list()
        self._refresh_dataset_menus()
        if datasets:
            self._select_dataset(datasets[-1].name)
            if first_load:
                self.enable_boxes["color"].setChecked(True)
                self.dataset_menus["color"].setCurrentText(datasets[0].name)

    def _unique_name(self, name: str) -> str:
        """Make a dataset name that is not already in use.

        Args:
            name: The wanted name. A blank name becomes "data".

        Returns:
            The name, or the name with " (2)", " (3)" and so on added if it is taken.
        """
        name = name.strip() or "data"
        candidate, n = name, 2
        while candidate in self.datasets:
            candidate = f"{name} ({n})"
            n += 1
        return candidate

    def _rename_clicked(self) -> None:
        """Rename the selected dataset, and update every row that uses it.

        The residue attribute name is kept, so values already stored on the structure stay
        valid.
        """
        from Qt.QtWidgets import QInputDialog
        ds = self._selected_dataset()
        if ds is None:
            return
        new, ok = QInputDialog.getText(self.tool_window.ui_area, "Rename dataset", "New name:", text=ds.name)
        new = new.strip()
        if not ok or not new or new == ds.name:
            return
        if new in self.datasets:
            self._status(f"A dataset named {new!r} already exists", error=True)
            return
        old = ds.name
        # Read the widgets first: the menus are rebuilt below and would lose the old name.
        self._read_display_settings()
        # Rebuild the dict rather than pop and re-add, so the dataset keeps its place in the order.
        self.datasets = {(new if k == old else k): v for k, v in self.datasets.items()}
        ds.name = new
        if old in self.match_reports:
            self.match_reports[new] = self.match_reports.pop(old)
        # The record of what was applied names datasets too; the size keys are built from it.
        for settings in [*self._row_settings().values(), *self._applied.values()]:
            if settings.dataset_name == old:
                settings.dataset_name = new
        self._refresh_dataset_list()
        self._refresh_dataset_menus()
        self._write_display_settings()
        self._select_dataset(new)

    def _remove_clicked(self) -> None:
        """Remove the selected dataset and its values on the structure.

        Rows that used the dataset are unchecked and left without a dataset. What they
        already painted stays until it is undone or reset.
        """
        ds = self._selected_dataset()
        if ds is None:
            return
        self._read_display_settings()        # read the widgets before the menus are rebuilt
        if self._structure_alive():
            mapping.remove_dataset(self.structure, ds)
        del self.datasets[ds.name]
        self.match_reports.pop(ds.name, None)
        for settings in self._row_settings().values():
            if settings.dataset_name == ds.name:
                settings.dataset_name = None
                settings.enabled = False
        self._refresh_dataset_list()
        self._refresh_dataset_menus()
        self._write_display_settings()

    def _write_bfactor_clicked(self) -> None:
        """Write the selected dataset's values into the structure's B-factors.

        This overwrites every B-factor and can't be undone, so the user is asked first.
        """
        from Qt.QtWidgets import QMessageBox
        ds = self._selected_dataset()
        if ds is None or not self._structure_alive():
            self._status("Choose a structure and a dataset first", error=True)
            return
        answer = QMessageBox.question(
            self.tool_window.ui_area, "Write to B-factor",
            f"Replace every B-factor in {self.structure.name} with {ds.name!r} values?\n"
            "Residues without data get 0. This can't be undone except by reopening the file.")
        if answer == QMessageBox.StandardButton.Yes:
            mapping.write_bfactor(self.session, self.structure, ds)

    def _selected_dataset(self) -> Dataset | None:
        """Return the dataset selected in the table, or None if no row is selected."""
        rows = self.dataset_table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.dataset_table.item(rows[0].row(), 0)
        return self.datasets.get(item.text()) if item else None

    def _select_dataset(self, name: str) -> None:
        """Select a dataset's row in the table.

        Args:
            name: The dataset's name. Nothing happens if no row has this name.
        """
        for r in range(self.dataset_table.rowCount()):
            if self.dataset_table.item(r, 0).text() == name:
                self.dataset_table.selectRow(r)
                return

    def _dataset_double_clicked(self, row: int, column: int) -> None:
        """Show the matching report when a row is double-clicked.

        Args:
            row: The table row. The row is already selected, so it is not used here.
            column: The table column. A double-click on Map min or Map max edits the
                cell instead.
        """
        if column not in (COL_MIN, COL_MAX):
            self._problems_clicked()

    def _problems_clicked(self) -> None:
        """Show the matching report for the selected dataset."""
        ds = self._selected_dataset()
        if ds is not None:
            self._show_match_report(ds)

    def _show_match_report(self, dataset: Dataset) -> None:
        """Show, in a message box, how a dataset matched the structure.

        Args:
            dataset: The dataset.
        """
        from Qt.QtWidgets import QMessageBox
        report = self.match_reports.get(dataset.name)
        text = report.detail_text() if report else "No structure chosen."
        source = f"\n\nFile: {dataset.source_path}" if dataset.source_path else ""
        QMessageBox.information(self.tool_window.ui_area, f"Matching: {dataset.name}", text + source)

    def _refresh_dataset_list(self) -> None:
        """Rebuild the dataset table, keeping the selected dataset selected."""
        from Qt.QtCore import Qt
        from Qt.QtWidgets import QTableWidgetItem
        selected = self._selected_dataset()
        table = self.dataset_table
        # Filling cells emits itemChanged, which would look like the user editing Map min/max.
        table.blockSignals(True)
        table.setRowCount(len(self.datasets))
        for r, ds in enumerate(self.datasets.values()):
            report = self.match_reports.get(ds.name)
            problems = f"⚠ {report.problem_count}" if report and report.has_problems else ""
            lo, hi = ds.mapping_range()
            cells = {COL_NAME: ds.name, COL_MATCHED: report.summary_text() if report else "-",
                     COL_DATA: f"{ds.data_min:.3g} to {ds.data_max:.3g}",
                     COL_MIN: f"{lo:.6g}", COL_MAX: f"{hi:.6g}", COL_PROBLEMS: problems}
            for c, text in cells.items():
                item = QTableWidgetItem(text)
                if c not in (COL_MIN, COL_MAX):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == COL_NAME and ds.source_path:
                    item.setToolTip(ds.source_path)
                elif c == COL_PROBLEMS and problems:
                    item.setToolTip("Double-click for details")
                elif c in (COL_MIN, COL_MAX):
                    item.setToolTip("Double-click to edit")
                table.setItem(r, c, item)
        table.resizeColumnsToContents()
        table.blockSignals(False)
        if selected is not None and selected.name in self.datasets:
            self._select_dataset(selected.name)
        elif self.datasets:
            table.selectRow(0)

    def _refresh_dataset_menus(self) -> None:
        """Refill the display rows' dataset dropdowns after a load, rename or removal.

        Each dropdown keeps its choice if that dataset still exists.
        """
        names = list(self.datasets)
        for key, menu in self.dataset_menus.items():
            current = menu.currentText()
            menu.blockSignals(True)          # clearing and refilling is not a user choice
            menu.clear()
            menu.addItems(names or [NO_DATASET])
            menu.setEnabled(bool(names))
            if current in names:
                menu.setCurrentText(current)
            menu.blockSignals(False)

    # ---- range ---------------------------------------------------------------

    def _dataset_item_changed(self, item) -> None:
        """Store the new mapping range after a Map min or Map max cell is edited.

        If the text is not a number, the old value is put back. If min ends up above max,
        the two are swapped.

        Args:
            item: The table cell that changed.
        """
        column = item.column()
        name_item = self.dataset_table.item(item.row(), COL_NAME)
        ds = self.datasets.get(name_item.text()) if name_item else None
        if ds is None or column not in (COL_MIN, COL_MAX):
            return
        from Qt.QtCore import QTimer
        lo, hi = ds.mapping_range()
        try:
            value = float(item.text())
        except ValueError:
            self._status(f"{item.text()!r} is not a number", error=True)
        else:
            lo, hi = (value, hi) if column == COL_MIN else (lo, value)
            ds.range_min, ds.range_max = min(lo, hi), max(lo, hi)
        # Rebuild the table only after Qt has finished committing the edit. Rebuilding it
        # here, inside the itemChanged signal, would delete the item Qt is still using.
        QTimer.singleShot(0, self._refresh_dataset_list)

    def _reset_range_clicked(self) -> None:
        """Set the selected dataset's mapping range back to its data range."""
        ds = self._selected_dataset()
        if ds is not None:
            ds.reset_range()
            self._refresh_dataset_list()

    # ---- display -------------------------------------------------------------

    def _all_settings(self) -> dict:
        """Return the settings of the four rows that paint the structure, by row key.

        The filter is not included, because it doesn't paint anything; it limits what these
        rows paint. Use _row_settings for every row that has a checkbox and a dataset menu.
        """
        return {"color": self.color, "worm": self.worm, "atoms": self.atoms, "labels": self.labels}

    def _row_settings(self) -> dict:
        """Return the settings of every row that has a checkbox and a dataset menu, by row key.

        These are the four painting rows plus the filter.
        """
        return {**self._all_settings(), "filter": self.filter}

    def _read_display_settings(self) -> None:
        """Copy the display widgets' values into the color, worm, atoms, labels and filter settings."""
        from chimerax.ui.widgets import hex_color_name
        for key, settings in self._row_settings().items():
            settings.enabled = self.enable_boxes[key].isChecked()
            name = self.dataset_menus[key].currentText()
            # The menu shows NO_DATASET when nothing is loaded; that is not a dataset.
            settings.dataset_name = name if name in self.datasets else None
        self.color.palette_name = self._chosen_palette_name()
        self.color.no_value_color = hex_color_name(self.no_value_color.get_color())
        self.color.color_ribbons = self.color_targets["ribbon"].isChecked()
        self.color.color_atoms = self.color_targets["atoms"].isChecked()
        self.color.color_surface = self.color_targets["surface"].isChecked()
        for key in ("worm", "atoms"):
            lo, hi, mode = getattr(self, f"{key}_widgets")
            settings = self._all_settings()[key]
            settings.min_size, settings.max_size = lo.value(), hi.value()
            settings.mode = mode.currentText()
        self.atoms.style = self.atoms_style.currentData()
        self.labels.decimals = self.label_decimals.value()
        self.labels.top_n = self.label_top.value() or None      # 0, shown as "all", means no limit
        self.filter.low = _bound(self.filter_low.text())
        self.filter.high = _bound(self.filter_high.text())

    def _write_display_settings(self) -> None:
        """Copy the display settings into the widgets, for example after a session is restored."""
        for key, settings in self._row_settings().items():
            self.enable_boxes[key].setChecked(settings.enabled)
            if settings.dataset_name in self.datasets:
                self.dataset_menus[key].setCurrentText(settings.dataset_name)
        self._refresh_palette_menu()
        self.no_value_color.set_color(self.color.no_value_color)
        self.color_targets["ribbon"].setChecked(self.color.color_ribbons)
        self.color_targets["atoms"].setChecked(self.color.color_atoms)
        self.color_targets["surface"].setChecked(self.color.color_surface)
        for key in ("worm", "atoms"):
            lo, hi, mode = getattr(self, f"{key}_widgets")
            settings = self._all_settings()[key]
            lo.setValue(settings.min_size)
            hi.setValue(settings.max_size)
            mode.setCurrentText(settings.mode)
        index = self.atoms_style.findData(self.atoms.style)
        self.atoms_style.setCurrentIndex(max(index, 0))      # an unknown style falls back to the first
        self.label_decimals.setValue(self.labels.decimals)
        self.label_top.setValue(self.labels.top_n or 0)
        self.filter_low.setText("" if self.filter.low is None else f"{self.filter.low:g}")
        self.filter_high.setText("" if self.filter.high is None else f"{self.filter.high:g}")

    def _refresh_palette_menu(self) -> None:
        """Fill the palette menu in labeled groups.

        The groups are the colorblind-safe palettes, then the traditional ones, then the
        user's own. The current palette stays chosen if it still exists; otherwise the
        default palette is chosen. Each item's data is the palette's name, because the
        shown text is indented.
        """
        from Qt.QtGui import QFont
        menu = self.palette_menu
        wanted = self.color.palette_name
        names = []
        menu.blockSignals(True)
        menu.clear()
        for label, palettes in grouped_palettes(self.session):
            if menu.count():
                menu.insertSeparator(menu.count())
            # A QComboBox has no headings, so each group label is a disabled, bold item.
            # Disabled items can't be chosen. The model of a QComboBox is a
            # QStandardItemModel, so its items can be changed directly.
            menu.addItem(label)
            header = menu.model().item(menu.count() - 1)
            header.setEnabled(False)
            font = QFont(header.font())
            font.setBold(True)
            header.setFont(font)
            for p in palettes:
                menu.addItem(f"  {p.name}", p.name)    # indented under its group label
                names.append(p.name)
        chosen = wanted if wanted in names else DEFAULT_PALETTE_NAME
        menu.setCurrentIndex(menu.findData(chosen))
        menu.blockSignals(False)

    def _chosen_palette_name(self) -> str:
        """Return the name of the palette chosen in the menu, or the default palette's name."""
        return self.palette_menu.currentData() or DEFAULT_PALETTE_NAME

    def _edit_palette_clicked(self) -> None:
        """Open the palette editor on the current palette.

        If the user saves a palette, it becomes the Color row's palette.
        """
        from Qt.QtWidgets import QDialog
        from .palette_editor import PaletteEditorDialog
        self._read_display_settings()
        dialog = PaletteEditorDialog(self.tool_window.ui_area, self.session,
                                     get_palette(self.session, self.color.palette_name))
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.saved_palette():
            self.color.palette_name = dialog.saved_palette().name
        self._refresh_palette_menu()

    def _dataset_for(self, key: str, settings) -> Dataset | None:
        """Look up a row's dataset, and report an error if it has none.

        Args:
            key: The row's key, such as "color". It is used in the error message.
            settings: The row's settings.

        Returns:
            The dataset, or None if the row has no dataset.
        """
        ds = self.datasets.get(settings.dataset_name)
        if ds is None:
            self._status(f"{key.capitalize()}: choose a dataset", error=True)
        return ds

    def _apply_clicked(self) -> None:
        """Paint the structure with every checked row.

        Rows that were applied before but are now unchecked are undone first. If the filter
        is on, every row paints only the residues whose value in the filter's dataset is in
        range; the rest are painted as having no data. A row without a dataset is reported
        and skipped. ChimeraX command errors are reported in the log, without a traceback.
        """
        if not self._structure_alive():
            self._status("Choose a structure first", error=True)
            return
        self._read_display_settings()
        flt = self.filter
        filter_ds = None
        if flt.enabled:
            filter_ds = self._dataset_for("filter", flt)
            if filter_ds is None:
                return
            if flt.low is not None and flt.high is not None and flt.low > flt.high:
                self._status(f"Filter: the low bound ({flt.low:g}) is above the high bound ({flt.high:g})",
                             error=True)
                return
        s, session = self.structure, self.session
        try:
            for key, settings in self._all_settings().items():
                if key in self._applied and not settings.enabled:
                    self._undo(key)
                    del self._applied[key]
            # The attribute to paint with, by dataset name. With the filter on, it is a
            # filtered copy of the dataset's attribute. Rows that share a dataset share the
            # copy, so it is made once per dataset.
            attrs = {}
            for key, settings in self._all_settings().items():
                if not settings.enabled:
                    continue
                ds = self._dataset_for(key, settings)
                if ds is None:
                    continue
                if ds.name not in attrs:
                    attrs[ds.name] = mapping.filtered_attr(session, s, ds, flt, filter_ds)
                attr = attrs[ds.name]
                if key == "color":
                    mapping.apply_color(session, s, ds, settings, get_palette(session, settings.palette_name), attr)
                elif key == "worm":
                    mapping.apply_worm(session, s, ds, settings, attr)
                elif key == "atoms":
                    # Ball & stick sets the ball scale to 1. Remember the scale from before
                    # the first time only, so that applying again doesn't record 1. Spheres
                    # don't use the ball scale, so put back the original one.
                    if settings.style == "ball":
                        if self._ball_scale_before is None:
                            self._ball_scale_before = s.ball_scale
                    else:
                        self._restore_ball_scale()
                    mapping.apply_atom_size(session, s, ds, settings, attr)
                elif key == "labels":
                    mapping.apply_labels(session, s, ds, settings, attr)
                # A copy, so later changes in the widgets don't change the record of what was applied.
                self._applied[key] = copy.copy(settings)
        except Exception as e:   # show command errors without a traceback dialog; re-raise real bugs
            from chimerax.core.errors import UserError
            if not isinstance(e, UserError):
                raise
            self._status(str(e), error=True)
        # While a legend is shown, keep its size keys in step with what is now applied.
        if legend.key_state(session) is not None or size_key.get_size_key(session) is not None:
            size_key.show_size_key(session, self._size_rows(), self.legend)

    def _undo(self, key: str) -> None:
        """Undo what one row did to the structure.

        Args:
            key: The row's key: "color", "worm", "atoms" or "labels".
        """
        s, session = self.structure, self.session
        if key == "color":
            mapping.reset_color(session, s)
        elif key == "worm":
            mapping.hide_worm(session, s)
        elif key == "atoms":
            mapping.reset_atom_size(session, s)
            self._restore_ball_scale()
        elif key == "labels":
            mapping.clear_labels(session, s)

    def _restore_ball_scale(self) -> None:
        """Put back the ball scale that ball & stick atoms changed to 1, if they changed it.

        If the structure has been closed, the remembered scale is simply forgotten.
        """
        if self._ball_scale_before is not None and self._structure_alive():
            mapping.set_ball_scale(self.session, self.structure, self._ball_scale_before)
        self._ball_scale_before = None

    def _reset_clicked(self) -> None:
        """Return the structure to default colors and styles, and forget what was applied.

        This also removes the legend and stops placing it with the mouse.
        """
        if not self._structure_alive():
            return
        self.set_mouse_placement(False)
        mapping.reset_display(self.session, self.structure)
        self._restore_ball_scale()
        self._applied = {}

    # ---- legend --------------------------------------------------------------

    def _legend_clicked(self) -> bool:
        """Show or update the legend: the color key and the size keys.

        The color key is for the Color row's dataset and palette. There is a size key for
        each applied Worm or Atoms row that the legend settings include. Either can be
        shown without the other. An error is reported only if there is nothing to show.

        Returns:
            True if the color key is shown, or False if the Color row has no dataset.
        """
        self._read_display_settings()
        rows = self._size_rows()
        ds = self.datasets.get(self.color.dataset_name)
        if ds is None and not rows:
            self._dataset_for("color", self.color)       # reports that a dataset is needed
            return False
        if ds is not None:
            legend.show_legend(self.session, ds, get_palette(self.session, self.color.palette_name),
                               self.legend)
            self._watch_key()
        size_key.show_size_key(self.session, rows, self.legend)
        return ds is not None

    def _size_rows(self) -> list:
        """Build the size keys for the applied Worm and Atoms rows.

        The keys come from what was applied, not from the widgets, so they match what is
        drawn. A row is left out if the legend settings turn its key off. The circles take
        the palette's colors if the applied Color row uses the same dataset.

        Returns:
            The size keys, Atoms first, so the worm's key sits nearest the color key.
        """
        rows = []
        color = self._applied.get("color")
        for key, wanted in (("atoms", self.legend.atom_key), ("worm", self.legend.worm_key)):
            applied = self._applied.get(key)
            ds = self.datasets.get(applied.dataset_name) if applied is not None else None
            if not wanted or ds is None:
                continue
            palette = None
            if color is not None and color.dataset_name == ds.name:
                palette = get_palette(self.session, color.palette_name)
            rows.append(size_key.size_row(key, ds, applied, self.legend, palette))
        return rows

    def _watch_key(self) -> None:
        """Keep the title next to the key when the key moves, for example when it is dragged.

        The handlers are added once, and stay until the key is closed.
        """
        if self._key_handlers:
            return
        self._key_handlers = legend.watch_key(self.session, lambda: legend.place_title(self.session),
                                              self._key_closed)

    def _key_closed(self) -> None:
        """Remove the title when the color key is closed."""
        # The handlers were on the key's own triggers, which go away with it, so there is
        # nothing to remove. Forget them, so that a new key gets new ones.
        self._key_handlers = []
        legend.remove_title(self.session)

    def _legend_options_clicked(self) -> None:
        """Open the Legend options dialog, or bring it to the front if it is open.

        The dialog is made once and kept, so it reopens where the user left it.
        """
        if self._legend_dialog is None:
            from .legend_dialog import LegendDialog
            self._legend_dialog = LegendDialog(self.tool_window.ui_area, self)
        self._legend_dialog.show_settings(self.legend)
        self._legend_dialog.show()
        self._legend_dialog.raise_()

    def legend_options_changed(self) -> None:
        """Read the Legend options dialog, and update the legend if one is shown.

        The dialog calls this after the user changes an option.
        """
        if self._legend_dialog is not None:
            self._legend_dialog.read_into(self.legend)
        shown = legend.key_state(self.session) is not None or size_key.get_size_key(self.session) is not None
        if shown and self._structure_alive():
            self._legend_clicked()

    def set_mouse_placement(self, on: bool) -> None:
        """Start or stop placing the key with the mouse.

        Starting binds ChimeraX's "color key" mouse mode to the right button. In that mode,
        dragging a box places and sizes the key, and dragging the key's middle moves it.
        The key is shown first if it isn't already. Stopping gives the right button back
        the mode it had before.

        Args:
            on: True to start, False to stop.
        """
        if on == (self._mouse_handler is not None):     # already in that state
            return
        if on:
            if legend.key_state(self.session) is None and not self._legend_clicked():
                on = False                  # there is no key to place; leave the button unchecked
            else:
                self._add_color_key_mode()
                mm = self.session.ui.mouse_modes
                self._prev_mouse_mode = mm.mode(button=LEGEND_MOUSE_BUTTON)
                self._set_mouse_mode("color key")
                # Notice if the user gives the right button another mode, so that the
                # "Place with mouse" button doesn't stay checked.
                self._mouse_handler = self.session.triggers.add_handler("set mouse mode",
                                                                        self._mouse_mode_changed)
                self._status("Legend: right-drag a box to place the key, or right-drag its middle to move it")
        else:
            self._mouse_handler.remove()
            self._mouse_handler = None
            prev, self._prev_mouse_mode = self._prev_mouse_mode, None
            self._set_mouse_mode(prev.name if prev is not None else DEFAULT_RIGHT_MODE)
        if self._legend_dialog is not None:
            self._legend_dialog.set_mouse_checked(on)

    def _add_color_key_mode(self) -> None:
        """Make sure ChimeraX's "color key" mouse mode is registered.

        ChimeraX registers this mode only when its Color Key tool opens, so until then
        "ui mousemode" doesn't know it. This registers it the same way that tool does.
        The mode is kept in the tool module's _mouse_mode global, which is private, so
        that the Color Key tool and this one share a single instance and the mode isn't
        registered twice.
        """
        import chimerax.color_key.tool as color_key_tool
        if color_key_tool._mouse_mode is None:
            from chimerax.color_key.mouse_key import ColorKeyMouseMode
            color_key_tool._mouse_mode = ColorKeyMouseMode(self.session)
            self.session.ui.mouse_modes.add_mode(color_key_tool._mouse_mode)

    def _set_mouse_mode(self, mode_name: str) -> None:
        """Bind a mouse mode to the legend's mouse button.

        The "ui mousemode" command fires the "set mouse mode" trigger. While it runs,
        _setting_mouse_mode is True, which tells _mouse_mode_changed that this change is
        the tool's own and should be ignored.

        Args:
            mode_name: The mode's name, such as "color key" or "translate".
        """
        from chimerax.core.commands import StringArg, run
        self._setting_mouse_mode = True
        try:
            run(self.session, f"ui mousemode {LEGEND_MOUSE_BUTTON} {StringArg.unparse(mode_name)}")
        finally:
            self._setting_mouse_mode = False

    def _mouse_mode_changed(self, trigger_name, data):
        """Stop placing the key when another mode is bound to the legend's mouse button.

        The earlier mode is not put back, because the user has just chosen a new one.

        Args:
            trigger_name: The trigger's name, "set mouse mode".
            data: The button, the modifier keys and the new mode.

        Returns:
            DEREGISTER to remove this handler once placement stops, or None to keep it.
        """
        if self._setting_mouse_mode:        # the tool's own change
            return None
        button, modifiers, mode = data
        if button != LEGEND_MOUSE_BUTTON or modifiers:     # another button, or right with a modifier key
            return None
        # Returning DEREGISTER removes the handler, so it must not also be removed here.
        self._mouse_handler = None
        self._prev_mouse_mode = None
        if self._legend_dialog is not None:
            self._legend_dialog.set_mouse_checked(False)
        from chimerax.core.triggerset import DEREGISTER
        return DEREGISTER

    def export_summary_clicked(self) -> None:
        """Ask where to save the legend summary, then save it."""
        path = self._save_path("Save legend summary", "legend.txt", "Text files (*.txt)")
        if path:
            self.export_summary(path)

    def export_svg_clicked(self) -> None:
        """Ask where to save the legend image, then save it."""
        path = self._save_path("Save legend image", "legend.svg", "SVG images (*.svg)")
        if path:
            self.export_svg(path)

    def _save_path(self, caption: str, name: str, filters: str) -> str:
        """Ask the user where to save a file.

        Args:
            caption: The file dialog's title.
            name: The suggested file name.
            filters: The file type filters, in Qt's format.

        Returns:
            The chosen path, or an empty string if the user cancelled.
        """
        from Qt.QtWidgets import QFileDialog
        # Open over the Legend options dialog if it is open, since the buttons are there.
        parent = self._legend_dialog or self.tool_window.ui_area
        path, _ = QFileDialog.getSaveFileName(parent, caption, name, filters)
        return path

    def export_summary(self, path: str) -> bool:
        """Save a plain-text summary of the legend.

        The summary describes the color key for the Color row's dataset, then a size key
        for each applied Worm or Atoms row (see _size_rows). It is made from the settings,
        so the legend doesn't need to be shown, and the radii don't depend on the zoom.

        Args:
            path: The file to write.

        Returns:
            True if the file was saved. False if there is nothing to describe or the file
            couldn't be written; the reason is reported in the log.
        """
        self._read_display_settings()
        if self._legend_dialog is not None:       # include options not yet applied
            self._legend_dialog.read_into(self.legend)
        ds = self.datasets.get(self.color.dataset_name)
        rows = self._size_rows()
        if ds is None and not rows:
            self._dataset_for("color", self.color)       # reports that a dataset is needed
            return False
        parts = []
        if ds is not None:
            name = f"{self.structure.name} ({self.structure.atomspec})" if self._structure_alive() else None
            parts.append(legend.summary_text(ds, get_palette(self.session, self.color.palette_name),
                                             self.legend, self.color.no_value_color, name))
        if rows:
            parts.append(size_key.summary_text(rows))
        return self._write_file(path, "\n".join(parts), "legend summary")

    def export_svg(self, path: str) -> bool:
        """Save the on-screen legend as an SVG image.

        The image is laid out from the legend as it is shown, so the legend is shown first
        if it isn't already. The size keys' circles are drawn at the current zoom.

        Args:
            path: The file to write.

        Returns:
            True if the file was saved. False if there is no legend to save or the file
            couldn't be written; the reason is reported in the log.
        """
        session = self.session
        if legend.key_state(session) is None and size_key.get_size_key(session) is None:
            self._legend_clicked()
        state = legend.key_state(session)
        sized = size_key.svg_layout(session, self.legend.font_size, self.legend.bold)
        if state is None and sized is None:
            return False
        title = ""
        if state is not None:
            ds = self.datasets.get(self.color.dataset_name)
            title = legend.legend_title(ds, self.legend) if ds is not None else self.legend.title
        svg = legend.svg_text(state, title, sized, self.legend.font_size, self.legend.bold)
        return self._write_file(path, svg, "legend image")

    def _write_file(self, path: str, text: str, what: str) -> bool:
        """Write text to a file, and report the result in the log.

        Args:
            path: The file to write.
            text: The text to write, as UTF-8.
            what: What the file is, for the log message, such as "legend image".

        Returns:
            True if the file was written, False if it couldn't be.
        """
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            self._status(f"Could not save {what}: {e}", error=True)
            return False
        self._status(f"Saved {what} to {path}")
        return True

    # ---- sessions and cleanup ------------------------------------------------

    def delete(self):
        """Close the tool: give the mouse button back, stop watching the key, and close the dialog.

        The key itself and what was painted stay in the graphics.
        """
        self.set_mouse_placement(False)
        for h in self._key_handlers:
            h.remove()
        self._key_handlers = []
        if self._legend_dialog is not None:
            self._legend_dialog.deleteLater()
            self._legend_dialog = None
        super().delete()

    def take_snapshot(self, session, flags):
        """Save the tool's state in a session.

        The state holds the chosen structure, the datasets with their ranges, the selected
        dataset, every row's settings, what Apply last did to the structure, the legend
        settings, the remembered ball scale, and the size keys shown (or None).
        The structure is saved as the model itself; ChimeraX saves it as a reference.

        Args:
            session: The ChimeraX session.
            flags: ChimeraX's snapshot flags, passed on to ToolInstance.

        Returns:
            The snapshot data, with the tool's state under "residue_painter".
        """
        self._read_display_settings()
        state = legend.key_state(session)
        if state is not None:                 # the key may have been moved with the mouse
            self.legend.pos, self.legend.size = state.pos, state.size
        data = super().take_snapshot(session, flags)
        # The size key's model isn't saved with the session's models, so save what it shows.
        key = size_key.get_size_key(session)
        size_rows = [asdict(row) for row in key.rows] if key is not None else None
        # "settings" has one entry per row: color, worm, atoms, labels and filter.
        data["residue_painter"] = {
            "version": SNAPSHOT_VERSION,
            "structure": self.structure if self._structure_alive() else None,
            "datasets": [ds.to_snapshot() for ds in self.datasets.values()],
            "selected": getattr(self._selected_dataset(), "name", None),
            "settings": {k: asdict(v) for k, v in self._row_settings().items()},
            "applied": {k: asdict(v) for k, v in self._applied.items()},
            "legend": asdict(self.legend),
            "ball_scale_before": self._ball_scale_before,
            "size_key": size_rows,
        }
        return data

    def set_state_from_snapshot(self, session, data):
        """Restore the tool's state from a session.

        Settings saved by an older version are read leniently: unknown keys are ignored
        and missing ones keep their defaults.

        Args:
            session: The ChimeraX session.
            data: The snapshot data from take_snapshot.
        """
        super().set_state_from_snapshot(session, data)
        state = data.get("residue_painter")
        if not state:
            return
        self.datasets = {}
        for d in state.get("datasets", []):
            ds = Dataset.from_snapshot(d)
            self.datasets[ds.name] = ds
        # Sessions from before the filter replaced the threshold row have "threshold"; it is ignored.
        for key, values in state.get("settings", {}).items():
            if key in SETTINGS_CLASSES:
                setattr(self, key, mapping.settings_from_dict(SETTINGS_CLASSES[key], values))
        if "legend" in state:
            self.legend = mapping.settings_from_dict(LegendSettings, state["legend"])
            # A session may give pos and size back as lists; the settings expect tuples.
            self.legend.pos, self.legend.size = tuple(self.legend.pos), tuple(self.legend.size)
        self._watch_key()                     # the key is restored with the session's models
        if state.get("size_key"):
            rows = [size_key.row_from_dict(d) for d in state["size_key"]]
            size_key.show_size_key(session, rows, self.legend)
        self._refresh_dataset_menus()
        self._write_display_settings()
        structure = state.get("structure")
        if structure is not None and not structure.deleted:
            self.model_menu.value = structure
        # Forget the current structure, so _structure_changed treats the restored one as
        # new and matches every dataset to it again.
        self.structure = None
        self._structure_changed()
        # Set these after _structure_changed, which would otherwise put the scale back and
        # clear the record. They describe the saved structure, so they are only kept if it
        # is the one now chosen.
        if self._structure_alive() and self.structure is structure:
            self._ball_scale_before = state.get("ball_scale_before")
            # Without this record, unchecking a row and pressing Apply wouldn't undo it, and
            # the size keys would vanish at the next legend update.
            self._applied = {k: mapping.settings_from_dict(SETTINGS_CLASSES[k], v)
                             for k, v in (state.get("applied") or {}).items() if k in SETTINGS_CLASSES}
        if state.get("selected"):
            self._select_dataset(state["selected"])
