# SPDX-License-Identifier: MIT
"""commands.py -- GUI commands for the OriginShift workbench.

Three menu/toolbar commands, each wrapped in one undoable transaction:

- ``OriginShift_AtVertex``    uses the vertex picked via Gui.Selection
- ``OriginShift_AtCentroid``  uses the tip solid's centre of mass
- ``OriginShift_AtBBoxBottom`` uses the centre of the bounding-box floor

Refusals (``core.OriginShiftError``) abort the transaction and show the
friendly message in a dialog; the document is left untouched.
"""
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

from freecad.OriginShift import core

ICON = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "Resources",
    "Icons",
    "originshift.svg",
)

COMMAND_NAMES = [
    "OriginShift_AtVertex",
    "OriginShift_AtCentroid",
    "OriginShift_AtBBoxBottom",
]


def _body_of(obj):
    """The PartDesign Body containing obj (or obj itself), else None."""
    if obj is None:
        return None
    if obj.isDerivedFrom("PartDesign::Body"):
        return obj
    parent = obj.getParentGeoFeatureGroup()
    if parent is not None and parent.isDerivedFrom("PartDesign::Body"):
        return parent
    return None


def _selected_body():
    for sel in Gui.Selection.getSelectionEx():
        body = _body_of(sel.Object)
        if body is not None:
            return body
    return None


def _selected_vertex():
    """(body, world_point) of the first picked vertex on a body feature."""
    for sel in Gui.Selection.getSelectionEx():
        body = _body_of(sel.Object)
        if body is None:
            continue
        for sub in sel.SubObjects:
            if sub.ShapeType == "Vertex":
                # Selection sub-objects resolve in global (world) coordinates.
                return body, App.Vector(sub.Point)
    return None, None


def _refuse(message):
    App.Console.PrintWarning("OriginShift: %s\n" % message)
    QtWidgets.QMessageBox.warning(Gui.getMainWindow(), "OriginShift", message)


def _report(body, delta):
    message = ("OriginShift: origin of '%s' moved by (%.6g, %.6g, %.6g) mm; "
               "the solid did not move." % (body.Label, delta.x, delta.y, delta.z))
    App.Console.PrintMessage(message + "\n")
    Gui.getMainWindow().statusBar().showMessage(message, 5000)


class _BaseCommand(object):
    MENU_TEXT = "OriginShift"
    TOOL_TIP = "Reseat the body origin"
    TRANSACTION = "OriginShift"

    def GetResources(self):
        return {"Pixmap": ICON, "MenuText": self.MENU_TEXT, "ToolTip": self.TOOL_TIP}

    def _resolve(self):
        """What the command needs from the current selection."""
        return _selected_body(), None

    def _run(self, body, point):
        raise NotImplementedError

    def IsActive(self):
        if App.ActiveDocument is None:
            return False
        body, _point = self._resolve()
        return body is not None

    def Activated(self):
        body, point = self._resolve()
        if body is None:
            _refuse("Select a vertex, a feature, or a body inside a PartDesign "
                    "Body first.")
            return
        doc = body.Document
        doc.openTransaction(self.TRANSACTION)
        try:
            delta = self._run(body, point)
            doc.recompute()
        except core.OriginShiftError as exc:
            doc.abortTransaction()
            doc.recompute()
            _refuse(str(exc))
            return
        except Exception:
            # Anything unexpected must not leave the transaction open with a
            # half-applied shift; abort first, then let the error surface.
            doc.abortTransaction()
            doc.recompute()
            raise
        doc.commitTransaction()
        _report(body, delta)


class OriginShiftAtVertexCommand(_BaseCommand):
    MENU_TEXT = "OriginShift at picked vertex"
    TOOL_TIP = ("Move the PartDesign Body's origin onto the picked vertex "
                "without moving the solid in world space")
    TRANSACTION = "OriginShift to vertex"

    def _resolve(self):
        return _selected_vertex()

    def _run(self, body, point):
        return core.origin_at_vertex(body, point)


class OriginShiftAtCentroidCommand(_BaseCommand):
    MENU_TEXT = "OriginShift at solid centroid"
    TOOL_TIP = ("Move the PartDesign Body's origin to the tip solid's centre "
                "of mass without moving the solid in world space")
    TRANSACTION = "OriginShift to centroid"

    def _run(self, body, point):
        return core.origin_at_centroid(body)


class OriginShiftAtBBoxBottomCommand(_BaseCommand):
    MENU_TEXT = "OriginShift at bounding-box bottom center"
    TOOL_TIP = ("Move the PartDesign Body's origin to the centre of the tip "
                "solid's bounding-box floor without moving the solid")
    TRANSACTION = "OriginShift to bounding-box floor"

    def _run(self, body, point):
        return core.origin_at_bbox_bottom_center(body)


_registered = False


def register():
    """Register all commands with FreeCAD; safe to call more than once."""
    global _registered
    if _registered:
        return
    Gui.addCommand("OriginShift_AtVertex", OriginShiftAtVertexCommand())
    Gui.addCommand("OriginShift_AtCentroid", OriginShiftAtCentroidCommand())
    Gui.addCommand("OriginShift_AtBBoxBottom", OriginShiftAtBBoxBottomCommand())
    _registered = True
