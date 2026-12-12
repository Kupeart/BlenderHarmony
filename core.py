"""Core helpers: pegs, layer matrices, picking. No UI here."""
import bpy
import numpy as np
from mathutils import Matrix, Vector
from bpy_extras import view3d_utils

_ENUM_KEEP = {}


def keep_items(key, items):
    """dynamic EnumProperty items must stay alive in Python, or Blender shows / matches freed strings (the menu
    turned to garbage and picks failed: 'enum "Char · upper" not found in (..., '@?>?){')')"""
    _ENUM_KEEP[key] = items
    return items

PEG_COLLECTION = "Harmony Pegs"
PEG_FLAG = "bh_peg"          # custom property marking an Empty as a peg
REST_KEY = "bh_rest"         # custom property holding the rest matrix_basis (16 floats)


# ---------------------------------------------------------------- character / layers
def get_character(context):
    ob = context.scene.bh_character
    if ob and ob.type == 'GREASEPENCIL':
        return ob
    ob = context.active_object
    if ob and ob.type == 'GREASEPENCIL':
        return ob
    return None


def frame_move(L, a, b):
    """move drawing a -> b. A locked layer would silently LOSE the drawing (Blender 5.2): unlock around it"""
    was = L.lock
    L.lock = False
    try:
        return L.frames.move(a, b)
    finally:
        L.lock = was


def frame_copy(L, a, b):
    """copy drawing a -> b (ignored by Blender on a locked layer: unlock around it)"""
    was = L.lock
    L.lock = False
    try:
        return L.frames.copy(a, b)
    finally:
        L.lock = was


def active_layer(ob):
    return ob.data.layers.active if ob else None


def layer_world_matrix(ob, layer):
    """Layer space -> world, matching Blender's own layer transform."""
    local = layer.matrix_local
    if layer.parent is not None:
        if layer.parent_bone and layer.parent.type == 'ARMATURE':
            pb = layer.parent.pose.bones.get(layer.parent_bone)
            pw = layer.parent.matrix_world @ pb.matrix if pb else layer.parent.matrix_world
        else:
            pw = layer.parent.matrix_world
        return pw @ layer.matrix_parent_inverse @ local
    return ob.matrix_world @ local


def layer_points(ob, layer, context):
    """Evaluated point positions (layer space) of the layer's current drawing, as Nx3 array."""
    dg = context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(dg)
    le = ob_eval.data.layers.get(layer.name)
    if le is None:
        return np.zeros((0, 3))
    fr = le.current_frame()
    if fr is None or fr.drawing is None:
        return np.zeros((0, 3))
    attr = fr.drawing.attributes.get("position")
    if attr is None or len(attr.data) == 0:
        return np.zeros((0, 3))
    arr = np.empty(len(attr.data) * 3, dtype=np.float32)
    attr.data.foreach_get("vector", arr)
    return arr.reshape(-1, 3)


def points_world(ob, layer, context):
    pts = layer_points(ob, layer, context)
    if len(pts) == 0:
        return pts
    m = np.array(layer_world_matrix(ob, layer))
    hom = np.c_[pts, np.ones(len(pts))]
    return (hom @ m.T)[:, :3]


def layer_bbox_center_world(ob, layer, context):
    """World-space centre of `layer`'s current drawing (its points' bounding-box middle), or the object's
    own origin if the layer is empty — a sensible default pivot for a brand-new peg."""
    pts = points_world(ob, layer, context)
    if len(pts) == 0:
        return ob.matrix_world.translation.copy()
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    return Vector(((lo + hi) / 2).tolist())


def plane_normal(ob):
    """Normal of the drawing plane (Grease Pencil draws on the object's X-Z plane by default)."""
    n = ob.matrix_world.to_3x3() @ Vector((0, 1, 0))
    return n.normalized() if n.length else Vector((0, 1, 0))


# ---------------------------------------------------------------- pegs
def peg_collection(context):
    col = bpy.data.collections.get(PEG_COLLECTION)
    if col is None:
        col = bpy.data.collections.new(PEG_COLLECTION)
        col.hide_render = True
    if col.name not in context.scene.collection.children:
        context.scene.collection.children.link(col)
    return col


def is_peg(obj):
    return isinstance(obj, bpy.types.Object) and obj.type == 'EMPTY' and bool(obj.get(PEG_FLAG))


def hidden(L):
    """the part is hidden: itself, or a folder it is in (a Switch Peg's replacement that isn't showing)"""
    if L.hide:
        return True
    g = L.parent_group
    while g is not None:
        if g.hide:
            return True
        g = g.parent_group
    return False


def layer_peg(layer):
    return layer.parent if (layer is not None and is_peg(layer.parent)) else None


def peg_layers(ob, peg):
    return [L for L in ob.data.layers if L.parent == peg]


def all_pegs(ob):
    seen = []
    for L in ob.data.layers:
        p = layer_peg(L)
        if p and p not in seen:
            seen.append(p)
    # include pegs that only parent other pegs
    for o in bpy.data.objects:
        if is_peg(o) and o.get("bh_character") == ob.name and o not in seen:
            seen.append(o)
    return seen


