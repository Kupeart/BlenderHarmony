"""Point keys in Smart Actions (12-04, Moho's way): move a part's own line points on the action's frames, the tween
finds the way between the keys.

While a Smart Action is edited, 'Key Points' puts a real copy of the part's drawing on that action frame; you move
its points / handles in Shapes. Confirm stores, per layer, how far every point moved on each key (a["pts"]) and
takes the copies out again. Playing: the summed movement of all actions at the controllers' values is written into
point attributes (bh_pk, bh_pkl, bh_pkr) of the drawing shown now, and one Geometry Nodes modifier ('BH Point Keys',
first in the stack: the deformers bend the moved shape) adds them on. The drawing data itself never changes.
"""
import bpy
import numpy as np

MOD = "BH Point Keys"
GROUP = "BH Point Keys"
ATTRS = (("position", "bh_pk"), ("handle_left", "bh_pkl"), ("handle_right", "bh_pkr"))
TRACK = "bh_pk_layers"                    # character object: layers that may carry point offsets


# ---------------------------------------------------------------- reading a drawing
def _arr(d, name):
    a = d.attributes.get(name) if d is not None else None
    if a is None or a.domain != 'POINT':
        return None
    A = np.zeros(len(a.data) * 3, np.float32)
    a.data.foreach_get("vector", A)
    return A.reshape(-1, 3).astype(np.float64)


def n_points(d):
    a = d.attributes.get("position") if d is not None else None
    return len(a.data) if a is not None else 0


def shown(L, f):
    best = None
    for fr in L.frames:
        if fr.frame_number <= f and (best is None or fr.frame_number > best.frame_number):
            best = fr
    return best


def frame_at(L, fn):
    return next((f for f in L.frames if f.frame_number == fn), None)


# ---------------------------------------------------------------- recording (Confirm)
def record(ob, B, N, end, aux=()):
    """{layer: {"n", "k": [offsets], "position"/"handle_left"/"handle_right": [[flat deltas] per key]}} from the
    keys on (B, end] whose drawing has as many points as the start drawing (at B)"""
    out = {}
    for L in ob.data.layers:
        if L.name in aux:
            continue
        base = shown(L, B)
        if base is None:
            continue
        n = n_points(base.drawing)
        keys = sorted((fr for fr in L.frames if B < fr.frame_number <= end and fr.frame_number <= B + N),
                      key=lambda fr: fr.frame_number)
        rows = {"n": n, "k": []}
        for nm, _t in ATTRS:
            rows[nm] = []
        for fr in keys:
            if fr.drawing == base.drawing or n_points(fr.drawing) != n:
                continue
            ds = {}
            for nm, _t in ATTRS:
                b, c = _arr(base.drawing, nm), _arr(fr.drawing, nm)
                ds[nm] = (c - b) if b is not None and c is not None and len(b) == len(c) == n else None
            if all(v is None or np.abs(v).max() < 1e-7 for v in ds.values()):
                continue
            rows["k"].append(fr.frame_number - B)
            for nm, _t in ATTRS:
                v = ds[nm]
                rows[nm].append(np.round(v, 6).ravel().tolist() if v is not None else None)
        if rows["k"]:
            out[L.name] = rows
    return out


def drop_keys(ob, B, end, aux=()):
    """the action frames' point keys out again (the held start drawing at B is not ours)"""
    for L in ob.data.layers:
        if L.name in aux:
            continue
        fns = [fr.frame_number for fr in L.frames if B < fr.frame_number <= end]
        if not fns:
            continue
        was = L.lock
        L.lock = False
        try:
            for fn in fns:
                L.frames.remove(fn)
        finally:
            L.lock = was


def restore_keys(ob, pts, B):
    """re-edit: the keys come back as drawings on the action frames (start drawing + the stored movement)"""
    for lname, rows in (pts or {}).items():
        L = ob.data.layers.get(lname)
        base = shown(L, B) if L is not None else None
        if base is None or n_points(base.drawing) != rows.get("n"):
            continue
        was = L.lock
        L.lock = False
        try:
            for i, k in enumerate(rows["k"]):
                fn = B + int(k)
                if frame_at(L, fn) is not None:
                    continue
                L.frames.copy(base.frame_number, fn, instance_drawing=False)
                d = frame_at(L, fn).drawing
                for nm, _t in ATTRS:
                    v = rows[nm][i] if i < len(rows.get(nm, [])) else None
                    cur = _arr(d, nm)
                    if v is None or cur is None or cur.size != len(v):
                        continue
                    d.attributes[nm].data.foreach_set("vector", (cur.ravel() + np.array(v)).astype(np.float32))
        finally:
            L.lock = was


