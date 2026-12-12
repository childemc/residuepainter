"""The Legend options dialog: title, labels, font, label side, size keys, placing the key
with the mouse, and exporting the legend.

The dialog is not modal, so it can stay open beside the tool. Changes update a key that
is already shown. They are applied after a short pause, so typing or spinning a value
doesn't run a ChimeraX command for every step.
"""

from __future__ import annotations

from Qt.QtCore import QTimer
from Qt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                          QLineEdit, QPushButton, QSpinBox, QVBoxLayout)

from .legend import LABEL_SIDES, LegendSettings

# The pause after the last change before the key is updated, in milliseconds.
UPDATE_DELAY_MS = 300


class LegendDialog(QDialog):
    """The Legend options dialog.

    The dialog only holds widgets. The tool owns the legend settings and does the work:
    the dialog calls the tool's legend_options_changed, set_mouse_placement,
    export_summary_clicked and export_svg_clicked.

    Attributes:
        tool: The ResiduePainterTool that opened the dialog.
        mouse_button: The checkable "Place with mouse" button.
    """

    def __init__(self, parent, tool):
        """Build the dialog and show the tool's current legend settings.

        Args:
            parent: The parent widget.
            tool: The ResiduePainterTool that owns the legend settings.
        """
        super().__init__(parent)
        self.tool = tool
        self.setWindowTitle("Legend options")
        self.setModal(False)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("dataset name")
        self.labels_spin = QSpinBox()
        self.labels_spin.setRange(2, 11)
        self.labels_spin.setToolTip("Number of evenly spaced value labels, including both ends")
        self.decimals_spin = QSpinBox()
        self.decimals_spin.setRange(-1, 6)
        self.decimals_spin.setSpecialValueText("auto")     # shown in place of -1
        self.font_spin = QSpinBox()
        self.font_spin.setRange(6, 96)
        self.font_spin.setSuffix(" px")
        self.bold_check = QCheckBox("Bold")
        self.side_menu = QComboBox()
        self.side_menu.addItems(list(LABEL_SIDES))
        self.side_menu.setToolTip("Labels below a horizontal key or right of a vertical one, or the other side")
        size_tip = ("Circles as wide as the worm or balls at each label value, at the current zoom. "
                    "Shown for applied Worm and Atoms rows. Exact with 'camera ortho'; with "
                    "perspective, exact at the center of rotation.")
        self.worm_key_check = QCheckBox("Worm")
        self.atom_key_check = QCheckBox("Atoms")
        for check in (self.worm_key_check, self.atom_key_check):
            check.setToolTip(size_tip)

        form = QFormLayout()
        form.addRow("Title:", self.title_edit)
        form.addRow("Labels:", self.labels_spin)
        form.addRow("Decimal places:", self.decimals_spin)
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_spin)
        font_row.addWidget(self.bold_check)
        font_row.addStretch(1)
        form.addRow("Font size:", font_row)
        form.addRow("Labels go:", self.side_menu)
        size_row = QHBoxLayout()
        size_row.addWidget(self.worm_key_check)
        size_row.addWidget(self.atom_key_check)
        size_row.addStretch(1)
        form.addRow("Size keys:", size_row)

        self.mouse_button = QPushButton("Place with mouse")
        self.mouse_button.setCheckable(True)
        self.mouse_button.setToolTip("Right-drag a box in the graphics to place and size the key "
                                     "(taller than wide makes it vertical). Right-drag the middle "
                                     "of the key to move it. Click again to stop.")
        self.mouse_button.toggled.connect(self.tool.set_mouse_placement)

        export_row = QHBoxLayout()
        for text, slot, tip in (
                ("Save summary (.txt)...", self.tool.export_summary_clicked,
                 "Range, palette stops, labels and no-data color as plain text"),
                ("Save image (.svg)...", self.tool.export_svg_clicked,
                 "The key as an SVG image, laid out as on screen")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            export_row.addWidget(b)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)        # close() runs closeEvent, unlike reject()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.mouse_button)
        layout.addLayout(export_row)
        layout.addWidget(buttons)

        # Each change restarts the timer, so the key is updated once, after the last change.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(UPDATE_DELAY_MS)
        self._timer.timeout.connect(self.tool.legend_options_changed)

        # Fill the widgets before connecting their signals, so filling them doesn't count
        # as a change.
        self.show_settings(tool.legend)
        self.title_edit.editingFinished.connect(self._timer.start)
        for spin in (self.labels_spin, self.decimals_spin, self.font_spin):
            spin.valueChanged.connect(self._timer.start)
        for check in (self.bold_check, self.worm_key_check, self.atom_key_check):
            check.toggled.connect(self._timer.start)
        self.side_menu.currentIndexChanged.connect(self._timer.start)

    def show_settings(self, s: LegendSettings) -> None:
        """Show legend settings in the widgets, without triggering an update.

        Args:
            s: The settings to show.
        """
        widgets = (self.title_edit, self.labels_spin, self.decimals_spin, self.font_spin,
                   self.bold_check, self.side_menu, self.worm_key_check, self.atom_key_check)
        for w in widgets:
            w.blockSignals(True)
        self.title_edit.setText(s.title)
        self.labels_spin.setValue(s.num_labels)
        self.decimals_spin.setValue(s.decimals)
        self.font_spin.setValue(s.font_size)
        self.bold_check.setChecked(s.bold)
        side_text = next((t for t, side in LABEL_SIDES.items() if side == s.label_side), None)
        if side_text:
            self.side_menu.setCurrentText(side_text)
        self.worm_key_check.setChecked(s.worm_key)
        self.atom_key_check.setChecked(s.atom_key)
        for w in widgets:
            w.blockSignals(False)

    def read_into(self, s: LegendSettings) -> None:
        """Copy the widgets' values into legend settings.

        The key's position and size are not in the dialog, so they are left unchanged.

        Args:
            s: The settings to update.
        """
        s.title = self.title_edit.text().strip()
        s.num_labels = self.labels_spin.value()
        s.decimals = self.decimals_spin.value()
        s.font_size = self.font_spin.value()
        s.bold = self.bold_check.isChecked()
        s.label_side = LABEL_SIDES[self.side_menu.currentText()]
        s.worm_key = self.worm_key_check.isChecked()
        s.atom_key = self.atom_key_check.isChecked()

    def set_mouse_checked(self, on: bool) -> None:
        """Check or uncheck "Place with mouse" without calling the tool back.

        The tool calls this when mouse placement starts or stops for another reason, such
        as the user choosing another right-mouse mode.

        Args:
            on: Whether the button should be checked.
        """
        self.mouse_button.blockSignals(True)
        self.mouse_button.setChecked(on)
        self.mouse_button.blockSignals(False)

    def closeEvent(self, event):
        """Apply any pending change and give the right mouse button back before closing."""
        if self._timer.isActive():
            self._timer.stop()
            self.tool.legend_options_changed()
        self.tool.set_mouse_placement(False)
        super().closeEvent(event)
