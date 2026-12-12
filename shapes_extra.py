"""Shape tools (Shape / Edit mode):

* Symmetrize   — mirror the selected shapes around a vertex you click (left <-> right). A half shape whose ends sit
                 on the mirror line becomes one whole shape.
* Hide Line    — right-click menu. Two neighbouring points selected: the line between them disappears (the fill
                 stays). A whole shape selected: its whole line. Again on a hidden line: it comes back.
* Shapes (Shift+A) — a menu of ready shapes (from the shape library file); drag in the canvas to place one.
* Shape order  — PageUp / PageDown: the selected shapes forward / back (Shift: to the front / to the back).
"""
import os
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix
from . import core, curvedata as cd

FREE, AUTO, VECTOR, ALIGN = 0, 1, 2, 3
AXIS_PX = 8
HELPER_T = 0.03          # helper points sit this close (fraction of the segment) to a hidden line's ends


def _editable(ob):
    out = []
    for L in ob.data.layers:
        if core.hidden(L) or L.lock:
            continue
        fr = L.current_frame()
        if fr and fr.drawing:
            out.append((L, fr.drawing))
    return out


def _sel_points(data):
    s = data.point.get(".selection")
    if s is not None:
        return s[1].astype(bool)
    s = data.curve.get(".selection")
    m = np.zeros(data.n_points, dtype=bool)
    if s is not None:
        for c in np.nonzero(s[1])[0]:
            a, b = data.curve_range(c)
            m[a:b] = True
    return m


def _set_selection(data, mask):
    """Select these points — and their handles, so the handles move along with the shape."""
    m = np.asarray(mask, dtype=bool)
    for name in (".selection", ".selection_handle_left", ".selection_handle_right"):
        data.curve.pop(name, None)
        data.set_p(name, m.copy(), 'BOOLEAN')


def _redraw(context):
    for a in context.screen.areas:
        if a.type == 'VIEW_3D':
            a.tag_redraw()


def _new_fill_ids(data, curves):
    fill = data.c("fill_id")
    if fill is None:
        return
    nxt = int(fill.max()) + 1 if len(fill) else 1
    for c in curves:
        if fill[c] != 0:
            fill[c] = nxt
            nxt += 1