def new_peg_object(context, ob, name, pivot_world):
    """A peg (no part on it yet) with its pivot at `pivot_world`."""
    col = peg_collection(context)
    peg = bpy.data.objects.new(f"{ob.name} · {name}", None)         # (2 characters: no "Peg-head.001")
    peg.empty_display_type = 'CIRCLE'
    peg.empty_display_size = 0.0001     # practically invisible; the add-on draws its own overlay
    peg[PEG_FLAG] = True
    peg["bh_character"] = ob.name
    col.objects.link(peg)
    peg.matrix_world = Matrix.Translation(pivot_world) @ ob.matrix_world.to_3x3().to_4x4()
    peg.rotation_mode = 'XYZ'
    context.view_layer.update()
    return peg


def create_peg(context, ob, layer, pivot_world):
    """Create a peg for `layer` with its pivot at `pivot_world`; the drawing does not move."""
    peg = new_peg_object(context, ob, layer.name, pivot_world)
    world_before = layer_world_matrix(ob, layer)
    layer.parent = peg                   # Blender sets matrix_parent_inverse
    context.view_layer.update()
    keep_layer_world(ob, layer, world_before)
    store_rest(peg)
    refresh_deps(ob)
    drop_end_markers(layer)               # a rig part holds its drawings (the 1-frame rule is for loose layers)
    return peg


END_MARK = 'GENERATED'                    # keyframe type of the empty frame that ends a fresh 1-frame drawing


def drop_end_markers(layer):
    """remove the automatic end-of-exposure frames (empty, tagged) so the drawings hold"""
    for f in list(layer.frames):
        try:
            tagged = f.keyframe_type == END_MARK
        except (AttributeError, TypeError):
            tagged = False
        if tagged and (f.drawing is None or len(f.drawing.curve_offsets) <= 1):
            was = layer.lock
            layer.lock = False
            try:
                layer.frames.remove(f.frame_number)
            finally:
                layer.lock = was


def is_end_mark(layer, n):
    """frame n of `layer` is an automatic end-of-exposure mark (empty, tagged)"""
    f = next((x for x in layer.frames if x.frame_number == n), None)
    if f is None:
        return False
    try:
        tagged = f.keyframe_type == END_MARK
    except (AttributeError, TypeError):
        tagged = False
    return tagged and (f.drawing is None or len(f.drawing.curve_offsets) <= 1)


def peg_short_name(ob, peg):
    """the timeline label: 'Mira · arm R' / 'Peg-arm R.001' -> 'arm R'"""
    import re
    n = peg.name
    if " · " in n:
        n = n.split(" · ", 1)[1]
    elif n.startswith("Peg-"):
        n = n[4:]
    return re.sub(r"\.\d{3}$", "", n)


def keep_layer_world(ob, layer, world_target):
    """Adjust the layer's own transform so its world matrix equals world_target."""
    if layer.parent is not None:
        base = layer.parent.matrix_world @ layer.matrix_parent_inverse
    else:
        base = ob.matrix_world
    local = base.inverted() @ world_target
    t, r, s = local.decompose()
    layer.translation = t
    layer.rotation = r.to_euler('XYZ')
    layer.scale = s


def remove_peg(context, ob, peg):
    for L in peg_layers(ob, peg):
        w = layer_world_matrix(ob, L)
        L.parent = None
        context.view_layer.update()
        keep_layer_world(ob, L, w)
    for child in [o for o in bpy.data.objects if o.parent == peg]:
        w = child.matrix_world.copy()
        child.parent = peg.parent
        child.matrix_world = w
    bpy.data.objects.remove(peg, do_unlink=True)
    refresh_deps(ob)


def set_peg_parent(context, peg, new_parent):
    if new_parent is not None:
        p = new_parent
        while p is not None:              # refuse cycles
            if p == peg:
                return False
            p = p.parent
    w = peg.matrix_world.copy()
    peg.parent = new_parent
    if new_parent is not None:
        peg.matrix_parent_inverse = new_parent.matrix_world.inverted()
    peg.matrix_world = w
    context.view_layer.update()
    store_rest(peg)
    _rebase(peg)
    ob = bpy.data.objects.get(peg.get("bh_character", ""))
    if ob:
        refresh_deps(ob)
    return True


def peg_is_animated(peg):
    ad = peg.animation_data
    return bool(ad and ad.action)


def move_pivot(context, ob, peg, pivot_world):
    """Move a peg's pivot without moving anything that hangs from it."""
    if peg_is_animated(peg):
        return repivot_animated(context, ob, peg, pivot_world)
    layers = peg_layers(ob, peg)
    layer_ws = [(L, layer_world_matrix(ob, L)) for L in layers]
    kids = [(o, o.matrix_world.copy()) for o in bpy.data.objects if o.parent == peg]
    mw = peg.matrix_world.copy()
    mw.translation = pivot_world
    peg.matrix_world = mw
    context.view_layer.update()
    for L, w in layer_ws:
        keep_layer_world(ob, L, w)
    for o, w in kids:
        o.matrix_world = w
    context.view_layer.update()
    store_rest(peg)
    _rebase(peg)


