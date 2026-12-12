"""Envelope deformer (like Moho's mesh deform / Spine's mesh): an outline plus optional inner points, cut into
triangles. Move a point and the drawing in its triangles bends with it.

What it is made of
* a hidden Grease Pencil layer of the character ("the deformer layer"): its own row in the timeline. Each of its
  keyframes holds the mesh at that key (curve 0 = the outline, every other curve = one inner point). You edit the
  mesh there in Shape (Edit Deformer), and move / copy / delete its keys like any part's.
* a hidden curve object, the cache Blender animates: spline 0 = the mesh now (one key per keyframe of the
  deformer layer, so Blender eases between them), spline 1 = the rest mesh.
* per drawing point of the parts it bends: which rest triangle it sits in and where (3 point numbers + 3
  weights, stored on the drawing). A Geometry Nodes modifier moves each point by the weighted movement of its
  triangle's corners. All inside Blender: renders without scripts.
"""
import bpy
import math
import numpy as np
from mathutils import Vector
from . import core

COLLECTION = "Harmony Pegs"
ENV_FLAG = "bh_envelope"
MAT_NAME = "BH Deformer"
LINE_RADIUS = 0.003


# ================================================================ find
def is_envelope(o):
    return isinstance(o, bpy.types.Object) and o.type == 'CURVE' and bool(o.get(ENV_FLAG))


def envelopes(ob):
    return [o for o in bpy.data.objects if is_envelope(o) and o.get("bh_character") == ob.name]


def env_layers(e):
    """Names of the parts this deformer bends."""
    return [x for x in e.get("bh_layers", "").split("\n") if x]


def layer_of(ob, e):
    """The deformer's own (hidden) layer: its timeline row."""
    return ob.data.layers.get(e.get("bh_layer", "")) if ob is not None else None


def deformer_layer_names(ob):
    if ob is None:
        return set()
    return {e.get("bh_layer", "") for e in envelopes(ob)} - {""}


def deformer_of_layer(ob, L):
    if L is None:
        return None
    return next((e for e in envelopes(ob) if e.get("bh_layer") == L.name), None)


def envelope_of(ob, L):
    """The deformer bending part L — or, for a deformer layer, that deformer."""
    if L is None or ob is None:
        return None
    e = deformer_of_layer(ob, L)
    if e is not None:
        return e
    from . import masks
    L = masks.source_of(ob, L)
    for e in envelopes(ob):
        if L.name in env_layers(e):
            return e
    return None


def _mod_name(e):
    return f"BH Envelope · {e.name}"


# ================================================================ mesh
def n_points(e):
    return len(e.data.splines[0].bezier_points) if len(e.data.splines) else 0


def is_empty(e):
    return n_points(e) < 3


def live(e):
    return e.data.splines[0].bezier_points if len(e.data.splines) else []


def rest(e):
    return e.data.splines[1].bezier_points if len(e.data.splines) > 1 else []


def loops_of(e):
    """Outline sizes, one per island."""
    lp = list(e.get("bh_loops", []))
    return [int(x) for x in lp] if lp else [int(e.get("bh_nc", n_points(e)))]


def outline_count(e):
    return sum(loops_of(e))


# ---- edge handles (12-05): each outline point has two handles that curve its edges. Stored as a BEND: how far the
# handle is pulled away from where it sits on a straight edge (1/3 of the way to the neighbour). Bend 0 = straight
# edges (as before) - moving points never bends an edge by itself. The bends live in the REST spline's handles
# (handle - co), keyed like the points.
def loop_next(e, i, step=1):
    s0 = 0
    for c in loops_of(e):
        if s0 <= i < s0 + c:
            return s0 + (i - s0 + step) % c
        s0 += c
    return None


def bends(e):
    """(left (n,3), right (n,3)) bends"""
    R = rest(e)
    co = np.array([bp.co[:] for bp in R], float).reshape(-1, 3)
    hl = np.array([bp.handle_left[:] for bp in R], float).reshape(-1, 3)
    hr = np.array([bp.handle_right[:] for bp in R], float).reshape(-1, 3)
    return hl - co, hr - co


def set_bends(e, BL, BR):
    if not e.get("bh_bendcols") and max(np.abs(np.asarray(BL)).max(initial=0.0),
                                        np.abs(np.asarray(BR)).max(initial=0.0)) > 1e-9:
        e["bh_bendcols"] = 1                             # (from now on the drawings carry the bend weights)
        flip = True
    else:
        flip = False
    for bp, l_, r_ in zip(rest(e), BL, BR):
        bp.handle_left = bp.co + Vector(l_)
        bp.handle_right = bp.co + Vector(r_)
    if flip:
        ob = bpy.data.objects.get(e.get("bh_character", ""))
        if ob is not None and not drive_kind(e):
            bake(ob, e, force=True)
            ensure_modifier(ob, e)


def handle_points(e, i):
    """(left, right) handle of outline point i where they show now (deformer space), or None"""
    if i >= outline_count(e):
        return None
    pts = live(e)
    nx, pv = loop_next(e, i, 1), loop_next(e, i, -1)
    BL, BR = bends(e)
    RL, RR = rest_bends(e)
    c = np.array(pts[i].co[:])
    left = c + (np.array(pts[pv].co[:]) - c) / 3.0 + BL[i] + RL[i]
    right = c + (np.array(pts[nx].co[:]) - c) / 3.0 + BR[i] + RR[i]
    return left, right


def outline_curve(e, pts=None, samples=12):
    """the outline as it shows now (Bezier, with its bends): [(loop) (k, 3) points] (deformer space)"""
    P = np.array([bp.co[:] for bp in live(e)], float).reshape(-1, 3) if pts is None else np.asarray(pts, float)
    if len(P) < 3:
        return []
    BL, BR = bends(e)
    RL, RR = rest_bends(e)
    if len(BL) != len(P):
        BL = BR = np.zeros_like(P)
    if len(RL) != len(P):
        RL = RR = np.zeros_like(P)
    out, s0 = [], 0
    t = np.linspace(0.0, 1.0, samples + 1)[:-1][:, None]
    b0, b1, b2, b3 = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
    for c in loops_of(e):
        seg = []
        for k in range(c):
            a, b = s0 + k, s0 + (k + 1) % c
            h1 = P[a] + (P[b] - P[a]) / 3.0 + BR[a] + RR[a]
            h2 = P[b] + (P[a] - P[b]) / 3.0 + BL[b] + RL[b]
            seg.append(b0 * P[a] + b1 * h1 + b2 * h2 + b3 * P[b])
        out.append(np.concatenate(seg))
        s0 += c
    return out


# ---- (round 2) folds: a Bezier piece whose handles are pulled past each other turns back on itself; the drawing
# inside folds over (its colour flips). Same in Toon Boom (they fix it with Fold / AutoFold nodes). We show the
# piece in red and the handle drag stops just before it folds.
_FT = np.linspace(0.0, 1.0, 25)[:, None]


def _piece_folds(p0, h1, h2, p3):
    ch = p3 - p0
    L2 = float(ch @ ch)
    if L2 < 1e-14:
        return False
    t = _FT
    d = (1 - t) ** 2 * (h1 - p0) + 2 * t * (1 - t) * (h2 - h1) + t * t * (p3 - h2)
    return float((d @ ch).min()) < -1e-4 * L2


def folded_pieces(e, pts=None):
    """[(a, b)] outline pieces that turn back on themselves (deformer space, as they show now)"""
    P = np.array([bp.co[:] for bp in live(e)], float).reshape(-1, 3) if pts is None else np.asarray(pts, float)
    if len(P) < 3 or not is_dense(e) or drive_kind(e):
        return []
    BL, BR = bends(e)
    RL, RR = rest_bends(e)
    if len(BL) != len(P):
        BL = BR = np.zeros_like(P)
    if len(RL) != len(P):
        RL = RR = np.zeros_like(P)
    out, s0 = [], 0
    for c in loops_of(e):
        for k in range(c):
            a, b = s0 + k, s0 + (k + 1) % c
            h1 = P[a] + (P[b] - P[a]) / 3.0 + BR[a] + RR[a]
            h2 = P[b] + (P[a] - P[b]) / 3.0 + BL[b] + RL[b]
            if _piece_folds(P[a], h1, h2, P[b]):
                out.append((a, b))
        s0 += c
    return out


def piece_curve(e, a, b, pts=None, samples=16):
    """one outline piece a -> b as points (deformer space)"""
    P = np.array([bp.co[:] for bp in live(e)], float).reshape(-1, 3) if pts is None else np.asarray(pts, float)
    BL, BR = bends(e)
    RL, RR = rest_bends(e)
    if len(BL) != len(P):
        BL = BR = np.zeros_like(P)
    if len(RL) != len(P):
        RL = RR = np.zeros_like(P)
    h1 = P[a] + (P[b] - P[a]) / 3.0 + BR[a] + RR[a]
    h2 = P[b] + (P[a] - P[b]) / 3.0 + BL[b] + RL[b]
    t = np.linspace(0.0, 1.0, samples + 1)[:, None]
    return (1 - t) ** 3 * P[a] + 3 * t * (1 - t) ** 2 * h1 + 3 * t * t * (1 - t) * h2 + t ** 3 * P[b]


def _bend_attrs(d, n):
    out = []
    for nm in ("bh_bl", "bh_br"):
        a = d.attributes.get(nm) if d is not None else None
        if a is None or len(a.data) != n:
            out.append(np.zeros((n, 3)))
            continue
        A = np.zeros(n * 3, np.float32)
        a.data.foreach_get("vector", A)
        out.append(A.reshape(n, 3).astype(np.float64))
    return out


def _write_bend_attrs(d, BL, BR):
    for nm, V in (("bh_bl", BL), ("bh_br", BR)):
        a = d.attributes.get(nm)
        if np.abs(V).max(initial=0.0) < 1e-9:
            if a is not None:
                d.attributes.remove(a)
            continue
        if a is None:
            a = d.attributes.new(nm, 'FLOAT_VECTOR', 'POINT')
        a.data.foreach_set("vector", np.ascontiguousarray(V, np.float32).ravel())


def tris(e):
    t = np.array(e.get("bh_tris", []), dtype=np.int32)
    return t.reshape(-1, 3) if len(t) else np.zeros((0, 3), np.int32)


def rest_array(e):
    return np.array([bp.co[:] for bp in rest(e)], dtype=np.float64).reshape(-1, 3)


def live_array(e):
    return np.array([bp.co[:] for bp in live(e)], dtype=np.float64).reshape(-1, 3)


def _area(xz):
    x, z = xz[:, 0], xz[:, 1]
    return 0.5 * float(np.dot(x, np.roll(z, -1)) - np.dot(np.roll(x, -1), z))


def _inside(poly, q):
    x, y = q
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cross = ((ys > y) != (yj > y)) & (x < (xj - xs) * (y - ys) / np.where(yj - ys == 0, 1e-12, yj - ys) + xs)
    return bool(cross.sum() % 2)


def _loops(nc):
    """Outline sizes: an int (one outline) or a list (one per island)."""
    if isinstance(nc, (list, tuple)):
        return [int(x) for x in nc]
    return [int(nc)]


def read_mesh(d, bends_out=None):
    """A drawing of the deformer layer -> (points (N,3), outline sizes [one per island], message).
    Every closed shape that isn't inside another is an outline (its own island, cut into its own triangles, so
    nothing bridges between e.g. two eyebrows). Points of other shapes inside an outline are its inner points;
    outside every outline they are dropped."""
    from . import curvedata as cd
    if d is None:
        return None, [], "Draw the outline first"
    data = cd.read(d)
    P = data.p("position")
    if P is None or data.n_points == 0:
        return None, [], "Draw the outline first (click points with the Pen, then click the first one again)"
    cyc = data.c("cyclic", False, 'BOOLEAN')
    rng = [data.curve_range(c) for c in range(data.n_curves)]
    closed = [c for c in range(data.n_curves) if cyc[c] and rng[c][1] - rng[c][0] >= 3]
    if not closed:
        return None, [], "Close the outline: click its first point again (or Close Shape)"
    polys = {c: P[slice(*rng[c])].astype(np.float64) for c in closed}
    HLa, HRa = data.p("handle_left"), data.p("handle_right")
    ctype = data.c("curve_type", 1, 'INT8')
    # an outline inside another (bigger) one is only inner points of it
    by_size = sorted(closed, key=lambda c: -abs(_area(polys[c][:, [0, 2]])))
    outlines = []
    for c in by_size:
        if not any(_inside(polys[o][:, [0, 2]], polys[c][0, [0, 2]]) for o in outlines):
            outlines.append(c)
    pts, loops, rbl, rbr = [], [], [], []
    for c in outlines:
        ol = polys[c]
        a_, b_ = rng[c]
        if HLa is not None and HRa is not None and int(ctype[c]) == 2:
            # (12-05) Bezier outline: each handle's bend = how far it sits from 1/3 of the way to its neighbour
            hl, hr = HLa[a_:b_].astype(np.float64), HRa[a_:b_].astype(np.float64)
            bl = hl - (ol + (np.roll(ol, 1, 0) - ol) / 3.0)
            br = hr - (ol + (np.roll(ol, -1, 0) - ol) / 3.0)
            bl[:, 1] = br[:, 1] = 0.0
        else:
            bl = br = np.zeros_like(ol)
        if _area(ol[:, [0, 2]]) < 0:
            ol = ol[::-1].copy()
            bl, br = br[::-1].copy(), bl[::-1].copy()            # (the other way round: left <-> right)
        polys[c] = ol
        pts.append(ol)
        loops.append(len(ol))
        rbl.append(bl)
        rbr.append(br)
    inner, dropped = [], 0
    for c in range(data.n_curves):
        if c in outlines:
            continue
        for k in range(*rng[c]):
            q = P[k].astype(np.float64)
            if any(_inside(polys[o][:, [0, 2]], q[[0, 2]]) for o in outlines):
                inner.append(q)
            else:
                dropped += 1
    pts = np.vstack(pts + ([np.array(inner)] if inner else []))
    if bends_out is not None:
        z = [np.zeros((len(inner), 3))] if inner else []
        bends_out[:] = [np.vstack(rbl + z), np.vstack(rbr + z)]
    msg = f"{dropped} point(s) outside the outlines were left out" if dropped else ""
    return pts, loops, msg


def _cdt(P, idx_outline, idx_inner):
    from mathutils.geometry import delaunay_2d_cdt
    ids = list(idx_outline) + list(idx_inner)
    xz = P[ids][:, [0, 2]]
    span = float(max(np.ptp(xz[:, 0]), np.ptp(xz[:, 1]), 1e-6))
    vs = [Vector((float(x), float(z))) for x, z in xz]
    try:
        out = delaunay_2d_cdt(vs, [], [list(range(len(idx_outline)))], 1, span * 1e-6, True)
    except Exception:
        return None
    overts, faces, orig = out[0], out[2], out[3]
    if len(overts) != len(vs):                   # points merged or the outline crosses itself
        return None
    m = [o[0] if len(o) else -1 for o in orig]
    if any(x < 0 for x in m):
        return None
    T = [[ids[m[i]] for i in f] for f in faces if len(f) == 3]
    return T or None


def triangulate(P, nc):
    """Triangles (T,3): each outline (island) with the inner points inside it, cut separately (or None)."""
    loops = _loops(nc)
    if P is None or not loops or min(loops) < 3:
        return None
    total = sum(loops)
    starts = np.r_[0, np.cumsum(loops)].astype(int)
    inner = list(range(total, len(P)))
    owner = {}
    for k in inner:                              # the smallest outline holding it
        best = None
        for li in range(len(loops)):
            poly = P[starts[li]:starts[li + 1]][:, [0, 2]]
            if _inside(poly, P[k][[0, 2]]):
                a = abs(_area(poly))
                if best is None or a < best[0]:
                    best = (a, li)
        if best is not None:
            owner.setdefault(best[1], []).append(k)
    T = []
    for li in range(len(loops)):
        t = _cdt(P, range(starts[li], starts[li + 1]), owner.get(li, []))
        if t is None:
            return None
        T += t
    return np.array(T, dtype=np.int32)


