# SPDX-License-Identifier: MIT
"""core.py -- reseat a PartDesign Body's origin without moving its solid.

App-side logic only (no GUI imports), so it runs under freecadcmd for the
headless regression in ``verify/headless_regression.py``. See README.md for
the v1 scope: which bodies can be reseated and which are refused with an
``OriginShiftError``.

The model, in one paragraph. A PartDesign Body is a coordinate container:
the shapes of its features live in body-local coordinates, and the Body's
own Placement puts the whole tree into the world. Moving ``Body.Placement``
by a world delta moves every feature's world geometry by that delta. To move
the ORIGIN instead, two things happen: the Body's placement is set so the
body frame starts at the wanted world point, and the base feature's
placement is counter-transformed by the inverse delta (expressed in
body-local coordinates) so the solid stays exactly where it was in the
world. Everything downstream of the base feature that is positioned relative
to the base solid (attached sketches, dress-ups, patterns) follows it.
"""
import FreeCAD as App

PAD_POCKET_TYPEIDS = frozenset({
    "PartDesign::Pad",
    "PartDesign::Pocket",
})

PRIMITIVE_TYPEIDS = frozenset(
    "PartDesign::" + kind + shape
    for kind in ("Additive", "Subtractive")
    for shape in ("Box", "Cylinder", "Sphere", "Cone", "Ellipsoid", "Torus", "Prism", "Wedge")
)

# Datum containers/elements that keep absolute positions inside a body.
# TypeIds are pinned because in FreeCAD 1.1 PartDesign::Plane does NOT
# report isDerivedFrom("App::DatumElement") (verified headless on 1.1.1),
# so the TypeId set and the isDerivedFrom sweep are both needed.
_DATUM_TYPEIDS = frozenset({
    "App::Plane", "App::Line", "App::Point",
    "PartDesign::Plane", "PartDesign::Line", "PartDesign::Point",
    "PartDesign::CoordinateSystem",
})

_BINDER_BASES = ("PartDesign::ShapeBinder", "PartDesign::SubShapeBinder")


class OriginShiftError(Exception):
    """User-facing refusal: this body cannot be reseated by this version."""


# ---------------------------------------------------------------------------
# small predicates / accessors
# ---------------------------------------------------------------------------
def _is_sketch(obj):
    return obj.isDerivedFrom("Sketcher::SketchObject")


def _is_datum(obj):
    if obj.TypeId in _DATUM_TYPEIDS:
        return True
    for base in ("App::DatumElement", "App::Plane", "App::Line", "App::Point"):
        if obj.isDerivedFrom(base):
            return True
    return False


def _is_binder(obj):
    return any(obj.isDerivedFrom(base) for base in _BINDER_BASES)


def _is_attached(sketch):
    return getattr(sketch, "MapMode", "Deactivated") != "Deactivated"


def _placement_expression(obj):
    """(path, expression) of the first expression driving obj.Placement, else None.

    A reseat writes Placement directly; if an expression binds Placement (or
    any component of it), the next recompute restores the expression value and
    the geometry moves. Callers refuse such objects.
    """
    for path, expr in getattr(obj, "ExpressionEngine", None) or []:
        if path.lstrip(".").startswith("Placement"):
            return path, expr
    return None


def _support_targets(sketch):
    """Objects a sketch is attached to (1.1 AttachmentSupport, pre-1.1 Support)."""
    support = getattr(sketch, "AttachmentSupport", None)
    if support is None:
        support = getattr(sketch, "Support", None)
    return [entry[0] for entry in (support or [])]


def _as_vector(point):
    """Accept an App.Vector, a Part.Vertex, or any 3-sequence; refuse the rest."""
    if isinstance(point, App.Vector):
        return App.Vector(point)
    if hasattr(point, "Point"):  # a Part.Vertex, as handed over by Gui.Selection
        return App.Vector(point.Point)
    try:
        vec = App.Vector(point)
    except Exception:
        raise OriginShiftError(
            "OriginShift expected a 3D point (Vector, vertex, or 3-tuple); got %r." % (point,))
    return vec


def _global_placement(body):
    """The body's effective world placement, also inside App::Part containers."""
    getter = getattr(body, "getGlobalPlacement", None)
    if getter is not None:
        return getter()
    return body.Placement


def _features(body):
    return [obj for obj in body.Group if obj.isDerivedFrom("PartDesign::Feature")]