def repivot_animated(context, ob, peg, pivot_world):
    """An animated peg gets a new pivot the Harmony way (user 12-12): its keys stay as they are and every turn /
    scale now happens around the new point; the rest pose doesn't move.
    The point of the part under the click (p, in the peg's own space) becomes the peg's origin: whatever hangs
    from the peg is shifted by -p inside it, and the location (every key) by the rest pose's turn/scale of p."""
    p = peg.matrix_world.inverted() @ Vector(pivot_world)
    if p.length < 1e-9:
        return
    rest = peg.get(REST_KEY)
    R0 = (Matrix([rest[0:4], rest[4:8], rest[8:12], rest[12:16]]) if rest is not None else basis(peg)).to_3x3()
    a = R0 @ p
    shift = Matrix.Translation(-p)
    for L in ob.data.layers:                                   # the parts (and lines, deformers) on this peg
        if L.parent == peg:                                    # (a layer's parent inverse is read-only: its own
            v = L.matrix_parent_inverse.to_3x3().inverted() @ -p   # place takes the shift instead)
            L.translation = Vector(L.translation) + v
    for o in bpy.data.objects:                                 # pegs hanging from it, deformer objects
        if o.parent == peg:
            o.matrix_parent_inverse = shift @ o.matrix_parent_inverse
    keyed = set()
    for fc in anim_fcurves(peg):
        if fc.data_path != "location":
            continue
        dv = a[fc.array_index]
        keyed.add(fc.array_index)
        for kp in fc.keyframe_points:
            kp.co.y += dv
            kp.handle_left.y += dv
            kp.handle_right.y += dv
        fc.update()
    loc = peg.location.copy()
    for i in range(3):
        loc[i] += a[i]
    peg.location = loc                                         # (the channels without keys, and this frame)
    if rest is not None:
        R = Matrix([rest[0:4], rest[4:8], rest[8:12], rest[12:16]])
        R.translation = R.translation + a
        peg[REST_KEY] = [v for row in R for v in row]
    sc = context.scene
    sc.frame_set(sc.frame_current)
    context.view_layer.update()
    refresh_deps(ob)
    _rebase(peg)


def _rebase(peg):
    from . import shape_watch
    shape_watch.rebase_peg(peg)


# ---------------------------------------------------------------- evaluation order
DEP_PROP = "bh_dep"


def refresh_deps(ob):
    """Blender does not always wait for a nested peg's final transform before evaluating the drawing
    (seen as parts lagging/jumping). A hidden driver that reads every peg's world transform forces the
    correct order."""
    gp = ob.data
    if gp.animation_data and gp.animation_data.drivers:
        for fc in list(gp.animation_data.drivers):
            if fc.data_path == f'["{DEP_PROP}"]':
                gp.animation_data.drivers.remove(fc)
    pegs = all_pegs(ob)
    if not pegs:
        if DEP_PROP in gp:
            del gp[DEP_PROP]
        return
    gp[DEP_PROP] = 0.0
    drv = gp.driver_add(f'["{DEP_PROP}"]').driver
    drv.type = 'SUM'
    for i, p in enumerate(pegs):
        v = drv.variables.new()
        v.name = f"p{i}"
        v.type = 'TRANSFORMS'
        t = v.targets[0]
        t.id = p
        t.transform_type = 'LOC_X'
        t.transform_space = 'WORLD_SPACE'


# ---------------------------------------------------------------- rest pose
def basis(peg):
    """the peg's own pose (location / rotation / scale) - matrix_basis WITHOUT the delta transforms, which
    Smart Actions play through (matrix_basis has them: a rest pose taken with a controller turned kept the turn)"""
    if peg.rotation_mode == 'QUATERNION':
        rot = peg.rotation_quaternion
    elif peg.rotation_mode == 'AXIS_ANGLE':
        from mathutils import Quaternion
        aa = peg.rotation_axis_angle
        rot = Quaternion(Vector(aa[1:4]), aa[0])
    else:
        rot = peg.rotation_euler
    return Matrix.LocRotScale(peg.location, rot, peg.scale)


def set_basis(peg, M):
    """the peg's own pose from a matrix (the delta transforms stay as they are)"""
    t, q, s = M.decompose()
    peg.location = t
    if peg.rotation_mode == 'QUATERNION':
        peg.rotation_quaternion = q
    elif peg.rotation_mode == 'AXIS_ANGLE':
        ax, an = q.to_axis_angle()
        peg.rotation_axis_angle = (an, *ax)
    else:
        peg.rotation_euler = q.to_euler(peg.rotation_mode, peg.rotation_euler)
    peg.scale = s


def store_rest(peg):
    peg[REST_KEY] = [v for row in basis(peg) for v in row]


