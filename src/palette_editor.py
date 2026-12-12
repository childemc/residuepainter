"""The palette editor dialog: add, move and remove color stops, and save, import and export palettes."""

from __future__ import annotations

from Qt.QtCore import Qt
from Qt.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from Qt.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QGridLayout,
                          QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
                          QWidget)

from .palettes import (DEFAULT_PALETTES, Palette, delete_user_palette, export_palette,
                       import_palette, save_user_palette)


class PaletteEditorDialog(QDialog):
    """Edit a copy of a palette.

    "Save and use" stores the palette in the user's preferences under its name, and the
    tool then selects it. Built-in palettes can't be overwritten, so editing one starts
    with "(copy)" added to its name.

    Attributes:
        session: The ChimeraX session.
        name_edit: The palette name field.
    """

    def __init__(self, parent, session, palette: Palette):
        """Build the dialog for a palette.

        Args:
            parent: The parent widget.
            session: The ChimeraX session.
            palette: The palette to start from. It is copied, not changed.
        """
        super().__init__(parent)
        self.session = session
        self.setWindowTitle("Edit palette")
        # Stops are lists, not tuples, so their position and color can be edited in place.
        self._stops: list[list] = [[p, c] for p, c in palette.stops]
        self._saved: Palette | None = None
        name = palette.name + " (copy)" if palette.builtin else palette.name
        self._build_ui(name)
        self._rebuild_stop_rows()

    def _build_ui(self, name: str) -> None:
        """Create the dialog's widgets.

        Args:
            name: The starting text of the name field.
        """
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Name:"))
        self.name_edit = QLineEdit(name)
        row.addWidget(self.name_edit)
        layout.addLayout(row)

        self.preview = QLabel()
        self.preview.setFixedHeight(28)
        self.preview.setMinimumWidth(300)
        layout.addWidget(self.preview)

        self.stop_area = QWidget()
        self.stop_grid = QGridLayout(self.stop_area)
        self.stop_grid.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stop_area)

        buttons = QHBoxLayout()
        for text, slot in (("Add stop", self._add_stop), ("Import...", self._import),
                           ("Export...", self._export), ("Delete saved", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                               | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Save).setText("Save and use")
        box.accepted.connect(self._save)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def _rebuild_stop_rows(self) -> None:
        """Rebuild one row per stop (position, color and Remove), in position order.

        The rows are rebuilt after every change to the stops, because a moved stop can
        change the order.
        """
        from chimerax.ui.widgets import ColorButton
        while self.stop_grid.count():
            w = self.stop_grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self._stops.sort(key=lambda s: s[0])
        self.stop_grid.addWidget(QLabel("Position (0-1)"), 0, 0)
        self.stop_grid.addWidget(QLabel("Color"), 0, 1)
        for i, (pos, color) in enumerate(self._stops):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1.0)
            spin.setSingleStep(0.05)
            spin.setDecimals(3)
            spin.setValue(pos)
            ends = i == 0 or i == len(self._stops) - 1
            spin.setEnabled(not ends)   # the first stop stays at 0 and the last at 1
            # Default arguments (i=i, s=spin) bind this row's values now. A plain closure
            # would see the loop's last values when the signal fires.
            spin.editingFinished.connect(lambda i=i, s=spin: self._stop_position_changed(i, s.value()))
            button = ColorButton(max_size=(32, 22))
            button.set_color(color)
            button.color_changed.connect(lambda rgba, i=i: self._stop_color_changed(i, rgba))
            remove = QPushButton("Remove")
            remove.setEnabled(len(self._stops) > 2 and not ends)
            remove.clicked.connect(lambda _=False, i=i: self._remove_stop(i))
            self.stop_grid.addWidget(spin, i + 1, 0)
            self.stop_grid.addWidget(button, i + 1, 1)
            self.stop_grid.addWidget(remove, i + 1, 2)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        """Redraw the gradient preview from the current stops."""
        width, height = max(self.preview.width(), 300), 28
        pixmap = QPixmap(width, height)
        painter = QPainter(pixmap)
        gradient = QLinearGradient(0, 0, width, 0)
        for pos, color in self._stops:
            gradient.setColorAt(pos, QColor(color))
        painter.fillRect(0, 0, width, height, gradient)
        painter.end()
        self.preview.setPixmap(pixmap)

    def _add_stop(self) -> None:
        """Add a stop in the middle of the widest gap, colored like the stop to its left."""
        gaps = [(self._stops[i + 1][0] - self._stops[i][0], i) for i in range(len(self._stops) - 1)]
        _, i = max(gaps)
        pos = (self._stops[i][0] + self._stops[i + 1][0]) / 2
        self._stops.append([pos, self._stops[i][1]])
        self._rebuild_stop_rows()

    def _remove_stop(self, index: int) -> None:
        """Remove a stop.

        Args:
            index: The stop's row, in position order.
        """
        del self._stops[index]
        self._rebuild_stop_rows()

    def _stop_position_changed(self, index: int, position: float) -> None:
        """Move a stop, then rebuild the rows in case the order changed.

        Args:
            index: The stop's row, in position order.
            position: The new position, from 0 to 1.
        """
        if self._stops[index][0] != position:
            self._stops[index][0] = position
            self._rebuild_stop_rows()

    def _stop_color_changed(self, index: int, rgba) -> None:
        """Change a stop's color.

        Args:
            index: The stop's row, in position order.
            rgba: The new color, as the color button reports it.
        """
        from chimerax.ui.widgets import hex_color_name
        self._stops[index][1] = hex_color_name(rgba)
        self._refresh_preview()

    def result_palette(self) -> Palette:
        """Return the palette as edited.

        Returns:
            A new Palette with the name and stops in the dialog.

        Raises:
            ValueError: If the name is empty or the stops are invalid.
        """
        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("Give the palette a name.")
        return Palette(name, [(p, c) for p, c in self._stops])

    def _save(self) -> None:
        """Save the palette in the user's preferences and close the dialog.

        If the palette can't be saved, a message explains why and the dialog stays open.
        """
        try:
            palette = self.result_palette()
            if palette.name in {p.name for p in DEFAULT_PALETTES}:
                raise ValueError(f"{palette.name!r} is a built-in palette. Choose another name.")
            save_user_palette(self.session, palette)
        except ValueError as e:
            QMessageBox.warning(self, "Can't save palette", str(e))
            return
        self._saved = palette
        self.accept()

    def saved_palette(self) -> Palette | None:
        """Return the palette saved with "Save and use", or None if it wasn't saved."""
        return self._saved

    def _delete(self) -> None:
        """Delete the saved user palette with the name in the name field.

        Built-in palettes can't be deleted. The stops in the dialog are left as they are.
        """
        name = self.name_edit.text().strip()
        if name in {p.name for p in DEFAULT_PALETTES}:
            QMessageBox.information(self, "Delete palette", "Built-in palettes can't be deleted.")
            return
        delete_user_palette(self.session, name)
        self.session.logger.info(f"Deleted saved palette {name!r}")

    def _import(self) -> None:
        """Load a palette file into the dialog. It isn't saved until "Save and use"."""
        path, _ = QFileDialog.getOpenFileName(self, "Import palette", "", "Palette files (*.json);;All files (*)")
        if not path:
            return
        try:
            palette = import_palette(path)
        except ValueError as e:
            QMessageBox.warning(self, "Can't import palette", str(e))
            return
        self.name_edit.setText(palette.name)
        self._stops = [[p, c] for p, c in palette.stops]
        self._rebuild_stop_rows()

    def _export(self) -> None:
        """Write the palette as edited to a JSON file, for sharing."""
        try:
            palette = self.result_palette()
        except ValueError as e:
            QMessageBox.warning(self, "Can't export palette", str(e))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export palette", palette.name + ".json",
                                              "Palette files (*.json)")
        if path:
            export_palette(palette, path)
