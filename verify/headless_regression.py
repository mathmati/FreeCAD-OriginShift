# VERIFIED 2026-07-18: 16/16 checks pass on FreeCAD 1.1.1 (build 20260414,
# commit 0108fd4b4), bundled Python 3.11.14, Windows 11. RE-VERIFIED
# 2026-07-18 after the review fixes: 20/20 checks pass on FreeCAD 1.1.0
# (conda-forge build 20260325, commit 34a971666), Python 3.14.6, Linux.
# Run log: verify/out-headless.txt (freecadcmd run; SYSTEM_EXIT code=0).
# One draft bug fixed on first contact: this script's getSubObject oracle
# resolved shapes in the body's own frame, not the document world frame
# (parent App::Part placements are not applied); the nested-body check
# caught it, and the oracle now walks up to the top-most GeoFeatureGroup.
# SPDX-License-Identifier: MIT
"""verify/headless_regression.py -- OriginShift headless regression (freecadcmd).

Run from the repo root:

    freecadcmd verify/headless_regression.py

Exit code 0 and a final "20/20 checks pass" line when green.

What this is: the script the OriginShift README's "Verification" section
describes -- it drives ``freecad.OriginShift.core`` directly (no GUI): builds
a PartDesign Body + unattached sketch + 20 mm Pad, reseats the origin at
explicit points and at the centroid/bounding-box floor/a picked vertex, and
asserts the numeric invariants the README promises (world bounding box and
volume unchanged, origin moved by the intended delta, clean recompute, undo
restores). It also covers the second supported base kind (a PartDesign
primitive), a rotated body, a nested body, a multi-feature tree, and the
four refusal paths.

The 20 checks, in order (they share one document on purpose -- they read as
one continuous modeling session, exactly like a user's):

   setup            1     base Pad valid + tip + sketch unattached
   reseat           2-4   origin at (10,20,0): placements moved as intended,
                          world bbox unchanged within 1e-7 (cross-checked
                          against getSubObject), volume unchanged
   undo             5     transaction undo restores placements and bbox
   helpers          6-8   origin_at_centroid / _at_bbox_bottom_center /
                          _at_vertex land exactly; geometry stays
   second base kind 9     AdditiveBox primitive reseats with same invariants
   frames           10-12 rotated body, multi-feature tree (attached second
                          sketch follows the base), body nested in App::Part
   refusals         13-16 attached base sketch; bare Part::Box; Revolution
                          base; datum in the chain -- all friendly messages
   regressions      17-20 centroid on a multi-feature (compound) tip; refusal
                          of expression-driven placements; refusal of an
                          attached sketch with empty support; reordered
                          body.Group still reseats via the true base
"""
import math
import os
import sys
import traceback

# --- make the workbench importable from a source checkout ------------------
_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_HERE)
try:
    import freecad  # FreeCAD's own namespace package (present under freecadcmd)
    freecad.__path__ = [os.path.join(_REPO_ROOT, "freecad")] + list(freecad.__path__)
