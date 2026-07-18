# SPDX-License-Identifier: MIT
"""Workbench registration for the OriginShift addon (namespace layout).

FreeCAD's addon loader imports ``freecad.OriginShift.InitGui`` at GUI
startup; the classic Mod-directory top-level ``InitGui.py`` imports it too.
The guard keeps registration single however many loader paths run. The file
is shipped with exact capitalisation: a lowercase-only name is never
executed on Linux.
"""
import os

import FreeCADGui as Gui

import freecad.OriginShift as _pkg


class OriginShiftWorkbench(Gui.Workbench):
    MenuText = "OriginShift"
    ToolTip = "Reseat a PartDesign Body's origin without moving its solid"
    Icon = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "Resources",
        "Icons",
        "originshift.svg",
    )

    def Initialize(self):
        # Import side effect registers the commands with Gui.addCommand.
        from freecad.OriginShift import commands

        commands.register()
        self.appendToolbar("OriginShift", list(commands.COMMAND_NAMES))
        self.appendMenu("OriginShift", list(commands.COMMAND_NAMES))

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"  # exact string, mandatory, do not change


if not getattr(_pkg, "_workbench_registered", False):
    _pkg._workbench_registered = True
    Gui.addWorkbench(OriginShiftWorkbench())