def mesh_message(P, nc):
    if P is None:
        return "Draw the outline first"
    if triangulate(P, nc) is None:
        return "An outline crosses itself (or two points sit on each other)"
    return ""


def weights(R2, T, Q2, with_inside=False):
    """For points Q2 (m,2): the rest triangle each sits in (or the nearest one) -> (corner indices (m,3), weights
    (m,3)). Outside the mesh a point follows the nearest point of the mesh's edge."""
    m = len(Q2)
    if m == 0 or len(T) == 0:
        return np.zeros((m, 3), np.int32), np.zeros((m, 3), np.float32)
    A, B, C = R2[T[:, 0]], R2[T[:, 1]], R2[T[:, 2]]            # (T,2)
    v0, v1 = B - A, C - A
    d00, d01, d11 = (v0 * v0).sum(-1), (v0 * v1).sum(-1), (v1 * v1).sum(-1)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) < 1e-20, 1e-20, den)
    qx, qy = Q2[:, 0:1], Q2[:, 1:2]                             # (m,1)
    v2x, v2y = qx - A[:, 0], qy - A[:, 1]                       # (m,T)
    d20 = v2x * v0[:, 0] + v2y * v0[:, 1]
    d21 = v2x * v1[:, 0] + v2y * v1[:, 1]
    v = (d11 * d20 - d01 * d21) / den
    w = (d00 * d21 - d01 * d20) / den
    u = 1 - v - w
    tol = -1e-7
    inside = (u >= tol) & (v >= tol) & (w >= tol)
    ins = inside.any(1)
    best = np.argmax(inside, 1)                                 # (the first triangle it sits in)
    r = np.arange(m)
    W = np.zeros((m, 3), np.float64)
    W[ins] = np.stack([u[r, best], v[r, best], w[r, best]], 1)[ins]
    out = np.nonzero(~ins)[0]
    if len(out):                                                # outside: the nearest edge point (only these)
        q = Q2[out][:, None, :]

        def seg(Pa, Pb):
            ab = Pb - Pa
            L2 = np.maximum((ab * ab).sum(-1), 1e-20)
            t = np.clip(((q - Pa) * ab).sum(-1) / L2, 0.0, 1.0)
            d = ((q - (Pa + t[..., None] * ab)) ** 2).sum(-1)
            return d, t
        dAB, tAB = seg(A, B)
        dBC, tBC = seg(B, C)
        dCA, tCA = seg(C, A)
        dist = np.minimum(np.minimum(dAB, dBC), dCA)
        bo = np.argmin(dist, axis=1)
        ro = np.arange(len(out))
        best[out] = bo
        dd = np.stack([dAB[ro, bo], dBC[ro, bo], dCA[ro, bo]], 1)
        which = np.argmin(dd, 1)
        t_ab, t_bc, t_ca = tAB[ro, bo], tBC[ro, bo], tCA[ro, bo]
        z = np.zeros(len(out))
        Wo = np.where((which == 0)[:, None], np.stack([1 - t_ab, t_ab, z], 1),
                      np.where((which == 1)[:, None], np.stack([z, 1 - t_bc, t_bc], 1),
                               np.stack([t_ca, z, 1 - t_ca], 1)))
        W[out] = Wo
    idx = T[best]
    if with_inside:
        return idx.astype(np.int32), W.astype(np.float32), ins
    return idx.astype(np.int32), W.astype(np.float32)


# ================================================================ the deformer layer's drawings
def material_index(ob):
    """Slot of the deformer look (thin blue lines, see-through blue fill), added once."""
    mat = bpy.data.materials.get(MAT_NAME)
    if mat is None or mat.grease_pencil is None:
        mat = bpy.data.materials.new(MAT_NAME)
        bpy.data.materials.create_gpencil_data(mat)
        gp = mat.grease_pencil
        gp.color = (0.18, 0.49, 1.0, 1.0)
        gp.show_fill = True
        gp.fill_color = (0.25, 0.55, 1.0, 0.15)
    mats = ob.data.materials
    for i, m in enumerate(mats):
        if m == mat:
            return i
    mats.append(mat)
    return len(mats) - 1


def mesh_drawing(ob, P, nc, rb=None):
    """Drawing data: one closed Bezier curve per outline (island; straight edges = Vector handles), then one curve
    per inner point."""
    from . import curvedata as cd
    n = len(P)
    loops = _loops(nc)
    sizes = loops + [1] * (n - sum(loops))
    out = cd.Drawing()
    out.offs = np.r_[0, np.cumsum(sizes)].astype(np.int32)
    out.set_p("position", np.asarray(P, np.float32), 'FLOAT_VECTOR')
    out.set_p("radius", np.full(n, LINE_RADIUS, np.float32), 'FLOAT')
    out.set_p("opacity", np.ones(n, np.float32), 'FLOAT')
    nc_ = len(sizes)
    ct = np.full(nc_, 1, np.int8)
    ct[:len(loops)] = 2
    out.set_c("curve_type", ct, 'INT8')
    P = np.asarray(P, np.float64)
    RL, RR = (np.zeros_like(P), np.zeros_like(P)) if rb is None else (np.asarray(rb[0], float),
                                                                       np.asarray(rb[1], float))
    HL, HR = P.copy(), P.copy()
    TL, TR = np.full(n, 2, np.int8), np.full(n, 2, np.int8)
    s0 = 0
    for c in loops:
        sl = slice(s0, s0 + c)
        Q = P[sl]
        HL[sl] = Q + (np.roll(Q, 1, 0) - Q) / 3.0 + RL[sl]
        HR[sl] = Q + (np.roll(Q, -1, 0) - Q) / 3.0 + RR[sl]
        for k in range(c):
            i = s0 + k
            if np.abs(RL[i]).max() > 1e-9 or np.abs(RR[i]).max() > 1e-9:
                a_, b_ = HL[i] - P[i], HR[i] - P[i]
                la, lb = np.linalg.norm(a_), np.linalg.norm(b_)
                al = la > 1e-9 and lb > 1e-9 and np.dot(a_, b_) / (la * lb) < -0.9995
                TL[i] = TR[i] = 3 if al else 0                  # ALIGN (smooth) / FREE (corner)
        s0 += c
    out.set_p("handle_left", HL.astype(np.float32), 'FLOAT_VECTOR')
    out.set_p("handle_right", HR.astype(np.float32), 'FLOAT_VECTOR')
    out.set_p("handle_type_left", TL, 'INT8')
    out.set_p("handle_type_right", TR, 'INT8')
    out.set_c("cyclic", np.array([True] * len(loops) + [False] * (nc_ - len(loops))), 'BOOLEAN')
    out.set_c("material_index", np.full(nc_, material_index(ob), np.int32), 'INT')
    return out


def write_mesh(ob, d, P, nc, rb=None):
    from . import curvedata as cd
    cd.write(d, mesh_drawing(ob, P, nc, rb))


def frame_positions(d, n):
    """The mesh points of a key (or None if the drawing isn't a mesh of n points)."""
    pos = d.attributes.get("position") if d is not None else None
    if pos is None or len(pos.data) != n:
        return None
    P = np.zeros(n * 3, np.float32)
    pos.data.foreach_get("vector", P)
    return P.reshape(n, 3).astype(np.float64)


def frame_at(L, fn):
    return next((f for f in L.frames if f.frame_number == fn), None)


def first_frame(L):
    fs = sorted(L.frames, key=lambda f: f.frame_number)
    return fs[0] if fs else None


# ================================================================ keys: deformer layer keyframes -> Blender keys
_keysig = {}


def _frames_sig(L, n):
    out = []
    for f in sorted(L.frames, key=lambda f: f.frame_number):
        P = frame_positions(f.drawing, n)
        out.append((f.frame_number, None if P is None else np.round(P, 6).tobytes()))
    return hash(repr(out))


def rebuild_keys(ob, e, force=False):
    """The cache curve gets one key per keyframe of the deformer layer (Blender eases between them)."""
    L = layer_of(ob, e)
    n = n_points(e)
    if L is None or n < 3:
        return False
    sig = _frames_sig(L, n)
    if not force and _keysig.get(e.name) == sig:
        return False
    _keysig[e.name] = sig
    rows = []
    for f in sorted(L.frames, key=lambda f: f.frame_number):
        P = frame_positions(f.drawing, n)
        if P is not None:
            rows.append((f.frame_number, P, *_bend_attrs(f.drawing, n)))
    cu = e.data
    _clear_keys(cu)
    pts = live(e)
    rp = rest(e)
    bent = any(np.abs(bl).max() > 1e-9 or np.abs(br).max() > 1e-9 for _f, _P, bl, br in rows)
    if len(rows) >= 2:
        for fn, P, bl, br in rows:
            for bp, p in zip(pts, P):
                bp.co = Vector(p)
                bp.keyframe_insert("co", frame=fn, group="Envelope")
            if bent:
                set_bends(e, bl, br)
                for bp in rp:
                    bp.keyframe_insert("handle_left", frame=fn, group="Envelope")
                    bp.keyframe_insert("handle_right", frame=fn, group="Envelope")
        if not bent:
            set_bends(e, np.zeros((n, 3)), np.zeros((n, 3)))
        _set_live_now(e, bpy.context.scene.frame_current)
    else:
        P = rows[0][1] if rows else rest_array(e)
        for bp, p in zip(pts, P):
            bp.co = Vector(p)
        if rows:
            set_bends(e, rows[0][2], rows[0][3])
        else:
            set_bends(e, np.zeros((n, 3)), np.zeros((n, 3)))
    _drop_empty(cu)
    cu.update_tag()
    ob.data.update_tag()
    return True


def _clear_keys(cu):
    """(12-05) the keys out but the same action kept: animation_data_clear here made keyframe_insert create a new
    Action ID from the watcher timer (outside any undo step), which crashed Undo / Redo later."""
    from .nodes import _fcurves
    ad = cu.animation_data
    if ad is None or ad.action is None:
        return
    if ad.action.users > 1:                              # shared (a duplicated curve): let go, never edit the other's
        cu.animation_data_clear()
        return
    for fc in _fcurves(ad.action):
        fc.keyframe_points.clear()


def ensure_action(cu):
    """the cache curve's own (empty) action, made inside an operator so the watcher never has to create an ID"""
    ad = cu.animation_data or cu.animation_data_create()
    if ad.action is None or ad.action.users > 1:
        ad.action = bpy.data.actions.new(f"{cu.name}Action")
    return ad.action


def _drop_empty(cu):
    ad = cu.animation_data
    act = ad.action if ad is not None else None
    if act is None:
        return
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                for fc in [fc for fc in bag.fcurves if not len(fc.keyframe_points)]:
                    bag.fcurves.remove(fc)


def _set_live_now(e, frame):
    from .nodes import _fcurves
    ad = e.data.animation_data
    fcs = _fcurves(ad.action) if ad and ad.action else []
    by = {}
    for fc in fcs:
        by[(fc.data_path, fc.array_index)] = fc
    for i, bp in enumerate(live(e)):
        co = bp.co.copy()
        for ax in range(3):
            fc = by.get((f"splines[0].bezier_points[{i}].co", ax))
            if fc is not None:
                co[ax] = fc.evaluate(frame)
        bp.co = co
    for i, bp in enumerate(rest(e)):                    # (the edge bends)
        for side in ("handle_left", "handle_right"):
            h = getattr(bp, side).copy()
            hit_ = False
            for ax in range(3):
                fc = by.get((f"splines[1].bezier_points[{i}].{side}", ax))
                if fc is not None:
                    h[ax] = fc.evaluate(frame)
                    hit_ = True
            if hit_:
                setattr(bp, side, h)


def is_animated(e, ob=None):
    """Has keys (more than its first keyframe, or a first keyframe that differs from the rest mesh)."""
    ob = ob or bpy.data.objects.get(e.get("bh_character", ""))
    L = layer_of(ob, e) if ob else None
    if L is None:
        ad = e.data.animation_data
        return bool(ad and ad.action)
    if len(L.frames) > 1:
        return True
    f = first_frame(L)
    n = n_points(e)
    P = frame_positions(f.drawing, n) if f is not None and n else None
    return P is not None and np.abs(P - rest_array(e)).max() > 1e-6


def key_count(e, ob=None):
    ob = ob or bpy.data.objects.get(e.get("bh_character", ""))
    L = layer_of(ob, e) if ob else None
    return len(L.frames) if L is not None and is_animated(e, ob) else 0


def clear_keys(ob, e):
    """Only the first keyframe stays, back at the rest mesh."""
    L = layer_of(ob, e)
    if L is None:
        return
    f0 = first_frame(L)
    for f in [f for f in L.frames if f != f0]:
        L.frames.remove(f.frame_number)
    if f0 is not None and not is_empty(e):
        write_mesh(ob, f0.drawing, rest_array(e), loops_of(e), rest_bends(e))
    _clear_keys(e.data)
    _drop_empty(e.data)
    for a, b in zip(live(e), rest(e)):
        a.co = b.co.copy()
    n = n_points(e)
    set_bends(e, np.zeros((n, 3)), np.zeros((n, 3)))
    _keysig.pop(e.name, None)
    ob.data.update_tag()


def key_current(context, ob, e, force=False):
    """Animate: the mesh as it is now becomes a key at this frame (Auto Key, or a key that is already here)."""
    L = layer_of(ob, e)
    if L is None or is_empty(e):
        return False
    fc = context.scene.frame_current
    fr = frame_at(L, fc)
    if fr is None:
        if not (force or context.scene.bh_autokey):
            return False
        was = L.lock
        L.lock = False
        fr = L.frames.new(fc)
        L.lock = was
    _BL, _BR = bends(e)
    _RL, _RR = rest_bends(e)
    write_mesh(ob, fr.drawing, live_array(e), loops_of(e), (_BL + _RL, _BR + _RR))
    _write_bend_attrs(fr.drawing, _BL, _BR)
    rebuild_keys(ob, e, force=True)
    return True


def reset_pose(context, ob, e, key=False):
    """The mesh back to its rest shape (a key at this frame with Auto Key)."""
    if is_empty(e):
        return
    for a, b in zip(live(e), rest(e)):
        a.co = b.co.copy()
    n = n_points(e)
    set_bends(e, np.zeros((n, 3)), np.zeros((n, 3)))
    if key:
        key_current(context, ob, e, force=True)
    e.data.update_tag()
    ob.data.update_tag()


# ================================================================ which point of each part sits where
_bakesig = {}


def _slot(ob, e):
    if "bh_slot" not in e:
        k = int(ob.data.get("bh_df_next", 1))
        ob.data["bh_df_next"] = k + 1
        e["bh_slot"] = k
    return int(e["bh_slot"])


SOFT_K = 6                                       # (old soft method, kept for reference)
DENSE_MAX = 40          # up to this many mesh points: every point follows ALL of them (smooth thin-plate field)
LOCAL_K = 27            # denser meshes (Puppet / Temp Rig grids): the 24 nearest in a smooth local field (+3 triangle)


def n_corners(e):
    if softness(e) <= 0:
        return 3
    n = n_points(e)
    if n > DENSE_MAX:
        return LOCAL_K
    return 3 * n if has_bendcols(e) else n               # (dense: points + their edge bends, once it has any)