def key_here(ob, L, f, B):
    """'Key Points': a real copy of what the part shows here, to move its points (never the start drawing)"""
    if f <= B:
        return "The action's first frame is its start pose: go to a later frame"
    if frame_at(L, f) is not None:
        return None
    src = shown(L, f)
    if src is None:
        return "This part shows no drawing here"
    was = L.lock
    L.lock = False
    try:
        L.frames.copy(src.frame_number, f, instance_drawing=False)
    finally:
        L.lock = was
    return None


# ---------------------------------------------------------------- playing
def tween(keys, vals, t):
    """smooth (Hermite, Catmull-Rom slopes) through (0, 0) and the keys; holds after the last key"""
    ks = [0.0] + [float(k) for k in keys]
    vs = [np.zeros_like(vals[0])] + list(vals)
    if t <= 0:
        return vs[0]
    if t >= ks[-1]:
        return vs[-1]
    i = max(j for j in range(len(ks) - 1) if ks[j] <= t)
    t0, t1 = ks[i], ks[i + 1]
    h = t1 - t0
    s = (t - t0) / h

    def slope(j):
        if j <= 0 or j >= len(ks) - 1:
            return np.zeros_like(vs[0])                    # eases in / out at the ends
        return (vs[j + 1] - vs[j - 1]) / (ks[j + 1] - ks[j - 1])
    m0, m1 = slope(i) * h, slope(i + 1) * h
    s2, s3 = s * s, s * s * s
    return ((2 * s3 - 3 * s2 + 1) * vs[i] + (s3 - 2 * s2 + s) * m0 + (-2 * s3 + 3 * s2) * vs[i + 1]
            + (s3 - s2) * m1)


def offsets(actions, t_of):
    """{layer: {attr: (n, 3)}} summed over the actions; t_of(a) = the action frame it shows now"""
    out = {}
    for a in actions:
        pts = a.get("pts")
        if not pts:
            continue
        t = t_of(a)
        if t is None:
            continue
        for lname, rows in pts.items():
            n = int(rows["n"])
            o = out.setdefault(lname, {"n": n})
            if o["n"] != n:
                continue
            for nm, _t in ATTRS:
                vals = rows.get(nm) or []
                if not vals or any(v is None for v in vals):
                    continue
                v = tween(rows["k"], [np.array(x, float).reshape(-1, 3) for x in vals], t)
                o[nm] = v if nm not in o else o[nm] + v
    return out


def _set_attr(d, name, V):
    a = d.attributes.get(name)
    if V is None:
        if a is not None:
            d.attributes.remove(a)
            return True
        return False
    if a is not None and (a.domain != 'POINT' or a.data_type != 'FLOAT_VECTOR'):
        d.attributes.remove(a)
        a = None
    if a is None:
        a = d.attributes.new(name, 'FLOAT_VECTOR', 'POINT')
    else:
        cur = np.zeros(len(a.data) * 3, np.float32)
        a.data.foreach_get("vector", cur)
        if np.abs(cur - V.ravel()).max(initial=0.0) < 1e-7:
            return False
    a.data.foreach_set("vector", V.astype(np.float32).ravel())
    return True


def write(ob, offs, frame):
    """the offsets onto the drawings shown at this frame (and gone from the layers that have none now)"""
    names = set(ob.get(TRACK, []) or []) | set(offs)
    changed = False
    for lname in names:
        L = ob.data.layers.get(lname)
        fr = shown(L, frame) if L is not None else None
        if fr is None or fr.drawing is None:
            continue
        d = fr.drawing
        o = offs.get(lname)
        ok = o is not None and o["n"] == n_points(d)
        for nm, att in ATTRS:
            V = o.get(nm) if ok else None
            if V is not None and np.abs(V).max() < 1e-9:
                V = None
            changed |= _set_attr(d, att, V)
    keep = sorted(n for n in names if n in offs)
    if list(ob.get(TRACK, []) or []) != keep:
        if keep:
            ob[TRACK] = keep
        elif TRACK in ob:
            del ob[TRACK]
    if keep:
        ensure_modifier(ob)
    if changed:
        ob.data.update_tag()