def _center_of_mass(shape):
    """Centre of mass of a tip shape.

    FreeCAD 1.1 wraps multi-feature tips in a Part.Compound, which has no
    CenterOfMass attribute; CenterOfGravity covers that case (verified
    headless on 1.1: a two-feature tip is a Compound with CenterOfGravity).
    """
    if hasattr(shape, "CenterOfMass"):
        return App.Vector(shape.CenterOfMass)
    if hasattr(shape, "CenterOfGravity"):
        return App.Vector(shape.CenterOfGravity)
    raise OriginShiftError(
        "The tip shape (a %s) has no computable centre of mass."
        % (getattr(shape, "ShapeType", type(shape).__name__),))


# ---------------------------------------------------------------------------
# world-coordinate helpers (shared by the commands and the regression)
# ---------------------------------------------------------------------------
def world_shape(body):
    """Copy of the tip shape in world coordinates."""
    tip = body.Tip
    if tip is None or not hasattr(tip, "Shape") or tip.Shape.isNull():
        raise OriginShiftError(
            "Body '%s' has no computed solid yet. Recompute the document first."
            % (body.Label,))
    shape = tip.Shape.copy()
    shape.transformShape(_global_placement(body).toMatrix())
    return shape


def world_bbox(body):
    return world_shape(body).BoundBox


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def _find_base_feature(body):
    """The first solid feature of the tree, found via the BaseFeature chain.

    body.Group order is insertion order, not tree order, and it can be
    reordered (tree drag, direct Group assignment), so Group[0] is not a safe
    answer. Walk the BaseFeature links down from the newest feature instead;
    the feature with no BaseFeature is the true base.
    """
    features = _features(body)
    if not features:
        return None
    tip = body.Tip
    feature = tip if tip in features else features[-1]
    seen = set()
    while feature.Name not in seen:  # guard against a broken link cycle
        seen.add(feature.Name)
        base = getattr(feature, "BaseFeature", None)
        if base is None or not base.isDerivedFrom("PartDesign::Feature"):
            return feature
        feature = base
    return feature


def _resolve_compensation_target(body, base):
    """The object whose Placement gets the counter-transform, plus its kind."""
    if base.TypeId in PAD_POCKET_TYPEIDS:
        profile = getattr(base, "Profile", None)
        if not profile:
            raise OriginShiftError(
                "The base feature '%s' of body '%s' has no profile."
                % (base.Label, body.Label))
        profile_obj = profile[0]
        subnames = profile[1] if len(profile) > 1 else ()
        if not _is_sketch(profile_obj):
            raise OriginShiftError(
                "The base feature '%s' of body '%s' profiles from a face of another "
                "solid, not from a sketch. v1 only reseats a base Pad/Pocket built on "
                "an unattached sketch, or a PartDesign primitive."
                % (base.Label, body.Label))
        if subnames:
            raise OriginShiftError(
                "The base feature '%s' of body '%s' profiles from only part of the "
                "sketch '%s'. v1 needs the whole sketch as the profile."
                % (base.Label, body.Label, profile_obj.Label))
        if _is_attached(profile_obj):
            targets = ", ".join("'%s'" % t.Label for t in _support_targets(profile_obj))
            raise OriginShiftError(
                "The base sketch '%s' is attached to %s (MapMode %s). Moving the "
                "origin under an attached sketch means rewriting attachment offsets "
                "through the whole tree; v1 refuses that instead of guessing. Detach "
                "the sketch first (set its MapMode to Deactivated after positioning "
                "it), then reseat."
                % (profile_obj.Label, targets or "something", profile_obj.MapMode))
        return profile_obj, "sketch"
    if base.TypeId in PRIMITIVE_TYPEIDS:
        return base, "primitive"
    raise OriginShiftError(
        "The base feature '%s' of body '%s' is a %s. v1 can only shift a base "
        "Pad/Pocket built on an unattached sketch, or a PartDesign primitive "
        "(AdditiveBox, AdditiveCylinder, and friends)."
        % (base.Label, body.Label, base.TypeId))


