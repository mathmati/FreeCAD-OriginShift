# DRAFT/UNVERIFIED - written 2026-07-18 and NEVER EXECUTED in this checkout
# (no display in the build environment; only verify/headless_regression.py
# was run). mathmati must run it once with the FreeCAD GUI and adjust before
# trusting it.
# SPDX-License-Identifier: MIT
"""verify/drivers/originshift_driver.py -- GUI driver for manual runs.

Run from the repo root with the real FreeCAD application (not freecadcmd):

    freecad verify/drivers/originshift_driver.py

What this is: the GUI counterpart of verify/headless_regression.py. It
invokes the REAL registered commands the way a menu click does
(``Gui.runCommand``), with the vertex pick supplied through the real
(non-simulated) ``Gui.Selection`` API:

  1. builds a Body + unattached sketch + 20 mm Pad (the supported base kind
     (a)) and selects a real vertex of the tip in the 3D view;
  2. runs ``OriginShift_AtVertex`` and asserts the body origin landed on
     that vertex's world point while the tip's world bounding box is
     unchanged;
  3. selects the Body itself and runs ``OriginShift_AtCentroid`` and
     ``OriginShift_AtBBoxBottom``, asserting the origin lands on the
     centroid / bounding-box floor each time;
  4. captures a full-main-window screenshot to
     ``verify/out/originshift.png``.

Result is printed to stdout AND written to
``verify/out/originshift_driver.result.txt`` (grep that file in CI; GUI
startup scripts do not reliably propagate process exit codes).
"""
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
_OUT_DIR = os.path.join(_REPO_ROOT, "verify", "out")
try:
    import freecad
    freecad.__path__ = [os.path.join(_REPO_ROOT, "freecad")] + list(freecad.__path__)
except ImportError:
    sys.path.insert(0, _REPO_ROOT)

import FreeCAD as App  # noqa: E402
import FreeCADGui as Gui  # noqa: E402
import Part  # noqa: E402
import Sketcher  # noqa: E402
import PartDesign  # noqa: E402
from PySide import QtCore, QtWidgets  # noqa: E402

from freecad.OriginShift import core  # noqa: E402


def pump(n=5):
    app = QtWidgets.QApplication.instance()
    for _ in range(n):
        app.processEvents()
    try:
        Gui.updateGui()
    except Exception:
        pass


def build_base(doc):
    """Same fixture as verify/headless_regression.py -- kept duplicated so
    each driver stays a standalone script."""
    body = doc.addObject("PartDesign::Body", "Body")
    sketch = body.newObject("Sketcher::SketchObject", "BaseSketch")
    pts = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)]
    for i in range(4):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % 4]
        sketch.addGeometry(
            Part.LineSegment(App.Vector(x1, y1, 0.0), App.Vector(x2, y2, 0.0)),
            False)
    pad = body.newObject("PartDesign::Pad", "BasePad")
    pad.Profile = sketch
    pad.Length = 20.0
    doc.recompute()
    return body, pad


def vclose(vec, xyz, tol=1e-7):
    return (abs(vec.x - xyz[0]) <= tol and abs(vec.y - xyz[1]) <= tol
            and abs(vec.z - xyz[2]) <= tol)


def bb_equal(bb1, bb2, tol=1e-7):
    return all(abs(getattr(bb1, a) - getattr(bb2, a)) <= tol
               for a in ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax"))


def get_view(doc):
    gui_doc = Gui.getDocument(doc.Name)
    view = getattr(gui_doc, "ActiveView", None)
    if view is None:
        view = gui_doc.createView()
    return view


def main():
    os.makedirs(_OUT_DIR, exist_ok=True)
    doc = App.newDocument("OriginShiftGuiVerify")
    App.setActiveDocument(doc.Name)
    try:
        Gui.ActiveDocument = Gui.getDocument(doc.Name)
    except Exception:
        pass
    view = get_view(doc)
    # Commands register lazily on first workbench activation, like a user
    # switching to it once before invoking anything.
    Gui.activateWorkbench("OriginShiftWorkbench")
    pump()
    body, pad = build_base(doc)
    pump()

    # --- 1-2: at picked vertex --------------------------------------------
    vertex_name = "Vertex1"
    vertex = pad.Shape.getElement(vertex_name)
    world_point = body.getGlobalPlacement().multVec(App.Vector(vertex.Point))
    bbox_before = core.world_bbox(body)
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(pad, vertex_name)  # the real selection API
    pump()
    Gui.runCommand("OriginShift_AtVertex")  # exactly what the menu click runs
    pump()
    assert vclose(body.Placement.Base,
                  (world_point.x, world_point.y, world_point.z)), \
        "origin is %r, want the picked vertex %r" % (body.Placement.Base, world_point)
    assert bb_equal(core.world_bbox(body), bbox_before), \
        "world bbox moved during the vertex reseat"
    print("[ ok ] OriginShift_AtVertex: origin on picked vertex, bbox unchanged")

    # --- 3: at centroid, then at bounding-box floor ------------------------
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(body)
    pump()
    bbox_before = core.world_bbox(body)
    centroid = core.world_shape(body).CenterOfMass
    Gui.runCommand("OriginShift_AtCentroid")
    pump()
    assert vclose(body.Placement.Base, (centroid.x, centroid.y, centroid.z)), \
        "origin is %r, want centroid %r" % (body.Placement.Base, centroid)
    assert bb_equal(core.world_bbox(body), bbox_before), \
        "world bbox moved during the centroid reseat"
    print("[ ok ] OriginShift_AtCentroid: origin on centroid, bbox unchanged")

    bbox_before = core.world_bbox(body)
    floor = App.Vector(0.5 * (bbox_before.XMin + bbox_before.XMax),
                       0.5 * (bbox_before.YMin + bbox_before.YMax),
                       bbox_before.ZMin)
    Gui.runCommand("OriginShift_AtBBoxBottom")
    pump()
    assert vclose(body.Placement.Base, (floor.x, floor.y, floor.z)), \
        "origin is %r, want bbox floor %r" % (body.Placement.Base, floor)
    assert bb_equal(core.world_bbox(body), bbox_before), \
        "world bbox moved during the bbox-floor reseat"
    print("[ ok ] OriginShift_AtBBoxBottom: origin on bbox floor, bbox unchanged")

    # --- 4: screenshot ------------------------------------------------------
    shot = os.path.join(_OUT_DIR, "originshift.png")
    try:
        view.fitAll()
    except Exception:
        pass
    pump()
    Gui.getMainWindow().grab().save(shot)
    print("[ ok ] screenshot: %s" % shot)


if __name__ == "__main__":
    status, detail = "PASS", ""
    try:
        main()
    except Exception:  # noqa: BLE001
        status, detail = "FAIL", traceback.format_exc()
        print(detail)
    os.makedirs(_OUT_DIR, exist_ok=True)
    with open(os.path.join(_OUT_DIR, "originshift_driver.result.txt"), "w") as fh:
        fh.write("%s\n%s" % (status, detail))
    print("originshift_driver: %s" % status)
    QtCore.QTimer.singleShot(0, QtWidgets.QApplication.instance().quit)
    if status != "PASS":
        sys.exit(1)