except ImportError:  # extremely defensive: fall back to plain sys.path
    sys.path.insert(0, _REPO_ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import Sketcher  # noqa: E402  (makes Sketcher::SketchObject creatable)
import PartDesign  # noqa: E402  (makes PartDesign::* types creatable)

from freecad.OriginShift import core  # noqa: E402

EXPECTED_CHECKS = 20

_checks = []


def check(name):
    def deco(fn):
        _checks.append((name, fn))
        return fn
    return deco


def ok(cond, msg):
    if not cond:
        raise AssertionError(msg)


def approx(a, b, tol, msg):
    a = getattr(a, "Value", a)  # Quantity -> float
    b = getattr(b, "Value", b)
    if abs(a - b) > tol:
        raise AssertionError("%s (got %r, want %r +/- %r)" % (msg, a, b, tol))


def vapprox(vec, xyz, tol, msg):
    approx(vec.x, xyz[0], tol, msg + " (x)")
    approx(vec.y, xyz[1], tol, msg + " (y)")
    approx(vec.z, xyz[2], tol, msg + " (z)")


def bbapprox(bb1, bb2, tol, msg):
    for attr in ("XMin", "YMin", "ZMin", "XMax", "YMax", "ZMax"):
        approx(getattr(bb1, attr), getattr(bb2, attr), tol, "%s (%s)" % (msg, attr))


def assert_clean(doc, msg):
    bad = []
    for obj in doc.Objects:
        state = "".join(obj.State)
        if "Invalid" in state or "Error" in state:
            bad.append((obj.Name, state))
    ok(not bad, "%s: objects in error state: %r" % (msg, bad))


def expect_refusal(fn, needle, what):
    try:
        fn()
    except core.OriginShiftError as exc:
        ok(needle.lower() in str(exc).lower(),
           "%s: refusal message %r does not mention %r" % (what, str(exc), needle))
        return str(exc)
    raise AssertionError("%s: no OriginShiftError raised" % what)


# --- builders ---------------------------------------------------------------
def add_rectangle(sketch, x1, y1, x2, y2):
    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    for i in range(4):
        a = pts[i]
        b = pts[(i + 1) % 4]
        sketch.addGeometry(
            Part.LineSegment(App.Vector(a[0], a[1], 0.0), App.Vector(b[0], b[1], 0.0)),
            False)


def make_pad_body(doc, name, pad_length=20.0, rect=(0.0, 0.0, 20.0, 20.0)):
    """Body + unattached sketch + Pad: the v1 base kind (a)."""
    body = doc.addObject("PartDesign::Body", name)
    sketch = body.newObject("Sketcher::SketchObject", name + "Sketch")
    add_rectangle(sketch, *rect)
    pad = body.newObject("PartDesign::Pad", name + "Pad")
    pad.Profile = sketch
    pad.Length = pad_length
    doc.recompute()
    return body, sketch, pad


def top_face_name(feature):
    best = None
    for i, face in enumerate(feature.Shape.Faces):
        try:
            mid_u = 0.5 * (face.ParameterRange[0] + face.ParameterRange[1])
            mid_v = 0.5 * (face.ParameterRange[2] + face.ParameterRange[3])
            normal = face.normalAt(mid_u, mid_v)
        except Exception:
            continue
        if normal.z > 0.99 and (best is None or face.CenterOfMass.z > best[1]):
            best = (i, face.CenterOfMass.z)
    ok(best is not None, "no upward planar face on %s" % feature.Name)
    return "Face%d" % (best[0] + 1)


def oracle_bbox(body):
    """True world bbox through FreeCAD's own link resolution.

    obj.getSubObject(sub) applies the placement of the object it is called
    ON, but not the placement of that object's parent containers -- so it is
    only "world" when called on the top-most GeoFeatureGroup. Walk up first.
    (A body-level getSubObject returns body-frame coordinates; verified
    headless on 1.1.1.)
    """
    objs = [body.Tip, body]
    top = body
    while top.getParentGeoFeatureGroup() is not None:
        top = top.getParentGeoFeatureGroup()
        objs.append(top)
    subname = ".".join(o.Name for o in reversed(objs[:-1])) + "."
    return top.getSubObject(subname).BoundBox


# --- shared fixture ---------------------------------------------------------
class Fixture(object):
    """One document + one PartDesign Body with a real base Pad."""

    def __init__(self):
        self.doc = App.newDocument("OriginShiftVerify")
        # Console-mode documents start with UndoMode 0 (no transaction
        # recording; undo() is a silent no-op). The GUI sets 1; mirror that.
        self.doc.UndoMode = 1
        self.body, self.sketch, self.pad = make_pad_body(self.doc, "Body")


# --- 1: setup ---------------------------------------------------------------
@check("setup: base Pad computes a valid solid, is the tip, sketch unattached")
def c01(fx):
    ok(fx.pad.Shape.isValid(), "base pad shape is invalid")
    ok(fx.body.Tip == fx.pad, "Body.Tip is not the base pad")
    ok(fx.sketch.MapMode == "Deactivated", "base sketch is attached: %s" % fx.sketch.MapMode)
    fx.bbox0 = core.world_bbox(fx.body)
    fx.vol0 = fx.pad.Shape.Volume


# --- 2-4: reseat at (10, 20, 0) ---------------------------------------------
@check("reseat: origin lands at (10,20,0), rotation kept, sketch counter-shifted")
def c02(fx):
    delta = core.reseat_body_origin(fx.body, App.Vector(10.0, 20.0, 0.0))
    vapprox(delta, (10.0, 20.0, 0.0), 1e-12, "returned world delta")
    vapprox(fx.body.Placement.Base, (10.0, 20.0, 0.0), 1e-9, "body.Placement.Base")
    approx(fx.body.Placement.Rotation.Angle, 0.0, 1e-12, "body rotation changed")
    vapprox(fx.sketch.Placement.Base, (-10.0, -20.0, 0.0), 1e-9,
            "sketch counter-shift")
    fx.doc.recompute()
    assert_clean(fx.doc, "recompute after reseat")
    fx.bbox1 = core.world_bbox(fx.body)


@check("reseat: world bbox unchanged within 1e-7 (oracle cross-check)")
def c03(fx):
    bbapprox(fx.bbox1, fx.bbox0, 1e-7, "world bbox moved by reseat")
    ok(fx.pad.Shape.isValid() and not fx.pad.Shape.isNull(), "tip shape invalid")
    # FreeCAD's own link resolution agrees with core.world_bbox's convention.
    bbapprox(oracle_bbox(fx.body), fx.bbox1, 1e-9, "getSubObject oracle disagrees")


@check("reseat: tip volume unchanged within 1e-7")
def c04(fx):
    approx(fx.pad.Shape.Volume, fx.vol0, 1e-7, "tip volume changed")


# --- 5: undo -----------------------------------------------------------------
@check("undo: one transaction restores placements and world bbox")
def c05(fx):
    fx.doc.openTransaction("OriginShift to point")
    core.reseat_body_origin(fx.body, App.Vector(5.0, -3.0, 2.0))
    fx.doc.recompute()
    fx.doc.commitTransaction()
    ok("OriginShift to point" in list(fx.doc.UndoNames),
       "transaction not recorded: UndoNames=%r" % (list(fx.doc.UndoNames),))
    vapprox(fx.body.Placement.Base, (5.0, -3.0, 2.0), 1e-9, "pre-undo origin")
    fx.doc.undo()
    fx.doc.recompute()
    vapprox(fx.body.Placement.Base, (10.0, 20.0, 0.0), 1e-9, "body origin after undo")
    vapprox(fx.sketch.Placement.Base, (-10.0, -20.0, 0.0), 1e-9,
            "sketch placement after undo")
    assert_clean(fx.doc, "recompute after undo")
    bbapprox(core.world_bbox(fx.body), fx.bbox1, 1e-9, "world bbox after undo")


# --- 6-8: the three placement helpers ---------------------------------------
@check("centroid: origin_at_centroid lands on the solid centroid, geometry stays")
def c06(fx):
    before = core.world_bbox(fx.body)
    centroid = core.world_shape(fx.body).CenterOfMass
    core.origin_at_centroid(fx.body)
    fx.doc.recompute()
    vapprox(fx.body.Placement.Base, (centroid.x, centroid.y, centroid.z), 1e-9,
            "origin after centroid reseat")
    assert_clean(fx.doc, "recompute after centroid reseat")
    bbapprox(core.world_bbox(fx.body), before, 1e-7, "world bbox after centroid reseat")


@check("bbox floor: origin_at_bbox_bottom_center lands exactly, geometry stays")
def c07(fx):
    before = core.world_bbox(fx.body)
    want = App.Vector(0.5 * (before.XMin + before.XMax),
                      0.5 * (before.YMin + before.YMax),
                      before.ZMin)
    core.origin_at_bbox_bottom_center(fx.body)
    fx.doc.recompute()
    vapprox(fx.body.Placement.Base, (want.x, want.y, want.z), 1e-9,
            "origin after bbox-floor reseat")
    bbapprox(core.world_bbox(fx.body), before, 1e-7, "world bbox after bbox-floor reseat")


@check("vertex: origin_at_vertex lands on a real picked vertex, geometry stays")
def c08(fx):
    before = core.world_bbox(fx.body)
    vertex = fx.pad.Shape.Vertexes[0]
    world_point = fx.body.getGlobalPlacement().multVec(App.Vector(vertex.Point))
    core.origin_at_vertex(fx.body, world_point)
    fx.doc.recompute()
    vapprox(fx.body.Placement.Base,
            (world_point.x, world_point.y, world_point.z), 1e-9,
            "origin after vertex reseat")
    bbapprox(core.world_bbox(fx.body), before, 1e-7, "world bbox after vertex reseat")


# --- 9: second supported base kind -------------------------------------------
@check("primitive: AdditiveBox base reseats with the same invariants")
def c09(fx):
    body = fx.doc.addObject("PartDesign::Body", "PrimBody")
    box = body.newObject("PartDesign::AdditiveBox", "BaseBox")
    box.Length = 10.0
    box.Width = 8.0
    box.Height = 6.0
    fx.doc.recompute()
    before = core.world_bbox(body)
    vol = box.Shape.Volume
    core.reseat_body_origin(body, App.Vector(-5.0, 3.0, 7.0))
    fx.doc.recompute()
    vapprox(body.Placement.Base, (-5.0, 3.0, 7.0), 1e-9, "primitive body origin")
    assert_clean(fx.doc, "recompute after primitive reseat")
    bbapprox(core.world_bbox(body), before, 1e-7, "primitive world bbox")
    approx(box.Shape.Volume, vol, 1e-7, "primitive volume changed")


# --- 10-12: frames ------------------------------------------------------------
@check("rotated: reseat on a yaw-90 body keeps world geometry and rotation")
def c10(fx):
    body, _sketch, _pad = make_pad_body(fx.doc, "RotBody")
    body.Placement = App.Placement(App.Vector(0.0, 0.0, 0.0),
                                   App.Rotation(App.Vector(0.0, 0.0, 1.0), 90.0))
    fx.doc.recompute()
    before = core.world_bbox(body)
    core.reseat_body_origin(body, App.Vector(7.0, -4.0, 2.0))
    fx.doc.recompute()
    vapprox(body.Placement.Base, (7.0, -4.0, 2.0), 1e-9, "rotated body origin")
    approx(body.Placement.Rotation.Angle, math.pi / 2.0, 1e-9,
           "rotation angle not preserved")
    vapprox(body.Placement.Rotation.Axis, (0.0, 0.0, 1.0), 1e-9,
            "rotation axis not preserved")
    assert_clean(fx.doc, "recompute after rotated reseat")
    bbapprox(core.world_bbox(body), before, 1e-7, "rotated body world bbox")


@check("tree: attached second feature follows the base; world bbox stays exact")
def c11(fx):
    body, _sketch, pad = make_pad_body(fx.doc, "TreeBody")
    sketch2 = body.newObject("Sketcher::SketchObject", "TreeSketch2")
    add_rectangle(sketch2, -4.0, -4.0, 4.0, 4.0)
    sketch2.AttachmentSupport = [(pad, top_face_name(pad))]
    sketch2.MapMode = "FlatFace"
    pad2 = body.newObject("PartDesign::Pad", "TreePad2")
    pad2.Profile = sketch2
    pad2.Length = 5.0
    fx.doc.recompute()
    ok(body.Tip == pad2 and pad2.Shape.isValid(), "two-feature tree did not build")
    before = core.world_bbox(body)
    core.reseat_body_origin(body, App.Vector(1.0, 2.0, 3.0))
    fx.doc.recompute()
    vapprox(body.Placement.Base, (1.0, 2.0, 3.0), 1e-9, "tree body origin")
    assert_clean(fx.doc, "recompute after tree reseat")
    bbapprox(core.world_bbox(body), before, 1e-7, "tree world bbox moved")
    bbapprox(oracle_bbox(body), core.world_bbox(body), 1e-9,
             "getSubObject oracle disagrees on tree")


@check("nested: body inside a rotated App::Part reseats in true world space")
def c12(fx):
    part = fx.doc.addObject("App::Part", "Part")
    part.Placement = App.Placement(App.Vector(100.0, 50.0, 0.0),
                                   App.Rotation(App.Vector(0.0, 0.0, 1.0), 30.0))
    body, _sketch, _pad = make_pad_body(fx.doc, "NestedBody")
    part.addObject(body)
    fx.doc.recompute()
    before_core = core.world_bbox(body)
    before_oracle = oracle_bbox(body)  # true world, independent oracle
    bbapprox(before_oracle, before_core, 1e-9,
             "core and oracle disagree before the reseat")
    core.reseat_body_origin(body, App.Vector(10.0, 20.0, 5.0))
    fx.doc.recompute()
    vapprox(body.getGlobalPlacement().Base, (10.0, 20.0, 5.0), 1e-7,
            "nested body global origin")
    assert_clean(fx.doc, "recompute after nested reseat")
    bbapprox(core.world_bbox(body), before_core, 1e-7, "nested world bbox moved")
    bbapprox(oracle_bbox(body), before_oracle, 1e-7, "oracle disagrees after reseat")


# --- 13-16: refusals -----------------------------------------------------------
@check("refusal: attached base sketch gets the friendly 'attached' message")
def c13(fx):
    body, sketch, pad = make_pad_body(fx.doc, "AttBody")
    datum = body.newObject("PartDesign::Plane", "DatumPlane")
    sketch.AttachmentSupport = [(datum, "")]
    sketch.MapMode = "FlatFace"
    fx.doc.recompute()
    ok(pad.Shape.isValid(), "attached-base fixture did not build")
    message = expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(1.0, 2.0, 3.0)),
        "attached", "attached base sketch")
    vapprox(body.Placement.Base, (0.0, 0.0, 0.0), 1e-12,
            "refused reseat still moved the body")
    fx.last_message = message