def reset_to_rest(peg, key=False):
    rest = peg.get(REST_KEY)
    if rest is None:
        return
    set_basis(peg, Matrix([rest[0:4], rest[4:8], rest[8:12], rest[12:16]]))
    if key:
        key_peg(peg)


def anim_fcurves(obj):
    """the F-curves of an object's action (Blender 5 layered actions, or the old list)"""
    ad = obj.animation_data
    act = ad.action if ad else None
    if act is None:
        return []
    try:
        from bpy_extras.anim_utils import action_get_channelbag_for_slot
        cb = action_get_channelbag_for_slot(act, ad.action_slot)
        if cb is not None:
            return list(cb.fcurves)
    except Exception:                                   # noqa: BLE001
        pass
    return list(getattr(act, "fcurves", []) or [])


def pose_is_animation(peg, frame, tol=1e-5):
    """the peg is exactly where its keys put it on this frame (nothing moved by hand)"""
    fcs = anim_fcurves(peg)
    if not fcs:
        return False
    for fc in fcs:
        try:
            cur = getattr(peg, fc.data_path)[fc.array_index]
        except Exception:                               # noqa: BLE001
            continue
        if abs(fc.evaluate(frame) - cur) > tol:
            return False
    return True


_POSE_PATHS = ("location", "rotation_euler", "rotation_quaternion", "scale")


def shift_rest_and_keys(peg, frame, tol=1e-6):
    """(12-12 rq1, user: "in the Rig tab a move should change the rest") Pegging (REC off) on a peg that has keys:
    the hand move shifts the rest pose AND every key of the moved channels by the same amount, so the animation
    keeps its shape around the new rest (before, the move sat in the pose unkeyed and was lost on the next
    frame). -> True when something moved"""
    fcs = [fc for fc in anim_fcurves(peg) if fc.data_path in _POSE_PATHS]
    keyed = {(fc.data_path, fc.array_index) for fc in fcs}
    deltas = {}
    for fc in fcs:
        try:
            cur = getattr(peg, fc.data_path)[fc.array_index]
        except Exception:                               # noqa: BLE001
            continue
        ev = fc.evaluate(frame)
        if fc.data_path == "scale":
            if abs(ev) < 1e-9 or abs(cur / ev - 1.0) < tol:
                continue
            f = cur / ev
            deltas[(fc.data_path, fc.array_index)] = ("mul", f)
            for k in fc.keyframe_points:
                k.co.y *= f
                k.handle_left.y *= f
                k.handle_right.y *= f
        else:
            d = cur - ev
            if abs(d) < tol:
                continue
            deltas[(fc.data_path, fc.array_index)] = ("add", d)
            for k in fc.keyframe_points:
                k.co.y += d
                k.handle_left.y += d
                k.handle_right.y += d
        fc.update()
    # channels without keys: the value you set IS the rest
    loose = {}
    for path in ("location", "rotation_euler", "scale"):
        for i in range(3):
            if (path, i) not in keyed:
                loose[(path, i)] = getattr(peg, path)[i]
    rest = peg.get(REST_KEY)
    if rest is None:
        if deltas:
            store_rest(peg)                             # (no rest yet: the pose now - keys shifted with it)
        return bool(deltas)
    R = Matrix([rest[0:4], rest[4:8], rest[8:12], rest[12:16]])
    saved = basis(peg)
    set_basis(peg, R)
    moved = bool(deltas)
    for (path, i), (op, v) in deltas.items():
        arr = getattr(peg, path)
        arr[i] = arr[i] * v if op == "mul" else arr[i] + v
    for (path, i), v in loose.items():
        arr = getattr(peg, path)
        if abs(arr[i] - v) > tol:
            arr[i] = v
            moved = True
    if moved:
        store_rest(peg)
    set_basis(peg, saved)
    if moved:
        _rebase(peg)
    return moved


def key_peg(peg):
    for path in ("location", "rotation_euler", "scale"):
        peg.keyframe_insert(path, group="Peg")


# ---------------------------------------------------------------- screen helpers / picking
def to_screen(region, rv3d, co):
    return view3d_utils.location_3d_to_region_2d(region, rv3d, co)


def mouse_on_plane(region, rv3d, mouse, plane_co, plane_no):
    from mathutils.geometry import intersect_line_plane
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    hit = intersect_line_plane(origin, origin + direction, plane_co, plane_no)
    return hit if hit is not None else view3d_utils.region_2d_to_location_3d(region, rv3d, mouse, plane_co)


def project_points(region, rv3d, pts_world):
    """Vectorised world -> region pixel projection. Returns Nx2 (nan for points behind)."""
    if len(pts_world) == 0:
        return np.zeros((0, 2))
    pm = np.array(rv3d.perspective_matrix)
    hom = np.c_[pts_world, np.ones(len(pts_world))] @ pm.T
    w = hom[:, 3:4]
    w[w <= 1e-9] = np.nan
    ndc = hom[:, :2] / w
    return np.c_[(ndc[:, 0] + 1) * 0.5 * region.width, (ndc[:, 1] + 1) * 0.5 * region.height]


