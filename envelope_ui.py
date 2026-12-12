"""Deformers in the canvas, like Moho's mesh deform / Toon Boom's deformers.

Animate
* a part with a deformer shows it as thin green lines and points when you select the part (no fill)
* click a point (or Tab) = you are in the deformer; drag points (the selected ones move together, a key is set);
  Shift+click adds / removes; R / S turn / scale; box / lasso on empty space
* Esc, Tab again or a click on the part = back to the peg

Edit Deformer (node button / panel)
* Shape mode on the deformer's own layer: the Pen draws straight lines (locked to Poly). Draw the outline and
  close it; then every click inside it is an inner point. Thin blue lines, see-through blue fill, and the
  triangles it will bend with.
* Test = take this mesh and try it in Animate (drags there are not kept) · Accept = take it · Cancel
* a deformer with keys asks first: its keys are deleted to change its shape
"""
import math
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix
from . import core, envelope as env

PX = 10
COL_LOOP = (0.25, 0.85, 0.45, 0.9)
COL_FOLD = (1.0, 0.18, 0.15, 1.0)          # (round 2) an outline piece that folds over
COL_LOOP_DIM = (0.25, 0.85, 0.45, 0.35)
COL_PT = (0.25, 0.85, 0.45, 1.0)
COL_SEL = (1.0, 0.6, 0.15, 1.0)
COL_EDIT = (0.25, 0.55, 1.0, 0.85)

_st = {"env": None, "sel": set()}
_band = {"pts": None, "lasso": False, "region": None}
_edit = {"snap": None, "switching": False, "count": None}


# ================================================================ state
def focus(context):
    """The deformer you are in (or None)."""
    e = bpy.data.objects.get(_st["env"] or "")
    if e is None or not env.is_envelope(e) or not _st["sel"]:
        return None
    return e


def clear(context=None):
    had = bool(_st["sel"])
    _st["env"], _st["sel"] = None, set()
    if had and context is not None:
        _gizmos(context)


def _gizmos(context):
    from .ops import set_view_gizmos
    from .tool import tool_active
    if context.mode == 'OBJECT' and tool_active(context) and not getattr(context.scene, "bh_pivot_edit", False):
        set_view_gizmos(context, not (_st["sel"] or _st.get("hover") or _st.get("smart") or testing(context)))


def hover(context, ob, region, rv3d, mouse):
    """Animate: the peg's gizmo would catch a click meant for a deformer point under it: it steps aside."""
    over = hit(context, ob, region, rv3d, mouse) is not None
    if over != bool(_st.get("hover")):
        _st["hover"] = over
        _gizmos(context)


def smart_hover(context, on):
    """a Smart Action controller under the mouse: the peg's gizmo steps aside (it would take the drag)"""
    if bool(on) != bool(_st.get("smart")):
        _st["smart"] = bool(on)
        _gizmos(context)


def enter(context, e, indices):
    _st["env"], _st["sel"] = e.name, set(indices)
    _gizmos(context)


def editing(context):
    """The deformer whose mesh is being edited (or None)."""
    e = bpy.data.objects.get(getattr(context.scene, "bh_def_edit", "") or "")
    return e if e is not None and env.is_envelope(e) else None


def testing(context):
    e = bpy.data.objects.get(getattr(context.scene, "bh_def_test", "") or "")
    return e if e is not None and env.is_envelope(e) else None


def visible(context, ob):
    """Deformers drawn in the canvas now (Animate / selected node / its row picked / testing)."""
    from .tool import tool_active
    from . import nodes
    out = []
    if getattr(context.scene, "bh_show_masks", False):
        out = list(env.envelopes(ob))
    t = nodes.tree_for(ob, create=False)
    act = t.nodes.active if t is not None else None
    if act is not None and act.select and act.bl_idname == "BH_EnvelopeNode":
        e = bpy.data.objects.get(act.get("bh_env", ""))
        if e is not None and e not in out:
            out.append(e)
    if context.mode == 'OBJECT' and tool_active(context):
        L = core.active_layer(ob)
        e = env.deformer_of_layer(ob, L)
        if e is None and context.scene.bh_part_selected:
            e = env.envelope_of(ob, L)
        if e is not None and e not in out:
            out.append(e)
        peg = core.selected_peg(context, ob) if context.scene.bh_part_selected else None
        if peg is not None:                      # (alpha 4.2) a peg shows EVERY deformer that hangs on it
            for e2 in env.envelopes(ob):
                if e2 in out:
                    continue
                D2 = env.layer_of(ob, e2)
                on_peg = D2 is not None and core.layer_peg(D2) == peg
                if not on_peg:
                    on_peg = any(ob.data.layers.get(n) is not None and core.layer_peg(ob.data.layers[n]) == peg
                                 for n in env.env_layers(e2))
                if on_peg:
                    out.append(e2)
    for f in (focus(context), testing(context)):
        if f is not None and f not in out:
            out.append(f)
    ed = editing(context)
    return [e for e in out if not env.is_empty(e) and e != ed]


def _screen(region, rv3d, M, v):
    s = core.to_screen(region, rv3d, M @ v)
    return None if s is None else (s.x, s.y)


def hit(context, ob, region, rv3d, mouse):
    """(deformer, 'POINT', index) under the mouse."""
    best, bd = None, PX * PX
    for e in visible(context, ob):
        M = e.matrix_world
        H = set(env.handles(e)) if env.drive_kind(e) else None
        for i, co in enumerate(_shown(e)):
            if H is not None and i not in H:
                continue                            # (Puppet / Bones: only the pins / joints are grabbed)
            s = _screen(region, rv3d, M, co)
            if s is None:
                continue
            d = (s[0] - mouse[0]) ** 2 + (s[1] - mouse[1]) ** 2
            if d < bd:
                best, bd = (e, 'POINT', i), d
    return best


# ================================================================ drawing
def _draw_band(region, line):
    pts = _band["pts"]
    if not pts or len(pts) < 2 or region.as_pointer() != _band["region"]:
        return
    if _band["lasso"]:
        seq = list(pts) + [pts[0]]
    else:
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        seq = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    line.uniform_float("viewportSize", (region.width, region.height))
    line.uniform_float("lineWidth", 1.2)
    line.uniform_float("color", (1, 1, 1, 0.8))
    batch_for_shader(line, 'LINE_STRIP', {"pos": [(x, y, 0.0) for x, y in seq]}).draw(line)


def _square(sh, c, r, col):
    x, y = c
    b = batch_for_shader(sh, 'TRIS', {"pos": [(x - r, y - r), (x + r, y - r), (x + r, y + r),
                                              (x - r, y - r), (x + r, y + r), (x - r, y + r)]})
    sh.uniform_float("color", col)
    b.draw(sh)


def _disc(sh, c, r, col, n=12):
    x, y = c
    pts = []
    for k in range(n):
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        pts += [(x, y), (x + r * math.cos(a0), y + r * math.sin(a0)), (x + r * math.cos(a1), y + r * math.sin(a1))]
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'TRIS', {"pos": pts}).draw(sh)


def _banner(text, col=(1, 1, 1, 0.9)):
    import blf
    blf.size(0, 13)
    blf.color(0, *col)
    blf.position(0, 20, 40, 0)
    blf.draw(0, text)


BOX_PAD, KNOB_UP = 12.0, 26.0


def box_of(e, scr):
    """the transform box around the picked points of deformer e (2 or more): (x0, y0, x1, y1), knob"""
    sel = _st["sel"] if _st["env"] == e.name else set()
    pts = [scr[i] for i in sel if i < len(scr) and scr[i] is not None]
    if len(pts) < 2:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs) - BOX_PAD, max(xs) + BOX_PAD, min(ys) - BOX_PAD, max(ys) + BOX_PAD
    return (x0, y0, x1, y1), ((x0 + x1) / 2, y1 + KNOB_UP)