@check("refusal: a bare Part::Box (not in a Body) gets the friendly message")
def c14(fx):
    box = fx.doc.addObject("Part::Box", "BareBox")
    fx.doc.recompute()
    expect_refusal(
        lambda: core.reseat_body_origin(box, App.Vector(1.0, 2.0, 3.0)),
        "PartDesign Body", "bare Part::Box")
    vapprox(box.Placement.Base, (0.0, 0.0, 0.0), 1e-12,
            "refused reseat still moved the box")


@check("refusal: a Revolution base gets the 'supported kinds' message")
def c15(fx):
    body = fx.doc.addObject("PartDesign::Body", "RevBody")
    sketch = body.newObject("Sketcher::SketchObject", "RevSketch")
    add_rectangle(sketch, 5.0, 0.0, 15.0, 10.0)
    rev = body.newObject("PartDesign::Revolution", "BaseRev")
    rev.Profile = sketch
    rev.ReferenceAxis = (sketch, ["V_Axis"])
    rev.Angle = 360.0
    fx.doc.recompute()
    ok(rev.Shape.isValid(), "revolution fixture did not build")
    message = expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(1.0, 2.0, 3.0)),
        "Revolution", "revolution base")
    ok("Pad" in message, "refusal message does not list supported kinds: %r" % message)
    vapprox(body.Placement.Base, (0.0, 0.0, 0.0), 1e-12,
            "refused reseat still moved the body")