def layer_box_corners(context, ob, layer):
    """4 world-space corners of the layer's bounding box, aligned to its peg (or object)."""
    peg = layer_peg(layer)
    return _box_corners(context, ob, [layer], peg.matrix_world if peg else ob.matrix_world)


def peg_box_layers(ob, peg):
    """The drawings a peg's box is drawn around: its own parts, or (group peg) everything below it."""
    own = peg_users(ob, peg)
    if own:
        return own
    out, stack = [], [peg]
    while stack:
        p = stack.pop()
        for o in bpy.data.objects:
            if o.parent == p and is_peg(o):
                out += peg_users(ob, o)
                stack.append(o)
    return out


def peg_box_corners(context, ob, peg):
    return _box_corners(context, ob, peg_box_layers(ob, peg), peg.matrix_world)


def _box_corners(context, ob, layers, frame):
    arrs = [points_world(ob, L, context) for L in layers if not hidden(L)]
    arrs = [a for a in arrs if len(a)]
    if not arrs:
        return None
    pts = np.vstack(arrs)
    inv = np.array(frame.inverted())
    loc = (np.c_[pts, np.ones(len(pts))] @ inv.T)[:, :3]
    lo, hi = loc.min(0), loc.max(0)
    pad = (hi - lo) * 0.04 + 1e-4
    lo, hi = lo - pad, hi + pad
    # drawing plane is local X-Z
    corners = [Vector((lo[0], 0, lo[2])), Vector((hi[0], 0, lo[2])),
               Vector((hi[0], 0, hi[2])), Vector((lo[0], 0, hi[2]))]
    y = (lo[1] + hi[1]) * 0.5
    return [frame @ Vector((c.x, y, c.z)) for c in corners]


# ---------------------------------------------------------------- hierarchy helpers
def layer_parent_layer(ob, layer):
    """The part (layer) this part hangs on, via peg parenting; None for top level."""
    peg = layer_peg(layer)
    if not peg or not is_peg(peg.parent):
        return None
    return next((L for L in ob.data.layers if L.parent == peg.parent), None)


def layer_children(ob, layer):
    """Parts that hang on `layer` (top of the stack first)."""
    peg = layer_peg(layer)
    if not peg:
        return []
    return [L for L in reversed(list(ob.data.layers)) if layer_peg(L) and layer_peg(L).parent == peg]


def peg_users(ob, peg):
    skip = deformer_layer_names(ob)
    return [L for L in ob.data.layers if L.parent == peg and L.name not in skip]


def deformer_layer_names(ob):
    from . import envelope
    return envelope.deformer_layer_names(ob)


def aux_layer_names(ob):
    """Layers that are not parts of their own: lines twins (they follow their part) and deformer layers."""
    from . import masks
    from . import reference
    return set(masks.split_map(ob).values()) | deformer_layer_names(ob) | set(masks.holes_map(ob)) | \
        masks.patch_layers(ob) | reference.ref_layer_names(ob)


def layer_tree(ob):
    """[(layer, depth)] in tree order: roots top-first, each followed by its children (DFS).
    Parts that share a peg are listed next to each other at the same depth."""
    skip = deformer_layer_names(ob)
    layers = [L for L in reversed(list(ob.data.layers)) if L.name not in skip]     # top first
    out, seen = [], set()

    def visit(L, depth):
        if L.name in seen:
            return
        seen.add(L.name)
        out.append((L, depth))
        peg = layer_peg(L)
        if peg:
            for L2 in layers:                              # shared-peg siblings right after
                if L2.parent == peg and L2.name not in seen:
                    seen.add(L2.name)
                    out.append((L2, depth))
            for L2 in layers:
                p2 = layer_peg(L2)
                if p2 and p2.parent == peg:
                    visit(L2, depth + 1)

    for L in layers:
        if layer_parent_layer(ob, L) is None:
            visit(L, 0)
    for L in layers:                                       # anything left (odd setups)
        if L.name not in seen:
            visit(L, 0)
    return out


def attach_layer_to_peg(context, ob, layer, peg):
    """Hang `layer` on an existing peg (shared peg). The drawing does not move.
    Its old peg is removed if nothing else uses it."""
    old = layer_peg(layer)
    if old == peg:
        return
    w = layer_world_matrix(ob, layer)
    layer.parent = peg
    context.view_layer.update()
    keep_layer_world(ob, layer, w)
    if old and not peg_users(ob, old) and not [o for o in bpy.data.objects if o.parent == old]:
        bpy.data.objects.remove(old, do_unlink=True)
    from . import masks
    masks.keep_twins_on_peg(ob)                   # its lines come along (and their old peg goes if unused)
    refresh_deps(ob)


