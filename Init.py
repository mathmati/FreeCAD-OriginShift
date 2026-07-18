# SPDX-License-Identifier: MIT
"""Classic Mod-directory App entry point for OriginShift.

FreeCAD executes the exactly-named ``Init.py`` of each Mod directory at App
startup; a lowercase-only variant would silently never run on Linux, so both
this file and ``InitGui.py`` ship with exact capitalisation. OriginShift has
no App-side registrations (no observers, no document hooks); this only makes
the bundled ``freecad.OriginShift`` package importable in macros and in the
Python console.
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