def _group():
    ng = bpy.data.node_groups.get(GROUP)
    if ng is not None and ng.bl_idname == "GeometryNodeTree" and ng.get("bh_v") == 2:
        return ng
    if ng is None or ng.bl_idname != "GeometryNodeTree":
        ng = bpy.data.node_groups.new(GROUP, "GeometryNodeTree")
    ng.nodes.clear()
    if not any(it.item_type == 'SOCKET' and it.in_out == 'INPUT' for it in ng.interface.items_tree):
        ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    if not any(it.item_type == 'SOCKET' and it.in_out == 'OUTPUT' for it in ng.interface.items_tree):
        ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N = ng.nodes
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    def named(att):
        n = N.new("GeometryNodeInputNamedAttribute")
        n.data_type = 'FLOAT_VECTOR'
        n.inputs["Name"].default_value = att
        return n.outputs["Attribute"]
    geo = gi.outputs[0]
    sp = N.new("GeometryNodeSetPosition")
    ng.links.new(geo, sp.inputs["Geometry"])
    ng.links.new(named("bh_pk"), sp.inputs["Offset"])
    geo = sp.outputs[0]
    # (12-05: Set Handle Positions does nothing on Grease Pencil in Blender 5.2 - the handles are written
    #  directly: where Set Position put them + their own keyed offset, as Free handles)
    hp = N.new("GeometryNodeInputCurveHandlePositions")
    news = []
    for key, att in (("Left", "bh_pkl"), ("Right", "bh_pkr")):
        add = N.new("ShaderNodeVectorMath")
        add.operation = 'ADD'
        ng.links.new(hp.outputs[key], add.inputs[0])
        ng.links.new(named(att), add.inputs[1])
        st = N.new("GeometryNodeStoreNamedAttribute")
        st.data_type, st.domain = 'FLOAT_VECTOR', 'POINT'
        st.inputs["Name"].default_value = "bh_pkn" + key[0]
        ng.links.new(geo, st.inputs["Geometry"])
        ng.links.new(add.outputs[0], st.inputs["Value"])
        geo = st.outputs[0]
    for key in ("Left", "Right"):
        ln = N.new("ShaderNodeVectorMath")
        ln.operation = 'LENGTH'
        ng.links.new(named("bh_pk" + key[0].lower()), ln.inputs[0])
        nz = N.new("ShaderNodeMath")
        nz.operation = 'GREATER_THAN'
        ng.links.new(ln.outputs["Value"], nz.inputs[0])
        nz.inputs[1].default_value = 1e-7
        for nm, dt, val in ((f"handle_type_{key.lower()}", 'INT8', 0),
                            (f"handle_{key.lower()}", 'FLOAT_VECTOR', named("bh_pkn" + key[0]))):
            st = N.new("GeometryNodeStoreNamedAttribute")
            st.data_type, st.domain = dt, 'POINT'
            st.inputs["Name"].default_value = nm
            ng.links.new(geo, st.inputs["Geometry"])
            ng.links.new(nz.outputs[0], st.inputs["Selection"])
            if isinstance(val, int):
                st.inputs["Value"].default_value = val
            else:
                ng.links.new(val, st.inputs["Value"])
            geo = st.outputs[0]
    for key in ("L", "R"):
        rm = N.new("GeometryNodeRemoveAttribute")
        ng.links.new(geo, rm.inputs["Geometry"])
        rm.inputs["Name"].default_value = "bh_pkn" + key
        geo = rm.outputs[0]
    ng.links.new(geo, go.inputs[0])
    ng["bh_v"] = 2
    return ng


def ensure_modifier(ob):
    md = ob.modifiers.get(MOD)
    if md is None:
        md = ob.modifiers.new(MOD, 'NODES')
        md.show_in_editmode = False
    if md.node_group is None or md.node_group.name != GROUP or md.node_group.get("bh_v") != 2:
        md.node_group = _group()
    i = ob.modifiers.find(MOD)
    if i > 0:                                              # first: the deformers bend the moved shape
        try:
            ob.modifiers.move(i, 0)
        except (AttributeError, TypeError, RuntimeError):
            pass
    return md


# ---------------------------------------------------------------- the button
class BH_OT_sa_key_points(bpy.types.Operator):
    bl_idname = "bh.sa_key_points"
    bl_label = "Key Points"
    bl_description = ("Smart Action: key the picked part's own points on this frame, then move them in Shapes "
                      "(the tween finds the way between keys, like Moho)")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        from . import smart
        return bool(smart.editing(context))

    def execute(self, context):
        from . import smart, core
        st = smart.editing(context)
        ob = smart.edit_object(st)
        L = core.active_layer(ob) if ob is not None else None
        if L is None or L.name in core.aux_layer_names(ob):
            self.report({'INFO'}, "Click a part first")
            return {'CANCELLED'}
        err = key_here(ob, L, context.scene.frame_current, int(st["base"]))
        if err:
            self.report({'INFO'}, err)
            return {'CANCELLED'}
        ob.data.layers.active = L
        try:                                     # the new key as its own undo step before Edit Mode (see Edit
            bpy.ops.ed.undo_push(message="Key Points")   # Deformer: one step for both crashed Undo)
        except RuntimeError:
            pass
        bpy.ops.bh.mode_shape()
        return {'FINISHED'}


classes = (BH_OT_sa_key_points,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