def detach_layer(context, ob, layer):
    """Take a part off its peg (drawing stays). Removes the peg if it is now unused."""
    old = layer_peg(layer)
    if not old:
        return
    w = layer_world_matrix(ob, layer)
    layer.parent = None
    context.view_layer.update()
    keep_layer_world(ob, layer, w)
    if not peg_users(ob, old) and not [o for o in bpy.data.objects if o.parent == old]:
        bpy.data.objects.remove(old, do_unlink=True)
    refresh_deps(ob)


# ---------------------------------------------------------------- better picking (fills + overlap)
def _curve_data(ob, layer, context):
    """Evaluated drawing of a layer: positions (world), offsets, cyclic, fill flags."""
    dg = context.evaluated_depsgraph_get()
    le = ob.evaluated_get(dg).data.layers.get(layer.name)
    fr = le.current_frame() if le else None
    d = fr.drawing if fr else None
    if d is None:
        return None
    pos = d.attributes.get("position")
    n = len(pos.data) if pos else 0
    if n == 0:
        return None
    arr = np.empty(n * 3, dtype=np.float32)
    pos.data.foreach_get("vector", arr)
    pts = arr.reshape(-1, 3)
    m = np.array(layer_world_matrix(ob, layer))
    pts = (np.c_[pts, np.ones(n)] @ m.T)[:, :3]
    offs = offsets(d)
    nc = len(offs) - 1

    def curve_attr(name, dtype):
        a = d.attributes.get(name)
        out = np.zeros(nc, dtype=dtype)
        if a is not None and a.domain == 'CURVE' and len(a.data) == nc:
            a.data.foreach_get("value", out)
        return out
    return pts, offs, curve_attr("cyclic", bool), curve_attr("fill_id", np.int32)


def _seg_dist2(scr, offs, cyc, mx, my):
    """Smallest squared distance from mouse to any stroke segment (screen space)."""
    best = np.inf
    for c in range(len(offs) - 1):
        p = scr[offs[c]:offs[c + 1]]
        if len(p) == 0 or np.isnan(p).any():
            continue
        if len(p) == 1:
            best = min(best, (p[0, 0] - mx) ** 2 + (p[0, 1] - my) ** 2)
            continue
        a = p[:-1]
        b = p[1:]
        if cyc[c]:
            a = np.vstack([a, p[-1:]])
            b = np.vstack([b, p[:1]])
        ab = b - a
        L2 = (ab ** 2).sum(1)
        L2[L2 == 0] = 1e-9
        t = np.clip(((mx - a[:, 0]) * ab[:, 0] + (my - a[:, 1]) * ab[:, 1]) / L2, 0, 1)
        q = a + ab * t[:, None]
        best = min(best, float(((q[:, 0] - mx) ** 2 + (q[:, 1] - my) ** 2).min()))
    return best


def _inside_fill(scr, offs, fill, mx, my):
    """Even-odd test over all filled curves (holes work like Blender's fills)."""
    groups = {}
    for c in range(len(offs) - 1):
        if fill[c] != 0:
            groups.setdefault(int(fill[c]), []).append(c)
    for cs in groups.values():
        inside = False
        for c in cs:
            p = scr[offs[c]:offs[c + 1]]
            if len(p) < 3 or np.isnan(p).any():
                continue
            x, y = p[:, 0], p[:, 1]
            xj, yj = np.roll(x, 1), np.roll(y, 1)
            cross = ((y > my) != (yj > my)) & (mx < (xj - x) * (my - y) / np.where(yj - y == 0, 1e-9, yj - y) + x)
            if cross.sum() % 2:
                inside = not inside
        if inside:
            return True
    return False


def pick_layers(context, ob, region, rv3d, mouse, radius=10, mattes=False):
    """All visible parts under the mouse, top of the stack first (inside a fill, or near a line).
    mattes=True: invisible matte-only parts count too."""
    mx, my = mouse
    hits = []
    from . import masks
    skip = aux_layer_names(ob) | (set() if mattes else masks.matte_only(ob))
    for L in reversed(list(ob.data.layers)):
        if hidden(L) or not L.current_frame() or L.name in skip:
            continue
        data = _curve_data(ob, L, context)
        if data is None:
            continue
        pts, offs, cyc, fill = data
        scr = project_points(region, rv3d, pts)
        if _inside_fill(scr, offs, fill, mx, my) or _seg_dist2(scr, offs, cyc, mx, my) <= radius * radius:
            hits.append(L)
    return hits


_last_pick = {"mouse": None, "names": (), "index": 0}


def pick_cycle(context, ob, region, rv3d, mouse, mattes=False):
    """Topmost part under the mouse; clicking again on the same spot steps to the part underneath."""
    hits = pick_layers(context, ob, region, rv3d, mouse, mattes=mattes)
    if not hits:
        _last_pick.update(mouse=None, names=(), index=0)
        return None
    names = tuple(L.name for L in hits)
    lm = _last_pick["mouse"]
    same_spot = lm is not None and abs(lm[0] - mouse[0]) <= 8 and abs(lm[1] - mouse[1]) <= 8
    if same_spot and names == _last_pick["names"]:
        i = (_last_pick["index"] + 1) % len(hits)
    else:
        i = 0
    _last_pick.update(mouse=tuple(mouse), names=names, index=i)
    return hits[i]