# ================================================================ Symmetrize
def _reflect(ob, axis_world):
    """4x4 world reflection across the plane through axis_world, perpendicular to the character's X axis."""
    x = (ob.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
    R = Matrix.Identity(4)
    for i in range(3):
        for j in range(3):
            R[i][j] = (1.0 if i == j else 0.0) - 2 * x[i] * x[j]
    a = Vector(axis_world)
    t = a - R.to_3x3() @ a
    R[0][3], R[1][3], R[2][3] = t
    return np.array(R), np.array(x), np.array(a)


def _pc_take(pc, idx):
    idx = list(idx)
    return {k: v[idx].copy() for k, v in pc.items()}


def _pc_cat(*pcs):
    return {k: np.concatenate([p[k] for p in pcs]) for k in pcs[0]}


def _pc_mirror(pc, Ml, reverse):
    """Mirror image of a chain of points (walked backwards when it gets joined to its source)."""
    def mir(v):
        return (np.c_[v, np.ones(len(v))] @ Ml.T)[:, :3]
    out = {k: v.copy() for k, v in pc.items()}
    out["position"] = mir(pc["position"])
    if "handle_left" in pc:
        hl, hr = mir(pc["handle_left"]), mir(pc["handle_right"])
        out["handle_left"], out["handle_right"] = (hr, hl) if reverse else (hl, hr)
    if reverse:
        if "handle_type_left" in pc:
            out["handle_type_left"], out["handle_type_right"] = out["handle_type_right"], out["handle_type_left"]
        out = {k: v[::-1].copy() for k, v in out.items()}
    return out


def _bez_point(pc, k, i, t, bezier):
    p0, p3 = pc["position"][k], pc["position"][i]
    if not bezier:
        return p0 + (p3 - p0) * t
    p1, p2 = pc["handle_right"][k], pc["handle_left"][i]
    u = 1 - t
    return u ** 3 * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t ** 3 * p3


def _merge(K, Ml, kind):
    """Join chain K (its end(s) on the mirror line) with its mirror image into one shape."""
    m = _pc_mirror(K, Ml, reverse=True)
    n = len(K["position"])
    has_h = "handle_left" in K
    if kind == 'BOTH':
        res = _pc_cat(K, _pc_take(m, range(1, n - 1)))
        seams = [(n - 1, 'R', m, 0), (0, 'L', m, n - 1)]
    elif kind == 'END':
        res = _pc_cat(K, _pc_take(m, range(1, n)))
        seams = [(n - 1, 'R', m, 0)]
    else:                                                   # START
        res = _pc_cat(_pc_take(m, range(0, n - 1)), K)
        seams = [(n - 1, 'L', m, n - 1)]
    for i, side, src, j in seams:                           # the outgoing handle = mirror of the incoming one
        if has_h:
            if side == 'R':
                res["handle_right"][i] = src["handle_right"][j]
            else:
                res["handle_left"][i] = src["handle_left"][j]
        for t in ("handle_type_left", "handle_type_right"):
            if t in res:
                res[t][i] = FREE
    return res


def symmetrize(context, ob, axis_world, region=None, rv3d=None):
    """Make the selected shapes symmetric left <-> right around axis_world, like Blender's mesh Symmetrize:
    where an outline crosses the mirror line it is cut, the side holding most of the shape stays, the other side
    becomes its mirror image, and the two halves are one shape. A shape that doesn't reach the line gets a
    separate mirrored copy. Returns (shapes made, notes)."""
    R, xdir, a = _reflect(ob, axis_world)
    made, notes = 0, []
    for L, d in _editable(ob):
        data = cd.read(d)
        sel = _sel_points(data)
        if not sel.any():
            continue
        M = cd.world_matrix_np(ob, L)
        Ml = np.linalg.inv(M) @ R @ M
        g = M[:3, :3].T @ xdir                       # signed distance to the mirror line, in layer space
        h = float((M[:3, 3] - a) @ xdir)
        shift = np.linalg.inv(M[:3, :3]) @ xdir      # moving a point by -s * shift puts it on the line
        tol = 1e-4
        if region is not None and rv3d is not None:
            s0 = core.to_screen(region, rv3d, Vector(a))
            s1 = core.to_screen(region, rv3d, Vector(a + xdir))
            if s0 is not None and s1 is not None and (s1 - s0).length > 1e-6:
                tol = AXIS_PX / (s1 - s0).length
        if data.p("handle_left") is not None:
            data.p("handle_type_left", FREE, 'INT8')
            data.p("handle_type_right", FREE, 'INT8')
        cyc = data.c("cyclic", False, 'BOOLEAN')
        ctype = data.c("curve_type", 1, 'INT8')
        per = _split_lists(data)
        curves = sorted({int(np.searchsorted(data.offs, i, side='right') - 1) for i in np.nonzero(sel)[0]})
        out = [(c, per[c], bool(cyc[c]), False) for c in range(data.n_curves)]
        copies, new_ids = [], []

        def dist(pc):
            return pc["position"] @ g + h

        def snap(pc, i):
            s_ = float(pc["position"][i] @ g + h)
            delta = -s_ * shift
            for k in ("position", "handle_left", "handle_right"):
                if k in pc:
                    pc[k][i] = pc[k][i] + delta

        for c in curves:
            pc = {k: v.copy() for k, v in per[c].items()}
            closed = bool(cyc[c])
            bez = ctype[c] == 2 and "handle_left" in pc
            n = len(pc["position"])
            s = dist(pc)
            for i in range(n):
                if abs(s[i]) < tol:
                    snap(pc, i)
            # cut the outline exactly where it crosses the mirror line
            segs = [(k, k + 1) for k in range(n - 1)] + ([(n - 1, 0)] if closed and n > 2 else [])
            for k, i in reversed(segs):
                s = dist(pc)
                if abs(s[k]) < 1e-7 or abs(s[i]) < 1e-7 or (s[k] > 0) == (s[i] > 0):
                    continue
                lo, hi = 0.0, 1.0
                for _ in range(40):
                    mid = (lo + hi) / 2
                    sm = float(_bez_point(pc, k, i, mid, bez) @ g + h)
                    if (sm > 0) == (s[k] > 0):
                        lo = mid
                    else:
                        hi = mid
                at = _insert_helper(pc, k, i, (lo + hi) / 2, bez)
                for key in ("bh_helper", "bh_helper_t"):
                    if key in pc:
                        pc[key][at] = 0
                snap(pc, at)
            n = len(pc["position"])
            s = dist(pc)
            Z = [i for i in range(n) if abs(s[i]) < 1e-6]
            res = None
            if closed:
                if not Z:
                    copies.append((c, _pc_mirror(pc, Ml, reverse=False), True))
                    notes.append("a shape that doesn't reach the mirror line got a separate mirrored copy")
                    made += 1
                    continue
                if len(Z) == 1:
                    z = Z[0]
                    chain = _pc_take(pc, list(range(z, n)) + list(range(0, z + 1)))
                elif len(Z) == 2:
                    z1, z2 = Z
                    A = list(range(z1, z2 + 1))
                    B = list(range(z2, n)) + list(range(0, z1 + 1))
                    score = lambda idx: float(np.abs(s[idx[1:-1]]).sum()) if len(idx) > 2 else 0.0
                    chain = _pc_take(pc, A if score(A) >= score(B) else B)
                else:
                    notes.append("a shape crosses the mirror line more than twice: left as it was")
                    continue
                if len(chain["position"]) < 3:
                    continue
                res, closed_now = _merge(chain, Ml, 'BOTH'), True
            else:
                e0, e1 = abs(s[0]) < 1e-6, abs(s[n - 1]) < 1e-6
                inner = [i for i in Z if 0 < i < n - 1]
                if len(inner) > 1:
                    notes.append("a line crosses the mirror line more than once: left as it was")
                    continue
                if inner:
                    z = inner[0]
                    left, right = list(range(0, z + 1)), list(range(z, n))
                    if float(np.abs(s[left]).sum()) >= float(np.abs(s[right]).sum()):
                        res, closed_now = _merge(_pc_take(pc, left), Ml, 'END'), False
                    else:
                        res, closed_now = _merge(_pc_take(pc, right), Ml, 'START'), False
                elif e0 and e1 and n >= 3:
                    res, closed_now = _merge(pc, Ml, 'BOTH'), True
                elif e1:
                    res, closed_now = _merge(pc, Ml, 'END'), False
                elif e0:
                    res, closed_now = _merge(pc, Ml, 'START'), False
                else:
                    copies.append((c, _pc_mirror(pc, Ml, reverse=False), False))
                    made += 1
                    continue
            out[c] = (c, res, closed_now, True)
            made += 1
        out += [(c, p, cy, True) for c, p, cy in copies]
        new = cd.Drawing()
        sizes = [len(p["position"]) for _, p, _, _ in out]
        new.offs = np.r_[0, np.cumsum(sizes)].astype(np.int32)
        for name, (dt, arr) in data.point.items():
            new.point[name] = (dt, np.concatenate([p[name] for _, p, _, _ in out]))
        src = np.array([c for c, _, _, _ in out], dtype=np.int64)
        for name, (dt, arr) in data.curve.items():
            new.curve[name] = (dt, arr[src].copy())
        new.set_c("cyclic", np.array([cy for _, _, cy, _ in out], dtype=bool), 'BOOLEAN')
        _new_fill_ids(new, list(range(data.n_curves, new.n_curves)))
        mask = np.zeros(new.n_points, dtype=bool)
        for k, (_, _, _, touched) in enumerate(out):
            if touched:
                mask[new.offs[k]:new.offs[k + 1]] = True
        _set_selection(new, mask)
        cd.write(d, new)
    ob.data.update_tag()
    return made, sorted(set(notes))


def _all_points_screen(context, ob, region, rv3d):
    """(world, screen) of every visible point (any layer — the mirror line can come from any part)."""
    W, S = [], []
    for L in ob.data.layers:
        if core.hidden(L):
            continue
        fr = L.current_frame()
        d = fr.drawing if fr else None
        if d is None or d.attributes.get("position") is None:
            continue
        n = len(d.attributes["position"].data)
        if not n:
            continue
        buf = np.zeros(n * 3, dtype=np.float32)
        d.attributes["position"].data.foreach_get("vector", buf)
        w = cd.to_world(cd.world_matrix_np(ob, L), buf.reshape(-1, 3))
        W.append(w)
        S.append(core.project_points(region, rv3d, w))
    if not W:
        return np.zeros((0, 3)), np.zeros((0, 2))
    return np.vstack(W), np.vstack(S)


_sym = {"op": None}


def _draw_sym():
    op = _sym["op"]
    ctx = bpy.context
    if op is None or ctx.region is None or ctx.region.as_pointer() != op.region_ptr:
        return
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    if op.hot is not None:
        x, y = op.hot
        h = ctx.region.height
        pts = []
        yy = 0
        while yy < h:
            pts += [(x, yy), (x, min(h, yy + 10))]
            yy += 16
        b = batch_for_shader(sh, 'LINES', {"pos": pts})
        sh.uniform_float("color", (1.0, 0.45, 0.1, 0.9))
        gpu.state.line_width_set(2.0)
        b.draw(sh)
        sq = [(x - 6, y - 6), (x + 6, y - 6), (x + 6, y + 6), (x - 6, y - 6), (x + 6, y + 6), (x - 6, y + 6)]
        b = batch_for_shader(sh, 'TRIS', {"pos": sq})
        sh.uniform_float("color", (1.0, 0.45, 0.1, 1.0))
        b.draw(sh)
        gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


class BH_OT_symmetrize(bpy.types.Operator):
    bl_idname = "bh.symmetrize"
    bl_label = "Symmetrize"
    bl_description = ("Mirror the selected shapes left <-> right: then click the vertex the mirror line goes "
                      "through. A half shape ending on that line becomes one whole shape")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        ob = context.active_object
        if ob is None or ob.type != 'GREASEPENCIL':
            return {'CANCELLED'}
        if not any(_sel_points(cd.read(d)).any() for L, d in _editable(ob)):
            self.report({'WARNING'}, "Select the shapes to mirror first")
            return {'CANCELLED'}
        area = context.area if context.area and context.area.type == 'VIEW_3D' else next(
            (a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
        if area is None:
            return {'CANCELLED'}
        self.area = area
        self.region = next(r for r in area.regions if r.type == 'WINDOW')
        self.region_ptr = self.region.as_pointer()
        self.rv3d = area.spaces.active.region_3d
        self.ob = ob
        self.W, self.S = _all_points_screen(context, ob, self.region, self.rv3d)
        self.hot = None
        self.hot_world = None
        _sym["op"] = self
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_sym, (), 'WINDOW', 'POST_PIXEL')
        area.header_text_set("Symmetrize: click the vertex the mirror line goes through   ·   Esc: cancel")
        context.window.cursor_modal_set('EYEDROPPER')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):         # a menu may call it without an event: wait for the click anyway
        return self.invoke(context, None)

    def _hover(self, event):
        mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        self.hot = self.hot_world = None
        if not len(self.S):
            return
        dd = (self.S[:, 0] - mx) ** 2 + (self.S[:, 1] - my) ** 2
        dd[np.isnan(dd)] = np.inf
        i = int(np.argmin(dd))
        if dd[i] <= 14 * 14:
            self.hot = (float(self.S[i, 0]), float(self.S[i, 1]))
            self.hot_world = Vector(self.W[i].tolist())

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        _sym["op"] = None
        self.area.header_text_set(None)
        context.window.cursor_modal_restore()
        self.area.tag_redraw()

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._hover(event)
            self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self._hover(event)
            if self.hot_world is None:
                return {'RUNNING_MODAL'}
            n, notes = symmetrize(context, self.ob, self.hot_world, self.region, self.rv3d)
            self._end(context)
            self.report({'WARNING'} if notes else {'INFO'},
                        f"Symmetrize: {n} shape(s)" + ("  ·  " + "; ".join(notes) if notes else ""))
            return {'FINISHED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# ================================================================ Hide Line
def _split_lists(data):
    """Per-curve dicts of point arrays (so points can be inserted / removed one curve at a time)."""
    out = []
    for c in range(data.n_curves):
        s, e = data.curve_range(c)
        out.append({name: arr[s:e].copy() for name, (dt, arr) in data.point.items()})
    return out


def _join_lists(data, per_curve):
    out = cd.Drawing()
    sizes = [len(next(iter(pc.values()))) if pc else 0 for pc in per_curve]
    out.offs = np.r_[0, np.cumsum(sizes)].astype(np.int32)
    for name, (dt, arr) in data.point.items():
        out.point[name] = (dt, np.concatenate([pc[name] for pc in per_curve]) if per_curve else arr[:0])
    out.curve = {k: (dt, a.copy()) for k, (dt, a) in data.curve.items()}
    return out


def _insert_helper(pc, k, i, t, bezier):
    """Insert a point on segment k -> i (i = k + 1, or 0 when it wraps) at t; returns the new point's index."""
    new = {}
    for name, arr in pc.items():
        if name in {"position", "handle_left", "handle_right", "handle_type_left", "handle_type_right",
                    ".selection", "bh_helper", "bh_helper_t"}:
            continue
        if arr.dtype == bool or np.issubdtype(arr.dtype, np.integer):
            new[name] = arr[k]
        else:
            new[name] = arr[k] + (arr[i] - arr[k]) * t
    pos = pc["position"]
    if bezier and "handle_left" in pc:
        hl, hr = pc["handle_left"], pc["handle_right"]
        nh0, (ml, mp, mr), nh1 = cd.split_bezier(pos[k], hr[k], hl[i], pos[i], t)
        hr[k], hl[i] = nh0, nh1
        new["position"], new["handle_left"], new["handle_right"] = mp, ml, mr
        for side, j in (("handle_type_right", k), ("handle_type_left", i)):
            if side in pc and pc[side][j] in (AUTO, VECTOR):
                pc[side][j] = FREE
                other = "handle_type_left" if side == "handle_type_right" else "handle_type_right"
                if pc[other][j] == AUTO:
                    pc[other][j] = FREE
        new["handle_type_left"] = new["handle_type_right"] = FREE
    else:
        new["position"] = pos[k] + (pos[i] - pos[k]) * t
        for h in ("handle_left", "handle_right"):
            if h in pc:
                new[h] = new["position"]
        for h in ("handle_type_left", "handle_type_right"):
            if h in pc:
                new[h] = pc[h][k]
    new[".selection"] = False
    new["bh_helper"] = True
    new["bh_helper_t"] = t
    at = k + 1                         # (a wrapping segment's helper goes at the end of the curve)
    for name in list(pc):
        v = new.get(name, np.zeros_like(pc[name][0]))
        pc[name] = np.insert(pc[name], at, v, axis=0)
    return at


def _remove_helper(pc, h, cyclic, bezier):
    n = len(pc["position"])
    k, i = h - 1, h + 1
    if k < 0:
        if not cyclic:
            return False
        k = n - 1
    if i >= n:
        if not cyclic:
            return False
        i = 0
    t = float(pc["bh_helper_t"][h]) or HELPER_T
    if bezier and "handle_left" in pc:
        p0, p3 = pc["position"][k], pc["position"][i]
        if t > 1e-6:
            pc["handle_right"][k] = p0 + (pc["handle_right"][k] - p0) / t
        if 1 - t > 1e-6:
            pc["handle_left"][i] = p3 + (pc["handle_left"][i] - p3) / (1 - t)
    for name in list(pc):
        pc[name] = np.delete(pc[name], h, axis=0)
    return True


def _fix_helpers(pc, cyclic, bezier):
    """Helper points: one right next to every hidden end that touches a visible line (so the line fades out over
    a tiny distance instead of over the whole neighbouring segment); none where they are no longer needed."""
    j = 0
    while j < len(pc["position"]):                       # 1. drop helpers that sit between two visible points
        n = len(pc["position"])
        if pc["bh_helper"][j]:
            k, i = j - 1, j + 1
            if (k >= 0 or cyclic) and (i < n or cyclic):
                k, i = k % n, i % n
                if pc["opacity"][k] > 1e-3 and pc["opacity"][i] > 1e-3 and _remove_helper(pc, j, cyclic, bezier):
                    continue
        j += 1
    j = 0
    while j < len(pc["position"]):                       # 2. add the missing ones
        n = len(pc["position"])
        if pc["opacity"][j] < 1e-3 and not pc["bh_helper"][j]:
            nxt = j + 1 if j + 1 < n else (0 if cyclic else None)
            if nxt is not None and pc["opacity"][nxt] > 1e-3 and not pc["bh_helper"][nxt]:
                at = _insert_helper(pc, j, nxt, HELPER_T, bezier)
                pc["opacity"][at] = 1.0
                n = len(pc["position"])
            prv = j - 1 if j >= 1 else (n - 1 if cyclic else None)
            if prv is not None and prv != j and pc["opacity"][prv] > 1e-3 and not pc["bh_helper"][prv]:
                at = _insert_helper(pc, prv, j, 1 - HELPER_T, bezier)
                pc["opacity"][at] = 1.0
                if at <= j:
                    j += 1
        j += 1


def hide_line(ob):
    """Toggle the line of the selected segments (2+ neighbouring points) or of whole selected shapes.
    Returns 'HIDDEN' / 'SHOWN' / None."""
    result = None
    for L, d in _editable(ob):
        data = cd.read(d)
        sel = _sel_points(data)
        if not sel.any():
            continue
        data.p("opacity", 1.0, 'FLOAT')
        data.p("bh_helper", False, 'BOOLEAN')
        data.p("bh_helper_t", 0.0, 'FLOAT')
        data.set_p(".selection", sel, 'BOOLEAN')
        data.curve.pop(".selection", None)
        cyc = data.c("cyclic", False, 'BOOLEAN')
        ctype = data.c("curve_type", 0, 'INT8')
        hide_stroke = data.c("hide_stroke", False, 'BOOLEAN')
        per = _split_lists(data)
        touched = False
        for c, pc in enumerate(per):
            s = pc[".selection"].astype(bool)
            n = len(s)
            if not s.any():
                continue
            helper = pc["bh_helper"].astype(bool)
            real = ~helper
            if s[real].all():                                       # the whole shape
                hide_stroke[c] = not hide_stroke[c]
                result = 'HIDDEN' if hide_stroke[c] else 'SHOWN'
                touched = True
                continue
            segs = [(j, j + 1) for j in range(n - 1) if s[j] and s[j + 1]]
            if cyc[c] and n > 2 and s[n - 1] and s[0]:
                segs.append((n - 1, 0))
            if not segs:
                continue
            op = pc["opacity"]
            hidden = all(op[x] < 1e-3 and op[y] < 1e-3 for x, y in segs)
            touched = True
            if hidden:                                              # show again
                keep = set()
                for j in range(n - 1 + (1 if cyc[c] and n > 2 else 0)):
                    x, y = j, (j + 1) % n
                    if (x, y) not in segs and op[x] < 1e-3 and op[y] < 1e-3 and not helper[x] and not helper[y]:
                        keep |= {x, y}                              # still part of another hidden line
                for x, y in segs:
                    for z in (x, y):
                        if z not in keep:
                            op[z] = 1.0
                result = 'SHOWN'
            else:
                for x, y in segs:
                    op[x] = op[y] = 0.0
                result = 'HIDDEN'
            _fix_helpers(pc, bool(cyc[c]), ctype[c] == 2)
        if touched:
            out = _join_lists(data, per)
            cd.write(d, out)
    ob.data.update_tag()
    return result


class BH_OT_hide_line(bpy.types.Operator):
    bl_idname = "bh.hide_line"
    bl_label = "Hide / Show Line"
    bl_description = ("Two neighbouring points selected: hide the line between them (the fill stays). "
                      "A whole shape selected: its whole line. Again: the line comes back")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        ob = context.active_object
        r = hide_line(ob)
        if r is None:
            self.report({'WARNING'}, "Select two neighbouring points (or a whole shape)")
            return {'CANCELLED'}
        self.report({'INFO'}, "Line hidden" if r == 'HIDDEN' else "Line shown")
        return {'FINISHED'}


def draw_context_menu(self, context):
    if context.mode != 'EDIT_GREASE_PENCIL':
        return
    layout = self.layout
    layout.separator()
    layout.operator_context = 'INVOKE_REGION_WIN'       # the menu runs EXEC: these wait for a click
    layout.operator("bh.hide_line", icon='HIDE_ON')
    layout.operator("bh.point_handles", text="No Handles (corner)", icon='HANDLE_VECTOR').mode = 'NONE'
    layout.operator("bh.point_handles", text="Smooth Handles", icon='HANDLE_AUTO').mode = 'SMOOTH'
    layout.operator("bh.symmetrize", text="Harmony Symmetrize (click a point)", icon='MOD_MIRROR')
    layout.separator()
    layout.operator_context = 'EXEC_REGION_WIN'
    for d, icon, label in (('TOP', 'TRIA_UP_BAR', "Bring to Front"), ('UP', 'TRIA_UP', "Bring Forward"),
                           ('DOWN', 'TRIA_DOWN', "Send Backward"), ('BOTTOM', 'TRIA_DOWN_BAR', "Send to Back")):
        layout.operator("bh.shape_order", text=label, icon=icon).direction = d


# ================================================================ shape library
_lib = {"shapes": None, "error": ""}


def library_path():
    try:
        prefs = bpy.context.preferences.addons[__package__].preferences
        p = bpy.path.abspath(prefs.shapes_file) if prefs.shapes_file else ""
    except (KeyError, AttributeError):
        p = ""
    if p and os.path.isfile(p):
        return p
    return os.path.join(os.path.dirname(__file__), "resources", "shapes.blend")


def load_library(force=False):
    """{name: Drawing with plane coordinates (x, z of the source) in position/handles} from the library file:
    every layer of every Grease Pencil object in it is one shape (named after the layer)."""
    if _lib["shapes"] is not None and not force:
        return _lib["shapes"]
    shapes = {}
    path = library_path()
    _lib["error"] = ""
    if not os.path.isfile(path):
        _lib["error"] = f"No shape library at {path}"
        _lib["shapes"] = shapes
        return shapes
    before = set(bpy.data.libraries)
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.objects = list(src.objects)
    lib = next((l for l in bpy.data.libraries if l not in before), None)
    try:
        for ob in dst.objects:
            if ob is None or ob.type != 'GREASEPENCIL':
                continue
            for L in ob.data.layers:
                fr = next(iter(sorted(L.frames, key=lambda f: f.frame_number)), None)
                d = fr.drawing if fr else None
                if d is None or len(d.curve_offsets) < 2:
                    continue
                data = cd.read(d)
                M = np.array(ob.matrix_world @ L.matrix_local)
                for name in ("position", "handle_left", "handle_right"):
                    arr = data.p(name)
                    if arr is not None:
                        data.set_p(name, cd.to_world(M, arr))
                cd.bake_auto_handles(data)
                for junk in (".selection", ".selection_handle_left", ".selection_handle_right", "bh_helper", "bh_helper_t"):
                    data.point.pop(junk, None)
                    data.curve.pop(junk, None)
                shapes[L.name] = data
    finally:
        if lib is not None:
            try:
                bpy.data.libraries.remove(lib)
            except Exception:
                pass
    _lib["shapes"] = shapes
    return shapes


class BH_OT_reload_shapes(bpy.types.Operator):
    bl_idname = "bh.reload_shapes"
    bl_label = "Reload Shapes"
    bl_description = "Read the shape library file again (after you added or changed shapes in it)"

    def execute(self, context):
        s = load_library(force=True)
        if _lib["error"]:
            self.report({'WARNING'}, _lib["error"])
        else:
            self.report({'INFO'}, f"{len(s)} shapes: " + ", ".join(s))
        return {'FINISHED'}


class VIEW3D_MT_bh_shapes(bpy.types.Menu):
    bl_label = "Shapes"

    def draw(self, context):
        shapes = load_library()
        pie = self.layout.menu_pie() if len(shapes) <= 8 else self.layout.column()
        if not shapes:
            pie.label(text=_lib["error"] or "The shape library is empty", icon='ERROR')
            return
        icons = {"circle": 'MESH_CIRCLE', "square": 'MESH_PLANE', "triangle": 'MESH_CONE', "star": 'SOLO_OFF',
                 "heart": 'FUND'}
        for name in shapes:
            pie.operator("bh.insert_shape", text=name.title(),
                         icon=icons.get(name.lower(), 'MESH_DATA')).shape = name


class BH_OT_shapes_menu(bpy.types.Operator):
    bl_idname = "bh.shapes_menu"
    bl_label = "Shapes"
    bl_description = "Ready shapes (square, triangle, circle, star…): pick one, then drag in the canvas"

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        shapes = load_library()
        if len(shapes) <= 8:
            bpy.ops.wm.call_menu_pie(name="VIEW3D_MT_bh_shapes")
        else:
            bpy.ops.wm.call_menu(name="VIEW3D_MT_bh_shapes")
        return {'FINISHED'}


def _bezier_poly(pos, hl, hr, offs, cyc, ctype, n=10):
    """Polylines (one per curve) through the bezier curves, for the drag preview."""
    out = []
    t = np.linspace(0, 1, n)[:, None]
    for c in range(len(offs) - 1):
        s, e = offs[c], offs[c + 1]
        idx = list(range(s, e))
        segs = list(zip(idx[:-1], idx[1:])) + ([(idx[-1], idx[0])] if cyc[c] and len(idx) > 2 else [])
        pts = []
        for i, j in segs:
            if ctype[c] == 2 and hl is not None:
                p0, p1, p2, p3 = pos[i], hr[i], hl[j], pos[j]
                pts.append(((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3)
            else:
                pts.append(np.array([pos[i], pos[j]]))
        if pts:
            out.append(np.vstack(pts))
    return out


_ins = {"op": None}


def _draw_insert():
    op = _ins["op"]
    ctx = bpy.context
    if op is None or ctx.region is None or ctx.region.as_pointer() != op.region_ptr or op.preview is None:
        return
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    sh.uniform_float("viewportSize", (ctx.region.width, ctx.region.height))
    sh.uniform_float("lineWidth", 2.0)
    sh.uniform_float("color", (0.25, 0.6, 1.0, 1.0))
    for poly in op.preview:
        scr = core.project_points(ctx.region, ctx.region_data, poly)
        scr = scr[~np.isnan(scr).any(1)]
        if len(scr) < 2:
            continue
        b = batch_for_shader(sh, 'LINE_STRIP', {"pos": [(float(x), float(y), 0.0) for x, y in scr]})
        b.draw(sh)
    gpu.state.blend_set('NONE')


def place_shape(context, ob, L, src, f):
    """Add library shape `src` to part L; f maps its source points (Nx3) to world points."""
    fr = L.current_frame()
    if fr is None:
        fr = L.frames.new(context.scene.frame_current)
    d = fr.drawing
    M = cd.world_matrix_np(ob, L)
    new = src.take([(c, range(*src.curve_range(c))) for c in range(src.n_curves)])
    for name in ("position", "handle_left", "handle_right"):
        arr = new.p(name)
        if arr is not None:
            new.set_p(name, cd.to_local(M, f(arr)))
    old = cd.read(d)
    nc0 = old.n_curves
    old.point.pop(".selection", None)
    old.curve.pop(".selection", None)
    out = old.append(new)
    mask = np.zeros(out.n_points, dtype=bool)
    mask[old.n_points:] = True
    _set_selection(out, mask)
    if "fill_id" in out.curve:
        out.c("fill_id")[nc0:] = 0
    cd.write(d, out)
    from .ops import stroke_type_for, apply_shape_settings
    core.style_curves(d, list(range(nc0, nc0 + new.n_curves)), stroke_type_for(ob.active_material),
                      material_index=ob.active_material_index)
    for L2 in ob.data.layers:                              # only the new shape is selected
        for fr2 in L2.frames:
            d2 = fr2.drawing
            if d2 is None or d2 == d:
                continue
            a = d2.attributes.get(".selection")
            if a is None and len(d2.curve_offsets) > 1:
                a = d2.attributes.new(".selection", 'BOOLEAN', 'POINT')
            if a is not None:
                a.data.foreach_set("value", np.zeros(len(a.data), dtype=bool))
    ob.data.update_tag()
    apply_shape_settings(context, smooth=False)
    return nc0, new.n_curves


class BH_OT_insert_shape(bpy.types.Operator):
    bl_idname = "bh.insert_shape"
    bl_label = "Insert Shape"
    bl_description = "Drag in the canvas to place the shape (Shift: keep its proportions · Alt: from the centre)"
    bl_options = {'REGISTER', 'UNDO'}
    shape: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        self.src = load_library().get(self.shape)
        ob = context.active_object
        L = ob.data.layers.active if ob else None
        if self.src is None or L is None:
            self.report({'WARNING'}, "No such shape / no part selected")
            return {'CANCELLED'}
        if L.lock or core.hidden(L):
            self.report({'WARNING'}, f"'{L.name}' is locked or hidden")
            return {'CANCELLED'}
        area = context.area if context.area and context.area.type == 'VIEW_3D' else next(
            (a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
        if area is None:
            return {'CANCELLED'}
        self.ob, self.layer = ob, L
        self.area = area
        self.region = next(r for r in area.regions if r.type == 'WINDOW')
        self.region_ptr = self.region.as_pointer()
        self.rv3d = area.spaces.active.region_3d
        pos = self.src.p("position")
        self.u = pos[:, 0]
        self.v = pos[:, 2]
        self.box = (self.u.min(), self.u.max(), self.v.min(), self.v.max())
        self.start = None
        self.preview = None
        _ins["op"] = self
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_insert, (), 'WINDOW', 'POST_PIXEL')
        area.header_text_set(f"{self.shape}: drag to place   ·   Shift: keep proportions   ·   Alt: from the centre"
                             f"   ·   Esc: cancel")
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _plane(self, event):
        mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        o = self.ob.matrix_world.translation
        w = core.mouse_on_plane(self.region, self.rv3d, (mx, my), o, core.plane_normal(self.ob))
        X = (self.ob.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
        Z = (self.ob.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized()
        return np.array(((w - o).dot(X), (w - o).dot(Z))), (np.array(o), np.array(X), np.array(Z))

    def _map(self, event):
        """Function: shape points (world Nx3, source plane x/z) -> target world points, for the current drag."""
        cur, (o, X, Z) = self._plane(event)
        s = self.start
        u0, u1, v0, v1 = self.box
        w, h = max(u1 - u0, 1e-6), max(v1 - v0, 1e-6)
        du, dv = cur[0] - s[0], cur[1] - s[1]
        if event.shift:                                   # keep proportions
            k = max(abs(du) / w, abs(dv) / h)
            du = np.copysign(k * w, du if du else 1.0)
            dv = np.copysign(k * h, dv if dv else 1.0)
        if event.alt:                                     # from the centre
            lo_u, hi_u = s[0] - abs(du), s[0] + abs(du)
            lo_v, hi_v = s[1] - abs(dv), s[1] + abs(dv)
        else:
            lo_u, hi_u = sorted((s[0], s[0] + du))
            lo_v, hi_v = sorted((s[1], s[1] + dv))
        su, sv = (hi_u - lo_u) / w, (hi_v - lo_v) / h

        def f(p):
            uu = lo_u + (p[:, 0] - u0) * su
            vv = lo_v + (p[:, 2] - v0) * sv
            return o + uu[:, None] * X + vv[:, None] * Z
        return f, (hi_u - lo_u) > 1e-5 and (hi_v - lo_v) > 1e-5

    def _update(self, event):
        f, ok = self._map(event)
        src = self.src
        pos = f(src.p("position"))
        hl = f(src.p("handle_left")) if src.p("handle_left") is not None else None
        hr = f(src.p("handle_right")) if src.p("handle_right") is not None else None
        self.preview = _bezier_poly(pos, hl, hr, src.offs, src.c("cyclic", False, 'BOOLEAN'),
                                    src.c("curve_type", 0, 'INT8'))
        return f, ok

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        _ins["op"] = None
        self.area.header_text_set(None)
        context.window.cursor_modal_restore()
        self.area.tag_redraw()

    def _place(self, context, f):
        with context.temp_override(area=self.area, region=self.region):
            place_shape(context, self.ob, self.layer, self.src, f)

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and self.start is None:
            self.start, _ = self._plane(event)
            self._update(event)
            self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_ALT', 'RIGHT_ALT'} and self.start is not None:
            self._update(event)
            self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.start is not None:
            f, ok = self._update(event)
            self._end(context)
            if not ok:
                return {'CANCELLED'}
            self._place(context, f)
            return {'FINISHED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# ================================================================ shape / part order
def reorder_curves(d, direction):
    """Selected shapes one step forward / back (later curves are drawn on top), or to the front / back."""
    data = cd.read(d)
    sel = _sel_points(data)
    nc = data.n_curves
    picked = [bool(sel[data.offs[c]:data.offs[c + 1]].any()) for c in range(nc)]
    if not any(picked):
        return 0
    order = list(range(nc))
    if direction == 'TOP':
        order = [c for c in order if not picked[c]] + [c for c in order if picked[c]]
    elif direction == 'BOTTOM':
        order = [c for c in order if picked[c]] + [c for c in order if not picked[c]]
    elif direction == 'UP':
        for i in range(nc - 2, -1, -1):
            if picked[order[i]] and not picked[order[i + 1]]:
                order[i], order[i + 1] = order[i + 1], order[i]
    else:
        for i in range(1, nc):
            if picked[order[i]] and not picked[order[i - 1]]:
                order[i], order[i - 1] = order[i - 1], order[i]
    if order == list(range(nc)):
        return 0
    cd.write(d, data.take([(c, range(*data.curve_range(c))) for c in order]))
    return 1


class BH_OT_shape_order(bpy.types.Operator):
    bl_idname = "bh.shape_order"
    bl_label = "Shape Order"
    bl_description = ("Shape: the selected shapes forward / back (Shift: to the front / back). "
                      "Draw / Animate: the whole part")
    bl_options = {'REGISTER', 'UNDO'}
    direction: bpy.props.EnumProperty(items=(('UP', "Forward", ""), ('DOWN', "Back", ""),
                                             ('TOP', "To Front", ""), ('BOTTOM', "To Back", "")))

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        if context.mode == 'EDIT_GREASE_PENCIL':
            moved = 0
            from . import depth
            for L, d in _editable(ob):
                m = reorder_curves(d, self.direction)
                moved += m
                if m and depth.is_on(ob):
                    depth.refresh_layer(ob, L)
            if not moved:
                self.report({'INFO'}, "Select the shapes to move forward / back")
                return {'CANCELLED'}
            ob.data.update_tag()
            _redraw(context)
            return {'FINISHED'}
        L = ob.data.layers.active
        if L is None:
            return {'CANCELLED'}
        from . import depth
        if depth.is_on(ob):
            depth.nudge(ob, L, self.direction)
            _redraw(context)
            return {'FINISHED'}
        names = [x.name for x in ob.data.layers]
        steps = {'UP': 1, 'DOWN': 1, 'TOP': len(names), 'BOTTOM': len(names)}[self.direction]
        way = 'UP' if self.direction in {'UP', 'TOP'} else 'DOWN'
        for _ in range(steps):
            i = [x.name for x in ob.data.layers].index(L.name)
            if (way == 'UP' and i == len(names) - 1) or (way == 'DOWN' and i == 0):
                break
            ob.data.layers.move(L, way)
        from . import depth
        if depth.is_on(ob):
            depth.refresh(ob)
        _redraw(context)
        return {'FINISHED'}


def _redraw_all(self, context):
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            a.tag_redraw()


class BH_AddonPrefs(bpy.types.AddonPreferences):
    bl_idname = __package__
    shapes_file: bpy.props.StringProperty(
        name="Shape Library", subtype='FILE_PATH', default="",
        description="A .blend file whose Grease Pencil layers are the ready shapes of the S menu "
                    "(empty: the library that comes with the add-on)")

    ui_mode: bpy.props.EnumProperty(
        name="Interface", default='HARMONY',
        items=[('HARMONY', "harmony", "The Harmony top bar: rooms Draw · Rig · 3D"),
               ('BLENDER', "blender", "Blender's normal top bar and menus")],
        update=lambda self, ctx: __import__(__package__ + ".shell", fromlist=["x"]).on_ui_mode())
    saved_theme: bpy.props.StringProperty(default="", options={'HIDDEN'},
                                          description="Your own theme colours while harmony mode shows the studio palette")
    saved_splash: bpy.props.IntProperty(default=-1, options={'HIDDEN'},
                                        description="Blender's splash setting from before harmony mode (-1: none)")
    harmony_timeline: bpy.props.BoolProperty(
        name="Harmony Timeline", default=True, update=_redraw_all,
        description="Draw and Rig rooms: our own timeline (folders, each peg on the row above its drawings, "
                    "exposures). Off: Blender's own sheet with the layer opacity sliders")
    show_start: bpy.props.BoolProperty(name="Start Screen", default=True,
                                       description="Harmony mode: show the Blender Harmony start screen when Blender opens")
    saved_overlap: bpy.props.IntProperty(
        default=-1, options={'HIDDEN'},
        description="Blender's Region Overlap setting from before harmony mode docked the panels (-1: none)")

    show_tips: bpy.props.BoolProperty(
        name="Show Tips", default=True,
        description="Show the how-to lines in the panels (keys, clicks…). Turn off once you know them",
        update=_redraw_all)
    paper_color: bpy.props.FloatVectorProperty(
        name="Paper", subtype='COLOR', size=3, min=0, max=1, default=(1.0, 1.0, 1.0),
        update=lambda self, ctx: __import__(__package__ + ".view2d", fromlist=["x"]).paper_changed(),
        description="Draw and Rig: the colour of the page inside the camera frame")
    frame_dim: bpy.props.FloatProperty(
        name="Frame Dim", default=0.6, min=0.0, max=1.0, subtype='FACTOR',
        description="Draw and Rig: how dark everything outside the camera frame is (0 = not at all)",
        update=_redraw_all)

    fav_brushes: bpy.props.StringProperty(
        name="Favourite Brushes", default="Pencil;Ink Pen;Marker Bold",
        description="The brush tiles at the top of the Brush section (star them in All brushes)")

    def draw(self, context):
        self.layout.row().prop(self, "ui_mode", expand=True)
        r = self.layout.row()
        r.prop(self, "show_tips")
        r.prop(self, "show_start")
        r.prop(self, "frame_dim", slider=True)
        r.prop(self, "paper_color", text="")
        r = self.layout.row(align=True)
        r.prop(self, "shapes_file")
        r.operator("bh.reload_shapes", text="", icon='FILE_REFRESH')


classes = (BH_OT_symmetrize, BH_OT_hide_line, BH_OT_reload_shapes, VIEW3D_MT_bh_shapes, BH_OT_shapes_menu,
           BH_OT_insert_shape, BH_OT_shape_order, BH_AddonPrefs)


def draw_order_header(self, context):
    """Q / Shape mode: the selected shapes' stacking order inside their layer, in the top bar (like vector apps)"""
    if context.mode != 'EDIT_GREASE_PENCIL' or core.get_character(context) is None:
        return
    r = self.layout.row(align=True)
    r.label(text="Order")
    for d, icon, tip in (('TOP', 'TRIA_UP_BAR', "To Front"), ('UP', 'TRIA_UP', "Forward"),
                         ('DOWN', 'TRIA_DOWN', "Back"), ('BOTTOM', 'TRIA_DOWN_BAR', "To Back")):
        r.operator("bh.shape_order", text="", icon=icon).direction = d


def register():
    bpy.types.VIEW3D_MT_greasepencil_edit_context_menu.append(draw_context_menu)
    bpy.types.VIEW3D_HT_header.append(draw_order_header)


def unregister():
    try:
        bpy.types.VIEW3D_MT_greasepencil_edit_context_menu.remove(draw_context_menu)
    except Exception:
        pass
    try:
        bpy.types.VIEW3D_HT_header.remove(draw_order_header)
    except Exception:
        pass
    _lib["shapes"] = None
