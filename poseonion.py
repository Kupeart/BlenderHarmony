"""Pose onion (Draw / Rig rooms, Onion on, animating): ghosts of the whole character at the previous keys (red)
and the next keys (green), from the pegs' animation - Blender's own onion only shows drawing changes, not where
the pegs were. How many keys each way = the Onion settings' Before / After."""
import math
import bpy
import gpu
import numpy as np
from mathutils import Euler, Matrix, Vector
from gpu_extras.batch import batch_for_shader
from . import core

_h = {"handle": None, "cache": {}}
PAST, FUTURE = (0.95, 0.35, 0.35), (0.35, 0.80, 0.45)


def _active(ctx):
    if not getattr(ctx.scene, "bh_onion", False) or ctx.mode != 'OBJECT':
        return False
    try:
        from .shell import in_room
        return in_room(ctx, 'DRAW') or in_room(ctx, 'RIG')
    except Exception:                                   # noqa: BLE001
        return False


def _basis_at(peg, f, smart_offs=None):
    """the peg's own matrix on frame f, from its keys (channels without keys keep their value) + what its Smart
    Actions add on that frame (a head turned by a keyed controller: the ghost turns too)"""
    loc, rot, scl = list(peg.location), list(peg.rotation_euler), list(peg.scale)
    for fc in core.anim_fcurves(peg):
        v = fc.evaluate(f)
        if fc.data_path == "location":
            loc[fc.array_index] = v
        elif fc.data_path == "rotation_euler":
            rot[fc.array_index] = v
        elif fc.data_path == "scale":
            scl[fc.array_index] = v
    o = (smart_offs or {}).get(peg.name)
    if o is not None:
        loc = [a + b for a, b in zip(loc, o["loc"])]
        rot = [a + b for a, b in zip(rot, o["rot"])]
        scl = [a * b for a, b in zip(scl, o["scl"])]
    mode = peg.rotation_mode if peg.rotation_mode in {'XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX'} else 'XYZ'
    return Matrix.LocRotScale(Vector(loc), Euler(rot, mode), Vector(scl))


def _world_at(obj, f, memo):
    if obj.name in memo:
        return memo[obj.name]
    if core.is_peg(obj):
        if "__smart__" not in memo:
            memo["__smart__"] = _smart_at(obj, f)
        m = _basis_at(obj, f, memo["__smart__"])
        if obj.parent is not None:
            m = _world_at(obj.parent, f, memo) @ obj.matrix_parent_inverse @ m
    else:
        m = obj.matrix_world.copy()                     # (a placement / plain object: as it is now)
    memo[obj.name] = m
    return m


def _smart_at(peg, f):
    ob = bpy.data.objects.get(peg.get("bh_character", ""))
    if ob is None or not ob.get("bh_smart"):
        return {}
    try:
        from . import smart
        return smart.offsets(ob, f)
    except Exception:                                    # noqa: BLE001
        return {}


def _layer_world_at(ob, L, f, memo):
    if L.parent is not None and core.is_peg(L.parent):
        return _world_at(L.parent, f, memo) @ L.matrix_parent_inverse @ L.matrix_local
    return core.layer_world_matrix(ob, L)


def _key_frames(ob):
    keys = set()
    for p in core.all_pegs(ob):
        for fc in core.anim_fcurves(p):
            for kp in fc.keyframe_points:
                keys.add(int(round(kp.co.x)))
    if ob.get("bh_smart"):                               # the Smart Action controllers' keys are poses too
        from . import smart
        for fc in smart._fcurves(ob):
            if fc.data_path.startswith('["bh_c_'):
                for kp in fc.keyframe_points:
                    keys.add(int(round(kp.co.x)))
    return sorted(k for k in keys if k < smart_base())


def smart_base():
    from .smart import BASE0
    return BASE0 - 1000            # (a Smart Action being edited has its keys out there: not main poses)


def _sample(pos, hl, hr, a, b, bez, cyc):
    """the curve as a polyline (Bezier segments sampled)"""
    pts = pos[a:b]
    if not bez or hl is None or len(pts) < 2:
        out = list(pts)
        if cyc and len(pts) > 2:
            out.append(pts[0])
        return out
    out = []
    n = b - a
    segs = n if cyc else n - 1
    for j in range(segs):
        i0, i1 = a + j, a + (j + 1) % n
        p0, p1, p2, p3 = pos[i0], hr[i0], hl[i1], pos[i1]
        for t in np.linspace(0, 1, 6, endpoint=(j == segs - 1)):
            u = 1 - t
            out.append(u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3)
    return out


def _ghost_lines(ob, f):
    """all strokes of the character at frame f (pose + the drawing showing then), as line segments in world"""
    from . import curvedata as cd
    memo = {}
    segs = []
    aux = core.aux_layer_names(ob)
    for L in ob.data.layers:
        if core.hidden(L) or L.name in aux:
            continue
        fr = L.get_frame_at(f) if hasattr(L, "get_frame_at") else L.current_frame()
        if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
            continue
        D = cd.read(fr.drawing)
        pos = D.p("position")
        if pos is None:
            continue
        hl, hr = D.p("handle_left"), D.p("handle_right")
        types = D.c("curve_type", 1, 'INT8')
        cyc = D.c("cyclic", False, 'BOOLEAN')
        M = np.array(_layer_world_at(ob, L, f, memo))
        for c in range(D.n_curves):
            a, b = D.curve_range(c)
            poly = _sample(pos, hl, hr, a, b, int(types[c]) == 2, bool(cyc[c]))
            if len(poly) < 2:
                continue
            P = np.c_[np.asarray(poly, np.float32), np.ones(len(poly), np.float32)] @ M.T
            P = P[:, :3]
            for k in range(len(P) - 1):
                segs.append(P[k]); segs.append(P[k + 1])
    return segs


def _draw():
    ctx = bpy.context
    if not _active(ctx):
        return
    ob = core.get_character(ctx)
    if ob is None:
        return
    keys = _key_frames(ob)
    if not keys:
        return
    f0 = ctx.scene.frame_current
    gp = ob.data
    nb = max(1, int(getattr(gp, "ghost_before_range", 1) or 1))
    na = max(1, int(getattr(gp, "ghost_after_range", 1) or 1))
    past = [k for k in keys if k < f0][-nb:]
    future = [k for k in keys if k > f0][:na]
    region = ctx.region
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    sh.uniform_float("viewportSize", (region.width, region.height))
    sh.uniform_float("lineWidth", 1.6)
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    cache = _h["cache"]
    for frames, col in ((past, PAST), (future, FUTURE)):
        for i, g in enumerate(reversed(frames) if frames is past else frames):
            key = (ob.name, g)
            segs = cache.get(key)
            if segs is None:
                segs = _ghost_lines(ob, g)
                cache[key] = segs
            if not segs:
                continue
            alpha = 0.55 * (0.6 ** i)
            b = batch_for_shader(sh, 'LINES', {"pos": [tuple(v) for v in segs]})
            sh.uniform_float("color", (*col, alpha))
            b.draw(sh)
    gpu.state.blend_set('NONE')


@bpy.app.handlers.persistent
def _invalidate(*_a):
    _h["cache"].clear()


def register():
    _h["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
    for h in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.undo_post, bpy.app.handlers.load_post):
        if _invalidate not in h:
            h.append(_invalidate)


def unregister():
    if _h["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_h["handle"], 'WINDOW')
        _h["handle"] = None
    for h in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.undo_post, bpy.app.handlers.load_post):
        if _invalidate in h:
            h.remove(_invalidate)
    _h["cache"].clear()