def same_spot_as_last_pick(mouse, hits):
    lm = _last_pick["mouse"]
    return (lm is not None and abs(lm[0] - mouse[0]) <= 4 and abs(lm[1] - mouse[1]) <= 4
            and tuple(L.name for L in hits) == _last_pick["names"])


def forget_pick():
    _last_pick.update(mouse=None, names=(), index=0)


def pick_layer(context, ob, region, rv3d, mouse, radius=10):
    """Topmost part under the mouse (no cycling)."""
    hits = pick_layers(context, ob, region, rv3d, mouse, radius)
    return hits[0] if hits else None


# ---------------------------------------------------------------- snapping
def box_snap_points(context, ob, target):
    """9 world points of the box (of a part or a peg): 4 corners, 4 edge middles, centre."""
    c = peg_box_corners(context, ob, target) if is_peg(target) else layer_box_corners(context, ob, target)
    if not c:
        return []
    mids = [(c[i] + c[(i + 1) % 4]) * 0.5 for i in range(4)]
    centre = (c[0] + c[2]) * 0.5
    return c + mids + [centre]


def snap_point(context, ob, layer, region, rv3d, mouse, world, use_drawing=False, px=12):
    """Snap a world point to the box points (or to drawing points with Ctrl) when close on screen."""
    if use_drawing:
        layers = peg_box_layers(ob, layer) if is_peg(layer) else [layer]
        cands = [p for L in layers for p in points_world(ob, L, context)]
    else:
        cands = box_snap_points(context, ob, layer)
    best, bd = None, px * px
    for w in cands:
        s = to_screen(region, rv3d, Vector(w))
        if s is None:
            continue
        d = (s.x - mouse[0]) ** 2 + (s.y - mouse[1]) ** 2
        if d <= bd:
            best, bd = Vector(w), d
    return best if best is not None else world


# ---------------------------------------------------------------- selection: in Animate you select pegs
SEL_PEG = "bh_sel_peg"
SEL_LAYER = "bh_sel_layer"


def selected_peg(context, ob):
    """The selected peg (Animate works on pegs). Follows the active part unless a peg was picked directly."""
    sc = context.scene
    if ob is None or not sc.bh_part_selected:
        return None
    L = active_layer(ob)
    name = sc.get(SEL_PEG, "")
    p = bpy.data.objects.get(name) if name else None
    if is_peg(p) and p.get("bh_character") == ob.name and sc.get(SEL_LAYER, "") == (L.name if L else ""):
        return p
    return layer_peg(L)


def extra_pegs(context, ob):
    """the pegs picked along with the selected one (Shift+click in Animate, Ctrl/Shift in the timeline)"""
    if ob is None:
        return []
    main = selected_peg(context, ob)
    out = []
    for n in context.scene.get("bh_sel_pegs", []) or []:
        p = bpy.data.objects.get(n)
        if is_peg(p) and p.get("bh_character") == ob.name and p != main and p not in out:
            out.append(p)
    return out


def selected_pegs(context, ob):
    main = selected_peg(context, ob)
    return ([main] if main is not None else []) + extra_pegs(context, ob)


def set_extra_pegs(context, pegs):
    """several pegs at once: R / S then turn / scale each around its own pivot (back to before when single)"""
    sc = context.scene
    sc["bh_sel_pegs"] = [p.name for p in pegs]
    ts = sc.tool_settings
    if pegs:
        if "bh_pivot_prev" not in sc:
            sc["bh_pivot_prev"] = ts.transform_pivot_point
        ts.transform_pivot_point = 'INDIVIDUAL_ORIGINS'
    elif "bh_pivot_prev" in sc:
        try:
            ts.transform_pivot_point = sc["bh_pivot_prev"]
        except TypeError:
            pass
        del sc["bh_pivot_prev"]
    for p in pegs:
        try:
            p.select_set(True)
        except RuntimeError:
            pass


def _peg_user_names(ob, peg):
    """`peg_users`, with a part's lines twin folded into its own name (it's the same part, not a second one -
    12-12: 'Mouth, Mouth · Lines, Teeth' was unreadable and double-counted the lines)."""
    from . import masks
    src_of_twin = {t: s_ for s_, t in masks.split_map(ob).items()}
    names, seen = [], set()
    for L in peg_users(ob, peg):
        nm = src_of_twin.get(L.name, L.name)
        if nm not in seen:
            seen.add(nm)
            names.append(nm)
    return names


def peg_label(ob, peg):
    """The full list of a peg's parts (lines twins folded in) - for a report message or a details view,
    not for a label that has to stay short (see `peg_short_label`)."""
    names = _peg_user_names(ob, peg)
    return ", ".join(names) if names else peg.name


