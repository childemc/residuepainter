# Residue Painter for ChimeraX

Residue Painter is a [UCSF ChimeraX](https://www.cgl.ucsf.edu/chimerax/) tool that shows
per-residue numbers on a structure. You load a table of values, such as RMSF from a
simulation or a difference between two simulations. The tool then paints the values onto
the structure as color, worm thickness, atom size or labels, and adds a color key.

> **Status:** beta (0.9). It needs ChimeraX 1.12 or newer.

## Features

- **Flexible input.** Reads CSV, tab-separated and space-separated files, and detects the
  delimiter automatically. GROMACS `.xvg` comment lines are skipped. A preview shows how
  each column will be read before you import.
- **Multiple chains.** Each line names a residue by chain and number. A file with no chain
  column can be applied to one chain of your choice.
- **Several datasets at once.** Each value column becomes its own dataset, and each display
  row can use a different one. For example, you can color by one dataset and size the worm
  by another.
- **Four ways to show data:** color by palette (ribbon, atoms and/or surface), worm
  thickness, atom size (ball & stick or spheres), and value labels (all residues or the
  top N).
- **Filter.** Paint only the residues whose value in a chosen dataset falls within a range.
  The rest are shown as having no data.
- **Colorblind-safe palettes.** Palettes based on the Okabe-Ito colors come first, then
  familiar scales such as Viridis and RdBu. A palette editor lets you make, save, import
  and export your own palettes.
- **Legend.** You can set the key's title, labels, font and orientation, and place it by
  dragging with the mouse. Size keys show the worm thickness and atom size as circles that
  follow the zoom. The legend can be exported as an SVG image for figures, or as a
  plain-text summary for a methods section.
- **Reproducible.** Every change is made with ordinary ChimeraX commands, which appear in
  the Log. Datasets and settings are saved in ChimeraX sessions.

## Installation

### From a release

1. Download the `.whl` file from the
   [latest release](https://github.com/childemc/residuepainter/releases/latest).
2. In the ChimeraX command line, run:

   ```
   toolshed install /path/to/chimerax_residuepainter-0.9-py3-none-any.whl
   ```

3. Restart ChimeraX.

Installation from the ChimeraX Toolshed is planned.

### From source

```
git clone https://github.com/OWNER/REPO.git
```

Then, in the ChimeraX command line:

```
devel install /path/to/REPO
```

## Quick start

1. Open your structure in ChimeraX.
2. Open the tool from **Tools → Depiction → Residue Painter**.
3. Click **Load...** and choose your data file. The format is described below.
4. In the import window, check the chain, residue and value columns, then click
   **Import**.
5. Click **Apply**. The Color row is turned on for the first dataset you load.
6. Click **Show legend** to add a color key.

## Input format

A text file with one residue per line. The columns are an optional chain, a residue
number, and one or more values. A header row is optional.

```
chain,residue,rmsf
A,1,5.53
A,2,3.72
B,1,2.59
```

- Residue numbers must be integers.
- A blank chain, or `n/a`, `nan` or `-`, means the residue has no chain ID
- Lines that start with `#` or `@` are treated as comments.
- A value that is blank, `nan`, `-`, `NA` or `N/A` means that residue has no value in that
  dataset, so it is shown as having no data. In a space-separated file, write `nan` or `-`,
  since a blank cell can't be seen there.
- Any other value that isn't a number rejects the whole file, and the error names the line.
- After import, the tool reports any lines that didn't match the structure, such as
  residues not in the model or residues listed twice.

The full guide is in the tool's help page: right-click in the tool window and choose
**Help**.

## Running the tests

The unit tests run without ChimeraX:

```
pytest -q tests
```

The ChimeraX test checks the installed tool, what it draws, and sessions. Install the
bundle first, then run it offscreen:

```
chimerax --nogui --exit --cmd "devel install . exit true"
RDM_RESULTS=results.txt QT_QPA_PLATFORM=offscreen chimerax --exit --script tests/chimerax/test_tool_gui.py
cat results.txt
```

## License

BSD 3-Clause. See [LICENSE](LICENSE).

## Acknowledgments

The colorblind-accessible palettes use the color set from Okabe, M. and Ito, K. (2008),
*Color Universal Design (CUD): How to make figures and presentations that are friendly to
colorblind people*.
