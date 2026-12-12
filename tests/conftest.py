"""Make src/ importable as package 'residue_painter' without running src/__init__.py,
which needs ChimeraX."""

import sys
import types
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
DATA = Path(__file__).resolve().parent / "data"

# Scripts in tests/chimerax/ run inside ChimeraX, not pytest.
collect_ignore = ["chimerax"]

if "residue_painter" not in sys.modules:
    pkg = types.ModuleType("residue_painter")
    pkg.__path__ = [str(SRC)]
    sys.modules["residue_painter"] = pkg