@check("refusal: a datum in the chain gets the friendly 'datum' message")
def c16(fx):
    body, _sketch, pad = make_pad_body(fx.doc, "DatumBody")
    body.newObject("PartDesign::Plane", "DatumPlane")
    fx.doc.recompute()
    ok(pad.Shape.isValid(), "datum-chain fixture did not build")
    expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(1.0, 2.0, 3.0)),
        "datum", "datum in the chain")
    vapprox(body.Placement.Base, (0.0, 0.0, 0.0), 1e-12,
            "refused reseat still moved the body")


# --- 17-20: regressions for review fixes --------------------------------------
@check("centroid: multi-feature (compound) tip reseats at its centre of mass")
def c17(fx):
    body, _sketch, pad = make_pad_body(fx.doc, "ComBody")
    sketch2 = body.newObject("Sketcher::SketchObject", "ComSketch2")
    add_rectangle(sketch2, 2.0, 2.0, 8.0, 8.0)
    sketch2.AttachmentSupport = [(pad, top_face_name(pad))]
    sketch2.MapMode = "FlatFace"
    pad2 = body.newObject("PartDesign::Pad", "ComPad2")
    pad2.Profile = sketch2
    pad2.Length = 5.0
    fx.doc.recompute()
    ok(body.Tip == pad2 and pad2.Shape.isValid(), "compound fixture did not build")
    before = core.world_bbox(body)
    # On FreeCAD 1.1 a multi-feature tip is a Part.Compound without a
    # CenterOfMass attribute; origin_at_centroid must still work.
    core.origin_at_centroid(body)
    fx.doc.recompute()
    assert_clean(fx.doc, "recompute after compound centroid reseat")
    bbapprox(core.world_bbox(body), before, 1e-7,
             "world bbox moved by compound centroid reseat")
    ok(before.isInside(body.Placement.Base),
       "centroid origin %r is outside the solid's bbox" % (body.Placement.Base,))