def peg_owner(ob, peg):
    """The part a peg was made for ("<character> · Head" or "Head" -> Head); None when the name says nothing
    (a peg renamed by hand: then no part counts as riding another's)."""
    users = peg_users(ob, peg)
    if len(users) == 1:
        return users[0]
    import re
    base = re.sub(r"\.\d{3}$", "", peg.name)
    for nm in (base.split(" · ", 1)[1] if " · " in base else None, base):
        L = ob.data.layers.get(nm) if nm else None
        if L is not None and layer_peg(L) == peg:
            return L
    return None


def rides_shared_peg(ob, layer):
    """True when `layer` has no peg of its own but rides another part's (12-12: Crown on the Head's peg - its
    pivot was the head's, by the nose, and the panel said it hangs on nothing)."""
    peg = layer_peg(layer) if layer is not None else None
    if peg is None or layer.name in aux_layer_names(ob):
        return False
    owner = peg_owner(ob, peg)
    return owner is not None and owner != layer


def own_peg(context, ob, layer, pivot_world=None):
    """Give a part that rides a shared peg its own peg, hanging on the shared one (it still follows it), with
    the pivot at `pivot_world` (default: the middle of the part). Its lines twin comes along."""
    shared = layer_peg(layer)
    from . import masks
    twin = ob.data.layers.get(masks.split_map(ob).get(layer.name, "") or "")
    twin_w = layer_world_matrix(ob, twin) if twin is not None and layer_peg(twin) == shared else None
    if pivot_world is None:
        pivot_world = layer_bbox_center_world(ob, layer, context)
    P = create_peg(context, ob, layer, pivot_world)
    if twin_w is not None:
        twin.parent = P
        context.view_layer.update()
        keep_layer_world(ob, twin, twin_w)
    if shared is not None:
        set_peg_parent(context, P, shared)
    refresh_deps(ob)
    return P


def peg_short_label(ob, peg):
    """A peg label that stays readable: its main part's name, plus how many more it also carries."""
    names = _peg_user_names(ob, peg)
    if not names:
        return peg.name
    extra = len(names) - 1
    return names[0] + (f"  (+{extra} more)" if extra > 0 else "")


# ---------------------------------------------------------------- shape style: line / fill per curve (5.1+)
def offsets(d):
    """Curve offsets as an array. (An empty drawing reports one offset but has none to read.)"""
    n = len(d.curve_offsets)
    o = np.zeros(max(n, 1), dtype=np.int32)
    if n > 1:
        d.curve_offsets.foreach_get("value", o)
    return o


def no_handle_points(d, n):
    """Points that have no handles to show or grab: corner points (Vector on both sides) and Hide Line's helper
    points at the ends of a hidden line."""
    import numpy as np
    out = np.zeros(n, dtype=bool)
    tl, tr = d.attributes.get("handle_type_left"), d.attributes.get("handle_type_right")
    if tl is not None and tr is not None and len(tl.data) == n and len(tr.data) == n:
        a = np.zeros(n, np.int8)
        b = np.zeros(n, np.int8)
        tl.data.foreach_get("value", a)
        tr.data.foreach_get("value", b)
        out |= (a == 2) & (b == 2)                       # VECTOR = 2
    h = d.attributes.get("bh_helper")
    if h is not None and len(h.data) == n:
        hb = np.zeros(n, bool)
        h.data.foreach_get("value", hb)
        out |= hb
    return out


def curve_attr_array(d, name, dtype, default=0):
    nc = len(d.curve_offsets) - 1
    a = d.attributes.get(name)
    out = np.full(nc, default, dtype=dtype)
    if a is not None and a.domain == 'CURVE' and len(a.data) == nc:
        a.data.foreach_get("value", out)
    return out


def _curve_attr_set(d, name, kind, values):
    a = d.attributes.get(name)
    if a is None:
        a = d.attributes.new(name, kind, 'CURVE')
    a.data.foreach_set("value", values)


def style_curves(d, idx, kind, material_index=None):
    """Give curves `idx` a line, a fill or both (what Blender's Set Stroke Type does), and a material."""
    if not len(idx):
        return
    idx = np.asarray(idx, dtype=np.int64)
    nc = len(d.curve_offsets) - 1
    fill = curve_attr_array(d, "fill_id", np.int32)
    if kind in {'FILL', 'BOTH'}:
        nxt = int(fill.max()) + 1 if nc else 1
        for i in idx:
            if fill[i] == 0:
                fill[i] = nxt
                nxt += 1
    else:
        fill[idx] = 0
    if fill.any() or d.attributes.get("fill_id") is not None:
        _curve_attr_set(d, "fill_id", 'INT', fill)
    hide = curve_attr_array(d, "hide_stroke", bool, False)
    hide[idx] = kind == 'FILL'
    if hide.any() or d.attributes.get("hide_stroke") is not None:
        _curve_attr_set(d, "hide_stroke", 'BOOLEAN', hide)
    if material_index is not None:
        mi = curve_attr_array(d, "material_index", np.int32)
        mi[idx] = material_index
        _curve_attr_set(d, "material_index", 'INT', mi)
