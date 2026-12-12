"""ChimeraX checks: the installed tool, what it draws, and sessions. Run offscreen with:

    QT_QPA_PLATFORM=offscreen chimerax --exit --script tests/chimerax/test_tool_gui.py

Prints PASS/FAIL lines. Saves a session to a temporary folder and reopens it.
"""

import os
import tempfile
import traceback
from pathlib import Path

from chimerax.core.commands import run

ROOT = Path(__file__).resolve().parents[2]
failures = []
# In GUI mode print() goes to the ChimeraX log, so results are also written to this file.
RESULTS = os.environ.get("RDM_RESULTS")
if RESULTS:
    open(RESULTS, "w").close()


def report(line):
    print(line, flush=True)
    if RESULTS:
        with open(RESULTS, "a") as f:
            f.write(line + "\n")


def check(name, condition, detail=""):
    report(("PASS " if condition else "FAIL ") + name + (f" -- {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(name)


def guarded(name, func):
    try:
        return func()
    except Exception:
        check(name, False, traceback.format_exc())


def near(color, rgb, tol=40):
    """True if a ChimeraX color is close to rgb. ChimeraX samples palettes from a lookup
    table, so colors are close, not exact."""
    return all(abs(int(a) - b) <= tol for a, b in zip(color[:3], rgb))


def tool_label_count(structure):
    """The number of 3D labels on the structure, the user's own included."""
    from chimerax.label.label3d import ObjectLabels
    return sum(len(m.labels()) for m in structure.child_models() if isinstance(m, ObjectLabels))


def get_tool():
    from chimerax.residue_painter.tool import ResiduePainterTool
    tools = [t for t in session.tools.list() if isinstance(t, ResiduePainterTool)]
    return tools[0] if tools else None


def main():
    s = run(session, f"open {ROOT / 'tests' / 'data' / '1tnp.pdb'}")[0]
    run(session, "ui tool show 'Residue Painter'")
    tool = get_tool()
    check("tool opens", tool is not None)
    check("model menu picks structure", tool.structure is s, str(tool.structure))
    import chimerax.residue_painter as pkg
    help_file = Path(pkg.__file__).parent / "docs" / "user" / "tools" / "residue_painter.html"
    check("help page installed", help_file.exists(), str(help_file))

    # Import dialog on the TSV example (two value columns).
    from chimerax.residue_painter.import_dialog import ImportDialog
    dlg = ImportDialog(None, str(ROOT / "examples" / "1tnp_rmsf.tsv"))
    check("import: tab detected", dlg.delimiter_menu.currentText() == "Tab")
    check("import: header detected", dlg.header_box.isChecked())
    check("import: chain/residue guessed", (dlg._chain_column(), dlg.residue_menu.currentIndex()) == (0, 1))
    check("import: values guessed", dlg._value_columns() == [2, 3])
    check("import: ok enabled", dlg.buttons.button(dlg.buttons.StandardButton.Ok).isEnabled())
    datasets = dlg._build()
    check("import: two datasets", [d.name for d in datasets] == ["rmsf", "signed_demo"])
    check("import: ready message", dlg.message.text().startswith("Ready: 90 residues, 2 datasets"),
          dlg.message.text())
    check("import: preview rows labeled with file lines", dlg.preview.verticalHeaderItem(0).text() == "2")

    # GROMACS-style file: comment and '@' lines at the top, no header, no chain column.
    dlgx = ImportDialog(None, str(ROOT / "tests" / "data" / "xvg_like.xvg"))
    check("import: xvg comments skipped", dlgx._chain_column() is None and not dlgx.header_box.isChecked()
          and dlgx.residue_menu.currentIndex() == 0 and dlgx._value_columns() == [1], dlgx.message.text())
    check("import: xvg ready", dlgx.buttons.button(dlgx.buttons.StandardButton.Ok).isEnabled())

    # Mixed spaces and tabs, with blank chains.
    dlg3 = ImportDialog(None, str(ROOT / "tests" / "data" / "mixed_whitespace.txt"))
    check("import: mixed whitespace detected", dlg3.delimiter_menu.currentText() == "Spaces/tabs",
          dlg3.delimiter_menu.currentText())
    check("import: mixed columns guessed",
          (dlg3._chain_column(), dlg3.residue_menu.currentIndex(), dlg3._value_columns()) == (0, 1, [2, 3]))
    mixed = dlg3._build()
    check("import: mixed blank chains", ("", 3) in mixed[0].values and len(mixed[0].values) == 5)

    # No chain column (the original Chimera script's mapping_data.dat): one chain for every row.
    dlg4 = ImportDialog(None, str(ROOT / "tests" / "data" / "1tnp_no_chain.dat"), chain_ids=[" "])
    check("import: no chain column guessed", dlg4._chain_column() is None and dlg4.fixed_chain_menu.isEnabled())
    check("import: no-chain residue guessed", dlg4.residue_menu.currentIndex() == 0)
    check("import: no-chain default chain", dlg4._fixed_chain() == "")
    nochain = dlg4._build()
    check("import: no-chain datasets", [d.name for d in nochain] == ["Residue", "RMSF", "P-value"][1:]
          and len(nochain[0].values) == 90 and ("", 1) in nochain[0].values)
    dlg5 = ImportDialog(None, str(ROOT / "tests" / "data" / "1tnp_no_chain.dat"), chain_ids=["A", "B"])
    dlg5.fixed_chain_menu.setCurrentText("B")
    check("import: user-selected chain", ("B", 1) in dlg5._build()[0].values)
    dlg6 = ImportDialog(None, str(ROOT / "tests" / "data" / "1tnp_no_chain.dat"), chain_ids=["C"])
    check("import: single model chain is default", dlg6._fixed_chain() == "C")

    # A residue-name column is text, so it isn't ticked as a value column.
    dlg7 = ImportDialog(None, str(ROOT / "tests" / "data" / "with_resname.txt"))
    check("import: text column not ticked as a value", dlg7._value_columns() == [3]
          and dlg7.residue_menu.currentIndex() == 2 and [d.name for d in dlg7.datasets()] == ["rmsf"],
          f"{dlg7._value_columns()} {dlg7.residue_menu.currentIndex()} {dlg7.message.text()}")

    # nan, - and NA are missing values: both columns are ticked, imported and counted.
    dlg8 = ImportDialog(None, str(ROOT / "tests" / "data" / "with_missing.csv"))
    check("import: missing values accepted", dlg8._value_columns() == [2, 3]
          and dlg8.buttons.button(dlg8.buttons.StandardButton.Ok).isEnabled()
          and "Ready: 3 residues" in dlg8.message.text() and "rmsf: 1 missing" in dlg8.message.text()
          and "delta: 2 missing" in dlg8.message.text(), dlg8.message.text())

    # CSV without the header box: the header row would be parsed as data and rejected.
    dlg2 = ImportDialog(None, str(ROOT / "examples" / "1tnp_rmsf.csv"))
    check("import: csv detected", dlg2.delimiter_menu.currentText() == "CSV")
    dlg2.header_box.setChecked(False)
    from chimerax.residue_painter.parsing import ParseError
    try:
        dlg2._build()
        check("import: header-as-data rejected", False)
    except ParseError as e:
        check("import: header-as-data rejected", "line 1" in str(e), str(e))
    check("import: inline error disables Import",
          not dlg2.buttons.button(dlg2.buttons.StandardButton.Ok).isEnabled() and "line 1" in dlg2.message.text(),
          dlg2.message.text())
    dlg2.header_box.setChecked(True)
    csv_sets = dlg2._build()

    tool.add_datasets(datasets + csv_sets)
    names = list(tool.datasets)
    check("datasets listed", names == ["rmsf", "signed_demo", "rmsf (2)"], str(names))
    check("table rows", tool.dataset_table.rowCount() == 3)
    check("all matched", all(r.matched == 90 for r in tool.match_reports.values()))
    check("menus filled", tool.dataset_menus["color"].count() == 3)
    check("first load turns on Color", tool.enable_boxes["color"].isChecked()
          and tool.dataset_menus["color"].currentText() == "rmsf")
    check("apply enabled with a structure", tool.apply_button.isEnabled())
    pm = tool.palette_menu
    check("palette default is OI Blue-Vermillion", pm.currentData() == "OI Blue-Vermillion", str(pm.currentData()))
    check("palette menu starts with colorblind-safe group label",
          pm.itemText(0) == "Colorblind-safe (Okabe-Ito)" and not pm.model().item(0).isEnabled())
    check("tool title", tool.display_name == "Residue Painter")

    # Range editing in the dataset table.
    from Qt.QtWidgets import QApplication
    from chimerax.residue_painter.tool import COL_MAX, COL_MIN
    row = list(tool.datasets).index("signed_demo")
    tool.dataset_table.item(row, COL_MIN).setText("-3")
    QApplication.processEvents()
    tool.dataset_table.item(row, COL_MAX).setText("3")
    QApplication.processEvents()
    check("range set", tool.datasets["signed_demo"].mapping_range() == (-3.0, 3.0),
          str(tool.datasets["signed_demo"].mapping_range()))
    tool.dataset_table.item(row, COL_MAX).setText("abc")
    QApplication.processEvents()
    check("bad range entry reverted", tool.dataset_table.item(row, COL_MAX).text() == "3"
          and tool.datasets["signed_demo"].mapping_range() == (-3.0, 3.0))

    # Turn on every row with different datasets and apply.
    tool.enable_boxes["color"].setChecked(True)
    tool.dataset_menus["color"].setCurrentText("signed_demo")
    tool.color_targets["surface"].setChecked(True)
    tool.enable_boxes["worm"].setChecked(True)
    tool.dataset_menus["worm"].setCurrentText("rmsf")
    tool.enable_boxes["atoms"].setChecked(True)
    tool.dataset_menus["atoms"].setCurrentText("signed_demo")
    tool.atoms_widgets[2].setCurrentText("magnitude")
    tool.enable_boxes["labels"].setChecked(True)
    tool.dataset_menus["labels"].setCurrentText("rmsf")
    tool.label_top.setValue(5)
    run(session, f"label {s.residues[50].atoms[0].atomspec} residues text mine")   # a user's own label
    guarded("apply", tool._apply_clicked)
    check("apply: worm on", s.worm_ribbon)
    check("apply: all rows recorded", set(tool._applied) == {"color", "worm", "atoms", "labels"},
          str(tool._applied))

    # What Apply drew: colors at both palette ends, exact sizes, labels.
    signed_vals = {r: r.rp_signed_demo for r in s.residues}
    lowest, highest = min(signed_vals, key=signed_vals.get), max(signed_vals, key=signed_vals.get)
    from chimerax.residue_painter.palettes import get_palette
    palette = get_palette(session, tool.color.palette_name)
    lo, hi = tool.datasets["signed_demo"].mapping_range()

    def expected(r):
        """The palette color at the residue's place in the mapping range, as (r, g, b)."""
        c = palette.color_at((r.rp_signed_demo - lo) / (hi - lo))
        return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    check("color: residues get the palette color for their value",
          near(lowest.ribbon_color, expected(lowest)) and near(highest.ribbon_color, expected(highest)),
          f"{lowest.ribbon_color} vs {expected(lowest)}, {highest.ribbon_color} vs {expected(highest)}")
    biggest = max(s.residues, key=lambda r: abs(r.rp_signed_demo)).find_atom("CA")
    check("atoms: largest |value| gets the max radius", abs(biggest.radius - tool.atoms.max_size) < 1e-3,
          f"{biggest.radius} vs {tool.atoms.max_size}")
    check("atoms: hydrogens stay hidden", not any(a.display for a in s.atoms if a.element.name == "H"))
    check("labels: top 5 plus the user's label", tool_label_count(s) == 6, str(tool_label_count(s)))
    top = max(s.residues, key=lambda r: abs(r.rp_rmsf))
    check("labels: text formatted", getattr(top, "rp_label_text") == f"{top.rp_rmsf:.2f}")

    # Atom style: ball & stick by default (ball scale 1 so balls are the chosen sizes), or spheres.
    from chimerax.atomic import Atom
    ca = s.residues[0].find_atom("CA")
    check("atoms: ball & stick by default", tool.atoms_style.currentText() == "ball & stick"
          and ca.draw_mode == Atom.BALL_STYLE and s.ball_scale == 1.0, f"{ca.draw_mode} {s.ball_scale}")
    tool.atoms_style.setCurrentText("spheres")
    guarded("apply spheres", tool._apply_clicked)
    check("atoms: spheres restore ball scale", ca.draw_mode == Atom.SPHERE_STYLE and s.ball_scale == 0.25,
          f"{ca.draw_mode} {s.ball_scale}")
    tool.atoms_style.setCurrentText("ball & stick")
    guarded("apply ball & stick", tool._apply_clicked)
    check("atoms: back to ball & stick", ca.draw_mode == Atom.BALL_STYLE and s.ball_scale == 1.0)

    # Filter by one dataset; every row paints only residues that pass, the rest get no data.
    tool.filter_box.setChecked(True)
    tool.dataset_menus["filter"].setCurrentText("signed_demo")
    tool.filter_low.setText("0")
    tool.filter_high.setText("")
    guarded("apply with filter", tool._apply_clicked)
    neg = next(r for r in s.residues if r.rp_signed_demo < 0)
    check("filter: negative signed value painted as no data",
          tuple(neg.ribbon_color[:3]) == (0x80, 0x80, 0x80) and neg.rp_signed_demo_flt is None,
          str(neg.ribbon_color))
    check("filter: applies to rows painting another dataset (labels by rmsf)",
          neg.rp_rmsf_flt is None and neg.rp_rmsf is not None)
    tool.filter_low.setText("5")
    tool.filter_high.setText("1")
    guarded("apply with bad filter", tool._apply_clicked)
    pos = next(r for r in s.residues if r.rp_signed_demo > 0)
    check("filter: low above high refused", pos.rp_signed_demo_flt == pos.rp_signed_demo)
    tool.filter_low.setText("0")
    tool.filter_high.setText("")
    tool.filter_box.setChecked(False)
    guarded("apply without filter", tool._apply_clicked)
    check("filter off: color back", tuple(neg.ribbon_color[:3]) != (0x80, 0x80, 0x80))
    tool.filter_box.setChecked(True)

    # Uncheck worm and re-apply: worm is undone.
    tool.enable_boxes["worm"].setChecked(False)
    guarded("apply 2", tool._apply_clicked)
    check("uncheck undoes worm", not s.worm_ribbon)

    guarded("legend", tool._legend_clicked)
    guarded("legend again", tool._legend_clicked)
    from chimerax.label.label2d import session_labels
    check("legend: one title", len(session_labels(session).all_labels) == 1)
    check("legend: watching the key", len(tool._key_handlers) == 2)

    # Size keys: one for each applied Worm or Atoms row, drawn at the current zoom.
    from chimerax.residue_painter import size_key as sk
    skey = sk.get_size_key(session)
    check("size key: atoms row only (worm is off)", skey is not None
          and [r.title for r in skey.rows] == ["Atoms: |signed_demo|"],
          str(skey and [r.title for r in skey.rows]))
    tool.enable_boxes["worm"].setChecked(True)
    tool.dataset_menus["worm"].setCurrentText("signed_demo")
    guarded("apply worm for size key", tool._apply_clicked)
    rows = skey.rows if skey else []
    check("size key: apply adds the worm row", [r.kind for r in rows] == ["atoms", "worm"],
          str([r.kind for r in rows]))
    check("size key: worm circles take the palette, magnitude atoms are grey",
          len(rows) == 2 and rows[1].fills[0] != sk.NEUTRAL_FILL and rows[0].fills == [sk.NEUTRAL_FILL] * 5,
          str([r.fills for r in rows]))
    tmp_img = tempfile.mkdtemp(dir=os.environ.get("RDM_TMP"))
    img = os.path.join(tmp_img, "view.png")
    guarded("render", lambda: run(session, f"save {img} width 400 height 300 supersample 1"))
    drawn = skey._drawn_for if skey else None
    check("size key: drawn", drawn is not None and not skey._hidden, str(drawn))
    if drawn:
        run(session, "zoom 2")
        guarded("render zoomed", lambda: run(session, f"save {img} width 400 height 300 supersample 1"))
        # Zooming moves the camera, so the scale at the center of rotation is only about half.
        check("size key: redrawn at the new zoom", abs(skey._drawn_for[4] - drawn[4] / 2) < 0.02 * drawn[4],
              f"{drawn[4]} -> {skey._drawn_for[4]}")
        run(session, "zoom 0.5")
    os.remove(img) if os.path.exists(img) else None
    os.rmdir(tmp_img)

    # Legend options dialog: changes update the shown key.
    from chimerax.color_key.model import get_model
    guarded("legend options", tool._legend_options_clicked)
    ld = tool._legend_dialog
    ld.labels_spin.setValue(3)
    ld.font_spin.setValue(30)
    ld.title_edit.setText("Signed (demo)")
    ld.side_menu.setCurrentText("above / left")
    guarded("legend options changed", tool.legend_options_changed)
    key = get_model(session, create=False)
    check("legend options: 3 labels", sum(1 for _, lab in key.rgbas_and_labels if lab) == 3)
    check("legend options: font and side", (key.font_size, key.label_side) == (30, "left/top"))
    ld.atom_key_check.setChecked(False)
    guarded("legend options: atom key off", tool.legend_options_changed)
    check("size key: atom key turned off", [r.kind for r in sk.get_size_key(session).rows] == ["worm"])
    check("size key: follows label count", len(sk.get_size_key(session).rows[0].values) == 3)
    ld.atom_key_check.setChecked(True)
    guarded("legend options: atom key on", tool.legend_options_changed)
    title = session_labels(session).named_label("rp_legend_title")       # re-created by each update
    check("legend options: title", title is not None and title.text == "Signed (demo)")

    # Place with mouse: binds the color key mode to the right button, then restores it.
    mm = session.ui.mouse_modes
    before = mm.mode(button="right").name
    ld.mouse_button.setChecked(True)
    check("mouse placement on", mm.mode(button="right").name == "color key" and tool._mouse_handler is not None)
    run(session, "key pos 0.6,0.6 size 0.05,0.3")       # what a mouse drag ends with
    check("title follows the key", title.xpos < 0.6 and title.ypos > 0.9, f"{title.xpos}, {title.ypos}")
    ld.mouse_button.setChecked(False)
    check("mouse placement off restores mode", mm.mode(button="right").name == before
          and tool._mouse_handler is None)
    ld.mouse_button.setChecked(True)
    run(session, "ui mousemode right rotate")
    check("another right-button mode ends placement", tool._mouse_handler is None
          and not ld.mouse_button.isChecked())
    run(session, f"ui mousemode right {before}")
    guarded("legend kept after redraw", tool._legend_clicked)
    check("legend keeps dragged place", tuple(get_model(session, create=False).pos) == (0.6, 0.6))

    # Export the legend.
    tmp_export = tempfile.mkdtemp(dir=os.environ.get("RDM_TMP"))
    txt, svg = os.path.join(tmp_export, "legend.txt"), os.path.join(tmp_export, "legend.svg")
    check("export summary", guarded("export summary", lambda: tool.export_summary(txt)) is True)
    text = open(txt, encoding="utf-8").read()
    check("summary content", "Dataset:        signed_demo" in text and "OI Blue-Vermillion" in text
          and "-3.00" in text and "No-data color:  #808080" in text, text)
    check("summary has size keys", "size key: Worm: signed_demo" in text and "size key: Atoms: |signed_demo|" in text
          and "Atom radius" in text, text)
    check("export svg", guarded("export svg", lambda: tool.export_svg(svg)) is True)
    import xml.etree.ElementTree as ET
    root = guarded("svg parses", lambda: ET.parse(svg).getroot())
    check("svg is vertical with title", root is not None and "Signed (demo)" in open(svg, encoding="utf-8").read()
          and 'x1="0" y1="1" x2="0" y2="0"' in open(svg, encoding="utf-8").read())
    check("svg has size key circles", root is not None
          and len(root.findall(".//{http://www.w3.org/2000/svg}circle")) == 6, open(svg, encoding="utf-8").read()[-600:])
    for p in (txt, svg):
        os.remove(p)
    os.rmdir(tmp_export)

    # No-data presets.
    from chimerax.ui.widgets import hex_color_name
    black = [b for b in tool.tool_window.ui_area.findChildren(type(tool.apply_button)) if b.text() == "Black"]
    check("no-data Black preset", len(black) == 1)
    black[0].click()
    check("no-data color black", hex_color_name(tool.no_value_color.get_color()) == "#000000",
          hex_color_name(tool.no_value_color.get_color()))
    grey = [b for b in tool.tool_window.ui_area.findChildren(type(tool.apply_button)) if b.text() == "Grey"][0]
    grey.click()

    # Rename keeps menus pointing at the dataset.
    tool._select_dataset("rmsf")
    from unittest import mock
    with mock.patch("Qt.QtWidgets.QInputDialog.getText", return_value=("RMSF A", True)):
        guarded("rename", tool._rename_clicked)
    check("renamed", "RMSF A" in tool.datasets and tool.labels.dataset_name == "RMSF A")
    check("rename menus", tool.dataset_menus["labels"].currentText() == "RMSF A")
    check("rename updates what was applied", tool._applied["labels"].dataset_name == "RMSF A",
          str(tool._applied.get("labels")))

    # Palette editor: build, add a stop, save a user palette, palette menu shows it.
    from chimerax.residue_painter.palette_editor import PaletteEditorDialog
    from chimerax.residue_painter.palettes import DEFAULT_PALETTES, available_palettes, delete_user_palette
    ped = PaletteEditorDialog(None, session, DEFAULT_PALETTES[0])
    ped._add_stop()
    check("palette editor add stop", len(ped._stops) == 4)
    ped.name_edit.setText("Test palette zz")
    ped._save()
    check("palette saved", ped.saved_palette() is not None and
          "Test palette zz" in [p.name for p in available_palettes(session)])
    tool.color.palette_name = "Test palette zz"
    tool._refresh_palette_menu()
    check("palette menu has user palette", tool.palette_menu.currentData() == "Test palette zz")
    guarded("apply with user palette", tool._apply_clicked)

    # Session save and restore.
    tmp = tempfile.mkdtemp(dir=os.environ.get("RDM_TMP"))
    path = os.path.join(tmp, "mapper_test.cxs")
    run(session, f"save {path}")
    run(session, "close session")
    check("closed", get_tool() is None)
    run(session, f"open {path}")
    t2 = get_tool()
    check("restored tool", t2 is not None)
    if t2:
        check("restored datasets", list(t2.datasets) == ["RMSF A", "signed_demo", "rmsf (2)"], str(list(t2.datasets)))
        check("restored structure", t2.structure is not None and t2.structure.name == "1tnp.pdb", str(t2.structure))
        check("restored range", t2.datasets["signed_demo"].mapping_range() == (-3.0, 3.0))
        check("restored settings", t2.color.dataset_name == "signed_demo" and t2.atoms.mode == "magnitude"
              and t2.enable_boxes["labels"].isChecked(), str(t2.color))
        check("restored menus", t2.dataset_menus["color"].currentText() == "signed_demo")
        check("restored filter", t2.filter_box.isChecked() and t2.filter_low.text() == "0"
              and t2.dataset_menus["filter"].currentText() == "signed_demo"
              and t2.filter_high.text() == "", str(t2.filter))
        check("restored legend settings", (t2.legend.num_labels, t2.legend.font_size, t2.legend.title,
                                           t2.legend.pos) == (3, 30, "Signed (demo)", (0.6, 0.6)), str(t2.legend))
        check("restored values on residues", t2.structure.residues[0].rp_rmsf is not None)
        restored_key = sk.get_size_key(session)
        check("restored size key", restored_key is not None
              and [r.kind for r in restored_key.rows] == ["atoms", "worm"],
              str(restored_key and [r.kind for r in restored_key.rows]))
        check("restored what was applied", set(t2._applied) == {"color", "worm", "atoms", "labels"}
              and t2._applied["labels"].dataset_name == "RMSF A", str(t2._applied))
        guarded("legend update after restore", t2.legend_options_changed)
        restored_key = sk.get_size_key(session)
        check("size key survives a legend update after restore", restored_key is not None
              and [r.kind for r in restored_key.rows] == ["atoms", "worm"],
              str(restored_key and [r.kind for r in restored_key.rows]))
        t2.enable_boxes["worm"].setChecked(False)
        guarded("apply after restore", t2._apply_clicked)
        check("uncheck after restore undoes worm", not t2.structure.worm_ribbon and "worm" not in t2._applied)
        guarded("reset", t2._reset_clicked)
        check("reset worm off", not t2.structure.worm_ribbon)
        check("reset keeps the user's own label", tool_label_count(t2.structure) == 1,
              str(tool_label_count(t2.structure)))
        check("reset removes size key", sk.get_size_key(session) is None)
        check("reset restores ball scale after session restore", t2.structure.ball_scale == 0.25,
              str(t2.structure.ball_scale))
        check("restored atom style", t2.atoms_style.currentText() == "ball & stick")

        # Write to B-factor (after the Yes in the confirmation box), then remove a dataset.
        from Qt.QtWidgets import QMessageBox
        t2._select_dataset("rmsf (2)")
        with mock.patch("Qt.QtWidgets.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            guarded("write bfactor", t2._write_bfactor_clicked)
        r1 = t2.structure.residues[0]
        check("bfactor written", abs(r1.atoms[0].bfactor - r1.rp_rmsf_2) < 1e-3, str(r1.atoms[0].bfactor))
        guarded("remove dataset", t2._remove_clicked)
        check("dataset removed", "rmsf (2)" not in t2.datasets and r1.rp_rmsf_2 is None, str(list(t2.datasets)))
        run(session, "close #1")
        QApplication.processEvents()     # the model menu updates on the next event loop pass
        check("apply disabled without a structure", t2.structure is None and not t2.apply_button.isEnabled(),
              str(t2.structure))

    delete_user_palette(session, "Test palette zz")
    os.remove(path)
    os.rmdir(tmp)


guarded("main", main)
if os.environ.get("RDM_LOG"):
    run(session, f"log save {os.environ['RDM_LOG']}")
report("RESULT " + ("FAILED: " + ", ".join(failures) if failures else "ALL PASSED"))