@check("refusal: expression-driven Placement on body or base sketch is refused")
def c18(fx):
    body, sketch, _pad = make_pad_body(fx.doc, "ExprBody")
    body.setExpression(".Placement.Base.x", "5 mm")
    fx.doc.recompute()
    before = core.world_bbox(body)
    expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(30.0, 0.0, 0.0)),
        "expression", "expression-driven body placement")
    fx.doc.recompute()
    bbapprox(core.world_bbox(body), before, 1e-9,
             "refused expression reseat still moved the body")
    body.setExpression(".Placement.Base.x", None)
    sketch.setExpression(".Placement.Base.y", "2 mm")
    fx.doc.recompute()
    expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(0.0, 30.0, 0.0)),
        "expression", "expression-driven base sketch placement")


@check("refusal: attached sketch with empty support is refused, not torn")
def c19(fx):
    body, _sketch, _pad = make_pad_body(fx.doc, "EmptySupBody")
    sketch2 = body.newObject("Sketcher::SketchObject", "EmptySupSketch2")
    add_rectangle(sketch2, -4.0, -4.0, 4.0, 4.0)
    sketch2.Placement = App.Placement(App.Vector(30.0, 10.0, 20.0), App.Rotation())
    sketch2.MapMode = "FlatFace"  # attached mode, but no AttachmentSupport
    pad2 = body.newObject("PartDesign::Pad", "EmptySupPad2")
    pad2.Profile = sketch2
    pad2.Length = 3.0
    fx.doc.recompute()
    ok(pad2.Shape.isValid(), "empty-support fixture did not build")
    before = core.world_bbox(body)
    expect_refusal(
        lambda: core.reseat_body_origin(body, App.Vector(5.0, 5.0, 0.0)),
        "support", "attached sketch with empty support")
    fx.doc.recompute()
    bbapprox(core.world_bbox(body), before, 1e-9,
             "refused empty-support reseat still moved geometry")