def width_follows(e):
    """(12-05) line width follows the bend: where the deformer stretches the drawing, lines get thicker; where it
    squeezes, thinner (a move / turn changes nothing). OFF by default (12-05 approved: the line keeps its width,
    like Harmony's Envelope)."""
    return bool(e.get("bh_width", 0)) if e is not None else False


def has_bendcols(e):
    """(12-05) the drawing stores weights for the edge bends only once this deformer has a bend (3x less data in
    the file for the many that never get one). Sticky: set by set_bends, kept after."""
    if e is None:
        return False
    if e.get("bh_bendcols"):
        return True
    try:
        BL, BR = bends(e)
        if max(np.abs(BL).max(initial=0.0), np.abs(BR).max(initial=0.0)) > 1e-9:
            return True
    except Exception:                                    # noqa: BLE001
        return False
    ad = e.data.animation_data
    if ad and ad.action:
        from .nodes import _fcurves
        return any(fc.data_path.startswith("splines[1].") and "handle" in fc.data_path for fc in _fcurves(ad.action))
    return False


def is_dense(e):
    return softness(e) > 0 and n_points(e) <= DENSE_MAX


def softness(e):
    """(12-05) the calculation: 1 = smooth (default - no kinks at triangle edges, no 'dead' points, exact at the mesh
    points, a move / turn / scale of the whole mesh moves the drawing exactly the same); 0 = the old triangles
    (each point follows only the 3 corners of its triangle); in between = a blend"""
    return float(e.get("bh_soft", 1.0)) if e is not None else 1.0


def _tps_weights(R2, Q2):
    """thin-plate spline: (m, n) weights, each row sums to 1, exact at R2, affine moves reproduced exactly"""
    n = len(R2)
    c = R2.mean(0)
    sc = float(np.ptp(R2, axis=0).max()) or 1.0
    X, x = (R2 - c) / sc, (Q2 - c) / sc

    def U(D):
        with np.errstate(divide='ignore', invalid='ignore'):
            r2 = (D ** 2).sum(-1)
            out = 0.5 * r2 * np.log(np.maximum(r2, 1e-300))
        return np.where(r2 > 1e-24, out, 0.0)
    K = U(X[:, None, :] - X[None, :, :]) + 1e-9 * np.eye(n)
    P = np.hstack([np.ones((n, 1)), X])
    L = np.zeros((n + 3, n + 3))
    L[:n, :n], L[:n, n:], L[n:, :n] = K, P, P.T
    rhs = np.vstack([np.eye(n), np.zeros((3, n))])
    try:
        C = np.linalg.solve(L, rhs)
    except np.linalg.LinAlgError:
        C = np.linalg.lstsq(L, rhs, rcond=None)[0]
    out = np.empty((len(x), n))
    for a in range(0, len(x), 4096):                      # (in chunks: dense lines have many points)
        xs = x[a:a + 4096]
        B = np.hstack([U(xs[:, None, :] - X[None, :, :]), np.ones((len(xs), 1)), xs])
        out[a:a + 4096] = B @ C
    return out


def _mls_weights(R2, Q2):
    """dense meshes: moving least squares (linear) with a smooth falloff (Wendland) - smooth, local, a move / turn /
    scale of the whole mesh reproduced exactly -> (m, n)"""
    n = len(R2)
    d = np.sqrt(((R2[:, None, :] - R2[None, :, :]) ** 2).sum(-1)) + np.eye(n) * 1e9
    h = 2.6 * float(np.median(d.min(1)))
    c = R2.mean(0)
    sc = float(np.ptp(R2, axis=0).max()) or 1.0
    X = (R2 - c) / sc
    h /= sc
    Pn = np.hstack([np.ones((n, 1)), X])                   # (n, 3)
    out = np.zeros((len(Q2), n))
    for a in range(0, len(Q2), 4096):
        x = (Q2[a:a + 4096] - c) / sc
        r = np.sqrt(((x[:, None, :] - X[None, :, :]) ** 2).sum(-1)) / h
        phi = np.where(r < 1, (1 - r) ** 4 * (4 * r + 1), 0.0)          # (m, n)
        far = phi.sum(1) < 1e-6
        if far.any():                                      # (outside the mesh: a wider reach)
            r2 = r[far] / 3.0
            phi[far] = np.where(r2 < 1, (1 - r2) ** 4 * (4 * r2 + 1), 0.0)
        M = np.einsum('mn,ni,nj->mij', phi, Pn, Pn) + 1e-12 * np.eye(3)
        px = np.hstack([np.ones((len(x), 1)), x])
        try:
            v = np.linalg.solve(M, px[:, :, None])[:, :, 0]               # (m, 3)
        except np.linalg.LinAlgError:
            v = np.einsum('mij,mj->mi', np.linalg.pinv(M), px)
        out[a:a + 4096] = phi * (v @ Pn.T)
    return out


def _islands(n, T):
    """mesh point -> its island (connected by triangles)"""
    lab = list(range(n))

    def f(x):
        while lab[x] != x:
            lab[x] = lab[lab[x]]
            x = lab[x]
        return x
    for t in T:
        a, b, c = f(int(t[0])), f(int(t[1])), f(int(t[2]))
        lab[b] = a
        lab[f(c)] = a
    return np.array([f(i) for i in range(n)])


def _border(T):
    """the mesh's outline edges (each in one triangle only)"""
    cnt = {}
    for t in T:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            k = (min(int(a), int(b)), max(int(a), int(b)))
            cnt[k] = cnt.get(k, 0) + 1
    return [k for k, v in cnt.items() if v == 1]


def _smooth_field(R2, Q2, T, dense, loops=None, bendcols=True):
    """(m, n): each island its own smooth field (one island never moves another's drawing); the outline edges stay
    straight between their points (the drawing near an edge that didn't move doesn't move)"""
    m, n = len(Q2), len(R2)
    lab = _islands(n, T)
    cols = 3 * n if (dense and loops and bendcols) else n   # (+ every point's left / right edge bend)
    W = np.zeros((m, cols))
    idx3, _w3 = weights(R2, T, Q2)
    qlab = lab[idx3[:, 0]]
    if dense and loops:                                 # the outline in order: edge a -> b (b = next of a)
        border, s0 = [], 0
        for c in loops:
            border += [(s0 + k, s0 + (k + 1) % c) for k in range(c)]
            s0 += c
    else:
        border = _border(T)
    for c in np.unique(lab):
        pc = np.where(lab == c)[0]
        rows = np.where(qlab == c)[0]
        if not len(rows):
            continue
        if len(pc) < 3:
            continue
        if dense:
            ext = [R2[pc]]
            B = np.zeros((len(pc), cols))
            B[np.arange(len(pc)), pc] = 1.0
            Bs = [B]
            pset = set(int(x) for x in pc)
            for a, b in border:
                if a in pset and b in pset:
                    for t in (0.2, 0.4, 0.6, 0.8):       # pinned along the edge: a cubic from a to b - straight
                        ext.append(((1 - t) * R2[a] + t * R2[b])[None])     # until its handles are pulled
                        r = np.zeros((1, cols))
                        r[0, a], r[0, b] = 1 - t, t
                        if cols > n:
                            r[0, 2 * n + a] = 3 * t * (1 - t) ** 2          # a's right handle
                            r[0, n + b] = 3 * t * t * (1 - t)               # b's left handle
                        Bs.append(r)
            W[rows] += _tps_weights(np.vstack(ext), Q2[rows]) @ np.vstack(Bs)
        else:
            W[np.ix_(rows, pc)] = _mls_weights(R2[pc], Q2[rows])
    return W


# ---- (12-05, approved) Bezier all the way: the envelope's outline is a Bezier curve (rest AND now). Each edge a -> b
# is the cubic with handles a + (b - a)/3 + bend (rest bend + its animated bend). The smooth field is pinned along the
# REST curve (SEG_T samples per edge) to the same place on the curve NOW, so a line sitting on the curve stays on it.
SEG_T = np.arange(1, 9) / 9.0                       # pins inside each edge
FINE_T = np.linspace(0.0, 1.0, 17)[:-1]             # the outline as a fine polygon (inside / nearest edge / overlay)


def rest_bends(e):
    """(left (n,3), right (n,3)): the REST outline's bends (drawn with handles in Edit Deformer); zeros = straight"""
    n = n_points(e)
    a = e.get("bh_rbend") if e is not None else None
    if a is None or len(a) != 6 * n:
        return np.zeros((n, 3)), np.zeros((n, 3))
    A = np.array(list(a), float).reshape(2, n, 3)
    return A[0].copy(), A[1].copy()


def set_rest_bends(e, RBL, RBR):
    A = np.concatenate([np.asarray(RBL, float).ravel(), np.asarray(RBR, float).ravel()])
    if not len(A) or np.abs(A).max() < 1e-9:
        if "bh_rbend" in e:
            del e["bh_rbend"]
        return
    e["bh_rbend"] = [float(x) for x in A]


def reach(e):
    """region of influence outside the outline: 0 = Infinite (everything follows the nearest edge), > 0 = fades to
    nothing that far out (x the envelope's size)"""
    return max(0.0, float(e.get("bh_reach", 0.0))) if e is not None else 0.0


def _rb2(rb, n):
    if rb is None:
        return np.zeros((n, 2)), np.zeros((n, 2))
    BL, BR = rb
    BL, BR = np.asarray(BL, float), np.asarray(BR, float)
    if BL.shape[0] != n:
        return np.zeros((n, 2)), np.zeros((n, 2))
    if BL.shape[1] == 3:
        BL, BR = BL[:, [0, 2]], BR[:, [0, 2]]
    return BL, BR


def _loop_samples(R2, s0, c, rb2, ts, cols):
    """samples along one outline loop's REST curve: (positions (S, 2), rows (S, cols)) in order around the loop"""
    n = len(R2)
    RBL, RBR = rb2
    a = s0 + np.repeat(np.arange(c), len(ts))
    b = s0 + (np.repeat(np.arange(c), len(ts)) + 1) % c
    t = np.tile(ts, c)
    b1, b2 = 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t)
    pos = (1 - t)[:, None] * R2[a] + t[:, None] * R2[b] + b1[:, None] * RBR[a] + b2[:, None] * RBL[b]
    rows = np.zeros((len(t), cols))
    r = np.arange(len(t))
    np.add.at(rows, (r, a), 1 - t)
    np.add.at(rows, (r, b), t)
    if cols >= 3 * n:
        np.add.at(rows, (r, 2 * n + a), b1)          # a's right handle bend
        np.add.at(rows, (r, n + b), b2)              # b's left handle bend
    return pos, rows


def _inside_poly(poly, Q):
    """(m,) bool: Q inside the closed polygon (even-odd), vectorised"""
    x, y = Q[:, 0:1], Q[:, 1:2]
    xs, ys = poly[None, :, 0], poly[None, :, 1]
    xj, yj = np.roll(xs, 1, 1), np.roll(ys, 1, 1)
    den = np.where(yj - ys == 0, 1e-12, yj - ys)
    cross = ((ys > y) != (yj > y)) & (x < (xj - xs) * (y - ys) / den + xs)
    return (cross.sum(1) % 2).astype(bool)


def _nearest_on_poly(poly, rows, Q):
    """nearest point of the closed polygon for each Q: (distance (m,), row (m, cols)) - the row blended between
    the two samples it falls between"""
    A = poly
    B = np.roll(poly, -1, 0)
    RA, RB = rows, np.roll(rows, -1, 0)
    best_d = np.full(len(Q), np.inf)
    out = np.zeros((len(Q), rows.shape[1]))
    for a in range(0, len(Q), 2048):
        q = Q[a:a + 2048][:, None, :]
        ab = (B - A)[None]
        L2 = np.maximum((ab * ab).sum(-1), 1e-20)
        t = np.clip(((q - A[None]) * ab).sum(-1) / L2, 0.0, 1.0)
        d = ((q - (A[None] + t[..., None] * ab)) ** 2).sum(-1)
        j = np.argmin(d, 1)
        r = np.arange(len(j))
        tt = t[r, j][:, None]
        best_d[a:a + 2048] = np.sqrt(d[r, j])
        out[a:a + 2048] = (1 - tt) * RA[j] + tt * RB[j]
    return best_d, out


