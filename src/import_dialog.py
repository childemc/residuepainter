"""The import dialog, which previews a data file and lets the user assign its columns."""

from __future__ import annotations

import os

from Qt.QtCore import Qt
from Qt.QtGui import QBrush, QColor
from Qt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                          QLabel, QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem,
                          QVBoxLayout)

from .dataset import Dataset
from .parsing import (CHAIN_HEADER, DELIMITERS, RESIDUE_HEADER, ParseError, build_datasets,
                      detect_delimiter, find_chain_column, guess_has_header, header_names,
                      numeric_columns, parse_residue_number, read_rows)

# Preview tints for each column role. They are light colors with black text, so they read
# on dark themes too.
ROLE_COLORS = {"chain": "#cfe2ff", "residue": "#d1f0d1", "value": "#fff3c4"}


class ImportDialog(QDialog):
    """Preview a data file and choose how to read it.

    The dialog shows the file's first rows and lets the user choose:

    * the delimiter (detected automatically, but it can be changed);
    * whether the first row is a header;
    * the chain column, or no chain column and one chain ID for every row;
    * the residue-number column;
    * one or more value columns, each of which becomes a dataset.

    After every change the whole file is parsed. The result is shown above the Import
    button: either how many residues and datasets will be imported, or the first problem
    with its line number. Import is only enabled when the file parses.

    Attributes:
        path: The file being imported.
        PREVIEW_ROWS: The number of data rows shown in the preview.
        NO_CHAIN_COLUMN: The chain menu's first item, meaning the file has no chain column.
        NO_CHAIN_ID: The fixed-chain menu's item meaning "no chain ID".
    """

    PREVIEW_ROWS = 20
    NO_CHAIN_COLUMN = "(none: one chain for all rows)"
    NO_CHAIN_ID = "(no chain ID)"

    def __init__(self, parent, path: str, chain_ids: list[str] | None = None):
        """Read the file and build the dialog.

        Args:
            parent: The parent widget.
            path: The file to import.
            chain_ids: The chosen structure's chain IDs. They are offered as the chain for
                every row when the file has no chain column. Blank IDs are left out, since
                "no chain ID" is always offered.
        """
        super().__init__(parent)
        self.path = path
        self._chain_ids = sorted({c.strip() for c in (chain_ids or [])} - {""})
        self._rows: list[list[str]] = []
        self._read_error = ""
        self._datasets: list[Dataset] = []
        self.setWindowTitle(f"Import {os.path.basename(path)}")
        self._build_ui()
        self._load_file()

    def _build_ui(self) -> None:
        """Create the dialog's widgets."""
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Columns separated by:"))
        self.delimiter_menu = QComboBox()
        self.delimiter_menu.addItems(list(DELIMITERS))
        self.delimiter_menu.currentIndexChanged.connect(self._delimiter_changed)
        top.addWidget(self.delimiter_menu)
        self.header_box = QCheckBox("First row is a header")
        self.header_box.toggled.connect(self._refresh)
        top.addWidget(self.header_box)
        top.addStretch(1)
        layout.addLayout(top)

        self.preview = QTableWidget()
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview.setMinimumHeight(220)
        self.preview.setToolTip("Row labels are line numbers in the file")
        layout.addWidget(self.preview)

        form = QFormLayout()
        self.chain_menu = QComboBox()
        self.residue_menu = QComboBox()
        self.value_list = QListWidget()
        self.value_list.setMaximumHeight(110)
        self.chain_menu.currentIndexChanged.connect(self._validate)
        self.residue_menu.currentIndexChanged.connect(self._validate)
        self.value_list.itemChanged.connect(self._validate)
        # The chain for every row, used when the file has no chain column. It is editable,
        # so any chain ID can be typed.
        self.fixed_chain_menu = QComboBox()
        self.fixed_chain_menu.setEditable(True)
        self.fixed_chain_menu.addItems([self.NO_CHAIN_ID] + self._chain_ids)
        if len(self._chain_ids) == 1:
            # The model has one chain, so that is the likely choice. Otherwise the default
            # stays "no chain ID".
            self.fixed_chain_menu.setCurrentText(self._chain_ids[0])
        self.fixed_chain_menu.currentTextChanged.connect(self._validate)
        form.addRow(_role_label("Chain column:", "chain"), self.chain_menu)
        form.addRow("Chain for all rows:", self.fixed_chain_menu)
        form.addRow(_role_label("Residue number column:", "residue"), self.residue_menu)
        form.addRow(_role_label("Value columns\n(one dataset each):", "value"), self.value_list)
        layout.addLayout(form)

        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.resize(660, 600)

    # ---- reading -------------------------------------------------------------

    def _load_file(self) -> None:
        """Detect the delimiter, read the rows, guess whether there is a header, and fill
        the preview and column choices."""
        try:
            delimiter = detect_delimiter(self.path)
        except ParseError:
            # The file has no data lines or can't be read. _read reports the problem.
            delimiter = ","
        name = next(k for k, v in DELIMITERS.items() if v == delimiter)
        # Block signals while setting the guesses, so the file isn't re-read for each one.
        self.delimiter_menu.blockSignals(True)
        self.delimiter_menu.setCurrentText(name)
        self.delimiter_menu.blockSignals(False)
        self._read()
        self.header_box.blockSignals(True)
        self.header_box.setChecked(guess_has_header(self._rows))
        self.header_box.blockSignals(False)
        self._refresh()

    def _read(self) -> None:
        """Read the file with the chosen delimiter, recording any read error for _validate."""
        try:
            self._rows = read_rows(self.path, DELIMITERS[self.delimiter_menu.currentText()])
            self._read_error = "" if self._rows else "The file has no data lines."
        except ParseError as e:
            self._rows = []
            self._read_error = str(e)

    def _delimiter_changed(self) -> None:
        """Re-read the file when the user picks another delimiter."""
        self._read()
        self._refresh()

    def _refresh(self) -> None:
        """Rebuild the preview and column choices, then check the file."""
        self._fill_preview()
        self._fill_column_choices()
        self._validate()

    @property
    def _has_header(self) -> bool:
        """True if the first row is used as the header."""
        return self.header_box.isChecked() and bool(self._rows)

    @property
    def _data_rows(self) -> list[list[str]]:
        """The rows to import, without the header row."""
        return self._rows[1:] if self._has_header else self._rows

    @property
    def _num_columns(self) -> int:
        """The number of columns in the widest row."""
        return max((len(r) for r in self._rows), default=0)

    def _column_names(self) -> list[str]:
        """Return a name for each column: the header's name, or "Column N"."""
        n = self._num_columns
        if self._has_header:
            names = header_names(self._rows[0]) + [""] * (n - len(self._rows[0]))
            return [name or f"Column {i + 1}" for i, name in enumerate(names)]
        return [f"Column {i + 1}" for i in range(n)]

    # ---- preview and column choices -----------------------------------------

    def _fill_preview(self) -> None:
        """Show the first data rows, labeled with their line numbers in the file."""
        names = self._column_names()
        shown = self._data_rows[:self.PREVIEW_ROWS]
        self.preview.clear()
        self.preview.setColumnCount(len(names))
        self.preview.setRowCount(len(shown))
        self.preview.setHorizontalHeaderLabels(names)
        self.preview.setVerticalHeaderLabels([str(getattr(row, "line", "")) for row in shown])
        for r, row in enumerate(shown):
            for c, cell in enumerate(row):
                self.preview.setItem(r, c, QTableWidgetItem(cell))
        self.preview.resizeColumnsToContents()

    def _color_preview(self) -> None:
        """Tint each preview column by its role (chain, residue or value) and name the role
        in the column header. Unused columns are left plain."""
        roles = {self._chain_column(): "chain", self.residue_menu.currentIndex(): "residue"}
        roles.update({c: "value" for c in self._value_columns() if c not in roles})
        names = self._column_names()
        for c in range(self.preview.columnCount()):
            role = roles.get(c)
            header = QTableWidgetItem(f"{names[c]}\n{role or 'not used'}")
            self.preview.setHorizontalHeaderItem(c, header)
            for r in range(self.preview.rowCount()):
                item = self.preview.item(r, c)
                if item is None:
                    continue           # a short row has no cell here
                if role:
                    item.setBackground(QBrush(QColor(ROLE_COLORS[role])))
                    item.setForeground(QBrush(QColor("black")))
                else:
                    # Clearing the data (rather than setting white) restores the theme's colors.
                    item.setData(Qt.ItemDataRole.BackgroundRole, None)
                    item.setData(Qt.ItemDataRole.ForegroundRole, None)

    def _fill_column_choices(self) -> None:
        """Fill the chain, residue and value selectors, guessing each column's role.

        Header names are used first. Otherwise the chain column is the first column with
        no numbers, and the residue column is the first column of whole numbers. Every
        other column whose cells are all numbers (in the rows after the first) is checked as
        a value column.
        """
        names = self._column_names()
        # None means no column looks like a chain, so the default is one chain for all rows.
        chain_guess = next((i for i, n in enumerate(names) if CHAIN_HEADER.match(n)),
                           find_chain_column(self._rows))
        residue_guess = next((i for i, n in enumerate(names) if RESIDUE_HEADER.match(n) and i != chain_guess),
                             self._first_integer_column(exclude=chain_guess))

        self.chain_menu.blockSignals(True)
        self.chain_menu.clear()
        # Item 0 is "no chain column", so a column's menu index is its column index + 1.
        self.chain_menu.addItems([self.NO_CHAIN_COLUMN] + names)
        self.chain_menu.setCurrentIndex(0 if chain_guess is None else chain_guess + 1)
        self.chain_menu.blockSignals(False)
        self.residue_menu.blockSignals(True)
        self.residue_menu.clear()
        self.residue_menu.addItems(names)
        if names:
            self.residue_menu.setCurrentIndex(min(residue_guess, len(names) - 1))
        self.residue_menu.blockSignals(False)
        self.value_list.blockSignals(True)
        self.value_list.clear()
        # Only columns of numbers are ticked, so a residue-name column isn't. The first row is
        # skipped whether or not it is used as the header: if a header is read as data, its
        # columns should stay ticked so the error names the line.
        numeric = set(numeric_columns(self._rows[1:self.PREVIEW_ROWS + 1] or self._rows))
        for i, name in enumerate(names):
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            checked = i in numeric and i not in (chain_guess, residue_guess)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.value_list.addItem(item)
        self.value_list.blockSignals(False)

    def _first_integer_column(self, exclude: int | None) -> int:
        """Find the first column whose previewed cells are all whole numbers.

        Args:
            exclude: A column to skip (the chain column), or None.

        Returns:
            The column's index. If no column qualifies, the first column that isn't
            ``exclude`` is returned, so the menu still has a choice.
        """
        for i in range(self._num_columns):
            if i == exclude:
                continue
            try:
                for row in self._data_rows[:self.PREVIEW_ROWS]:
                    parse_residue_number(row[i])
            except (ParseError, IndexError):
                continue
            return i
        return 1 if exclude == 0 else 0

    def _chain_column(self) -> int | None:
        """Return the chosen chain column, or None if every row gets one chain."""
        index = self.chain_menu.currentIndex()
        return None if index <= 0 else index - 1

    def _fixed_chain(self) -> str:
        """Return the chain ID for every row when there is no chain column ("" for none)."""
        text = self.fixed_chain_menu.currentText().strip()
        return "" if text == self.NO_CHAIN_ID else text

    def _value_columns(self) -> list[int]:
        """Return the indexes of the checked value columns."""
        return [i for i in range(self.value_list.count())
                if self.value_list.item(i).checkState() == Qt.CheckState.Checked]

    # ---- checking and importing ---------------------------------------------

    def _validate(self) -> None:
        """Check the choices and parse the whole file, then report the result.

        The datasets are built here, so accept() can return them without parsing again.
        Import is enabled only if the file parses.
        """
        chain, residue, values = self._chain_column(), self.residue_menu.currentIndex(), self._value_columns()
        self.fixed_chain_menu.setEnabled(chain is None)
        self._color_preview()
        self._datasets = []
        problem = ""
        if self._read_error:
            problem = self._read_error
        elif chain == residue:
            problem = "The chain and residue columns must be different."
        elif not values:
            problem = "Check at least one value column."
        elif chain in values or residue in values:
            problem = "The chain and residue columns can't also be value columns."
        else:
            try:
                self._datasets = self._build()
            except ParseError as e:
                problem = f"Can't import: {e}"
        if problem:
            self._show_message(problem, error=True)
        else:
            first = self._datasets[0]
            n = len(first.values) + len(first.missing_keys)     # every residue in the file
            names = ", ".join(f"{d.name}: {len(d.missing_keys)} missing" if d.missing_keys else d.name
                              for d in self._datasets)
            dups = len(self._datasets[0].duplicate_keys)
            extra = f" ({dups} residues listed twice; the first value is used)" if dups else ""
            self._show_message(f"Ready: {n} residues, {len(self._datasets)} dataset"
                               f"{'s' if len(self._datasets) > 1 else ''} ({names}){extra}.", error=False)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(not problem)

    def _show_message(self, text: str, error: bool) -> None:
        """Show the result of checking the file, in red for a problem and green otherwise."""
        self.message.setStyleSheet(f"color: {'#b00000' if error else '#1a7f37'}")
        self.message.setText(text)

    def _build(self) -> list[Dataset]:
        """Parse the file with the current choices.

        Datasets are named after their header, or after the file and column number when
        there is no header (such as "rmsf column 3").

        Returns:
            One dataset per checked value column.

        Raises:
            ParseError: If any row can't be read.
        """
        names = self._column_names()
        value_cols = self._value_columns()
        stem = os.path.splitext(os.path.basename(self.path))[0]
        ds_names = [names[c] if self._has_header else f"{stem} {names[c].lower()}" for c in value_cols]
        return build_datasets(self._data_rows, chain_col=self._chain_column(),
                              residue_col=self.residue_menu.currentIndex(), value_cols=value_cols,
                              names=ds_names, source_path=self.path,
                              first_line_number=2 if self._has_header else 1,
                              fixed_chain=self._fixed_chain())

    def accept(self) -> None:
        """Close the dialog with Import, but only if the file parsed."""
        if self._datasets:
            super().accept()

    def datasets(self) -> list[Dataset]:
        """Return the datasets built from the current choices.

        Returns:
            The datasets, or an empty list if the file doesn't parse.
        """
        return self._datasets


def _role_label(text: str, role: str) -> QLabel:
    """Make a form label tinted with a column role's preview color, as a color key."""
    label = QLabel(text)
    label.setStyleSheet(f"background-color: {ROLE_COLORS[role]}; color: black; padding: 1px 4px;")
    return label
