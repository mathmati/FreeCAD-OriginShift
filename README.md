# FreeCAD OriginShift

OriginShift moves a FreeCAD PartDesign Body's origin to a point you pick (a
vertex, the solid's center of mass, or the center of the bounding-box floor)
without moving the solid in world space.

## Why

FreeCAD has no command for this. The tracker issue
[FreeCAD/FreeCAD#12470](https://github.com/FreeCAD/FreeCAD/issues/12470),
"[Problem] No way to move or reset the origin of a body/part", was opened
2024-02-17, has 14 reactions, and is still open as of 2026-07-18, labeled
"Type: Feature" and "Status: In Fork / Addon available" (checked via the
GitHub API on 2026-07-18). The label is the maintainers pointing at exactly
the route this addon takes. The typical case is an imported or early-sketched
part whose origin ended up somewhere unhelpful: you want the origin on the
PCB plane, under the pick-and-place point, or on the center of mass, and
redrawing the part is not appealing.

### Prior art, checked 2026-07-18

- The fork in the "In Fork / Addon available" label is generally read as
  realthunder's LinkStage3 (LS3) fork, whose builds carry extra origin tools
  for bodies and parts. I did not re-test an LS3 build for this README; that
  clause is the issue label's claim, not something I verified hands-on today.
- The maintainer-suggested core route is
  [FreeCAD/FreeCAD#16106](https://github.com/FreeCAD/FreeCAD/issues/16106),
  "PartDesign: No parametric translation feature" (opened 2024-08-28, open,
  labeled "Priority: High" and "Status: Solution proposed"). In the #12470
  thread (2025-01-20), maxwxyz points out that such a parametric transform
  feature would move the shape inside the body, which works out to a
  workaround for changing the origin relative to the geometry.
- The same thread (2024-10-19) points at the TugBoat object in mwganson's
  MeshRemodel addon, which hauls an imported object to a new home position;
  it targets imported objects rather than reseating a live PartDesign Body.
- NomAnor's first comment on #12470 (2024-02-17) names the hard part: for a
  PartDesign Body this "would mean to change all attachment offsets of every
  feature/sketch in the Body". That comment is the design constraint behind
  the v1 scope below.

## What it does (v1 scope)

Three menu commands in a small OriginShift workbench:

- **OriginShift at picked vertex**: select a vertex of the tip solid the
  normal FreeCAD way, run the command, and the body origin moves onto it.
- **OriginShift at solid centroid**: the origin moves to the tip solid's
  center of mass.
- **OriginShift at bounding-box bottom center**: the origin moves to the
  center of the bounding-box floor, the PCB-plane style datum.

Each command runs as one undoable transaction. The solid's world geometry
does not change: the regression asserts the world-space bounding box to
1e-7 mm and the tip volume to 1e-7 mm^3 on every reseat, against
FreeCAD's own link-resolution as an independent oracle.

Supported base features in v1: (a) a base Pad or Pocket built on an
unattached sketch (MapMode Deactivated), and (b) PartDesign primitives with
their own Placement (AdditiveBox, AdditiveCylinder, and friends, additive
or subtractive). Anything else is refused with a dialog that says why, not
a silent no-op; see "Known gaps".

## How it works

A PartDesign Body is a coordinate container: feature shapes live in
body-local coordinates and `Body.Placement` puts the tree into the world.
The reseat sets the body placement so the body frame starts at the wanted
world point, then counter-transforms the base feature's placement (the base
sketch's Placement for kind (a), the primitive's own Placement for kind (b))
by the inverse delta expressed in body-local coordinates. Downstream
features that are positioned relative to the base solid (attached sketches,
dress-ups, patterns) follow it exactly; the regression covers a two-feature
tree to 1e-7 mm. Bodies nested inside an App::Part are handled through
`getGlobalPlacement`, so the picked point is understood in true world
coordinates, and a rotated body keeps its rotation. `core.py` is pure App
API, so all of this runs headless under freecadcmd.

## Verification

Built and verified against a real, installed FreeCAD 1.1.1 (build 20260414,
commit 0108fd4b4, bundled Python 3.11.14, Windows 11), not a mock:

- **Headless (freecadcmd)**: `verify/headless_regression.py` drives
  `freecad.OriginShift.core` directly. It builds a Body + unattached sketch
  + 20 mm Pad, reseats the origin at explicit points and at the centroid,
  bounding-box floor, and a real vertex, and checks the invariants above
  (world bbox to 1e-7 mm, volume to 1e-7 mm^3, origin moved by the intended
  delta, clean recompute, one transaction undone restoring the original
  placements). It also covers the primitive base kind, a yaw-90 rotated
  body, a two-feature tree, a body nested in a rotated App::Part, the
  four refusal paths, and four regression checks added in review (centroid
  on a multi-feature compound tip, refusal of expression-driven placements,
  refusal of an attached sketch with empty support, and a reordered
  body.Group still reseating via the true base feature). **20/20 checks
  pass** (re-run on FreeCAD 1.1.0 conda-forge, Linux); run log
  `verify/out-headless.txt`. One real bug surfaced building this: the
  script's first `getSubObject` oracle resolved shapes in the body's own
  frame rather than the document world frame (parent App::Part placements
  are not applied), and the nested-body check caught it.
- **GUI**: `verify/drivers/originshift_driver.py` invokes the real
  registered commands via `Gui.runCommand` (what a menu click runs), with
  the vertex pick through the real `Gui.Selection` API, and captures a
  screenshot. It is marked DRAFT/UNVERIFIED: it has never been executed,
  because the build environment has no display. Run it once with the FreeCAD
  GUI before trusting it.

## Requirements

FreeCAD 1.1 or later (developed and verified on 1.1.1). No dependencies
beyond FreeCAD itself. Install by copying or symlinking this directory into
FreeCAD's Mod directory, or with `pip install .`; both loader layouts are
covered, with `Init.py` and `InitGui.py` at the root in exact capitalisation
plus the `freecad.OriginShift` namespace package.

## Known gaps (disclosed up front)

- Attached-sketch bases are refused in v1. Reseating under an attached
  sketch means rewriting attachment offsets through the whole tree, the hard
  part NomAnor names on #12470; v1 refuses rather than guesses. Workaround:
  position the sketch, set its MapMode to Deactivated, then reseat.
- Base kinds beyond Pad/Pocket-on-unattached-sketch and the primitives
  (Revolution, Groove, Loft, Pipe, Helix, BaseFeature, and similar) are
  refused.
- Bodies containing datums, ShapeBinders, extra unattached sketches, or
  extra primitives are refused. Each of those keeps an absolute position
  inside the body that would not follow the base, so v1 refuses the whole
  body instead of moving only part of the tree.
- A body or base sketch whose Placement is driven by an expression (or a
  spreadsheet cell through an expression) is refused: the reseat writes the
  Placement directly and the next recompute would restore the expression
  value and move the solid. Remove the expression first, then reseat.
- Multi-feature trees are reseated via the base feature. Geometry stays put
  exactly, but intermediate feature frames follow the base: their attachment
  frames shift with it, which matters if you later edit attachment offsets.
- Not internationalized (UI strings are plain Python, not
  `QT_TRANSLATE_NOOP`-wrapped).
- The GUI driver is unverified, as above.

## License

MIT, see `LICENSE`.

## Transparency

Built with AI assistance (Kimi Code CLI); reviewed and posted by a human.