def box_hit(context, ob, region, rv3d, mouse):
    """'SCALE' on a corner of the transform box, 'ROTATE' on its knob, else None"""
    e = bpy.data.objects.get(_st["env"] or "") if _st.get("env") else None
    if e is None or not env.is_envelope(e) or len(_st["sel"]) < 2:
        return None
    M = e.matrix_world
    scr = [_screen(region, rv3d, M, co) for co in _shown(e)]
    bx = box_of(e, scr)
    if bx is None:
        return None
    (x0, y0, x1, y1), knob = bx
    mx, my = mouse
    if (mx - knob[0]) ** 2 + (my - knob[1]) ** 2 <= 9 ** 2:
        return 'ROTATE'
    if any((mx - cx) ** 2 + (my - cy) ** 2 <= 8 ** 2 for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
        return 'SCALE'
    return None


COL_HANDLE = (1.0, 0.62, 0.25, 1.0)


def _handle_list(e):
    """the picked outline points' handles: [(point, 'L'/'R', deformer-space position)]"""
    if _st["env"] != e.name:
        return []
    kind = env.drive_kind(e)
    off = env.ride_shown(e)
    if off is not None:                                 # a rider: its handles turn with the parent there too
        ob = bpy.data.objects.get(e.get("bh_character", ""))
        lv = env.live_array(e)
        Js = {}

        def sh(i, p):
            if i not in Js:
                Js[i] = env.ride_jacobian(ob, e, lv[i]) if ob is not None else None
            J = Js[i] if Js[i] is not None else np.eye(3)
            return lv[i] + off[i] + J @ (np.asarray(p, float) - lv[i])
    else:
        def sh(i, p):
            return p
    if kind == 'PUPPET':                                # a picked pin: its handle (turn / scale around it)
        H = set(env.handles(e))
        return [(i, 'L', sh(i, env.pin_handle(e, i))) for i in sorted(_st["sel"]) if i in H]
    if kind == 'BONES' and env.bone_mode(e) == 'REGION':   # (12-05) a picked joint: its bone's region edge
        out = []
        for i in sorted(_st["sel"]):
            p = env.bone_rad_dot(e, i)
            if p is not None:
                out.append((i, 'RAD', sh(i, p)))
        return out
    if kind or not env.is_dense(e):
        return []
    out = []
    for i in sorted(_st["sel"]):
        hp = env.handle_points(e, i)
        if hp is not None:
            out += [(i, 'L', sh(i, hp[0])), (i, 'R', sh(i, hp[1]))]
    return out


def handle_hit(context, ob, region, rv3d, mouse):
    """(deformer, point, side) of the edge handle under the mouse"""
    best, bd = None, PX * PX
    for e in visible(context, ob):
        M = e.matrix_world
        for i, side, p in _handle_list(e):
            s_ = _screen(region, rv3d, M, Vector(p))
            if s_ is None:
                continue
            d = (s_[0] - mouse[0]) ** 2 + (s_[1] - mouse[1]) ** 2
            if d < bd:
                best, bd = (e, i, side), d
    return best


def draw(context, ob, region, rv3d, line):
    _draw_band(region, line)
    flat = gpu.shader.from_builtin('UNIFORM_COLOR')
    line.uniform_float("viewportSize", (region.width, region.height))
    ed = editing(context)
    if ed is not None:
        _draw_edit(context, ob, ed, region, rv3d, line)
    es = visible(context, ob)
    for e in es:
        M = e.matrix_world
        scr = [_screen(region, rv3d, M, co) for co in _shown(e)]
        if env.drive_kind(e) and ed is None:
            _draw_driven(e, scr, flat, line, region, rv3d, M)
            continue
        inside = _st["env"] == e.name and _st["sel"] and context.mode == 'OBJECT'   # (12-12: the banner stayed on in Draw)
        col = COL_LOOP if inside or len(es) == 1 else COL_LOOP_DIM
        nc = env.outline_count(e)
        oe = env.outline_edges(e)
        seg_o, seg_i = [], []
        curved = env.is_dense(e) and not env.drive_kind(e)
        for i, j in env.edges(e):
            if scr[i] is None or scr[j] is None:
                continue
            outline = (i, j) in oe
            if curved and outline:
                continue                                # (drawn below as the Bezier curve it is)
            if curved and i < nc and j < nc:
                continue                                # (the field isn't triangles: no inner mesh lines)
            (seg_o if outline else seg_i).extend([(*scr[i], 0.0), (*scr[j], 0.0)])
        if curved:                                      # (12-05) the outline as the curve the drawing follows
            for loop in env.outline_curve(e, [v[:] for v in _shown(e)]):
                ps = [_screen(region, rv3d, M, Vector(p)) for p in loop]
                ps = [p for p in ps if p is not None]
                for a_, b_ in zip(ps, ps[1:] + ps[:1]):
                    seg_o.extend([(*a_, 0.0), (*b_, 0.0)])
        seg_f = []
        if curved:                                      # (round 2) a piece that folds over: red
            try:
                pts_ = [v[:] for v in _shown(e)]
                for a_, b_ in env.folded_pieces(e, pts_):
                    ps = [_screen(region, rv3d, M, Vector(p)) for p in env.piece_curve(e, a_, b_, pts_)]
                    ps = [p for p in ps if p is not None]
                    for u_, w_ in zip(ps, ps[1:]):
                        seg_f.extend([(*u_, 0.0), (*w_, 0.0)])
            except Exception:                           # noqa: BLE001 - only a warning colour
                seg_f = []
        if seg_i:
            line.uniform_float("lineWidth", 1.0)
            line.uniform_float("color", (col[0], col[1], col[2], col[3] * 0.55))
            batch_for_shader(line, 'LINES', {"pos": seg_i}).draw(line)
        if seg_o:
            line.uniform_float("lineWidth", 1.8 if inside else 1.3)
            line.uniform_float("color", col)
            batch_for_shader(line, 'LINES', {"pos": seg_o}).draw(line)
        if seg_f:
            line.uniform_float("lineWidth", 3.0)
            line.uniform_float("color", COL_FOLD)
            batch_for_shader(line, 'LINES', {"pos": seg_f}).draw(line)
        sel = _st["sel"] if _st["env"] == e.name else set()
        for i, s in enumerate(scr):
            if s is None:
                continue
            c = COL_SEL if i in sel else COL_PT
            if i < nc:
                _square(flat, s, 5.0, (0, 0, 0, 0.9))
                _square(flat, s, 3.6, c)
            else:
                _disc(flat, s, 5.2, (0, 0, 0, 0.9))
                _disc(flat, s, 3.8, c)
        hl_ = _handle_list(e)                           # a picked outline point: its two edge handles
        if hl_:
            segs = []
            for i, _side, p in hl_:
                hs = _screen(region, rv3d, M, Vector(p))
                if hs is not None and scr[i] is not None:
                    segs += [(*scr[i], 0.0), (*hs, 0.0)]
            if segs:
                line.uniform_float("lineWidth", 1.2)
                line.uniform_float("color", COL_HANDLE)
                batch_for_shader(line, 'LINES', {"pos": segs}).draw(line)
            for _i, _side, p in hl_:
                hs = _screen(region, rv3d, M, Vector(p))
                if hs is not None:
                    _disc(flat, hs, 4.6, (0, 0, 0, 0.9))
                    _disc(flat, hs, 3.2, COL_HANDLE)
        bx = box_of(e, scr) if inside else None
        if bx is not None:                              # the transform box: corners scale, the knob turns
            (x0, y0, x1, y1), knob = bx
            line.uniform_float("lineWidth", 1.2)
            line.uniform_float("color", (1, 1, 1, 0.55))
            batch_for_shader(line, 'LINES', {"pos": [(x0, y0, 0), (x1, y0, 0), (x1, y0, 0), (x1, y1, 0), (x1, y1, 0),
                                                     (x0, y1, 0), (x0, y1, 0), (x0, y0, 0),
                                                     ((x0 + x1) / 2, y1, 0), (knob[0], knob[1], 0)]}).draw(line)
            for c_ in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                _square(flat, c_, 5.0, (0, 0, 0, 0.9))
                _square(flat, c_, 3.6, (1, 1, 1, 1))
            _disc(flat, knob, 6.0, (0, 0, 0, 0.9))
            _disc(flat, knob, 4.5, COL_SEL)
        if inside:
            _banner(f"Deformer · {_label(ob, e)}   ·   "
                    "Esc / Tab: back to the peg", COL_LOOP)
    te = testing(context)
    if te is not None and ed is None:
        _banner(f"Testing deformer '{_label(ob, te)}': drag its points (not kept)   ·   End Test / Esc: back to its "
                "shape   ·   Done: stay in Animate   (tool bar, top)", (0.55, 0.8, 1.0, 1.0))


COL_BONE = (0.71, 0.55, 1.0, 1.0)


def _draw_driven(e, scr, flat, line, region=None, rv3d=None, M=None):
    """Puppet: the outline faint + its pins (+ a picked pin's handle) · Bones: the bones + their joints (+ their
    regions, a picked joint's region edge dot, its heat map)"""
    sel = _st["sel"] if _st["env"] == e.name else set()
    if region is not None and env.drive_kind(e) == 'BONES' and env.bone_mode(e) == 'CURVE':   # (12-05) its curve
        H_, par_ = env.handles(e), env.handle_parents(e)
        pts_ = env.live(e)
        y_ = float(pts_[H_[0]].co[1]) if H_ else 0.0
        for ch in env._chains(par_):
            C = env._spine([np.array(pts_[H_[k]].co[:])[[0, 2]] for k in ch])
            ps = [_screen(region, rv3d, M, Vector((x, y_, z))) for x, z in C]
            ps = [p for p in ps if p is not None]
            segs = []
            for p0, p1 in zip(ps[:-1], ps[1:]):
                segs.extend([(*p0, 0.0), (*p1, 0.0)])
            if segs:
                line.uniform_float("lineWidth", 2.0)
                line.uniform_float("color", (1.0, 0.62, 0.25, 0.9))
                batch_for_shader(line, 'LINES', {"pos": segs}).draw(line)
    if region is not None and env.drive_kind(e) == 'BONES' and env.bone_mode(e) == 'REGION':
        H_, par_ = env.handles(e), env.handle_parents(e)
        pts_ = env.live(e)
        from .harmony_tools import capsule
        for k, h in enumerate(H_):
            if par_[k] < 0:
                continue
            r = env.bone_rad(e, k)
            a = np.array(pts_[H_[par_[k]]].co[:])
            b = np.array(pts_[h].co[:])
            C = capsule(a[[0, 2]], b[[0, 2]], r)
            ps = [_screen(region, rv3d, M, Vector((x, a[1], z))) for x, z in C]
            ps = [p for p in ps if p is not None]
            mine = h in sel
            segs = []
            for p0, p1 in zip(ps, ps[1:] + ps[:1]):
                segs.extend([(*p0, 0.0), (*p1, 0.0)])
            if segs:
                line.uniform_float("lineWidth", 1.6 if mine else 1.0)
                line.uniform_float("color", (COL_BONE[0], COL_BONE[1], COL_BONE[2], 0.85 if mine else 0.28))
                batch_for_shader(line, 'LINES', {"pos": segs}).draw(line)
        if getattr(bpy.context.scene, "bh_st_heat", False) and len(sel) == 1:
            _heat_driven(e, next(iter(sel)), region, rv3d, M)
    if region is not None:                              # a picked pin's / joint's handle
        for i, _side, p in _handle_list(e):
            hs = _screen(region, rv3d, M, Vector(p))
            if hs is None or scr[i] is None:
                continue
            line.uniform_float("lineWidth", 1.2)
            line.uniform_float("color", COL_HANDLE)
            batch_for_shader(line, 'LINES', {"pos": [(*scr[i], 0.0), (*hs, 0.0)]}).draw(line)
            _disc(flat, hs, 4.6, (0, 0, 0, 0.9))
            _disc(flat, hs, 3.2, COL_HANDLE)
    seg = []
    oe = env.outline_edges(e)
    for i, j in oe:
        if scr[i] is not None and scr[j] is not None:
            seg.extend([(*scr[i], 0.0), (*scr[j], 0.0)])
    if seg:
        line.uniform_float("lineWidth", 1.0)
        line.uniform_float("color", (COL_LOOP[0], COL_LOOP[1], COL_LOOP[2], 0.3))
        batch_for_shader(line, 'LINES', {"pos": seg}).draw(line)
    H = env.handles(e)
    if env.drive_kind(e) == 'BONES':
        par = env.handle_parents(e)
        bones = []
        for k, h in enumerate(H):
            if par[k] >= 0 and scr[h] is not None and scr[H[par[k]]] is not None:
                bones.extend([(*scr[H[par[k]]], 0.0), (*scr[h], 0.0)])
        if bones:
            line.uniform_float("lineWidth", 3.0)
            line.uniform_float("color", COL_BONE)
            batch_for_shader(line, 'LINES', {"pos": bones}).draw(line)
    for h in H:
        if scr[h] is None:
            continue
        c = COL_SEL if h in sel else (COL_BONE if env.drive_kind(e) == 'BONES' else COL_PT)
        _disc(flat, scr[h], 7.0, (0, 0, 0, 0.9))
        _disc(flat, scr[h], 5.2, c)


def _heat_driven(e, i, region, rv3d, M):
    """(12-05) Bones: how much the picked joint's bone pulls each mesh point (red = all, blue = nothing)"""
    H, par = env.handles(e), env.handle_parents(e)
    if i not in H:
        return
    k = H.index(i)
    if par[k] < 0:
        return
    R = env.rest_array(e)
    J = R[H][:, [0, 2]]
    bones = [(par[j], j) for j in range(len(H)) if par[j] >= 0]
    b = [j for _p, j in bones].index(k)
    W = env.bone_weights(R[:, [0, 2]], J, bones, e.get("bh_blend", 0.3) if not hasattr(e.get("bh_blend", 0.3), "__len__")
                         else [float(x) for x in e.get("bh_blend")], env.bone_mode(e), env.bone_radius_list(e))[:, b]
    pts = env.live(e)
    pos, cols = [], []
    for bp, w in zip(pts, W):
        s_ = _screen(region, rv3d, M, bp.co)
        if s_ is None:
            continue
        pos.append((*s_, 0.0))
        cols.append((float(w), 0.25 + 0.3 * (1 - abs(2 * float(w) - 1)), float(1 - w), 0.9))
    if pos:
        sh = gpu.shader.from_builtin('FLAT_COLOR')
        gpu.state.point_size_set(6.0)
        batch_for_shader(sh, 'POINTS', {"pos": pos, "color": cols}).draw(sh)
        gpu.state.point_size_set(1.0)


def _label(ob, e):
    L = env.layer_of(ob, e)
    return L.name if L is not None else e.name


def _draw_edit(context, ob, e, region, rv3d, line):
    """Edit Deformer: the triangles the mesh will bend with (thin blue)."""
    D = env.layer_of(ob, e)
    fr = env.first_frame(D) if D is not None else None
    if fr is None:
        return
    P, nc, msg = env.read_mesh(fr.drawing)
    M = core.layer_world_matrix(ob, D)
    if P is not None and len(P) <= env.DENSE_MAX:
        msg = msg or f"{len(P)} points · the drawing follows the curve itself (drag with the Pen = handles)"
    elif P is not None:
        T = env.triangulate(P, nc)
        if T is not None:
            scr = [_screen(region, rv3d, M, Vector(p)) for p in P]
            segs = []
            seen = set()
            for a, b, c in T.tolist():
                for i, j in ((a, b), (b, c), (c, a)):
                    k = (min(i, j), max(i, j))
                    if k in seen or scr[i] is None or scr[j] is None:
                        continue
                    seen.add(k)
                    segs += [(*scr[i], 0.0), (*scr[j], 0.0)]
            if segs:
                line.uniform_float("lineWidth", 1.0)
                line.uniform_float("color", COL_EDIT)
                batch_for_shader(line, 'LINES', {"pos": segs}).draw(line)
            if not msg:
                msg = f"{len(P)} points · {len(T)} triangles"
        else:
            msg = env.mesh_message(P, nc)
    _banner(f"Edit Deformer '{_label(ob, e)}':  Pen = outline (click the first point to close) · click inside = "
            f"inner point · outside = another outline (own island)   ·   {msg}   ·   Test / Accept / Cancel: tool bar",
            (0.55, 0.75, 1.0, 1.0))


# ================================================================ moving points (Animate)
def _snapshot(e):
    return [bp.co.copy() for bp in env.live(e)]


def _shown(e):
    """the deformer's points where they show (a rider: + its parent's bend)"""
    bps = env.live(e)
    off = env.ride_shown(e)
    if off is None:
        return [bp.co.copy() for bp in bps]
    return [bp.co + Vector(o) for bp, o in zip(bps, off)]


def _ride_refresh(ob):
    """deformers riding on the one you move follow it now (not only on the next frame)"""
    if ob is not None and env.has_riders(ob):
        from . import smart
        smart.apply(ob)


def _restore(e, snap):
    for bp, co in zip(env.live(e), snap):
        bp.co = co
    b = _st.get("bend_snap")
    if b is not None and b[0] == e.name:
        env.set_bends(e, b[1], b[2])


def _done(context, ob, e):
    """Drag / turn / scale finished: a key (unless this is a test)."""
    if testing(context) == e:
        pass
    else:
        env.key_current(context, ob, e)
    e.data.update_tag()
    ob.data.update_tag()
    _ride_refresh(ob)


class BH_OT_env_drag(bpy.types.Operator):
    bl_idname = "bh.env_drag"
    bl_label = "Move Deformer Point"
    bl_description = "Drag a deformer point (the selected ones move together). Shift+click: add to selection"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        region, rv3d = context.region, context.region_data
        if ob is None or region is None or rv3d is None or region.type != 'WINDOW':
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        bh_ = box_hit(context, ob, region, rv3d, mouse) if not event.shift else None
        if bh_ is not None:                             # the transform box: drag a corner / the knob
            bpy.ops.bh.env_transform('INVOKE_DEFAULT', mode=bh_, drag=True)
            return {'FINISHED'}
        hh = handle_hit(context, ob, region, rv3d, mouse) if not event.shift else None
        if hh is not None and hh[2] == 'RAD':           # (12-05) a bone's region edge: its radius
            e, i, side = hh
            self.ob, self.e, self.kind, self.i, self.side = ob, e, 'RAD', i, side
            self.region, self.rv3d = region, rv3d
            self.snap = _snapshot(e)
            self.rad0 = list(e.get("bh_radius", [])) if "bh_radius" in e else None
            self.M3inv = e.matrix_world.to_3x3().inverted()
            self.grab_world = e.matrix_world @ Vector(env.bone_rad_dot(e, i))
            self.normal = core.plane_normal(ob)
            self.p0 = core.mouse_on_plane(region, rv3d, mouse, self.grab_world, self.normal)
            self.start = Vector(mouse)
            self.moved = False
            _st["bend_snap"] = None
            context.window.cursor_modal_set('SCROLL_XY')
            context.window_manager.modal_handler_add(self)
            context.area.header_text_set("Bone region: drag its edge = how far the bone pulls   ·   Esc: cancel")
            return {'RUNNING_MODAL'}
        if hh is not None:                              # an edge handle: pull it = curve the edges
            e, i, side = hh
            self.ob, self.e, self.kind, self.i, self.side = ob, e, 'HANDLE', i, side
            self.region, self.rv3d = region, rv3d
            self.snap = _snapshot(e)
            if not env.drive_kind(e) and not e.get("bh_bendcols"):
                e["bh_bendcols"] = 1                    # first bend: the drawings get their bend weights now
                env.bake(ob, e, force=True)
                env.ensure_modifier(ob, e)
            BL, BR = env.bends(e)
            _st["bend_snap"] = (e.name, BL.copy(), BR.copy())
            if env.drive_kind(e) == 'PUPPET':
                self.h0 = Vector(env.pin_handle(e, i))
            else:
                hp = env.handle_points(e, i)
                self.h0 = Vector(hp[0] if side == 'L' else hp[1])
            self.M3inv = e.matrix_world.to_3x3().inverted()
            self.grab_world = e.matrix_world @ self.h0
            J = env.ride_jacobian(ob, e, env.live(e)[i].co[:])
            self.Jinv = Matrix(np.linalg.inv(J).tolist()) if J is not None else None
            self.normal = core.plane_normal(ob)
            self.p0 = core.mouse_on_plane(region, rv3d, mouse, self.grab_world, self.normal)
            self.start = Vector(mouse)
            self.moved = False
            context.window.cursor_modal_set('SCROLL_XY')
            context.window_manager.modal_handler_add(self)
            context.area.header_text_set("Edge handle: curve the deformer's edge   ·   Esc: cancel")
            return {'RUNNING_MODAL'}
        _st["bend_snap"] = None
        h = hit(context, ob, region, rv3d, mouse)
        if h is None:
            band_env = focus(context)
            if band_env is not None:                # in the deformer: drag on empty space = box / lasso select
                return self._start_band(context, event, ob, band_env, mouse)
            if _st["sel"] and not event.shift:
                clear(context)                     # a click elsewhere: back to the peg
                context.area.tag_redraw()
            return {'PASS_THROUGH'}
        e, kind, i = h
        if event.shift and not (_st["env"] == e.name and _st["sel"]):
            L = core.active_layer(ob)
            mine = env.deformer_of_layer(ob, L) or env.envelope_of(ob, L)
            if mine != e:                          # (Shift+click = another peg along, not a point of a
                return {'PASS_THROUGH'}            # deformer you aren't working in)
        if _st["env"] != e.name:
            _st["env"], _st["sel"] = e.name, set()
        import time
        now_t = time.monotonic()
        last = _st.get("last_click")
        _st["last_click"] = (e.name, i, now_t)
        quick = last is not None and last[0] == e.name and last[1] == i and now_t - last[2] < 0.35
        if event.value == 'DOUBLE_CLICK' or (quick and not event.shift):   # double-click: its whole island
            _st["last_click"] = None
            _st["sel"] = set(env.island_of(e, i)) | (_st["sel"] if event.shift else set())
            _gizmos(context)
            context.area.tag_redraw()
            return {'FINISHED'}
        if event.shift:
            _st["sel"] ^= {i}
            if not _st["sel"]:
                clear(context)
            else:
                _gizmos(context)
            context.area.tag_redraw()
            return {'FINISHED'}
        if i not in _st["sel"]:
            _st["sel"] = {i}
        _gizmos(context)
        self.ob, self.e, self.kind, self.i = ob, e, kind, i
        self.region, self.rv3d = region, rv3d
        self.snap = _snapshot(e)
        self.M3inv = e.matrix_world.to_3x3().inverted()
        self.grab_world = e.matrix_world @ _shown(e)[i]
        J = env.ride_jacobian(ob, e, env.live(e)[i].co[:])
        self.Jinv = Matrix(np.linalg.inv(J).tolist()) if J is not None else None
        self.normal = core.plane_normal(ob)
        self.p0 = core.mouse_on_plane(region, rv3d, mouse, self.grab_world, self.normal)
        self.start = Vector(mouse)
        self.moved = False
        context.window.cursor_modal_set('SCROLL_XY')
        context.window_manager.modal_handler_add(self)
        context.area.header_text_set("Deformer point")
        return {'RUNNING_MODAL'}

    def _start_band(self, context, event, ob, e, mouse):
        from .ops import remembered_select_tool
        self.kind = 'BAND'
        self.ob, self.e = ob, e
        self.lasso = remembered_select_tool(context) == "builtin.select_lasso"
        self.op = 'SUB' if event.ctrl else ('ADD' if event.shift else 'SET')
        self.path = [mouse]
        self.start = Vector(mouse)
        self.moved = False
        _band["pts"], _band["lasso"], _band["region"] = self.path, self.lasso, context.region.as_pointer()
        context.window_manager.modal_handler_add(self)
        context.area.header_text_set(("Lasso" if self.lasso else "Box") + " select deformer points   ·   "
                                     "Shift: add · Ctrl: remove")
        return {'RUNNING_MODAL'}

    def _band_end(self, context, event):
        _band["pts"] = None
        context.area.header_text_set(None)
        if not self.moved:                          # a click on empty space: back to the peg / pick the part
            clear(context)
            context.area.tag_redraw()
            try:
                bpy.ops.bh.animate_drag('INVOKE_DEFAULT')
            except RuntimeError:
                pass
            return
        M = self.e.matrix_world
        region, rv3d = context.region, context.region_data
        inside = set()
        if self.lasso:
            poly = np.array(self.path, dtype=float)
        else:
            (x0, y0), (x1, y1) = self.path[0], self.path[-1]
            lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        for i, bp in enumerate(env.live(self.e)):
            s = core.to_screen(region, rv3d, M @ bp.co)
            if s is None:
                continue
            if self.lasso:
                if env._inside(poly, (s.x, s.y)):
                    inside.add(i)
            elif lo_x <= s.x <= hi_x and lo_y <= s.y <= hi_y:
                inside.add(i)
        cur = _st["sel"] if _st["env"] == self.e.name else set()
        if env.drive_kind(self.e):                  # (Puppet / Bones: only pins / joints can be picked)
            inside &= set(env.handles(self.e))
        new = {'SET': inside, 'ADD': cur | inside, 'SUB': cur - inside}[self.op]
        _st["env"], _st["sel"] = self.e.name, new
        _gizmos(context)
        context.area.tag_redraw()

    def _apply(self, context, event):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if self.kind == 'BAND':
            if (Vector(mouse) - self.start).length >= 4:
                self.moved = True
            if self.lasso:
                self.path.append(mouse)
            else:
                self.path[1:] = [mouse]
            context.area.tag_redraw()
            return
        if not self.moved and (Vector(mouse) - self.start).length < 3:
            return
        self.moved = True
        now = core.mouse_on_plane(self.region, self.rv3d, mouse, self.grab_world, self.normal)
        dl = self.M3inv @ (now - self.p0)
        if self.kind == 'RAD':                          # the region's radius = the mouse's distance from the bone
            H, par = env.handles(self.e), env.handle_parents(self.e)
            k = H.index(self.i)
            pts = env.live(self.e)
            a = np.array(pts[H[par[k]]].co[:])[[0, 2]]
            b = np.array(pts[self.i].co[:])[[0, 2]]
            q = np.array((self.e.matrix_world.inverted() @ now)[:])[[0, 2]]
            ab = b - a
            t = float(np.clip(((q - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1))
            env.set_bone_radius(self.e, k, max(float(np.linalg.norm(q - (a + t * ab))), 1e-4))
            env.follow_handles(self.e)
            self.e.data.update_tag()
            self.ob.data.update_tag()
            context.area.tag_redraw()
            return
        if getattr(self, "Jinv", None) is not None:     # a rider: the move as it shows through its parent's bend
            dl = self.Jinv @ dl
        if self.kind == 'HANDLE':
            _n, BL, BR = _st["bend_snap"]
            BL, BR = BL.copy(), BR.copy()
            dv = np.array(dl[:])
            dv[1] = 0.0                                 # (in the deformer's plane)
            B0 = (BL.copy(), BR.copy())
            pc = (env.loop_next(self.e, self.i, -1), self.i) if self.side == 'L' else \
                (self.i, env.loop_next(self.e, self.i, 1))

            def _with(f):
                bl_, br_ = B0[0].copy(), B0[1].copy()
                if self.side == 'L':
                    bl_[self.i] = bl_[self.i] + dv * f
                else:
                    br_[self.i] = br_[self.i] + dv * f
                return bl_, br_

            def _folds(bl_, br_):
                env.set_bends(self.e, bl_, br_)
                return pc in env.folded_pieces(self.e)
            BL, BR = _with(1.0)
            if None not in pc and _folds(BL, BR) and not _folds(*B0):
                lo, hi = 0.0, 1.0                       # (round 2) stop just before the piece folds over
                for _k in range(14):
                    mid = (lo + hi) / 2
                    if _folds(*_with(mid)):
                        hi = mid
                    else:
                        lo = mid
                BL, BR = _with(lo)
            env.set_bends(self.e, BL, BR)
            if env.drive_kind(self.e) == 'PUPPET':
                env.follow_handles(self.e)              # (the pin's handle turns the drawing around it)
            self.e.data.update_tag()
            self.ob.data.update_tag()
            _ride_refresh(self.ob)
            context.area.tag_redraw()
            return
        bps = env.live(self.e)
        kind = env.drive_kind(self.e)
        if kind == 'BONES':                         # a joint: its bone turns (stretches), the rest follows
            _restore(self.e, self.snap)
            H = env.handles(self.e)
            k = H.index(self.i) if self.i in H else None
            if k is not None:
                tgt = self.snap[self.i] + dl
                J = env.drag_joint(self.e, k, (tgt.x, tgt.z))
                for kk, h in enumerate(H):
                    bps[h].co = Vector((float(J[kk][0]), bps[h].co.y, float(J[kk][1])))
                env.follow_handles(self.e)
        else:
            for j in _st["sel"]:
                bps[j].co = self.snap[j] + dl
            if kind == 'PUPPET':                    # pins moved: the whole mesh follows them
                env.follow_handles(self.e)
        self.e.data.update_tag()
        self.ob.data.update_tag()
        _ride_refresh(self.ob)
        context.area.tag_redraw()

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._apply(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if self.kind == 'BAND':
                self._band_end(context, event)
                return {'FINISHED'}
            if self.moved and self.kind == 'RAD':       # (not a key: every key follows the new region)
                env.refollow_keys(self.ob, self.e)
                _st["last_click"] = None
            elif self.moved:
                _done(context, self.ob, self.e)
                _st["last_click"] = None             # a drag is not half of a double-click
            self._end(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if self.kind == 'BAND':
                _band["pts"] = None
                context.area.header_text_set(None)
                context.area.tag_redraw()
                return {'CANCELLED'}
            if self.kind == 'RAD':
                if self.rad0 is None:
                    if "bh_radius" in self.e:
                        del self.e["bh_radius"]
                else:
                    self.e["bh_radius"] = self.rad0
                env.follow_handles(self.e)
            _restore(self.e, self.snap)
            self.ob.data.update_tag()
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_env_toggle(bpy.types.Operator):
    bl_idname = "bh.env_toggle"
    bl_label = "Peg / Deformer"
    bl_description = "Tab: switch between the selected part's peg and its deformer (all its points selected)"

    def invoke(self, context, event):
        ob = core.get_character(context)
        L = core.active_layer(ob) if ob else None
        e = env.deformer_of_layer(ob, L) or env.envelope_of(ob, L) if ob else None
        if e is None:
            e = testing(context)
        if e is None or env.is_empty(e):
            return {'PASS_THROUGH'}
        if _st["sel"]:
            clear(context)
        else:
            enter(context, e, range(env.n_points(e)))
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_env_leave(bpy.types.Operator):
    bl_idname = "bh.env_leave"
    bl_label = "Back to the Peg"

    def invoke(self, context, event):
        if testing(context) is not None:           # Esc in a test: back to editing the deformer
            bpy.ops.bh.deformer_end_test(edit=True)
            return {'FINISHED'}
        if _st["sel"]:
            clear(context)
            context.area.tag_redraw()
            return {'FINISHED'}
        return {'PASS_THROUGH'}


class BH_OT_env_transform(bpy.types.Operator):
    bl_idname = "bh.env_transform"
    bl_label = "Turn / Scale Deformer Points"
    bl_description = "R: turn, S: scale the selected deformer points around their middle"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}
    mode: bpy.props.EnumProperty(items=(('ROTATE', "Turn", ""), ('SCALE', "Scale", "")))
    drag: bpy.props.BoolProperty(options={'SKIP_SAVE'})      # from the transform box: done on release

    def invoke(self, context, event):
        e = focus(context)
        ob = core.get_character(context)
        if e is None or ob is None or context.region is None:
            return {'PASS_THROUGH'}
        self.e, self.ob = e, ob
        self.snap = _snapshot(e)
        sel = sorted(_st["sel"])
        self.centre = sum((env.live(e)[i].co for i in sel), Vector()) / len(sel)
        s = core.to_screen(context.region, context.region_data, e.matrix_world @ self.centre)
        self.cs = Vector((s.x, s.y)) if s else Vector((0, 0))
        self.m0 = Vector((event.mouse_region_x, event.mouse_region_y))
        context.window_manager.modal_handler_add(self)
        context.area.header_text_set(("Turn" if self.mode == 'ROTATE' else "Scale") +
                                     " deformer points   ·   click / Enter: done   ·   Esc: cancel")
        return {'RUNNING_MODAL'}

    def _apply(self, context, event):
        m = Vector((event.mouse_region_x, event.mouse_region_y))
        a0, a1 = self.m0 - self.cs, m - self.cs
        if self.mode == 'ROTATE':
            ang = math.atan2(a1.y, a1.x) - math.atan2(a0.y, a0.x)
            T = Matrix.Rotation(-ang, 3, 'Y')           # front view: X right, Z up
        else:
            k = a1.length / max(a0.length, 1e-6)
            T = Matrix.Diagonal((k, 1.0, k))
        c = self.centre
        bps = env.live(self.e)
        for j in _st["sel"]:
            bps[j].co = c + T @ (self.snap[j] - c)
        if env.drive_kind(self.e):                  # (the mesh follows the turned / scaled handles)
            env.follow_handles(self.e)
        self.e.data.update_tag()
        self.ob.data.update_tag()
        _ride_refresh(self.ob)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._apply(context, event)
            return {'RUNNING_MODAL'}
        if (event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'}) and (
                event.value == 'PRESS' or (self.drag and event.type == 'LEFTMOUSE' and event.value == 'RELEASE')):
            _done(context, self.ob, self.e)
            context.area.header_text_set(None)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            _restore(self.e, self.snap)
            self.ob.data.update_tag()
            context.area.header_text_set(None)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_env_select_tool(bpy.types.Operator):
    bl_idname = "bh.env_select_tool"
    bl_label = "Box / Lasso"
    bl_description = "How a drag on empty space selects points (deformer and shapes alike)"
    tool: bpy.props.EnumProperty(items=(('BOX', "Box", ""), ('LASSO', "Lasso", "")))

    def execute(self, context):
        context.scene["bh_select_tool"] = "builtin.select_lasso" if self.tool == 'LASSO' else "builtin.select_box"
        return {'FINISHED'}


# ================================================================ Edit Deformer / Test / Accept / Cancel
def _view3d(context):
    """(window, area, region) of the biggest 3D view."""
    best = None
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D' and (best is None or a.width * a.height > best[1].width * best[1].height):
                r = next((r for r in a.regions if r.type == 'WINDOW'), None)
                if r is not None:
                    best = (w, a, r)
    return best


def _run_mode(context, op):
    """bh.mode_draw / mode_shape / mode_animate, from wherever the button was (node window, panel)."""
    v = _view3d(context)
    if op == "mode_shape" and context.mode != 'EDIT_GREASE_PENCIL':
        try:                                     # (12-05) an undo step of its own: Blender rewrites the step
            bpy.ops.ed.undo_push(message="Before Shape")   # before Edit Mode with the state at entry - without
        except RuntimeError:                     # this one that was the user's last step (e.g. deformer keys
            pass                                 # lost for good) and Undo could crash. Ctrl+Z x2 = keys back
    _edit["switching"] = True
    try:
        if v is None:
            getattr(bpy.ops.bh, op)()
        else:
            with context.temp_override(window=v[0], area=v[1], region=v[2]):
                getattr(bpy.ops.bh, op)()
    finally:
        _edit["switching"] = False


def _current_mode(context):
    from .tool import tool_active
    if context.mode == 'EDIT_GREASE_PENCIL':
        return "SHAPE"
    if context.mode == 'PAINT_GREASE_PENCIL':
        return "DRAW"
    if context.mode == 'OBJECT' and tool_active(context):
        return "ANIMATE"
    return "ANIMATE"


def start_edit(context, ob, e, prev=None):
    if env.drive_kind(e):                    # its mesh points are tied to pins / joints: editing would break them
        return "This deformer is posed by its pins / joints (Animate tool); Bake or Remove it to change the mesh"
    sc = context.scene
    end_test(context)
    clear(context)
    D = env.layer_of(ob, e)
    if D is None:
        return "This deformer has lost its layer"
    sc.bh_def_prev = prev or _current_mode(context)   # (alpha 4.1) Accept brings you back to this mode
    act = core.active_layer(ob)
    sc["bh_def_prev_layer"] = act.name if act is not None and act != D else ""
    f0 = env.first_frame(D)
    if f0 is None:
        f0 = D.frames.new(sc.frame_start)
    from . import curvedata as cd
    if not env.is_empty(e):
        env.write_mesh(ob, f0.drawing, env.rest_array(e), env.loops_of(e), env.rest_bends(e))
    _edit["snap"] = cd.read(f0.drawing)
    _edit["count"] = None
    if sc.frame_current < f0.frame_number:
        sc.frame_set(f0.frame_number)
    D.hide = False
    D.lock = False
    ob.data.layers.active = D
    sc.bh_def_edit = e.name
    _run_mode(context, "mode_shape")
    ob.data.layers.active = D
    from .ops import apply_autolock
    apply_autolock(context, ob)
    _redraw(context)
    return ""


def _finish(context, ob, e, test=False, stay_on=None):
    sc = context.scene
    D = env.layer_of(ob, e)
    sc.bh_def_edit = ""
    _edit["snap"] = None
    if D is not None:
        try:
            if context.mode == 'EDIT_GREASE_PENCIL':
                bpy.ops.grease_pencil.select_all(action='DESELECT')
        except RuntimeError:
            pass
        D.hide = True
    prev = stay_on or ob.data.layers.get(sc.get("bh_def_prev_layer", "") or "")
    names = env.env_layers(e)
    back = prev or (ob.data.layers.get(names[0]) if names else None)
    if back is not None:
        ob.data.layers.active = back
    if test:
        sc.bh_def_test = e.name
        _run_mode(context, "mode_animate")
        if D is not None:
            ob.data.layers.active = D                 # Animate shows this deformer's points
        v = _view3d(context)
        if v is not None:
            with context.temp_override(window=v[0], area=v[1], region=v[2]):
                _gizmos(bpy.context)
    else:
        # (round 2) every way out - Accept, Cancel, a mode button, Tab, picking another part - goes back to the
        # mode you were in when the editing started; picking another part leaves you on that part
        mode = sc.bh_def_prev or "SHAPE"
        if stay_on is not None:
            back = stay_on
        if not (stay_on is not None and mode == "SHAPE" and context.mode == 'EDIT_GREASE_PENCIL'):
            _run_mode(context, {"DRAW": "mode_draw", "SHAPE": "mode_shape", "ANIMATE": "mode_animate"}.get(
                mode, "mode_shape"))
        if back is not None:
            ob.data.layers.active = back
            from .ops import apply_autolock
            apply_autolock(context, ob)
    from . import masks
    masks._rebuild_tree(ob)
    _redraw(context)


def accept(context, test=False, stay_on=None):
    """Take the drawn mesh. Returns an error text or ''."""
    ob = core.get_character(context)
    e = editing(context)
    if ob is None or e is None:
        return "Not editing a deformer"
    D = env.layer_of(ob, e)
    f0 = env.first_frame(D) if D is not None else None
    rb = []
    P, nc, msg = env.read_mesh(f0.drawing if f0 else None, rb)
    if P is None:
        return msg
    T = env.triangulate(P, nc)
    if T is None:
        return env.mesh_message(P, nc)
    env.set_mesh(ob, e, P, nc, T, rb if (rb and not env.drive_kind(e)) else None)
    _finish(context, ob, e, test=test, stay_on=stay_on)
    return msg and ("Accepted · " + msg)


def cancel(context, stay_on=None):
    ob = core.get_character(context)
    e = editing(context)
    if ob is None or e is None:
        return
    D = env.layer_of(ob, e)
    f0 = env.first_frame(D) if D is not None else None
    if f0 is not None and _edit["snap"] is not None:
        from . import curvedata as cd
        cd.write(f0.drawing, _edit["snap"])
    _finish(context, ob, e, stay_on=stay_on)


def end_test(context):
    e = testing(context)
    context.scene.bh_def_test = ""
    if e is None:
        return
    _gizmos(context)
    ob = bpy.data.objects.get(e.get("bh_character", ""))
    if ob is not None and not env.is_animated(e, ob):
        for a, b in zip(env.live(e), env.rest(e)):
            a.co = b.co.copy()                    # the test drags are not kept
        e.data.update_tag()
        ob.data.update_tag()
    clear(context)


def on_mode_change(context):
    """A mode button while editing / testing: editing ends (the mesh is kept if it is valid), a test ends."""
    if _edit["switching"]:
        return
    if editing(context) is not None:
        if accept(context) and editing(context) is not None:
            cancel(context)
    end_test(context)


def _redraw(context):
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            a.tag_redraw()


def _target_deformer(context, name):
    ob = core.get_character(context)
    e = bpy.data.objects.get(name) if name else None
    if e is None and ob is not None:
        L = core.active_layer(ob)
        e = env.deformer_of_layer(ob, L) or env.envelope_of(ob, L)
    return ob, (e if e is not None and env.is_envelope(e) else None)


class BH_OT_deformer_edit(bpy.types.Operator):
    bl_idname = "bh.deformer_edit"
    bl_label = "Edit Deformer"
    bl_description = ("Draw / change the deformer's mesh in Shape: the Pen draws straight lines. Draw the outline "
                      "and close it, then click inside it for inner points. Test / Accept / Cancel in the tool bar (top)")
    bl_options = {'REGISTER', 'UNDO'}
    env: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob, e = _target_deformer(context, self.env)
        if e is None:
            self.report({'WARNING'}, "No deformer here: add an Envelope node (or Add Deformer in the panel)")
            return {'CANCELLED'}
        self.env = e.name
        if env.is_animated(e, ob):
            k = env.key_count(e, ob)
            return context.window_manager.invoke_confirm(
                self, event, title="Delete all keyframes of the envelope?",
                message=f"'{_label(ob, e)}' has {k} keyframe(s). To change its shape they are deleted "
                        f"(Ctrl+Z twice brings them back).", confirm_text="Yes, delete and edit", icon='WARNING')
        return self.execute(context)

    def execute(self, context):
        ob, e = _target_deformer(context, self.env)
        if e is None:
            return {'CANCELLED'}
        if editing(context) is not None and editing(context) != e:
            cancel(context)
        if env.is_animated(e, ob):
            env.clear_keys(ob, e)
        err = start_edit(context, ob, e)
        if err:
            self.report({'WARNING'}, err)
            return {'CANCELLED'}
        return {'FINISHED'}


class BH_OT_deformer_accept(bpy.types.Operator):
    bl_idname = "bh.deformer_accept"
    bl_label = "Accept"
    bl_description = "Take this mesh as the deformer's shape"
    bl_options = {'REGISTER', 'UNDO'}
    test: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return ("Take this mesh and try it in Animate: drag its points (not kept). Edit Deformer brings you back"
                if props.test else "Take this mesh as the deformer's shape")

    def execute(self, context):
        err = accept(context, test=self.test)
        if err and editing(context) is not None:
            self.report({'WARNING'}, err)
            return {'CANCELLED'}
        if err:
            self.report({'INFO'}, err)
        return {'FINISHED'}


class BH_OT_deformer_cancel(bpy.types.Operator):
    bl_idname = "bh.deformer_cancel"
    bl_label = "Cancel"
    bl_description = "Leave the deformer's mesh as it was"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        cancel(context)
        return {'FINISHED'}


class BH_OT_deformer_end_test(bpy.types.Operator):
    bl_idname = "bh.deformer_end_test"
    bl_label = "End Test"
    bl_options = {'REGISTER', 'UNDO'}
    edit: bpy.props.BoolProperty(default=True, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return ("End the test and go back to editing the deformer's shape (the test drags are not kept)"
                if props.edit else "End the test and stay in Animate with this shape (the test drags are not kept)")

    def execute(self, context):
        e = testing(context)
        if e is None:
            return {'CANCELLED'}
        ob = bpy.data.objects.get(e.get("bh_character", ""))
        end_test(context)
        if self.edit and ob is not None:
            err = start_edit(context, ob, e)
            if err:
                self.report({'WARNING'}, err)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_add_deformer(bpy.types.Operator):
    bl_idname = "bh.add_deformer"
    bl_label = "Add Deformer"
    bl_description = "A new deformer for the selected part (on its peg), then draw its mesh"
    bl_options = {'REGISTER', 'UNDO'}

    curves: bpy.props.BoolProperty(
        name="Lines to Curves", default=True,
        description="(12-05) the part's plain point lines (brush strokes) become curves with handles first - "
                    "within a hair of how they were drawn - so the deformer bends them smoothly. Untick to keep "
                    "them as they are")

    def execute(self, context):
        from . import masks
        ob = core.get_character(context)
        L = masks.source_of(ob, core.active_layer(ob)) if ob else None
        if L is None or env.deformer_of_layer(ob, L) is not None:
            self.report({'WARNING'}, "Select a part first")
            return {'CANCELLED'}
        if env.envelope_of(ob, L) is not None:
            self.report({'WARNING'}, f"'{L.name}' already has a deformer: Edit Deformer")
            return {'CANCELLED'}
        prev = _current_mode(context)                 # (alpha 4.1: before anything below changes the mode)
        nconv = 0
        if self.curves:
            from . import tools2d
            nconv = tools2d.to_curves(ob, L, smooth=tools2d.brush_smooth(context))
        e = env.new_deformer(context, ob, f"Envelope {L.name}", peg=core.layer_peg(L), below=L)
        env.set_targets(ob, e, [L.name])
        masks._rebuild_tree(ob)
        if nconv:
            self.report({'INFO'}, f"{nconv} line(s) became curves, so the deformer bends them smoothly "
                                  "(Ctrl+Z brings the old lines back)")
        err = start_edit(context, ob, e, prev=prev)
        if err:
            self.report({'WARNING'}, err)
        return {'FINISHED'}


class BH_OT_remove_envelope(bpy.types.Operator):
    bl_idname = "bh.remove_envelope"
    bl_label = "Remove Deformer"
    bl_description = "Remove the selected part's deformer (the drawing goes back to its own shape)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        L = core.active_layer(ob) if ob else None
        e = (env.deformer_of_layer(ob, L) or env.envelope_of(ob, L)) if ob else None
        if e is None:
            return {'CANCELLED'}
        if editing(context) == e:
            cancel(context)
        clear(context)
        end_test(context)
        env.remove(ob, e)
        from . import masks
        masks._rebuild_tree(ob)
        return {'FINISHED'}


class BH_OT_deformer_remove(bpy.types.Operator):
    bl_idname = "bh.deformer_remove"
    bl_label = "Remove Deformer"
    bl_description = "Take the deformer off (the drawings go back to their own shape)"
    bl_options = {'REGISTER', 'UNDO'}

    env: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = core.get_character(context)
        e = bpy.data.objects.get(self.env)
        if ob is None or e is None or not env.is_envelope(e):
            return {'CANCELLED'}
        if editing(context) == e:
            cancel(context)
        clear(context)
        end_test(context)
        env.remove(ob, e)
        from . import masks
        masks._rebuild_tree(ob)
        return {'FINISHED'}


class BH_OT_deformer_fit(bpy.types.Operator):
    bl_idname = "bh.deformer_fit"
    bl_label = "Fit Outline to Part"
    bl_description = ("Move the deformer's outline onto the part it bends (its edge + a small margin) - e.g. after "
                      "Duplicate. Same points: pins, inner points and keys come along")
    bl_options = {'REGISTER', 'UNDO'}
    env: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob, e = _target_deformer(context, self.env)
        if e is None:
            self.report({'WARNING'}, "No deformer here")
            return {'CANCELLED'}
        if editing(context) is not None:
            self.report({'WARNING'}, "Accept or Cancel the mesh you're editing first")
            return {'CANCELLED'}
        err = env.fit_to_part(context, ob, e)
        if err:
            self.report({'WARNING'}, err)
            return {'CANCELLED'}
        self.report({'INFO'}, f"'{_label(ob, e)}' fits its part now")
        return {'FINISHED'}


class BH_MT_deformer_points(bpy.types.Menu):
    """(12-12, user: the point menu while editing a deformer was far too long) only what helps shape a mesh"""
    bl_idname = "BH_MT_deformer_points"
    bl_label = "Deformer Points"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'EXEC_REGION_WIN'
        lay.operator("grease_pencil.stroke_subdivide", text="Add Points Between (Subdivide)",
                     icon='PARTICLE_POINT').only_selected = True
        lay.operator("grease_pencil.delete", text="Delete Points", icon='X')
        lay.operator("grease_pencil.stroke_smooth", text="Smooth Points", icon='MOD_SMOOTH')
        lay.separator()
        lay.operator("grease_pencil.select_all", text="Select All", icon='SELECT_SET').action = 'SELECT'
        lay.operator("grease_pencil.select_all", text="Deselect", icon='SELECT_SUBTRACT').action = 'DESELECT'
        lay.operator("grease_pencil.select_linked", text="Select the Whole Loop", icon='SELECT_EXTEND')
        lay.separator()
        lay.operator("bh.deformer_accept", text="Accept", icon='CHECKMARK')
        lay.operator("bh.deformer_cancel", text="Cancel", icon='CANCEL')


class BH_OT_deformer_menu(bpy.types.Operator):
    bl_idname = "bh.deformer_menu"
    bl_label = "Deformer Points Menu"
    bl_description = "Right-click while editing a deformer: the few point actions that matter there"

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL' and editing(context) is not None

    def execute(self, context):
        bpy.ops.wm.call_menu(name="BH_MT_deformer_points")
        return {'FINISHED'}


class BH_OT_deformer_bake(bpy.types.Operator):
    bl_idname = "bh.deformer_bake"
    bl_label = "Bake to Drawings"
    bl_description = ("Write the deformer's bend into the drawings (each drawing as it looks on its own frame) "
                      "and take the deformer off")
    bl_options = {'REGISTER', 'UNDO'}

    env: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = core.get_character(context)
        e = bpy.data.objects.get(self.env)
        if ob is None or e is None or not env.is_envelope(e):
            return {'CANCELLED'}
        if editing(context) == e:
            cancel(context)
        clear(context)
        end_test(context)
        sc = context.scene
        f0 = sc.frame_current
        names = env.env_layers(e)
        got = {}
        for name in names:                           # the bent points of every drawing, on its own frame
            L = ob.data.layers.get(name)
            if L is None:
                continue
            for fr in L.frames:
                sc.frame_set(fr.frame_number)
                dg = context.evaluated_depsgraph_get()
                le = ob.evaluated_get(dg).data.layers.get(name)
                fe = le.current_frame() if le is not None else None
                if fe is None or fe.drawing is None:
                    continue
                out = {}
                for att in ("position", "handle_left", "handle_right"):
                    a = fe.drawing.attributes.get(att)
                    if a is not None:
                        buf = np.zeros(len(a.data) * 3, np.float32)
                        a.data.foreach_get("vector", buf)
                        out[att] = buf
                got[(name, fr.frame_number)] = out
        sc.frame_set(f0)
        env.remove(ob, e)
        n = 0
        done = {}                                    # drawing -> what it was baked to (linked loop repeats)
        for (name, fn), out in got.items():
            L = ob.data.layers.get(name)
            fr = next((x for x in L.frames if x.frame_number == fn), None) if L is not None else None
            if fr is None or fr.drawing is None:
                continue
            was = L.lock
            L.lock = False
            ptr = fr.drawing.as_pointer()
            prev = done.get(ptr)
            if prev is not None:
                if all(k in prev and np.allclose(prev[k], v, atol=1e-5) for k, v in out.items()):
                    L.lock = was
                    continue                         # the same look on both: stays linked
                base = max(x.frame_number for x in L.frames) + 1000   # bent differently here: its own drawing
                L.frames.copy(fn, base, instance_drawing=False)
                L.frames.remove(fn)
                L.frames.move(base, fn)
                fr = next(x for x in L.frames if x.frame_number == fn)
            done[fr.drawing.as_pointer()] = out
            for att, buf in out.items():
                a = fr.drawing.attributes.get(att)
                if a is not None and len(a.data) * 3 == len(buf):
                    a.data.foreach_set("vector", buf)
            L.lock = was
            n += 1
        from . import masks
        masks._rebuild_tree(ob)
        ob.data.update_tag()
        self.report({'INFO'}, f"Baked into {n} drawing(s)")
        return {'FINISHED'}


# ================================================================ while editing: keep the deformer layer tidy
def edit_tick(context, ob, busy):
    """Shape on the deformer layer: Bezier outlines (drag = handles), its look, and after the outline is closed each click is
    a new inner point. Leaving Shape some other way (Tab, mode menu) = Accept (or Cancel if it isn't a mesh)."""
    e = editing(context)
    if e is None:
        return
    if _edit["switching"]:
        return
    if context.mode != 'EDIT_GREASE_PENCIL':
        if accept(context) and editing(context) is not None:
            cancel(context)
        return
    D = env.layer_of(ob, e)
    if D is None:
        context.scene.bh_def_edit = ""
        return
    act = ob.data.layers.active
    if act != D:
        if act is not None and env.deformer_of_layer(ob, act) is None and not busy:
            # picked another part (Alt+RMB / the list): editing ends like Accept (Cancel if it isn't a mesh yet)
            if accept(context, stay_on=act) and editing(context) is not None:
                cancel(context, stay_on=act)
            return
        ob.data.layers.active = D
    if D.hide:
        D.hide = False
    if busy:
        return
    f0 = env.first_frame(D)
    d = f0.drawing if f0 is not None else None
    if d is None:
        return
    nc = len(d.curve_offsets) - 1 if len(d.curve_offsets) > 1 else 0
    if nc == 0:
        return
    changed = False                     # (12-05: Bezier all the way - the Pen draws the outline with handles)
    mi = env.material_index(ob)
    m = d.attributes.get("material_index")
    if m is None:
        m = d.attributes.new("material_index", 'INT', 'CURVE')
    cur = np.zeros(nc, np.int32)
    m.data.foreach_get("value", cur)
    if (cur != mi).any():
        m.data.foreach_set("value", np.full(nc, mi, np.int32))
        changed = True
    r = d.attributes.get("radius")
    if r is not None:
        rv = np.zeros(len(r.data), np.float32)
        r.data.foreach_get("value", rv)
        if np.abs(rv - env.LINE_RADIUS).max() > 1e-6:
            r.data.foreach_set("value", np.full(len(r.data), env.LINE_RADIUS, np.float32))
            changed = True
    # once the outline is closed, a click makes a new single point (not a line from the last one)
    cyc = core.curve_attr_array(d, "cyclic", bool, False)
    offs = core.offsets(d)
    sizes = np.diff(offs)
    closed = [c for c in range(nc) if cyc[c] and sizes[c] >= 3]
    new_inside = False
    if closed and _edit["count"] is not None and nc > _edit["count"] and sizes[-1] == 1:
        pos = d.attributes.get("position")
        P = np.zeros(len(pos.data) * 3, np.float32)
        pos.data.foreach_get("vector", P)
        P = P.reshape(-1, 3)
        q = P[offs[-2]][[0, 2]]
        new_inside = any(env._inside(P[offs[c]:offs[c + 1]][:, [0, 2]], q) for c in closed)
    # a click inside a closed outline = an inner point (the next click is a new one); outside every outline =
    # the start of another outline (another island), drawn on like a normal shape
    if new_inside:
        sel = d.attributes.get(".selection")
        if sel is not None:
            s = np.zeros(len(sel.data), bool)
            sel.data.foreach_get("value", s)
            if s.any():
                sel.data.foreach_set("value", np.zeros(len(sel.data), bool))
                for nm in (".selection_handle_left", ".selection_handle_right"):
                    a = d.attributes.get(nm)
                    if a is not None:
                        a.data.foreach_set("value", np.zeros(len(a.data), bool))
                changed = True
    _edit["count"] = nc
    if changed:
        ob.data.update_tag()
        _redraw(context)


def draw_header(self, context):
    e = editing(context)
    ob = core.get_character(context)
    te = testing(context)
    if e is None and te is not None:
        row = self.layout.row(align=True)
        row.alert = True
        row.label(text=f"Testing: {_label(ob, te) if ob else te.name}", icon='PLAY')
        row = self.layout.row(align=True)
        row.scale_x = 1.3
        row.operator("bh.deformer_end_test", text="End Test (back to edit)", icon='GREASEPENCIL').edit = True
        row.operator("bh.deformer_end_test", text="Done", icon='CHECKMARK').edit = False
        return
    if e is None:
        return
    row = self.layout.row(align=True)
    row.alert = True
    row.label(text=f"Deformer: {_label(ob, e) if ob else e.name}", icon='MOD_LATTICE')
    row = self.layout.row(align=True)
    row.scale_x = 1.3
    row.operator("bh.deformer_accept", text="Test", icon='PLAY').test = True
    row.operator("bh.deformer_accept", text="Accept", icon='CHECKMARK').test = False
    row.operator("bh.deformer_cancel", text="Cancel", icon='X')


classes = (BH_OT_deformer_remove, BH_OT_deformer_bake, BH_OT_deformer_fit, BH_MT_deformer_points, BH_OT_deformer_menu, BH_OT_env_drag, BH_OT_env_toggle, BH_OT_env_leave, BH_OT_env_transform, BH_OT_remove_envelope,
           BH_OT_env_select_tool, BH_OT_deformer_edit, BH_OT_deformer_accept, BH_OT_deformer_cancel,
           BH_OT_add_deformer, BH_OT_deformer_end_test)


@bpy.app.handlers.persistent
def _on_load(*_):
    """Old envelopes become deformers; a file saved while editing opens with the deformer put away."""
    ctx = bpy.context
    for ob in [o for o in bpy.data.objects if o.type == 'GREASEPENCIL']:
        try:
            if any(not e.get("bh_layer") for e in env.envelopes(ob)):
                env.migrate(ctx, ob)
                from . import masks
                masks._rebuild_tree(ob)
            for e in env.envelopes(ob):
                D = env.layer_of(ob, e)
                if D is not None and not D.hide:
                    D.hide = True
        except Exception as ex:
            print("Blender Harmony: deformers on load:", ex)
    try:                                                # the shared groups the deformers' trees use: made now, on
        if any(env.envelopes(o) for o in bpy.data.objects if o.type == 'GREASEPENCIL'):   # load, never later
            env._sum3_group(True)                       # outside an undo step (that crashed Undo)
            env._sum3_group(False)
            for o in bpy.data.objects:                  # and the trees rebuilt now (new calculation), not on a
                if o.type == 'GREASEPENCIL':            # timer after the first undo step
                    for e in env.envelopes(o):
                        env.ensure_action(e.data)       # the keys' action: the watcher never makes one
                        if not env.is_empty(e) and env.layer_of(o, e) is not None:
                            env.ensure_modifier(o, e)
    except Exception as ex:                             # noqa: BLE001
        print("Blender Harmony: deformer trees on load:", ex)
    _edit["snap"] = None


def _get_soft(self):
    return float(self.get("bh_soft", 1.0))


def _set_soft(self, v):
    self["bh_soft"] = float(v)
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is not None and env.is_envelope(self):
        env.bake(ob, self, force=True)
        env.ensure_modifier(ob, self)
        ob.data.update_tag()


_ride_items_keep = []


def _ride_items(self, context):
    """the deformers this one can ride on (not itself, not its own riders)"""
    items = [("NONE", "Nothing (on its own)", "This deformer bends on its own", 'BLANK1', 0)]
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is not None and env.is_envelope(self):
        for i, x in enumerate(sorted(env.envelopes(ob), key=lambda o: o.name)):
            if x != self and not env.is_empty(x) and env.ride_chain_ok(ob, self, x):
                items.append((x.name, x.name, f"Ride on {x.name}: this deformer's whole pose follows its bend "
                              "(a mouth deformer on the head's deformer)", 'MOD_LATTICE', 1 + (hash(x.name) & 0xFFFF)))
    _ride_items_keep[:] = items                          # (Blender needs the strings kept alive)
    return items


def _get_ride(self):
    nm = self.get("bh_ride", "")
    for it in _ride_items(self, None):
        if it[0] == nm:
            return it[4]
    return 0


def _set_ride(self, v):
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is None:
        return
    nm = next((it[0] for it in _ride_items(self, None) if it[4] == v), "NONE")
    env.set_ride(ob, self, None if nm == "NONE" else bpy.data.objects.get(nm))
    from . import smart
    smart.apply(ob)


def _get_width(self):
    return bool(self.get("bh_width", 0))


def _set_width(self, v):
    self["bh_width"] = int(bool(v))
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is not None and env.is_envelope(self):
        env.bake(ob, self, force=True)
        env.ensure_modifier(ob, self)
        ob.data.update_tag()


def _get_bind(self):
    return {'REGION': 0, 'FLEXI': 1, 'CURVE': 2}.get(env.bone_mode(self), 1)


def _set_bind(self, v):
    self["bh_bind"] = ('REGION', 'FLEXI', 'CURVE')[v] if 0 <= v <= 2 else 'FLEXI'
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is not None and env.is_envelope(self) and env.drive_kind(self) == 'BONES':
        env.refollow_keys(ob, self)


def _get_reach(self):
    return float(self.get("bh_reach", 0.0))


def _set_reach(self, v):
    self["bh_reach"] = float(v)
    ob = bpy.data.objects.get(self.get("bh_character", ""))
    if ob is not None and env.is_envelope(self):
        env.bake(ob, self, force=True)
        env.ensure_modifier(ob, self)
        ob.data.update_tag()


def register():
    bpy.types.Object.bh_env_bind = bpy.props.EnumProperty(
        name="Binding", get=_get_bind, set=_set_bind,
        items=[('REGION', "Region", "Each bone pulls only inside its region (pick a joint, drag the orange dot on its "
                "region's edge) - a point in no region follows the nearest bone (Moho's Region binding)", 0),
               ('FLEXI', "Flexi", "Every bone pulls every point, the nearest most", 1),
               ('CURVE', "Curve", "The drawing bends along a smooth curve through the joints (like Inkscape's Bend "
                "Path) - for eyelids, a mouth, brows, hair", 2)])
    bpy.types.Object.bh_env_reach = bpy.props.FloatProperty(
        name="Reach", min=0.0, max=2.0, get=_get_reach, set=_set_reach,
        description="Region of influence outside the outline (like Toon Boom's Influence Fade Radius). 0 = Infinite "
                    "(default): everything outside follows the nearest edge. More: the bend fades to nothing that "
                    "far out (x the deformer's size)")
    bpy.types.Object.bh_env_width = bpy.props.BoolProperty(
        name="Width Follows", get=_get_width, set=_set_width,
        description="The lines' width follows the bend: where the deformer stretches the drawing the lines get "
                    "thicker, where it squeezes them thinner (moving / turning changes nothing)")
    bpy.types.Object.bh_env_ride = bpy.props.EnumProperty(
        name="Ride On", items=_ride_items, get=_get_ride, set=_set_ride,
        description="Deformer on deformer: this deformer rides on another one - its whole pose turns and bends "
                    "with it (like a deformer chain in Toon Boom). The parts it bends are left to it")
    bpy.types.Object.bh_env_soft = bpy.props.FloatProperty(
        name="Soft", min=0.0, max=1.0, get=_get_soft, set=_set_soft,
        description="1 (default): the drawing bends smoothly - every deformer point counts, no kinks at the "
                    "triangle edges, a move / turn of the whole deformer moves the drawing exactly. 0: the old way "
                    "(each bit follows only the 3 corners of its triangle). In between: a blend")
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    bpy.types.Scene.bh_def_edit = bpy.props.StringProperty(default="", options={'SKIP_SAVE'})
    bpy.types.Scene.bh_def_test = bpy.props.StringProperty(default="", options={'SKIP_SAVE'})
    bpy.types.Scene.bh_def_prev = bpy.props.StringProperty(default="")
    bpy.types.VIEW3D_HT_tool_header.append(draw_header)       # the tool bar under the header has room


def unregister():
    try:
        del bpy.types.Object.bh_env_soft
    except AttributeError:
        pass
    try:
        del bpy.types.Object.bh_env_ride
    except AttributeError:
        pass
    try:
        del bpy.types.Object.bh_env_width
    except AttributeError:
        pass
    try:
        del bpy.types.Object.bh_env_reach
    except AttributeError:
        pass
    try:
        del bpy.types.Object.bh_env_bind
    except AttributeError:
        pass
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    try:
        bpy.types.VIEW3D_HT_tool_header.remove(draw_header)
    except Exception:
        pass
    for nm in ("bh_def_edit", "bh_def_test", "bh_def_prev"):
        if hasattr(bpy.types.Scene, nm):
            delattr(bpy.types.Scene, nm)
