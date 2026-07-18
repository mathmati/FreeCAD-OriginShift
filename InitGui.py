# SPDX-License-Identifier: MIT
"""Classic Mod-directory GUI entry point for OriginShift.

FreeCAD executes the exactly-named ``InitGui.py`` of each Mod directory at
GUI startup; a lowercase-only variant would silently never run on Linux, so
both this file and ``Init.py`` ship with exact capitalisation. Makes the
bundled ``freecad`` namespace package importable, then hands over to
``freecad.OriginShift.InitGui``, which registers the workbench (once).
"""
import os as _os
import sys as _sys

try:
    _HERE = _os.path.dirname(_os.path.abspath(__file__))
except NameError:  # FreeCAD's classic loader exec()s this file with no globals
    _HERE = None

if _HERE is not None:
    try:
        import freecad as _freecad_ns

        _freecad_ns.__path__ = [_os.path.join(_HERE, "freecad")] + list(_freecad_ns.__path__)
    except ImportError:  # extremely defensive: fall back to plain sys.path
        _sys.path.insert(0, _HERE)

from freecad.OriginShift import InitGui as _init_gui  # noqa: F401,E402  (registers on import)