def _fade(d, reach_, span):
    if reach_ <= 0:
        return np.ones_like(d)
    x = np.clip(1.0 - d / max(reach_ * span, 1e-9), 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _bezier_field(R2, Q2, T, loops, rb, reach_, bendcols):
    """(m, cols) weights + (m,) ok: each island (outline loop + its inner points) its own thin-plate field pinned to
    its points and along its REST Bezier outline; outside every outline a point follows the nearest point of the
    curve (faded by the reach)"""
    m, n = len(Q2), len(R2)
    cols = 3 * n if bendcols else n
    W = np.zeros((m, cols))
    ok = np.zeros(m, bool)
    if m == 0 or not loops:
        return W, ok
    rb2 = _rb2(rb, n)
    lab = _islands(n, T)
    span = float(np.ptp(R2, axis=0).max()) or 1.0
    starts = np.r_[0, np.cumsum(loops)].astype(int)
    fine, owner, dist = [], np.full(m, -1), np.full(m, np.inf)
    for li, c in enumerate(loops):
        fp, fr = _loop_samples(R2, starts[li], c, rb2, FINE_T, cols)
        fine.append((fp, fr))
        ins = _inside_poly(fp, Q2) & (owner < 0)
        owner[ins] = li
    out = np.nonzero(owner < 0)[0]
    if len(out):
        best_row = np.zeros((len(out), cols))
        for li, (fp, fr) in enumerate(fine):
            d, row = _nearest_on_poly(fp, fr, Q2[out])
            better = d < dist[out]
            dist[out[better]] = d[better]
            best_row[better] = row[better]
        W[out] = best_row * _fade(dist[out], reach_, span)[:, None]
        ok[out] = True
    for li, c in enumerate(loops):
        rows = np.nonzero(owner == li)[0]
        if not len(rows):
            continue
        pc = np.nonzero(lab == lab[starts[li]])[0]
        if len(pc) < 3:
            continue
        sp, sr = _loop_samples(R2, starts[li], c, rb2, SEG_T, cols)
        B = np.zeros((len(pc), cols))
        B[np.arange(len(pc)), pc] = 1.0
        W[rows] = _tps_weights(np.vstack([R2[pc], sp]), Q2[rows]) @ np.vstack([B, sr])
        ok[rows] = True
    return W, ok


def full_weights(R2, Q2, soft, T, loops=None, bendcols=True, rb=None, reach_=0.0):
    """-> ((m, cols) weights, mode): mode 'TRI' (the old triangles), True (dense: fixed columns) or False (local)"""
    m, n = len(Q2), len(R2)
    idx3, W3, ins = weights(R2, T, Q2, with_inside=True)
    Wt = np.zeros((m, n))
    if m:
        np.add.at(Wt, (np.repeat(np.arange(m), 3), idx3.ravel()), W3.ravel().astype(np.float64))
    if soft <= 0 or m == 0:
        return Wt, 'TRI'
    s = min(max(soft, 0.0), 1.0)
    dense = n <= DENSE_MAX
    if dense and loops:
        Ws, ok = _bezier_field(R2, Q2, T, loops, rb, reach_, bendcols)
        if Ws.shape[1] > n:
            Wt = np.pad(Wt, ((0, 0), (0, Ws.shape[1] - n)))
        Ws[~ok] = Wt[~ok]
    else:
        Ws = _smooth_field(R2, Q2, T, dense, loops, bendcols)
        if Ws.shape[1] > n:
            Wt = np.pad(Wt, ((0, 0), (0, Ws.shape[1] - n)))
        bad = ~ins | (np.abs(Ws[:, :n].sum(1) - 1.0) > 1e-3)   # outside / a tiny island: the triangles' way
        Ws[bad] = Wt[bad]
    return s * Ws + (1 - s) * Wt, dense


def compress(W, mode):
    """full weights -> (indices (m, k) or None when dense, weights (m, k) float32)"""
    if mode is True:
        return None, W.astype(np.float32)
    m, n = W.shape
    K = 3 if mode == 'TRI' else LOCAL_K
    k = min(K, n)
    if m == 0:
        return np.zeros((0, K), np.int32), np.zeros((0, K), np.float32)
    top = np.argpartition(-np.abs(W), k - 1, axis=1)[:, :k] if n > k else np.tile(np.arange(n), (m, 1))
    Wk = np.take_along_axis(W, top, 1)
    sm = Wk.sum(1, keepdims=True)
    full = W.sum(1, keepdims=True)                       # (keep a faded point's total: it moves less)
    Wk = Wk * np.where(np.abs(sm) < 1e-9, 1.0, full / np.where(np.abs(sm) < 1e-9, 1.0, sm))
    if k < K:
        top = np.pad(top, ((0, 0), (0, K - k)))
        Wk = np.pad(Wk, ((0, 0), (0, K - k)))
    return top.astype(np.int32), Wk.astype(np.float32)


def smooth_weights(R2, Q2, soft, T, loops=None, bendcols=True, rb=None, reach_=0.0):
    """-> (indices (m, k) or None when dense, weights (m, k))"""
    W, mode = full_weights(R2, Q2, soft, T, loops, bendcols, rb, reach_)
    return compress(W, mode)


def attr_names(slot, tag, k=3):
    """k corner index attributes + the weights packed 3 per vector attribute"""
    ws = [f"bh_df{slot}{tag}w"] + [f"bh_df{slot}{tag}w{j}" for j in range(2, (k + 2) // 3 + 1)]
    return [f"bh_df{slot}{tag}{j}" for j in range(k)], (ws[0] if k <= 3 else ws)


def soft_weights(R2, Q2, soft, k=SOFT_K, T=None):
    """the triangle pull averaged over a disc around each point (radius = soft x a quarter of the mesh size): smooth (no
    kink at triangle edges), exact at rest and for a move / turn / scale of the whole mesh. The strongest k
    corners are kept, summing to 1."""
    m, n = len(Q2), len(R2)
    if m == 0 or n == 0 or T is None or len(T) == 0:
        return np.zeros((m, k), np.int32), np.zeros((m, k), np.float32)
    span = float(np.linalg.norm(R2.max(0) - R2.min(0))) or 1.0
    r = 0.25 * span * min(max(soft, 0.0), 1.0)
    offs = [(0.0, 0.0)]
    for ring, cnt in ((0.5, 8), (1.0, 16)):
        for a in np.linspace(0, 2 * np.pi, cnt, endpoint=False):
            offs.append((ring * r * np.cos(a), ring * r * np.sin(a)))
    offs = np.array(offs)
    S = len(offs)
    acc = np.zeros((m, n))
    rows = np.repeat(np.arange(m), 3)
    for o in offs:
        idx, W = weights(R2, T, Q2 + o)
        np.add.at(acc, (rows, idx.ravel()), W.ravel().astype(np.float64) / S)
    kk = min(k, n)
    top = np.argpartition(-np.abs(acc), kk - 1, axis=1)[:, :kk] if n > kk else np.tile(np.arange(n), (m, 1))
    Wt = np.take_along_axis(acc, top, 1)
    Wt = Wt / np.where(np.abs(Wt.sum(1, keepdims=True)) < 1e-9, 1.0, Wt.sum(1, keepdims=True))
    if kk < k:
        top = np.pad(top, ((0, 0), (0, k - kk)))
        Wt = np.pad(Wt, ((0, 0), (0, k - kk)))
    return top.astype(np.int32), Wt.astype(np.float32)


def targets(ob, e):
    """The parts it bends, with their lines twins: [(layer, source layer)]. (A part that a deformer riding on this
    one bends is left to the rider: it carries this one's bend already.)"""
    from . import masks
    smap = masks.split_map(ob)
    pmap = masks.patch_map(ob)
    skip = set()
    for r in riders(ob, e, deep=True):
        skip |= set(env_layers(r))
    out = []
    for nm in env_layers(e):
        L = ob.data.layers.get(nm)
        if L is None or nm in skip:
            continue
        out.append(L)
        t = ob.data.layers.get(smap.get(nm, ""))
        if t is not None:
            out.append(t)
        pt = ob.data.layers.get(pmap.get(nm, {}).get("layer", ""))
        if pt is not None:
            out.append(pt)                     # its Auto-Patch bends with it
    return out


def rel_matrix(ob, e, T):
    """Part T's space -> the deformer layer's space."""
    D = layer_of(ob, e)
    if D is None:
        return np.eye(4)
    if D.parent is not None and D.parent == T.parent and D.parent_bone == T.parent_bone:
        # same peg (the usual case): leave the peg out - its pose made float noise each frame, and that noise
        # re-baked the weights during playback (12-12: 1 fps)
        return np.array((D.matrix_parent_inverse @ D.matrix_local).inverted()
                        @ (T.matrix_parent_inverse @ T.matrix_local))
    return np.array(core.layer_world_matrix(ob, D).inverted() @ core.layer_world_matrix(ob, T))


def _grad_weights(R2, Q2, soft, T, loops, idx, W, bendcols=True, rb=None, reach_=0.0):
    """(gx, gz) (m, k): how each weight changes per unit step in x / z at the points (same columns as W)"""
    span = float(np.linalg.norm(R2.max(0) - R2.min(0))) or 1.0
    eps = 1e-3 * span
    out = []
    for dv in ((eps, 0.0), (0.0, eps)):
        i2, W2 = smooth_weights(R2, Q2 + np.array(dv), soft, T, loops, bendcols, rb, reach_)
        W2 = np.asarray(W2, np.float64)
        if idx is None:
            G = (W2 - np.asarray(W, np.float64)) / eps
        else:
            m, n = len(Q2), len(R2)
            F = np.zeros((m, n))
            np.add.at(F, (np.repeat(np.arange(m), i2.shape[1]), i2.ravel()), W2.ravel())
            F0 = np.zeros((m, n))
            np.add.at(F0, (np.repeat(np.arange(m), idx.shape[1]), idx.ravel()), np.asarray(W, np.float64).ravel())
            G = np.take_along_axis((F - F0) / eps, idx.astype(np.int64), 1)
        out.append(G)
    return out


def _put_weights(d, names, W):
    wl = names if isinstance(names, list) else [names]
    Wp = np.pad(W, ((0, 0), (0, 3 * len(wl) - W.shape[1])))
    for j, wn in enumerate(wl):
        at = d.attributes.get(wn)
        if at is None or at.data_type != 'FLOAT_VECTOR' or at.domain != 'POINT':
            if at is not None:
                d.attributes.remove(at)
            at = d.attributes.new(wn, 'FLOAT_VECTOR', 'POINT')
        at.data.foreach_set("vector", np.ascontiguousarray(Wp[:, 3 * j:3 * j + 3], np.float32).ravel())


def _vec(d, name, n):
    a = d.attributes.get(name)
    if a is None or len(a.data) != n:
        return None
    X = np.zeros(n * 3, np.float32)
    a.data.foreach_get("vector", X)
    return X.reshape(n, 3).astype(np.float64)


def _curve_info(d, n):
    """(offsets, cyclic, bezier) of the drawing's curves"""
    offs = np.asarray(core.offsets(d), np.int64)
    nc = len(offs) - 1
    cyc = core.curve_attr_array(d, "cyclic", bool, False) if nc > 0 else np.zeros(0, bool)
    ct = core.curve_attr_array(d, "curve_type", np.int8, 1) if nc > 0 else np.zeros(0, np.int8)
    return offs, np.asarray(cyc, bool)[:nc], np.asarray(ct)[:nc] == 2


# (12-05, approved: the line itself) each Bezier segment is fitted to the bend ALONG its length: its two handles
# are the least-squares cubic through the deformed segment at t = 1/4, 1/2, 3/4 (exact for a move / turn / scale,
# exact at rest). Linear in the deformer's movement, so it is just another set of weights for the handles.
FIT_T = np.array([0.25, 0.5, 0.75])
_b = np.stack([3 * FIT_T * (1 - FIT_T) ** 2, 3 * FIT_T ** 2 * (1 - FIT_T)], 1)      # (3, 2): H1, H2 basis
FIT_PI = np.linalg.pinv(_b)                                                          # (2, 3)
FIT_A0 = FIT_PI @ ((1 - FIT_T) ** 3)                                                 # (2,)
FIT_A3 = FIT_PI @ (FIT_T ** 3)
JAC_EPS = 0.05                     # an open end's handle: the field's local turn / stretch at its point


def _segments(offs, cyc, bez):
    """(i, j) point pairs of the Bezier segments (i's right handle, j's left one) + (open ends: (point, side))"""
    seg, ends = [], []
    for c in np.nonzero(bez)[0]:
        a, b = int(offs[c]), int(offs[c + 1])
        if b - a < 1:
            continue
        for i in range(a, b - 1):
            seg.append((i, i + 1))
        if cyc[c] and b - a > 1:
            seg.append((b - 1, a))
        elif b - a >= 1:
            ends += [(a, 'L'), (b - 1, 'R')]
    return np.array(seg, np.int64).reshape(-1, 2), ends


def _handle_weights(P, HL, HR, W, mode_W, to2, field, offs, cyc, bez):
    """full weights of the left / right handles (rows of points on plain point lines = the point's own)"""
    WL, WR = W.copy(), W.copy()
    seg, ends = _segments(offs, cyc, bez)
    for a in range(0, len(seg), 3000):
        sg = seg[a:a + 3000]
        i, j = sg[:, 0], sg[:, 1]
        S = []
        for t in FIT_T:
            b0, b1, b2, b3 = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
            S.append(b0 * P[i] + b1 * HR[i] + b2 * HL[j] + b3 * P[j])
        Ws = field(to2(np.concatenate(S)))
        k = len(sg)
        Wk = [Ws[q * k:(q + 1) * k] for q in range(3)]
        for h, tgt, idx in ((0, WR, i), (1, WL, j)):
            tgt[idx] = sum(FIT_PI[h, q] * Wk[q] for q in range(3)) - FIT_A0[h] * W[i] - FIT_A3[h] * W[j]
    if ends:
        ids = np.array([p for p, _s in ends], np.int64)
        H = np.array([HL[p] if s_ == 'L' else HR[p] for p, s_ in ends])
        We = field(to2(P[ids] + JAC_EPS * (H - P[ids])))
        rows = W[ids] + (We - W[ids]) / JAC_EPS
        for (p, s_), r in zip(ends, rows):
            (WL if s_ == 'L' else WR)[p] = r
    return WL, WR


def _g1_flags(d, n, P, HL, HR, offs, cyc, bez):
    """smooth points (their two handles in one line): the bend keeps them smooth"""
    g1 = np.zeros(n, bool)
    tl = d.attributes.get("handle_type_left")
    tr = d.attributes.get("handle_type_right")
    TL, TR = np.zeros(n, np.int8), np.zeros(n, np.int8)
    if tl is not None and len(tl.data) == n:
        tl.data.foreach_get("value", TL)
    if tr is not None and len(tr.data) == n:
        tr.data.foreach_get("value", TR)
    L, R = HL - P, HR - P
    ln, rn = np.linalg.norm(L, axis=1), np.linalg.norm(R, axis=1)
    cos = (L * R).sum(1) / np.maximum(ln * rn, 1e-12)
    line = (ln > 1e-7) & (rn > 1e-7) & (cos < -0.9995)
    soft_t = np.isin(TL, (1, 3)) & np.isin(TR, (1, 3))
    inner = np.zeros(n, bool)
    for c in np.nonzero(bez)[0]:
        a, b = int(offs[c]), int(offs[c + 1])
        if cyc[c]:
            inner[a:b] = True
        elif b - a > 2:
            inner[a + 1:b - 1] = True
    g1 = inner & (line | (soft_t & (ln > 1e-7) & (rn > 1e-7)))
    return g1


def _bake_drawing(d, slot, A, R2, T, soft=0.0, loops=None, width=False, bendcols=True, rb=None, reach_=0.0):
    pos = d.attributes.get("position")
    n = len(pos.data) if pos is not None else 0
    if n == 0:
        return
    P = _vec(d, "position", n)
    HL, HR = _vec(d, "handle_left", n), _vec(d, "handle_right", n)

    def to2(X):
        return ((A[:3, :3] @ X.T).T + A[:3, 3])[:, [0, 2]]

    def field(Q2):
        return full_weights(R2, Q2, soft, T, loops, bendcols, rb, reach_)[0]
    Q = to2(P)
    W, mode = full_weights(R2, Q, soft, T, loops, bendcols, rb, reach_)
    if HL is not None and HR is not None:
        offs, cyc, bez = _curve_info(d, n)
        WL, WR = _handle_weights(P, HL, HR, W, mode, to2, field, offs, cyc, bez)
        g1 = _g1_flags(d, n, P, HL, HR, offs, cyc, bez)
    else:
        WL, WR, g1 = W, W, np.zeros(n, bool)
    at = d.attributes.get("bh_g1")
    if g1.any():
        if at is None or at.data_type != 'BOOLEAN' or at.domain != 'POINT':
            if at is not None:
                d.attributes.remove(at)
            at = d.attributes.new("bh_g1", 'BOOLEAN', 'POINT')
        at.data.foreach_set("value", g1)
    elif at is not None:
        d.attributes.remove(at)
    for tag, Wf in (("p", W), ("l", WL), ("r", WR)):
        idx, Wc = compress(Wf, mode)
        inames, wname = attr_names(slot, tag, Wc.shape[1])
        for k, nm in enumerate(inames if idx is not None else []):
            at = d.attributes.get(nm)
            if at is None or at.data_type != 'INT' or at.domain != 'POINT':
                if at is not None:
                    d.attributes.remove(at)
                at = d.attributes.new(nm, 'INT', 'POINT')
            at.data.foreach_set("value", np.ascontiguousarray(idx[:, k], np.int32))
        _put_weights(d, wname, Wc)
        if tag == "p" and width:                         # (line width follows the bend: the stretch there)
            gx, gz = _grad_weights(R2, Q, soft, T, loops, idx, Wc, bendcols, rb, reach_)
            _put_weights(d, attr_names(slot, "x", Wc.shape[1])[1], gx)
            _put_weights(d, attr_names(slot, "z", Wc.shape[1])[1], gz)


def _dsig(d):
    pos = d.attributes.get("position") if d is not None else None
    n = len(pos.data) if pos is not None else 0
    if not n:
        return 0
    P = np.zeros(n * 3, np.float32)
    pos.data.foreach_get("vector", P)
    parts = [P.tobytes()]
    for nm in ("handle_left", "handle_right"):
        a = d.attributes.get(nm)
        if a is not None and len(a.data) == n:
            H = np.zeros(n * 3, np.float32)
            a.data.foreach_get("vector", H)
            parts.append(H.tobytes())
    return hash(b"".join(parts))


def bake(ob, e, force=False):
    """Store, on every drawing of the parts it bends, where each point sits in the rest mesh."""
    if is_empty(e):
        return False
    slot = _slot(ob, e)
    T = tris(e)
    R = rest_array(e)
    R2 = R[:, [0, 2]]
    soft = softness(e)
    lp = loops_of(e)
    wf = width_follows(e)
    bc = has_bendcols(e)
    rb = rest_bends(e)
    rch = reach(e)
    rsig = hash((R.round(6).tobytes(), T.tobytes(), round(soft, 4), tuple(lp), "bez2", wf, bc,
                 np.round(rb[0], 6).tobytes(), np.round(rb[1], 6).tobytes(), round(rch, 4)))
    did = False
    for L in targets(ob, e):
        A = rel_matrix(ob, e, L)
        for f in L.frames:
            d = f.drawing
            if d is None:                                # an empty (end) key
                continue
            key = (e.name, L.name, f.frame_number)
            ds = _dsig(d)
            old = _bakesig.get(key)
            # (the part's place compared with a tolerance: rounding put float noise on either side of a digit)
            if (not force and old is not None and old[0] == rsig and old[2] == ds
                    and np.allclose(old[1], A, rtol=0.0, atol=1e-5)):
                continue
            _bake_drawing(d, slot, A, R2, T, soft, lp, wf, bc, rb, rch)
            _bakesig[key] = (rsig, np.array(A, copy=True), _dsig(d))
            did = True
    if did:
        ob.data.update_tag()
    return did


# ================================================================ geometry nodes
class _G:
    def __init__(self, ng):
        self.ng, self.x = ng, 0

    def node(self, kind, **props):
        n = self.ng.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        n.location = (self.x, 0)
        self.x += 20
        return n

    def link(self, a, b):
        self.ng.links.new(a, b)

    def math(self, op, a, b=None):
        n = self.node("ShaderNodeMath", operation=op)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0]

    def vmath(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (tuple, list)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        if scale is not None:
            if isinstance(scale, (int, float)):
                n.inputs["Scale"].default_value = scale
            else:
                self.link(scale, n.inputs["Scale"])
        return n.outputs["Value"] if op in {'LENGTH', 'DOT_PRODUCT', 'DISTANCE'} else n.outputs["Vector"]

    def xyz(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self.link(v, n.inputs[0])
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def combine(self, x, y, z):
        n = self.node("ShaderNodeCombineXYZ")
        for i, v in enumerate((x, y, z)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                self.link(v, n.inputs[i])
        return n.outputs[0]

    def sample(self, geo, value, index):
        n = self.node("GeometryNodeSampleIndex", data_type='FLOAT_VECTOR', domain='POINT')
        self.link(geo, n.inputs["Geometry"])
        self.link(value, n.inputs["Value"])
        self.link(index, n.inputs["Index"])
        return n.outputs[0]

    def named(self, name, dtype):
        n = self.node("GeometryNodeInputNamedAttribute", data_type=dtype)
        n.inputs["Name"].default_value = name
        return n.outputs["Attribute"]


SUM3_V = 1


def _sum3_group(dense):
    """Acc + w.x * D[i0] + w.y * D[i1] + w.z * D[i2]: D = the mesh points' movement (a point cloud), w = one packed
    weight attribute (its name an input), i = the corners (dense: fixed numbers; else index attributes by name).
    One shared group: a deformer's tree needs a node per 3 columns, not ~10 per column (building is slow)."""
    name = "BH Env Sum3" + ("" if dense else " Idx")
    ng = bpy.data.node_groups.get(name)
    if ng is not None and ng.bl_idname == "GeometryNodeTree" and ng.get("bh_v") == SUM3_V:
        return ng
    if ng is None or ng.bl_idname != "GeometryNodeTree":
        ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.nodes.clear()
    ng.interface.clear()
    ng.interface.new_socket("Sum", in_out='OUTPUT', socket_type='NodeSocketVector')
    ng.interface.new_socket("Points", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket("Acc", in_out='INPUT', socket_type='NodeSocketVector')
    ng.interface.new_socket("Weights", in_out='INPUT', socket_type='NodeSocketString')
    for c in range(3):
        ng.interface.new_socket(f"I{c}", in_out='INPUT', socket_type='NodeSocketInt' if dense else 'NodeSocketString')
    G = _G(ng)
    gi = G.node("NodeGroupInput")
    go = G.node("NodeGroupOutput")
    wn = G.node("GeometryNodeInputNamedAttribute", data_type='FLOAT_VECTOR')
    G.link(gi.outputs["Weights"], wn.inputs["Name"])
    w = G.xyz(wn.outputs["Attribute"])
    P = G.node("GeometryNodeInputPosition").outputs[0]
    acc = gi.outputs["Acc"]
    for c in range(3):
        if dense:
            idx = gi.outputs[f"I{c}"]
        else:
            na = G.node("GeometryNodeInputNamedAttribute", data_type='INT')
            G.link(gi.outputs[f"I{c}"], na.inputs["Name"])
            idx = na.outputs["Attribute"]
        acc = G.vmath('ADD', acc, G.vmath('SCALE', G.sample(gi.outputs["Points"], P, idx), scale=w[c]))
    G.link(acc, go.inputs["Sum"])
    ng["bh_v"] = SUM3_V
    return ng


def _movement_points(G, mesh, P, n, cnt):
    """a point cloud of cnt points: point j < n = mesh point j's movement (now + Smart Actions - rest); n <= j < 2n /
    2n <= j < 3n = point j mod n's left / right edge bend (rest + Smart Actions)"""
    pts = G.node("GeometryNodePoints")
    pts.inputs["Count"].default_value = int(cnt)
    j = G.node("GeometryNodeInputIndex").outputs[0]
    i = G.math('MODULO', j, float(n))
    i1 = G.math('ADD', i, float(n))
    i2 = G.math('ADD', i, float(2 * n))
    p1 = G.sample(mesh, P, i1)
    p2 = G.sample(mesh, P, i2)
    pos = G.vmath('SUBTRACT', G.vmath('ADD', G.sample(mesh, P, i), p2), p1)
    if cnt > n:
        hp = G.node("GeometryNodeInputCurveHandlePositions")
        part = G.math('FLOOR', G.math('DIVIDE', j, float(n)))

        def bend(side):
            h = hp.outputs[side]
            return G.vmath('ADD', G.vmath('SUBTRACT', G.sample(mesh, h, i1), p1),
                           G.vmath('SUBTRACT', G.sample(mesh, h, i2), p2))
        s2 = G.node("GeometryNodeSwitch", input_type='VECTOR')
        G.link(G.math('GREATER_THAN', part, 1.5), s2.inputs["Switch"])
        G.link(bend("Left"), s2.inputs["False"])
        G.link(bend("Right"), s2.inputs["True"])
        s1 = G.node("GeometryNodeSwitch", input_type='VECTOR')
        G.link(G.math('GREATER_THAN', part, 0.5), s1.inputs["Switch"])
        G.link(pos, s1.inputs["False"])
        G.link(s2.outputs[0], s1.inputs["True"])
        pos = s1.outputs[0]
    G.link(pos, pts.inputs["Position"])
    return pts.outputs["Points"]


def build_group(e, slot, items, n, k=3, dense=False, width=False):
    """items: [(layer name, 3x3 deformer-space -> part-space)]. Each point moves by the weighted movement of the
    3 mesh corners it is bound to (rest -> now)."""
    name = f"BH Envelope · {e.name}"
    ng = bpy.data.node_groups.get(name)
    if ng is None or ng.bl_idname != "GeometryNodeTree":
        ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    else:
        ng.nodes.clear()                         # rebuilt in place: a group in use is never deleted
    if not any(it.item_type == 'SOCKET' and it.in_out == 'INPUT' for it in ng.interface.items_tree):
        ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    if not any(it.item_type == 'SOCKET' and it.in_out == 'OUTPUT' for it in ng.interface.items_tree):
        ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    G = _G(ng)
    gi = G.node("NodeGroupInput")
    go = G.node("NodeGroupOutput")
    info = G.node("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    info.inputs["Object"].default_value = e
    mesh = info.outputs["Geometry"]
    P = G.node("GeometryNodeInputPosition").outputs[0]

    Dgeo = _movement_points(G, mesh, P, n, k if dense else n)
    # (both shared groups made together, every time: a new group made later - outside an undo step, e.g. Soft
    # moved from a script / a timer - and used right away crashed Blender on the next Undo / Redo)
    subs = {True: _sum3_group(True), False: _sum3_group(False)}
    accs = {}

    def field(tag):
        """the weighted movement (deformer space) of a point - built once per tag, shared by all layers (tags x / z:
        the change of the movement per unit step in x / z, with the point's own corners). 3 columns per node."""
        if tag in accs:
            return accs[tag]
        inames = attr_names(slot, "p" if tag in ("x", "z") else tag, k)[0]
        wname = attr_names(slot, tag, k)[1]
        wl = wname if isinstance(wname, list) else [wname]
        sub = subs[dense]
        acc = None
        for g, wn in enumerate(wl):
            nd = G.node("GeometryNodeGroup")
            nd.node_tree = sub
            G.link(Dgeo, nd.inputs["Points"])
            nd.inputs["Weights"].default_value = wn
            for c in range(3):
                j = 3 * g + c
                if dense:
                    nd.inputs[f"I{c}"].default_value = j if j < k else 0
                else:
                    nd.inputs[f"I{c}"].default_value = inames[j] if j < k else ""
            if acc is not None:
                G.link(acc, nd.inputs["Acc"])
            acc = nd.outputs[0]
        accs[tag] = G.xyz(acc)
        return accs[tag]

    def moved(tag, src, M):
        dx, dy, dz = field(tag)
        tx = G.math('ADD', G.math('MULTIPLY', dx, float(M[0][0])), G.math('MULTIPLY', dz, float(M[0][2])))
        tz = G.math('ADD', G.math('MULTIPLY', dx, float(M[2][0])), G.math('MULTIPLY', dz, float(M[2][2])))
        return G.vmath('ADD', src, G.combine(tx, 0.0, tz))         # depth (Y) stays the drawing's own

    geo = gi.outputs[0]
    for lname, M in items:
        s = G.node("GeometryNodeInputNamedLayerSelection")
        s.inputs[0].default_value = lname
        sel = s.outputs[0]
        # (12-05) both new handles worked out on the drawing as it is (Set Position drags the handles along, and
        # an Aligned handle set on one side turns the other): stored first, set after as Free handles
        hp = G.node("GeometryNodeInputCurveHandlePositions")
        for tag, key in (("l", "Left"), ("r", "Right")):
            st = G.node("GeometryNodeStoreNamedAttribute", data_type='FLOAT_VECTOR', domain='POINT')
            st.inputs["Name"].default_value = f"bh_n{tag}"
            G.link(geo, st.inputs["Geometry"])
            G.link(sel, st.inputs["Selection"])
            G.link(moved(tag, hp.outputs[key], M), st.inputs["Value"])
            geo = st.outputs[0]
        setp = G.node("GeometryNodeSetPosition")
        G.link(geo, setp.inputs["Geometry"])
        G.link(sel, setp.inputs["Selection"])
        G.link(moved("p", G.node("GeometryNodeInputPosition").outputs[0], M), setp.inputs["Position"])
        geo = setp.outputs[0]
        # (Set Handle Positions does nothing on Grease Pencil in Blender 5.2: the handle attributes are written
        #  directly, as Free handles)
        for side in ("left", "right"):
            geo = _store(G, geo, sel, f"handle_type_{side}", 'INT8', 0)
        for tag, side in (("l", "left"), ("r", "right")):
            geo = _store(G, geo, sel, f"handle_{side}", 'FLOAT_VECTOR', G.named(f"bh_n{tag}", 'FLOAT_VECTOR'))
        for tag in ("l", "r"):
            rm = G.node("GeometryNodeRemoveAttribute")
            G.link(geo, rm.inputs["Geometry"])
            rm.inputs["Name"].default_value = f"bh_n{tag}"
            geo = rm.outputs[0]
        geo = _keep_smooth(G, geo, sel)
        if width:                                        # the lines' width x sqrt(how much the area grows there)
            gx, gz = field("x"), field("z")
            det = G.math('SUBTRACT', G.math('MULTIPLY', G.math('ADD', gx[0], 1.0), G.math('ADD', gz[2], 1.0)),
                         G.math('MULTIPLY', gz[0], gx[2]))
            sc_ = G.math('SQRT', G.math('MAXIMUM', det, 0.0025))
            rad = G.node("GeometryNodeInputRadius").outputs[0]
            st = G.node("GeometryNodeSetCurveRadius")
            G.link(geo, st.inputs[0])
            G.link(sel, st.inputs["Selection"])
            G.link(G.math('MULTIPLY', rad, sc_), st.inputs["Radius"])
            geo = st.outputs[0]
    G.link(geo, go.inputs[0])
    return ng


def _store(G, geo, sel, name, dtype, value):
    st = G.node("GeometryNodeStoreNamedAttribute", data_type=dtype, domain='POINT')
    st.inputs["Name"].default_value = name
    G.link(geo, st.inputs["Geometry"])
    G.link(sel, st.inputs["Selection"])
    if isinstance(value, (int, float)):
        st.inputs["Value"].default_value = value
    else:
        G.link(value, st.inputs["Value"])
    return st.outputs[0]


def _keep_smooth(G, geo, sel):
    """(12-05) a smooth point (bh_g1) keeps its two handles on one line after the bend (each keeps its length)"""
    bm = G.node("FunctionNodeBooleanMath", operation='AND')
    G.link(sel, bm.inputs[0])
    G.link(G.named("bh_g1", 'BOOLEAN'), bm.inputs[1])
    sel2 = bm.outputs[0]
    P = G.node("GeometryNodeInputPosition").outputs[0]
    hp = G.node("GeometryNodeInputCurveHandlePositions")
    L = G.vmath('SUBTRACT', hp.outputs["Left"], P)
    R = G.vmath('SUBTRACT', hp.outputs["Right"], P)
    st = G.node("GeometryNodeStoreNamedAttribute", data_type='FLOAT_VECTOR', domain='POINT')
    st.inputs["Name"].default_value = "bh_g1d"
    G.link(geo, st.inputs["Geometry"])
    G.link(sel2, st.inputs["Selection"])
    G.link(G.vmath('NORMALIZE', G.vmath('SUBTRACT', R, L)), st.inputs["Value"])
    geo = st.outputs[0]
    for side, key, sign in (("left", "Left", -1.0), ("right", "Right", 1.0)):
        P_ = G.node("GeometryNodeInputPosition").outputs[0]
        hp_ = G.node("GeometryNodeInputCurveHandlePositions")
        ln = G.vmath('LENGTH', G.vmath('SUBTRACT', hp_.outputs[key], P_))
        dn = G.named("bh_g1d", 'FLOAT_VECTOR')
        geo = _store(G, geo, sel2, f"handle_{side}", 'FLOAT_VECTOR',
                     G.vmath('ADD', P_, G.vmath('SCALE', dn, scale=G.math('MULTIPLY', ln, sign))))
    rm = G.node("GeometryNodeRemoveAttribute")
    G.link(geo, rm.inputs["Geometry"])
    rm.inputs["Name"].default_value = "bh_g1d"
    return rm.outputs[0]


def ensure_modifier(ob, e):
    n = n_points(e)
    md = ob.modifiers.get(_mod_name(e))
    tl = targets(ob, e)
    if n < 3 or not tl:
        if md is not None:
            ng = md.node_group
            ob.modifiers.remove(md)
            if ng is not None and ng.users == 0:
                bpy.data.node_groups.remove(ng)
        return None
    slot = _slot(ob, e)
    items = []
    for L in tl:
        A = rel_matrix(ob, e, L)
        Minv = np.linalg.inv(A[:3, :3]) if abs(np.linalg.det(A[:3, :3])) > 1e-12 else np.eye(3)
        items.append((L.name, np.round(Minv, 4).tolist()))     # (rounding noise from pivot moves: no rebuild)
    k = n_corners(e)
    dense = is_dense(e)
    wf = width_follows(e)
    key = repr((items, n, slot, "sa1", k, dense, "sum3", wf, "g1c"))
    if md is None or md.node_group is None or md.node_group.get("bh_key") != key:
        ng = build_group(e, slot, items, n, k, dense, wf)
        ng["bh_key"] = key
        if md is None:
            md = ob.modifiers.new(_mod_name(e), 'NODES')
            try:                                        # deform first (before the line / colour opacity modifiers)
                ob.modifiers.move(ob.modifiers.find(md.name), 0)
            except (AttributeError, TypeError, RuntimeError):
                pass
        md.node_group = ng
        md.show_in_editmode = False                     # edit the drawings undeformed (like Toon Boom)
    return md


# ================================================================ create / remove
def _unique_layer_name(ob, base):
    names = {L.name for L in ob.data.layers}
    if base not in names:
        return base
    k = 2
    while f"{base} {k}" in names:
        k += 1
    return f"{base} {k}"


def _fill_splines(cu, P):
    """Spline 0 (now) and spline 1 (rest) = the mesh points P."""
    while len(cu.splines):
        cu.splines.remove(cu.splines[0])
    if P is None or len(P) == 0:
        return
    for _ in range(2):
        sp = cu.splines.new('BEZIER')
        sp.bezier_points.add(len(P) - 1)
        for bp, p in zip(sp.bezier_points, P):
            bp.handle_left_type = bp.handle_right_type = 'FREE'
            bp.co = bp.handle_left = bp.handle_right = Vector(p)


def new_deformer(context, ob, name="Envelope", peg=None, below=None):
    """An empty deformer (no mesh yet) with its own hidden layer (its timeline row)."""
    from . import masks
    L = ob.data.layers.new(_unique_layer_name(ob, name))
    L.hide = True                   # drawn by the add-on (points + lines); its keys stay movable in the timeline
    try:
        L.use_onion_skinning = False
    except AttributeError:
        pass
    if below is not None:
        masks.place_above(ob.data, L, below)
    if peg is not None:
        w = core.layer_world_matrix(ob, L)
        L.parent = peg
        context.view_layer.update()
        core.keep_layer_world(ob, L, w)
    cu = bpy.data.curves.new(f"Deformer · {L.name}", 'CURVE')
    cu.dimensions = '3D'
    ensure_action(cu)
    e = bpy.data.objects.new(f"Deformer · {L.name}", cu)
    e[ENV_FLAG] = True
    e["bh_character"] = ob.name
    e["bh_layers"] = ""
    e["bh_layer"] = L.name
    e.hide_render = True
    e.display_type = 'WIRE'
    core.peg_collection(context).objects.link(e)
    e.hide_set(True)
    _slot(ob, e)
    sync_space(ob, e)
    ob.data.update_tag()
    return e


def set_mesh(ob, e, P, nc, T, rb=None):
    """A new rest mesh (only while it has no keys): the deformer layer keeps one keyframe = this mesh. rb: the
    rest outline's bends (left, right) (n, 3) - a Bezier outline (12-05)."""
    _fill_splines(e.data, P)
    if rb is not None and len(rb) == 2 and len(rb[0]) == len(P):
        set_rest_bends(e, rb[0], rb[1])
    elif "bh_rbend" in e:
        del e["bh_rbend"]
    e["bh_loops"] = _loops(nc)
    e["bh_nc"] = sum(_loops(nc))
    e["bh_tris"] = [int(x) for x in np.asarray(T).ravel()]
    L = layer_of(ob, e)
    if L is not None:
        f0 = first_frame(L)
        if f0 is None:
            was = L.lock
            L.lock = False
            f0 = L.frames.new(bpy.context.scene.frame_start)
            L.lock = was
        for f in [f for f in L.frames if f != f0]:
            L.frames.remove(f.frame_number)
        write_mesh(ob, f0.drawing, P, nc, rest_bends(e))
    _clear_keys(e.data)
    _drop_empty(e.data)
    _keysig.pop(e.name, None)
    for k in [k for k in _bakesig if k[0] == e.name]:
        _bakesig.pop(k, None)
    bake(ob, e, force=True)
    ensure_modifier(ob, e)
    ob.data.update_tag()


def fit_to_part(context, ob, e, margin=0.04):
    """(12-12, ri2) 'Fit Outline to Part': the mesh moves onto the part(s) it bends - first the whole mesh to the
    part's box, then each outline point out / in to the part's edge (+ a small margin). Same points, same order:
    pins and inner points come along, and every key keeps its pose (moved by the same amount as the rest mesh).
    Returns an error text or None."""
    if is_empty(e):
        return "The deformer has no mesh yet: Edit Deformer first"
    Q = []
    for L in targets(ob, e):
        cur = context.scene.frame_current
        fr = max((f for f in L.frames if f.frame_number <= cur), key=lambda f: f.frame_number, default=None) \
            or first_frame(L)
        d = fr.drawing if fr is not None else None
        pos = d.attributes.get("position") if d is not None else None
        if pos is None or not len(pos.data):
            continue
        P = np.zeros(len(pos.data) * 3, np.float32)
        pos.data.foreach_get("vector", P)
        P = P.reshape(-1, 3).astype(np.float64)
        A = rel_matrix(ob, e, L)
        Q.append((A[:3, :3] @ P.T).T + A[:3, 3])
    if not Q:
        return "The part has no drawing on this frame to fit to"
    Q = np.concatenate(Q)[:, [0, 2]]
    R = rest_array(e)
    n, nc = len(R), outline_count(e)
    loops = loops_of(e)
    R2 = R[:, [0, 2]]
    lo, hi = Q.min(0), Q.max(0)
    size = float(np.linalg.norm(hi - lo)) or 1.0
    pad = margin * size
    # 1) the whole mesh onto the part's box (a copy made for the other side / another part lands on it)
    olo, ohi = R2[:nc].min(0), R2[:nc].max(0)
    span = np.where(ohi - olo > 1e-9, ohi - olo, 1.0)
    N2 = (R2 - olo) / span * ((hi + pad) - (lo - pad)) + (lo - pad)
    # 2) each outline point out / in along the ray from its loop's middle to the part's edge (+ margin)
    starts = np.r_[0, np.cumsum(loops)].astype(int)
    cents = [N2[starts[i]:starts[i + 1]].mean(0) for i in range(len(loops))]
    near = np.argmin([[np.linalg.norm(q - c) for c in cents] for q in Q], axis=1) if len(cents) > 1 \
        else np.zeros(len(Q), int)
    for li in range(len(loops)):
        c = cents[li]
        mine = Q[near == li] - c
        if not len(mine):
            continue
        ang = np.arctan2(mine[:, 1], mine[:, 0])
        rad = np.linalg.norm(mine, axis=1)
        nb = 72                                          # the part's edge seen from the middle, every 5 degrees
        b = ((ang + np.pi) / (2 * np.pi) * nb).astype(int) % nb
        prof = np.full(nb, np.nan)
        for j in range(nb):
            if (b == j).any():
                prof[j] = rad[b == j].max()
        have = np.flatnonzero(~np.isnan(prof))
        if not len(have):
            continue
        xs = np.r_[have - nb, have, have + nb]           # (gaps filled round the circle)
        prof = np.interp(np.arange(nb), xs, np.r_[prof[have], prof[have], prof[have]])
        for i in range(starts[li], starts[li + 1]):
            v = N2[i] - c
            if np.linalg.norm(v) < 1e-12:
                continue
            x = (np.arctan2(v[1], v[0]) + np.pi) / (2 * np.pi) * nb - 0.5
            r = float(np.interp(x, np.arange(-1, nb + 1), np.r_[prof[-1], prof, prof[0]])) + pad
            N2[i] = c + v / np.linalg.norm(v) * r
    NEW = R.copy()
    NEW[:, 0], NEW[:, 2] = N2[:, 0], N2[:, 1]
    delta = NEW - R
    T = triangulate(NEW, loops)
    if T is None or not len(T):
        return "Couldn't build a mesh on that shape"
    # the keys (poses) keep what they do, moved as the rest mesh moved
    D = layer_of(ob, e)
    keep = []
    f0 = first_frame(D) if D is not None else None
    for f in (sorted(D.frames, key=lambda f: f.frame_number) if D is not None else []):
        P = frame_positions(f.drawing, n)
        if P is None:
            continue
        if f == f0 and np.abs(P - R).max(initial=0.0) < 1e-7:
            continue
        keep.append((f.frame_number, P + delta, *_bend_attrs(f.drawing, n)))
    rb = rest_bends(e)
    set_mesh(ob, e, NEW, loops, T, rb)
    RL, RR = rest_bends(e)
    for fn, P, BL, BR in keep:
        fr = frame_at(D, fn)
        if fr is None:
            was = D.lock
            D.lock = False
            fr = D.frames.new(fn)
            D.lock = was
        write_mesh(ob, fr.drawing, P, loops, (BL + RL, BR + RR))
        _write_bend_attrs(fr.drawing, BL, BR)
    for bp, co in zip(live(e), NEW):
        bp.co = Vector(co)
    rebuild_keys(ob, e, force=True)
    bake(ob, e, force=True)
    e.data.update_tag()
    ob.data.update_tag()
    return None


def remove(ob, e):
    md = ob.modifiers.get(_mod_name(e))
    if md is not None:
        ng = md.node_group
        ob.modifiers.remove(md)
        if ng is not None and ng.users == 0:
            bpy.data.node_groups.remove(ng)
    L = layer_of(ob, e)
    if L is not None:
        ob.data.layers.remove(L)
    cu = e.data
    bpy.data.objects.remove(e, do_unlink=True)
    if cu.users == 0:
        bpy.data.curves.remove(cu)
    ob.data.update_tag()


def set_targets(ob, e, names):
    names = [x for x in names if x]
    if env_layers(e) != names:
        e["bh_layers"] = "\n".join(names)
        bake(ob, e)
        ensure_modifier(ob, e)


# ================================================================ driven deformers: Puppet pins / Bones (Make Deformer)
# A deformer made from Smart Transform keeps its handles: some of its mesh points are pins (Puppet) or joints
# (Bones). Posing moves only the handles; every other mesh point follows them (rigid MLS for pins, the bones'
# blended turn + stretch for joints). Keys and render are the Envelope's own.
def drive_kind(e):
    return e.get("bh_drive", "") if e is not None else ""


def label(e):
    """the deformer's row name: the part(s) it bends + its kind, e.g. "Head Puppet" (user 12-11)"""
    kind = {"PUPPET": "Puppet", "BONES": "Bones"}.get(drive_kind(e), "Envelope")
    parts = env_layers(e)
    return (", ".join(parts) + " " + kind) if parts else e.name.split(" · ")[-1]


def handles(e):
    return [int(i) for i in e.get("bh_handles", [])]


def handle_parents(e):
    return [int(i) for i in e.get("bh_parents", [])]


def _rot(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s], [s, c]])


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


REGION_DEFAULT = 0.35          # (12-05) a bone's region radius, x its length (Moho's Bone Strength)


def bone_radii(J, bones, radius=None, factor=REGION_DEFAULT):
    """per bone (same order as bones): its region radius (radius: per joint i - the bone ending at i - or None)"""
    out = []
    for p_, i in bones:
        L = float(np.linalg.norm(np.asarray(J[i]) - np.asarray(J[p_])))
        r = None
        try:
            r = float(radius[i]) if radius is not None and i < len(radius) and radius[i] is not None else None
        except (TypeError, ValueError):
            r = None
        out.append(r if r is not None and r > 0 else max(factor * L, 1e-6))
    return out


def bone_weights(P, J, bones, blend=0.3, mode='FLEXI', radius=None):
    """how much each bone carries each point (n, bones), rows sum to 1. Near a joint the two bones share the
    points over a zone of +-blend/2 of the bone's length (the line bends round, not in a kink); away from the
    joints the nearest bone rules.
    (12-05) mode 'REGION' (Moho's region binding): each bone pulls only inside its capsule (radius per bone, fading
    to nothing at the edge); a point inside no capsule follows the nearest bone. 'FLEXI': every bone counts."""
    if mode == 'REGION' and bones:
        Wf = bone_weights(P, J, bones, blend, 'FLEXI')
        rad = bone_radii(J, bones, radius)
        D = []
        for p_, i in bones:
            a, b = np.asarray(J[p_]), np.asarray(J[i])
            ab = b - a
            t = np.clip(((P - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1)
            D.append(np.linalg.norm(P - (a + t[:, None] * ab), axis=1))
        D = np.stack(D, 1)                                            # (n, bones) distance to each bone
        R = np.array(rad)[None]
        x = np.clip(1.0 - D / R, 0.0, 1.0)
        inside = x * x * (3 - 2 * x)                                  # 1 on the bone, 0 at its region's edge
        W = Wf * inside
        tau = 0.15 * float(np.mean(rad))                              # outside every region: the nearest bone
        near = np.exp(-(D - D.min(1, keepdims=True)) / max(tau, 1e-9))
        near = near / near.sum(1, keepdims=True)
        s = W.sum(1, keepdims=True)
        k = np.clip(s / 0.05, 0.0, 1.0)                               # (a soft hand-over at the edge)
        W = k * (W / np.maximum(s, 1e-12)) + (1 - k) * near
        return W / W.sum(1, keepdims=True)
    has_child = {p_ for p_, _i in bones}
    has_parent = {i for _p, i in bones}
    try:
        bl = [float(x) for x in blend]                  # (12-05) per joint
    except TypeError:
        bl = None

    def hw(j):
        v = bl[j] if bl is not None and 0 <= j < len(bl) else (float(blend) if bl is None else 0.3)
        return max(v, 1e-3) * 0.5
    W = []
    for p_, i in bones:
        a, b = J[p_], J[i]
        ab = b - a
        L2 = max(float(ab @ ab), 1e-12)
        tt = ((P - a) @ ab) / L2
        t = np.clip(tt, 0, 1)
        dist = np.linalg.norm(P - (a + t[:, None] * ab), axis=1)
        w = 1.0 / (dist ** 2 + 0.0025 * L2)
        if p_ in has_parent:                       # a bone before this one: share around the start
            h = hw(p_)
            w = w * (0.02 + 0.98 * _smooth(-h, h, tt))
        if i in has_child:                         # a bone after: share around the end
            h = hw(i)
            w = w * (0.02 + 0.98 * _smooth(1 + h, 1 - h, tt))
        W.append(w)
    W = np.stack(W, 1)
    return W / W.sum(1, keepdims=True)


def bones_deform(P, J, par, ang, stretch, root, blend=None, mode='FLEXI', radius=None):
    """points P (n,2) bent by bones (joint i hangs on par[i]); ang / stretch per joint, root = the root's move"""
    n = len(J)
    acc, Jn = [0.0] * n, [None] * n
    for i in range(n):
        if par[i] < 0:
            Jn[i] = J[i] + root
        else:
            acc[i] = acc[par[i]] + ang[i]
            Jn[i] = Jn[par[i]] + _rot(acc[i]) @ ((J[i] - J[par[i]]) * stretch[i])
    bones = [(par[i], i) for i in range(n) if par[i] >= 0]
    if not bones:
        return P + root
    if mode == 'CURVE':                                  # (12-05) along a curve through the joints (Bend Path)
        return curve_deform(P, J, Jn, par)
    W = bone_weights(P, J, bones, 0.3 if blend is None else blend, mode, radius)
    # (12-05) the bones' TURNS are blended, not where each would put the point: each point turns round its own
    # spot on the bones (at a joint: the joint) by the blended turn - the drawing bends round smoothly and keeps its
    # length (averaging positions squashed the inside of a bend)
    th = np.array([acc[i] for _p, i in bones])
    tb = W @ th                                                   # (n,) each point's turn
    C = 0.0
    for k_, (p_, i) in enumerate(bones):
        a, b = J[p_], J[i]
        ab = b - a
        t = np.clip(((P - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1)
        C = C + W[:, k_:k_ + 1] * (a + t[:, None] * ab)         # the point's spot on its bones
    Tc, Sx = 0.0, 0.0
    for k_, (p_, i) in enumerate(bones):
        a, b = J[p_], J[i]
        ab = b - a
        k = stretch[i]
        Vc, Vx = C - a, P - C
        if abs(k - 1.0) > 1e-9:
            u = ab / (np.linalg.norm(ab) or 1.0)
            Vc = Vc + (k - 1.0) * (Vc @ u)[:, None] * u[None]
            Vx = Vx + (k - 1.0) * (Vx @ u)[:, None] * u[None]
        Tc = Tc + W[:, k_:k_ + 1] * (Jn[p_] + Vc @ _rot(acc[i]).T)   # where each bone takes that spot
        Sx = Sx + W[:, k_:k_ + 1] * Vx
    c, s = np.cos(tb), np.sin(tb)
    return Tc + np.stack([c * Sx[:, 0] - s * Sx[:, 1], s * Sx[:, 0] + c * Sx[:, 1]], 1)


CURVE_PER = 24          # (12-05) Curve binding: samples per joint-to-joint piece of the curve


def _spine(Q, per=CURVE_PER):
    """a smooth curve through the points Q (centripetal Catmull-Rom) as a fine polyline"""
    Q = np.asarray(Q, float)
    if len(Q) < 2:
        return Q.copy()
    if len(Q) > 2:                                       # (the ends carry on the curve's bend, not straight)
        E = np.vstack([3 * Q[0] - 3 * Q[1] + Q[2], Q, 3 * Q[-1] - 3 * Q[-2] + Q[-3]])
    else:
        E = np.vstack([2 * Q[0] - Q[1], Q, 2 * Q[-1] - Q[-2]])
    out = [Q[0]]
    for k in range(len(Q) - 1):
        p0, p1, p2, p3 = E[k], E[k + 1], E[k + 2], E[k + 3]
        t0 = 0.0
        t1 = t0 + max(float(np.linalg.norm(p1 - p0)) ** 0.5, 1e-6)
        t2 = t1 + max(float(np.linalg.norm(p2 - p1)) ** 0.5, 1e-6)
        t3 = t2 + max(float(np.linalg.norm(p3 - p2)) ** 0.5, 1e-6)
        for t in np.linspace(t1, t2, per + 1)[1:]:
            a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
            a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
            a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
            b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
            b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
            out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
    return np.array(out)


def _frames(C):
    """arc length, unit tangents and normals at each polyline point (smooth: averaged at the points)"""
    d = np.diff(C, axis=0)
    L = np.linalg.norm(d, axis=1)
    s = np.r_[0.0, np.cumsum(L)]
    Ts = d / np.maximum(L, 1e-12)[:, None]
    T = np.vstack([Ts[:1], Ts[:-1] + Ts[1:], Ts[-1:]])
    T /= np.maximum(np.linalg.norm(T, axis=1), 1e-12)[:, None]
    return s, T, np.stack([-T[:, 1], T[:, 0]], 1)


def _project(P, C, s):
    """each point's place along the polyline C: arc length (beyond the ends: along the end's tangent) and the
    segment it is on"""
    best_d = np.full(len(P), np.inf)
    best_s = np.zeros(len(P))
    A, B = C[:-1], C[1:]
    AB = B - A
    LL = np.maximum((AB ** 2).sum(1), 1e-18)
    nseg = len(A)
    for a0 in range(0, len(P), 2048):
        Q = P[a0:a0 + 2048]
        t = ((Q[:, None] - A[None]) * AB[None]).sum(2) / LL[None]
        lo = np.zeros(nseg)
        hi = np.ones(nseg)
        lo[0] = -np.inf                                  # (the first / last piece go on past the ends)
        hi[-1] = np.inf
        t = np.clip(t, lo[None], hi[None])
        X = A[None] + t[..., None] * AB[None]
        d = ((Q[:, None] - X) ** 2).sum(2)
        k = np.argmin(d, 1)
        r = np.arange(len(Q))
        best_d[a0:a0 + 2048] = d[r, k]
        best_s[a0:a0 + 2048] = s[k] + t[r, k] * np.sqrt(LL[k])
    return best_s


def _at(C, s, T, N, q):
    """the point at arc length q along C (straight on past the ends) and its normal there"""
    q = np.asarray(q, float)
    k = np.clip(np.searchsorted(s, q, side='right') - 1, 0, len(s) - 2)
    seg = np.maximum(s[k + 1] - s[k], 1e-12)
    f = (q - s[k]) / seg
    X = C[k] + (C[k + 1] - C[k]) * f[:, None]
    fc = np.clip(f, 0.0, 1.0)[:, None]
    Nq = N[k] * (1 - fc) + N[k + 1] * fc
    Nq /= np.maximum(np.linalg.norm(Nq, axis=1), 1e-12)[:, None]
    return X, Nq


def _chains(par):
    """the root-to-tip paths of a joint tree (joint indices)"""
    n = len(par)
    kids = [[] for _ in range(n)]
    for i, p in enumerate(par):
        if p >= 0:
            kids[p].append(i)
    out = []
    for i in range(n):
        if par[i] >= 0 and not kids[i]:
            path = [i]
            while par[path[-1]] >= 0:
                path.append(par[path[-1]])
            out.append(path[::-1])
    return out


def curve_deform(P, J, Jn, par):
    """(12-05, approved: Inkscape's Bend Path) the drawing bends along a smooth curve through the joints: every
    point keeps how far ALONG the curve it is (scaled with the curve's length) and how far ACROSS it - for eyelids,
    a mouth, brows, hair. A tree of joints: each root-to-tip path is a curve; a point follows the nearest one (blended
    where they meet)."""
    P = np.asarray(P, float)
    chains = _chains(par)
    if not chains or len(P) == 0:
        return P.copy()
    outs, D = [], []
    for ch in chains:
        C0 = _spine([np.asarray(J[i], float) for i in ch])
        C1 = _spine([np.asarray(Jn[i], float) for i in ch])
        s0, T0, N0 = _frames(C0)
        s1, T1, N1 = _frames(C1)
        q0 = _project(P, C0, s0)
        X0, Nq0 = _at(C0, s0, T0, N0, q0)
        y = ((P - X0) * Nq0).sum(1)
        x = ((P - X0) * np.stack([Nq0[:, 1], -Nq0[:, 0]], 1)).sum(1)     # (the little rest along it: exact at rest)
        # how far along: piece by piece (joint to joint), so a bend at the tip doesn't slide the root's drawing
        kn0, kn1 = s0[::CURVE_PER], s1[::CURVE_PER]
        q1 = np.interp(q0, kn0, kn1)
        r0 = (kn1[1] - kn1[0]) / max(kn0[1] - kn0[0], 1e-12)
        r1 = (kn1[-1] - kn1[-2]) / max(kn0[-1] - kn0[-2], 1e-12)
        q1 = np.where(q0 < 0, q0 * r0, q1)
        q1 = np.where(q0 > kn0[-1], kn1[-1] + (q0 - kn0[-1]) * r1, q1)
        X1, Nq1 = _at(C1, s1, T1, N1, q1)
        outs.append(X1 + y[:, None] * Nq1 + x[:, None] * np.stack([Nq1[:, 1], -Nq1[:, 0]], 1))
        D.append(((P - X0) ** 2).sum(1))
    if len(chains) == 1:
        return outs[0]
    D = np.stack(D, 1)
    span = float(np.ptp(np.asarray(J, float), axis=0).max()) or 1.0
    sig2 = (0.05 * span) ** 2
    W = np.exp(-(D - D.min(1, keepdims=True)) / sig2)
    W /= W.sum(1, keepdims=True)
    return np.einsum('nk,knd->nd', W, np.stack(outs, 0))


def auto_radii(P, J, bones, floor=0.2):
    """(12-05) each bone's region big enough for the drawing it carries: the points nearest to it (95%, + 10%)"""
    if not bones or len(P) == 0:
        return [None] * len(bones)
    D = []
    for p_, i in bones:
        a, b = np.asarray(J[p_]), np.asarray(J[i])
        ab = b - a
        t = np.clip(((P - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1)
        D.append(np.linalg.norm(P - (a + t[:, None] * ab), axis=1))
    D = np.stack(D, 1)
    own = np.argmin(D, 1)
    out = []
    for k_, (p_, i) in enumerate(bones):
        L = float(np.linalg.norm(np.asarray(J[i]) - np.asarray(J[p_])))
        ds = D[own == k_, k_]
        r = 1.1 * float(np.percentile(ds, 95)) if len(ds) else REGION_DEFAULT * L
        out.append(max(r, floor * L, 1e-6))
    return out


def bone_mode(e):
    """(12-05) 'REGION' (new Bones deformers) or 'FLEXI' (older ones, as they were)"""
    return e.get("bh_bind", "FLEXI") if e is not None else 'FLEXI'


def bone_radius_list(e):
    """per joint: its bone's region radius (deformer units); one not set = big enough for the drawing it carries"""
    if e is None:
        return None
    H, par = handles(e), handle_parents(e)
    r = list(e.get("bh_radius", []))
    r = [float(x) if float(x) > 0 else None for x in r] + [None] * (len(H) - len(r))
    if all(x is not None for k, x in enumerate(r) if k < len(par) and par[k] >= 0):
        return r
    R = rest_array(e)[:, [0, 2]]
    J = R[H]
    bones = [(par[k], k) for k in range(len(H)) if par[k] >= 0]
    inner = R[outline_count(e):] if len(R) > outline_count(e) else R
    auto = auto_radii(inner, J, bones)
    for (p_, k), a in zip(bones, auto):
        if r[k] is None:
            r[k] = a
    return r


def bone_rad(e, k):
    """joint k's bone region radius (deformer units), default = REGION_DEFAULT x its rest length"""
    H, par = handles(e), handle_parents(e)
    if k >= len(H) or par[k] < 0:
        return None
    R = rest_array(e)
    rl = bone_radius_list(e)
    if rl is not None and k < len(rl) and rl[k]:
        return rl[k]
    return REGION_DEFAULT * float(np.linalg.norm(R[H[k]][[0, 2]] - R[H[par[k]]][[0, 2]]))


def bone_rad_dot(e, i):
    """(mesh point i = a joint) the dot on its bone's region edge, where it shows now (deformer space), or None"""
    H, par = handles(e), handle_parents(e)
    if i not in H:
        return None
    k = H.index(i)
    r = bone_rad(e, k)
    if r is None:
        return None
    pts = live(e)
    a, b = np.array(pts[H[par[k]]].co[:]), np.array(pts[i].co[:])
    v = (b - a)[[0, 2]]
    L = float(np.hypot(*v)) or 1.0
    m = (a + b) / 2
    return m + np.array([-v[1] / L * r, 0.0, v[0] / L * r])


def refollow_keys(ob, e):
    """(Bones / Puppet) its rig changed (a region's radius): every key's mesh again from its joints / pins"""
    L = layer_of(ob, e)
    if L is None or is_empty(e):
        return
    n = n_points(e)
    keep = live_array(e)
    for f in L.frames:
        P = frame_positions(f.drawing, n)
        if P is None:
            continue
        for bp, p in zip(live(e), P):
            bp.co = Vector(p)
        follow_handles(e)
        write_mesh(ob, f.drawing, live_array(e), loops_of(e))
    for bp, p in zip(live(e), keep):
        bp.co = Vector(p)
    follow_handles(e)
    rebuild_keys(ob, e, force=True)
    ob.data.update_tag()


def set_bone_radius(e, j, r):
    n = len(handles(e))
    cur = list(e.get("bh_radius", [0.0] * n))
    cur += [0.0] * (n - len(cur))
    cur[j] = float(max(r, 0.0))
    e["bh_radius"] = cur


def bone_pose(e, joints_now):
    """(turn, stretch, root) per joint from where the joints are now"""
    H, par = handles(e), handle_parents(e)
    R = rest_array(e)[:, [0, 2]][H]
    ang, st, acc = [0.0] * len(H), [1.0] * len(H), [0.0] * len(H)
    root = np.zeros(2)
    for i in range(len(H)):
        p_ = par[i]
        if p_ < 0:
            root = joints_now[i] - R[i]
            continue
        r = R[i] - R[p_]
        v = joints_now[i] - joints_now[p_]
        a_world = np.arctan2(v[1], v[0]) - np.arctan2(r[1], r[0])
        ang[i] = a_world - acc[p_]
        acc[i] = acc[p_] + ang[i]
        st[i] = (np.linalg.norm(v) / (np.linalg.norm(r) or 1e-9)) if e.get("bh_stretch") else 1.0
    return ang, st, root


def pin_lever(e):
    """(Puppet) a pin handle's resting lever (deformer space, along +X): an eighth of the mesh's size"""
    R = rest_array(e)[:, [0, 2]]
    span = float(np.ptp(R, axis=0).max()) if len(R) else 1.0
    return np.array([max(span, 1e-3) * 0.125, 0.0, 0.0])


def pin_handle(e, h):
    """where pin h's handle shows now (deformer space)"""
    BL, _BR = bends(e)
    return np.array(live(e)[h].co[:]) + pin_lever(e) + BL[h]


def pin_geo_d2(e, n_mesh):
    """(12-05) (n, pins) squared distances ALONG the drawing (stored at Make Deformer), or None"""
    g = e.get("bh_geo")
    H = handles(e)
    if g is None or not H or len(g) != n_mesh * len(H):
        return None
    return np.array(list(g), float).reshape(n_mesh, len(H)) ** 2


def pin_twist(e, R, new, pins_now, alpha=1.0, D2=None):
    """(12-05) Puppet pin handles: turning a pin's handle turns the drawing around that pin, pulling it longer /
    shorter scales it there - fading with distance like the pins' own pull. Untouched handles change nothing."""
    H = handles(e)
    BL, _BR = bends(e)
    base = pin_lever(e)[[0, 2]]
    rot, scl = [], []
    for h in H:
        v = base + BL[h][[0, 2]]
        rot.append(math.atan2(v[1], v[0]) - math.atan2(base[1], base[0]))
        scl.append(max(float(np.linalg.norm(v)), 1e-6) / max(float(np.linalg.norm(base)), 1e-6))
    rot, scl = np.array(rot), np.array(scl)
    if np.abs(rot).max(initial=0) < 1e-9 and np.abs(scl - 1).max(initial=0) < 1e-9:
        return new
    p = R[H]
    d2 = ((p[None] - R[:, None]) ** 2).sum(-1) if D2 is None else D2
    w = 1.0 / (d2 ** alpha + 1e-12)
    w = w / w.sum(1, keepdims=True)                      # (n, pins): how much each pin rules each point
    out = new.copy()
    for k in range(len(H)):
        if abs(rot[k]) < 1e-9 and abs(scl[k] - 1) < 1e-9:
            continue
        c = np.asarray(pins_now[k], float)
        a = w[:, k] * rot[k]
        f = scl[k] ** w[:, k]
        v = out - c
        ca, sa = np.cos(a), np.sin(a)
        out = c + f[:, None] * np.stack([ca * v[:, 0] - sa * v[:, 1], sa * v[:, 0] + ca * v[:, 1]], 1)
    return out


def follow_handles(e):
    """every mesh point follows the handles where they are now (live)"""
    kind = drive_kind(e)
    H = handles(e)
    if not kind or not H:
        return
    R3 = rest_array(e)
    R = R3[:, [0, 2]]
    pts = live(e)
    Lv = np.array([bp.co[:] for bp in pts], dtype=np.float64)
    if kind == 'PUPPET':
        from .harmony_tools import _mls_rigid
        ns = [k for k, v in enumerate(e.get("bh_nospin", [])) if v]
        alpha = float(e.get("bh_stiffness", 1.0))
        D2 = pin_geo_d2(e, len(R))
        new = _mls_rigid(R, [[R[h], Lv[h][[0, 2]]] for h in H], alpha=alpha, nospin=ns, D2=D2)
        new = pin_twist(e, R, new, [Lv[h][[0, 2]] for h in H], alpha, D2)
    else:
        J = R[H]
        ang, st, root = bone_pose(e, Lv[H][:, [0, 2]])
        raw = e.get("bh_blend", 0.3)
        try:
            bl = [float(x) for x in raw]                # (per joint)
        except TypeError:
            bl = float(raw)
        bm, br = bone_mode(e), bone_radius_list(e)
        new = bones_deform(R, J, handle_parents(e), ang, st, root, bl, bm, br)
        Jn = bones_deform(J, J, handle_parents(e), ang, st, root, bl, bm, br)   # (the joints themselves exactly)
        new[H] = Jn if not e.get("bh_stretch") else Lv[H][:, [0, 2]]
    for i, bp in enumerate(pts):
        bp.co = Vector((float(new[i][0]), float(Lv[i][1]), float(new[i][1])))
    e.data.update_tag()


def drag_joint(e, i, target):
    """Bones: joint i goes toward target (turning its bone; longer / shorter only when stretchy); what hangs
    below it follows. -> the joints now (n,2)"""
    H, par = handles(e), handle_parents(e)
    Lv = np.array([live(e)[h].co[:] for h in H], dtype=np.float64)[:, [0, 2]]
    if par[i] < 0:                                       # the root: the whole bone chain moves
        return Lv + (np.asarray(target) - Lv[i])
    p_ = par[i]
    v0 = Lv[i] - Lv[p_]
    v1 = np.asarray(target) - Lv[p_]
    da = np.arctan2(v1[1], v1[0]) - np.arctan2(v0[1], v0[0])
    k = (np.linalg.norm(v1) / (np.linalg.norm(v0) or 1e-9)) if e.get("bh_stretch") else 1.0
    sub = {i}
    changed = True
    while changed:                                       # i and everything hanging on it
        changed = False
        for j in range(len(H)):
            if j not in sub and par[j] in sub:
                sub.add(j)
                changed = True
    out = Lv.copy()
    Rm = _rot(da)
    for j in sub:
        rel = Lv[j] - Lv[p_]
        if j == i:
            rel = rel * k
        else:                                            # (a stretched bone pushes what hangs on it along)
            rel = (Lv[i] - Lv[p_]) * k + (Lv[j] - Lv[i])
        out[j] = Lv[p_] + Rm @ rel
    return out


# ================================================================ space: the cache curve sits on the deformer layer
def sync_space(ob, e):
    L = layer_of(ob, e)
    if L is None:
        return
    if L.parent is not None:
        if e.parent != L.parent:
            e.parent = L.parent
        if e.parent_type != 'OBJECT':
            e.parent_type = 'OBJECT'
        pi = L.matrix_parent_inverse
        if any(abs(a - b) > 1e-6 for r1, r2 in zip(e.matrix_parent_inverse, pi) for a, b in zip(r1, r2)):
            e.matrix_parent_inverse = pi.copy()
        want = L.matrix_local
        if any(abs(a - b) > 1e-6 for r1, r2 in zip(e.matrix_basis, want) for a, b in zip(r1, r2)):
            e.matrix_basis = want.copy()
    else:
        if e.parent is not None:
            e.parent = None
        want = ob.matrix_world @ L.matrix_local
        if any(abs(a - b) > 1e-6 for r1, r2 in zip(e.matrix_world, want) for a, b in zip(r1, r2)):
            e.matrix_world = want.copy()


def world_points(ob, e):
    M = e.matrix_world
    return [M @ bp.co for bp in live(e)]


def outline_edges(e):
    out = set()
    s0 = 0
    for n in loops_of(e):
        for k in range(n):
            i, j = s0 + k, s0 + (k + 1) % n
            out.add((min(i, j), max(i, j)))
        s0 += n
    return out


def island_of(e, i):
    """All points of the island (outline + its inner points) point i belongs to."""
    n = n_points(e)
    adj = {k: set() for k in range(n)}
    for a, b in edges(e):
        adj[a].add(b)
        adj[b].add(a)
    seen, todo = {i}, [i]
    while todo:
        k = todo.pop()
        for j in adj.get(k, ()):
            if j not in seen:
                seen.add(j)
                todo.append(j)
    return seen


def edges(e):
    """Mesh lines (pairs of point indices): the outlines and the triangles' inner sides."""
    out = set(outline_edges(e))
    for a, b, c in tris(e).tolist():
        for i, j in ((a, b), (b, c), (c, a)):
            out.add((min(i, j), max(i, j)))
    return sorted(out)


def sync_all(ob, busy=False):
    for e in envelopes(ob):
        if layer_of(ob, e) is None:
            continue
        sync_space(ob, e)
        if busy:
            continue
        if not is_empty(e):
            rebuild_keys(ob, e)
            bake(ob, e)
        ensure_modifier(ob, e)


# ================================================================ old files: a loop envelope -> a deformer
def migrate(context, ob):
    """Envelopes from before (a curve loop without its own layer) become deformers: same points, same keys."""
    from .nodes import _fcurves
    for e in list(envelopes(ob)):
        if e.get("bh_layer"):
            continue
        names = env_layers(e)
        T0 = ob.data.layers.get(names[0]) if names else None
        old_rest = [bp.co.copy() for bp in e.data.splines[1].bezier_points] if len(e.data.splines) > 1 else []
        ad = e.data.animation_data
        fcs = _fcurves(ad.action) if ad and ad.action else []
        frames = sorted({int(round(k.co.x)) for fc in fcs for k in fc.keyframe_points})
        keyed = []
        for fn in frames:
            pts = []
            for i, bp in enumerate(e.data.splines[0].bezier_points):
                co = bp.co.copy()
                for fc in fcs:
                    if fc.data_path == f"splines[0].bezier_points[{i}].co":
                        co[fc.array_index] = fc.evaluate(fn)
                pts.append(co)
            keyed.append((fn, pts))
        # the old envelope lived in the part's own space: the new layer copies that part's place
        L = ob.data.layers.new(_unique_layer_name(ob, "Envelope"))
        L.hide = True
        if T0 is not None:
            from . import masks
            masks.place_above(ob.data, L, T0)
            if T0.parent is not None:
                L.parent = T0.parent
                context.view_layer.update()
            core.keep_layer_world(ob, L, core.layer_world_matrix(ob, T0))
        e["bh_layer"] = L.name
        md = ob.modifiers.get(_mod_name(e))           # the old modifier goes (a new one comes with the mesh)
        if md is not None:
            ng = md.node_group
            ob.modifiers.remove(md)
            if ng is not None and ng.users == 0:
                bpy.data.node_groups.remove(ng)
        e.data.animation_data_clear()
        old_name = e.name
        e.name = f"Deformer · {L.name}"
        for x in envelopes(ob):                          # (deformers riding on it follow the new name)
            if x.get("bh_ride", "") == old_name:
                x["bh_ride"] = e.name
        if len(old_rest) < 3:
            _fill_splines(e.data, None)
            continue
        P = np.array([v[:] for v in old_rest], np.float64)
        if _area(P[:, [0, 2]]) < 0:
            order = list(range(len(P)))[::-1]
        else:
            order = list(range(len(P)))
        P = P[order]
        T = triangulate(P, len(P))
        if T is None:
            _fill_splines(e.data, None)
            continue
        set_mesh(ob, e, P, len(P), T)
        if keyed:
            for fn, pts in keyed:
                fr = frame_at(L, fn)
                if fr is None:
                    was = L.lock
                    L.lock = False
                    fr = L.frames.new(fn)
                    L.lock = was
                write_mesh(ob, fr.drawing, np.array([pts[i][:] for i in order], np.float64), len(P))
            rebuild_keys(ob, e, force=True)


# ================================================================ deformer on deformer (12-05)
# A deformer can RIDE on another one (Toon Boom's deformer chains): e["bh_ride"] = the parent's name. Every frame the
# rider's mesh points (its pose + its Smart Actions) go through the parent's bend; the difference is added to the
# rider's 3rd spline (with the Smart Actions' movement), so the rider's whole pose turns / bends with the parent.
# The parts the rider bends are left out of the parent (they get its bend through the rider).
def ride_parent(ob, e):
    nm = e.get("bh_ride", "") if e is not None else ""
    if not nm or nm == e.name:
        return None
    p = bpy.data.objects.get(nm)
    if p is None or not is_envelope(p) or p.get("bh_character", "") != e.get("bh_character", ""):
        return None
    return p


def riders(ob, e, deep=False):
    out = [r for r in envelopes(ob) if r.get("bh_ride", "") == e.name and r != e]
    if deep:
        seen = {e.name}
        todo = list(out)
        out = []
        while todo:
            r = todo.pop()
            if r.name in seen:
                continue
            seen.add(r.name)
            out.append(r)
            todo += [x for x in envelopes(ob) if x.get("bh_ride", "") == r.name and x != r]
    return out


def ride_chain_ok(ob, e, parent):
    """no loops: the parent is not e itself nor one of its riders"""
    if parent is None:
        return True
    return parent != e and parent.name not in {r.name for r in riders(ob, e, deep=True)}


def set_ride(ob, e, parent):
    """e rides on parent (None = on its own)"""
    if parent is not None and not ride_chain_ok(ob, e, parent):
        return "That deformer rides on this one already"
    old = ride_parent(ob, e)
    if parent is None:
        if "bh_ride" in e:
            del e["bh_ride"]
    else:
        e["bh_ride"] = parent.name
    touched = []                                         # the parents up the chain lose / get back parts
    for x in (old, parent):
        while x is not None and x not in touched:
            touched.append(x)
            x = ride_parent(ob, x)
    for x in touched:
        bake(ob, x)
        ensure_modifier(ob, x)
    ob.data.update_tag()
    return None


def _space(ob, e):
    D = layer_of(ob, e)
    return np.array(core.layer_world_matrix(ob, D)) if D is not None else np.eye(4)


def field_at(ob, e, Q, O=None, Bd=None):
    """the movement (deformer e's space, (m, 3)) e gives points Q (its space): what its node group would do, with the
    extra movement O (n, 3) on its points and Bd (2n, 3) on its edge bends"""
    m = len(Q)
    n = n_points(e)
    if m == 0 or n < 3 or is_empty(e):
        return np.zeros((m, 3))
    R = rest_array(e)
    T = tris(e)
    idx, W = smooth_weights(R[:, [0, 2]], np.asarray(Q, float)[:, [0, 2]], softness(e), T, loops_of(e),
                            has_bendcols(e), rest_bends(e), reach(e))
    W = np.asarray(W, float)
    mv = live_array(e) - R
    if O is not None and np.shape(O) == (n, 3):
        mv = mv + O
    if idx is not None:
        return (W[:, :, None] * mv[idx]).sum(1)
    cols = [mv]
    if W.shape[1] > n:
        BL, BR = bends(e)
        if Bd is not None and np.shape(Bd) == (2 * n, 3):
            BL, BR = BL + Bd[:n], BR + Bd[n:]
        cols += [BL, BR]
    D = np.concatenate(cols)[:W.shape[1]]
    return W @ D


def ride(ob, eoffs, eboffs, frame=None):
    """adds, in place, each rider's ride movement to eoffs {name: (n, 3)} (parents first: chains work)"""
    es = [e for e in envelopes(ob) if n_points(e) >= 3 and layer_of(ob, e) is not None]
    by = {e.name: e for e in es}
    done = set()

    def depth(e):
        d, x, seen = 0, e, set()
        while True:
            p = ride_parent(ob, x)
            if p is None or p.name in seen or p.name not in by:
                return d
            seen.add(p.name)
            d += 1
            x = p
    for e in sorted(es, key=depth):
        p = ride_parent(ob, e)
        if p is None or p.name not in by or not ride_chain_ok(ob, e, p):
            continue
        if frame is not None:
            _set_live_now(e, frame)
            if p.name not in done:
                _set_live_now(p, frame)
        done |= {e.name, p.name}
        n = n_points(e)
        O = eoffs.get(e.name)
        O = np.zeros((n, 3)) if O is None or np.shape(O) != (n, 3) else np.asarray(O, float)
        M = np.linalg.inv(_space(ob, p)) @ _space(ob, e)          # rider space -> parent space
        posed = live_array(e) + O
        Q = posed @ M[:3, :3].T + M[:3, 3]
        d = field_at(ob, p, Q, eoffs.get(p.name), eboffs.get(p.name))
        dr = d @ np.linalg.inv(M[:3, :3]).T
        eoffs[e.name] = O + dr
        _ride_last[e.name] = dr
    for nm in [nm for nm in _ride_last if nm not in by or ride_parent(ob, by[nm]) is None]:
        _ride_last.pop(nm, None)
    return eoffs


_ride_last = {}                                          # {rider: (n, 3) its ride movement now} - for the overlay


def ride_shown(e):
    """(n, 3): how far the rider's points show away from where they sit (the parent's bend), or None"""
    d = _ride_last.get(e.name) if e is not None and e.get("bh_ride") else None
    return d if d is not None and len(d) == n_points(e) else None


def _spline2(e):
    cu = e.data
    n = n_points(e)
    if len(cu.splines) < 3 or len(cu.splines[2].bezier_points) != n:
        return None, None
    bps = cu.splines[2].bezier_points
    O = np.array([b.co[:] for b in bps], float).reshape(-1, 3)
    HL = np.array([b.handle_left[:] for b in bps], float).reshape(-1, 3)
    HR = np.array([b.handle_right[:] for b in bps], float).reshape(-1, 3)
    return O, np.concatenate([HL - O, HR - O])


def ride_jacobian(ob, e, p_local):
    """3x3: how a small move of the rider's point at p_local (its space) shows on screen (the parent's local turn /
    scale there) - a drag is divided by it so the point follows the mouse. None when it rides on nothing."""
    p = ride_parent(ob, e)
    if p is None:
        return None
    M = np.linalg.inv(_space(ob, p)) @ _space(ob, e)
    q = M[:3, :3] @ np.asarray(p_local, float) + M[:3, 3]
    O, Bd = _spline2(p)
    h = 1e-3
    Q = np.array([q, q + [h, 0, 0], q + [0, 0, h]])
    f = Q + field_at(ob, p, Q, O, Bd)
    J = np.eye(3)
    J[:, 0] = (f[1] - f[0]) / h
    J[:, 2] = (f[2] - f[0]) / h
    J2 = J[np.ix_([0, 2], [0, 2])]
    U, S, Vt = np.linalg.svd(J2)
    if not np.all(np.isfinite(S)) or S[0] < 1e-9:
        return None
    if S[1] / S[0] < 0.2:                                # squashed flat there (outside the parent's mesh): only
        J2 = U @ Vt                                      # its turn counts, or a drag would fly off
        if np.linalg.det(J2) < 0:
            return None
    J = np.eye(3)
    J[np.ix_([0, 2], [0, 2])] = J2
    Mi = np.linalg.inv(M[:3, :3])
    return Mi @ J @ M[:3, :3]


def has_riders(ob):
    return any(e.get("bh_ride") for e in envelopes(ob))