def _validate_tree(body, base, target_obj):
    """Refuse bodies whose tree would not follow the base feature exactly.

    Everything here is about one failure mode: an element with an absolute
    position inside the body would keep that position while the base shifts,
    and the solid would silently tear apart in world space. Refusing loudly
    is the documented v1 behaviour.
    """
    for obj in body.Group:
        if _is_datum(obj):
            raise OriginShiftError(
                "Body '%s' contains the datum '%s'. Datums keep absolute positions "
                "inside the body and would not follow the new origin, so v1 refuses "
                "the whole body instead of moving only part of the tree."
                % (body.Label, obj.Label))
        if _is_binder(obj):
            raise OriginShiftError(
                "Body '%s' contains '%s', a ShapeBinder referencing geometry outside "
                "the body. External references are out of v1 scope."
                % (body.Label, obj.Label))
        if _is_sketch(obj) and obj is not target_obj:
            if not _is_attached(obj):
                raise OriginShiftError(
                    "Sketch '%s' in body '%s' is not attached to anything (MapMode "
                    "Deactivated) and is not the base profile. It would keep its "
                    "absolute position while the base shifts, so v1 refuses the body."
                    % (obj.Label, body.Label))
            targets = _support_targets(obj)
            if not targets:
                raise OriginShiftError(
                    "Sketch '%s' in body '%s' has MapMode %s but no attachment "
                    "support left, so its placement is effectively absolute and "
                    "would not follow the new origin. v1 refuses the body; "
                    "re-attach the sketch or set its MapMode to Deactivated."
                    % (obj.Label, body.Label, obj.MapMode))
            for target in targets:
                if not target.isDerivedFrom("PartDesign::Feature"):
                    raise OriginShiftError(
                        "Sketch '%s' in body '%s' is attached to '%s', which is not "
                        "solid geometry of this body (a datum or the origin). It "
                        "would not follow the new origin, so v1 refuses the body."
                        % (obj.Label, body.Label, target.Label))
        if obj.TypeId in PRIMITIVE_TYPEIDS and obj is not base:
            raise OriginShiftError(
                "Body '%s' contains a second primitive '%s' with its own absolute "
                "Placement; it would not follow the new origin. v1 refuses the body."
                % (body.Label, obj.Label))
        if obj.isDerivedFrom("PartDesign::Feature"):
            profile = getattr(obj, "Profile", None)
            if profile and _is_sketch(profile[0]) and profile[0] not in body.Group:
                raise OriginShiftError(
                    "Feature '%s' profiles from sketch '%s', which lives outside "
                    "body '%s'. External references are out of v1 scope."
                    % (obj.Label, profile[0].Label, body.Label))


def check_supported(body):
    """(True, '') if reseat_body_origin would proceed, else (False, reason)."""
    try:
        _validate(body)
    except OriginShiftError as exc:
        return False, str(exc)
    return True, ""


def _validate(body):
    if body is None or not body.isDerivedFrom("PartDesign::Body"):
        what = "nothing" if body is None else "'%s' (a %s)" % (body.Label, body.TypeId)
        raise OriginShiftError(
            "OriginShift works on a PartDesign Body; got %s. Put the solid into a "
            "PartDesign Body first, or move it directly with its own Placement."
            % what)
    base = _find_base_feature(body)
    if base is None:
        raise OriginShiftError(
            "Body '%s' has no solid feature yet. Add a base feature (a Pad or a "
            "PartDesign primitive) before reseating its origin." % (body.Label,))
    target_obj, _kind = _resolve_compensation_target(body, base)
    _validate_tree(body, base, target_obj)
    for obj in (body, target_obj):
        bound = _placement_expression(obj)
        if bound is not None:
            raise OriginShiftError(
                "'%s' has its Placement driven by an expression (%s = %s). "
                "The reseat writes the Placement directly, and the next "
                "recompute would restore the expression value and move the "
                "solid. Remove that expression first, then reseat."
                % (obj.Label, bound[0], bound[1]))
    return target_obj


# ---------------------------------------------------------------------------
# the reseat itself
# ---------------------------------------------------------------------------
def reseat_body_origin(body, new_origin_world):
    """Move body origin to the world point; the solid stays put in world space.

    Returns the applied world delta as an App.Vector. Raises OriginShiftError
    with a friendly message for every body shape v1 does not support. Does
    not open a transaction and does not recompute; both are the caller's job
    (the GUI commands wrap this in one undoable transaction).
    """
    target = _as_vector(new_origin_world)
    target_obj = _validate(body)

    global_pl = _global_placement(body)
    delta_world = target - global_pl.Base
    # The same delta expressed in body-local coordinates.
    delta_local = global_pl.Rotation.inverted().multVec(delta_world)

    body.Placement = body.Placement.multiply(
        App.Placement(delta_local, App.Rotation()))
    compensation = App.Placement(-delta_local, App.Rotation())
    target_obj.Placement = compensation.multiply(target_obj.Placement)
    return delta_world


def origin_at_vertex(body, vertex):
    """Reseat so the body origin lands on the given world-space vertex/point."""
    return reseat_body_origin(body, _as_vector(vertex))


def origin_at_centroid(body):
    """Reseat so the body origin lands on the tip solid's centre of mass."""
    return reseat_body_origin(body, _center_of_mass(world_shape(body)))


def origin_at_bbox_bottom_center(body):
    """Reseat so the body origin lands at the centre of the bounding-box floor."""
    bb = world_bbox(body)
    point = App.Vector(0.5 * (bb.XMin + bb.XMax),
                       0.5 * (bb.YMin + bb.YMax),
                       bb.ZMin)
    return reseat_body_origin(body, point)