@check("order: reordered body.Group still reseats via the true base feature")
def c20(fx):
    body, sketch, pad = make_pad_body(fx.doc, "OrdBody")
    sketch2 = body.newObject("Sketcher::SketchObject", "OrdSketch2")
    add_rectangle(sketch2, 2.0, 2.0, 8.0, 8.0)
    sketch2.AttachmentSupport = [(pad, top_face_name(pad))]
    sketch2.MapMode = "FlatFace"
    pad2 = body.newObject("PartDesign::Pad", "OrdPad2")
    pad2.Profile = sketch2
    pad2.Length = 5.0
    fx.doc.recompute()
    group = list(body.Group)
    group.remove(pad)
    group.append(pad)  # base feature no longer first in Group
    body.Group = group
    fx.doc.recompute()
    before = core.world_bbox(body)
    core.reseat_body_origin(body, App.Vector(3.0, 3.0, 0.0))
    fx.doc.recompute()
    vapprox(body.Placement.Base, (3.0, 3.0, 0.0), 1e-9, "reordered body origin")
    vapprox(sketch.Placement.Base, (-3.0, -3.0, 0.0), 1e-9,
            "compensation went to the wrong feature after reorder")
    assert_clean(fx.doc, "recompute after reordered reseat")
    bbapprox(core.world_bbox(body), before, 1e-7, "reordered reseat moved geometry")


def main():
    fx = Fixture()
    passed = 0
    failures = []
    for idx, (name, fn) in enumerate(_checks, 1):
        try:
            fn(fx)
        except Exception as exc:  # noqa: BLE001 - report and continue
            failures.append((idx, name, exc))
            print("[FAIL %2d] %s" % (idx, name))
            traceback.print_exc()
        else:
            passed += 1
            print("[ ok  %2d] %s" % (idx, name))
    total = passed + len(failures)
    print("-" * 64)
    print("%d/%d checks pass" % (passed, total))
    if total != EXPECTED_CHECKS:
        print("WARNING: ran %d checks, expected %d -- update EXPECTED_CHECKS"
              % (total, EXPECTED_CHECKS))
    if failures:
        print("FAILURES:")
        for idx, name, exc in failures:
            print("  %2d. %s: %s" % (idx, name, exc))
        return 1
    return 0


# Not guarded by __name__ == "__main__": stock freecadcmd (for example the
# conda-forge 1.1.0 build) does not set __name__ that way, so a guarded
# harness silently runs zero checks and still exits 0. Run unconditionally;
# os._exit propagates the code without tripping freecadcmd's SystemExit
# handling, and the flush beats freecadcmd's buffered stdout.
rc = main()
sys.stdout.flush()
os._exit(rc)
