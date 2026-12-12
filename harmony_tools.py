"""The new Draw-room tools (2026-11-29 plan): Bucket, Eyedropper, Sculpt / Liquify, Smart Transform.

They are ToolDefs of our own (shown only in the Draw room's toolbar, see tools2d), each with its own keymap
("3D View Tool: Harmony …") and its settings in the tool bar above the canvas.

- Bucket (Draw mode): a click gives a region the current material. Shapes = recolour the shape under the cursor
  (Fills / Lines / Both); Screen = a new fill shape from the lines you see (flood fill on a raster of the
  visible lines, traced back into a shape) with Extend / Close gaps and temporary boundary lines (Alt + drag).
- Eyedropper (Draw mode): Material = the material of the shape under the cursor; Colour = the pixel on screen
  into the current material's fill (Shift: the line). Alt + click in Brush / Bucket = a quick material sample.
- Sculpt (Shape mode): Pull, Push, Inflate, Pinch, Thickness on the points of the active (and selected) parts,
  Ctrl + drag = lasso select points, Selected only = the brush moves only selected points.
- Smart Transform (Shape mode): Transform box · Warp grid · Puppet pins · Temp Rig bones on the selected points
  (or the active part) of the current frame. Enter applies, Esc cancels.
"""
import math
import os
import time

import bpy
import gpu
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from . import core, curvedata as cd

ICON_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")
ACCENT = (0.37, 0.89, 0.75)
VIOLET = (0.71, 0.55, 1.0)

SCULPT_BRUSHES = (('PULL', "Pull", "Grab the points under the brush and drag them", "brush.uv_sculpt.grab"),
                  ('PUSH', "Push", "Push points along the stroke", "ops.transform.push_pull"),
                  ('INFLATE', "Inflate", "Points move away from the brush centre", "ops.transform.tosphere"),
                  ('PINCH', "Pinch", "Points move toward the brush centre", "brush.uv_sculpt.pinch"),
                  ('THICKNESS', "Thickness", "Lines get thicker (Ctrl: thinner)", "ops.transform.shrink_fatten"))
SCULPT_ICON = {'PULL': "pull", 'PUSH': "push", 'INFLATE': "inflate", 'PINCH': "pinch",   # (the user's SVGs)
               'THICKNESS': "linewidth"}
SCULPT_IDS = {f"bh.sculpt_{k.lower()}": k for k, *_r in SCULPT_BRUSHES}
PAINT_TOOLS = {"bh.bucket", "bh.eyedropper"}
EDIT_TOOLS = set(SCULPT_IDS) | {"bh.smart_transform"}

_hover = {"mouse": None, "t": 0.0}
_bucket = {"bounds": [], "tool_seen": 0.0}
_eye = {"mouse": None, "colour": None}


def icon(name, builtin):
    p = os.path.join(ICON_DIR, name)
    return p if os.path.exists(p + ".dat") else builtin


# ================================================================ shared helpers
def _ctx_view(context):
    return context.region, context.region_data


def _mats(ob, L):
    M = np.array(core.layer_world_matrix(ob, L))
    return M, np.linalg.inv(M)


def _canvas(ob):
    """the character's drawing plane: origin, x axis, z axis, normal (world)"""
    mw = ob.matrix_world
    o = np.array(mw.translation)
    ex = np.array(mw.to_3x3() @ Vector((1, 0, 0)))
    ez = np.array(mw.to_3x3() @ Vector((0, 0, 1)))
    ex /= np.linalg.norm(ex) or 1
    ez /= np.linalg.norm(ez) or 1
    n = np.cross(ez, ex)
    n /= np.linalg.norm(n) or 1
    return o, ex, ez, n


def mouse_world(context, ob, mouse, plane_co=None, plane_no=None):
    region, rv3d = _ctx_view(context)
    o, ex, ez, n = _canvas(ob)
    co = Vector(plane_co if plane_co is not None else o)
    no = Vector(plane_no if plane_no is not None else n)
    return np.array(core.mouse_on_plane(region, rv3d, Vector(mouse), co, no))


def to_uv(ob, W):
    o, ex, ez, n = _canvas(ob)
    R = W - o
    return np.c_[R @ ex, R @ ez], R @ n


def from_uv(ob, UV, depth):
    o, ex, ez, n = _canvas(ob)
    return o + UV[:, :1] * ex + UV[:, 1:2] * ez + depth[:, None] * n


def screen(context, W):
    region, rv3d = _ctx_view(context)
    return core.project_points(region, rv3d, np.asarray(W, np.float64))


def target_layers(context, ob, all_visible=False):
    """the active part (+ parts selected in the list) that can be edited now"""
    aux = core.aux_layer_names(ob)
    act = ob.data.layers.active
    out = []
    for L in ob.data.layers:
        if L.name in aux or core.hidden(L) or L.lock:
            continue
        if all_visible or L == act or L.select:
            if L.current_frame() is not None:
                out.append(L)
    return out


def split_here(context, L):
    """TVPaint frames: a held drawing is split before it is changed"""
    try:
        from .tools2d import prepare_frame
        prepare_frame(context, L, context.scene.frame_current)
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: split:", e)
    return L.current_frame()


def sample_curve(pos, hl, hr, a, b, bezier, cyclic, steps=8):
    """the curve as a polyline (Bezier segments sampled)"""
    pts = pos[a:b]
    if len(pts) < 2 or not bezier or hl is None:
        out = list(pts)
        if cyclic and len(pts) > 2:
            out.append(pts[0])
        return np.asarray(out, np.float64).reshape(-1, 3)
    n = b - a
    segs = n if cyclic else n - 1
    out = []
    ts = np.linspace(0, 1, steps, endpoint=False)
    for j in range(segs):
        i0, i1 = a + j, a + (j + 1) % n
        p0, p1, p2, p3 = pos[i0], hr[i0], hl[i1], pos[i1]
        u = 1 - ts[:, None]
        t = ts[:, None]
        out.append(u ** 3 * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t ** 3 * p3)
    out.append(pos[a] if cyclic else pos[b - 1])
    return np.vstack([np.vstack(out), np.asarray(out[-1]).reshape(1, 3)])


def _poly_inside(poly, x, y):
    if len(poly) < 3:
        return False
    px, py = poly[:, 0], poly[:, 1]
    qx, qy = np.roll(px, 1), np.roll(py, 1)
    dy = np.where(qy - py == 0, 1e-12, qy - py)
    cross = ((py > y) != (qy > y)) & (x < (qx - px) * (y - py) / dy + px)
    return bool(cross.sum() % 2)


def _seg_dist(poly, x, y):
    if len(poly) == 0:
        return 1e18
    if len(poly) == 1:
        return float(np.hypot(*(poly[0] - (x, y))))
    a, b = poly[:-1], poly[1:]
    ab = b - a
    L2 = (ab ** 2).sum(1)
    L2[L2 == 0] = 1e-12
    t = np.clip(((x - a[:, 0]) * ab[:, 0] + (y - a[:, 1]) * ab[:, 1]) / L2, 0, 1)
    q = a + ab * t[:, None]
    return float(np.sqrt(((q[:, 0] - x) ** 2 + (q[:, 1] - y) ** 2).min()))


def shape_under(context, ob, mouse, want='BOTH', radius=8, layers=None):
    """the topmost shape under the mouse -> (layer, curve index, 'fill'|'line') or None"""
    x, y = mouse
    aux = core.aux_layer_names(ob)
    for L in reversed(list(layers if layers is not None else ob.data.layers)):
        if core.hidden(L) or L.name in aux:
            continue
        fr = L.current_frame()
        if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
            continue
        D = cd.read(fr.drawing)
        pos = D.p("position")
        if pos is None:
            continue
        M, _Mi = _mats(ob, L)
        hl, hr = D.p("handle_left"), D.p("handle_right")
        types = D.c("curve_type", 0, 'INT8')
        cyc = D.c("cyclic", False, 'BOOLEAN')
        fid = D.c("fill_id", 0, 'INT')
        hide = D.c("hide_stroke", False, 'BOOLEAN')
        polys = {}

        def poly_of(c):
            if c not in polys:
                a, b = D.curve_range(c)
                poly = sample_curve(pos, hl, hr, a, b, int(types[c]) == 2, bool(cyc[c]))
                polys[c] = screen(context, cd.to_world(M, poly))
            return polys[c]
        order = list(reversed(range(D.n_curves)))      # (the last curve is drawn on top)
        # fills: a real fill shape first (so a shape split before is just repainted), then closed lines;
        # lines: a pure line first, then lines that carry a fill
        passes = {'FILLS': [('fill', True), ('fill', False)], 'LINES': [('line', True), ('line', False)],
                  'BOTH': [('any', None)]}[want]
        for kind_, strict in passes:
            for c in order:
                scr = poly_of(c)
                if np.isnan(scr).any():
                    continue
                closed = bool(cyc[c]) or fid[c] != 0
                near = not hide[c] and _seg_dist(scr, x, y) <= radius
                inside = closed and _poly_inside(scr, x, y)
                if kind_ == 'any':
                    if near:
                        return L, c, 'line'
                    if inside:
                        return L, c, 'fill'
                elif kind_ == 'fill' and inside and (fid[c] != 0) == strict:
                    return L, c, 'fill'
                elif kind_ == 'line' and near and (fid[c] == 0) == strict:
                    return L, c, 'line'
    return None


def material_slot(ob, m):
    for i, s in enumerate(ob.material_slots):
        if s.material == m:
            return i
    ob.data.materials.append(m)
    return len(ob.data.materials) - 1


# ================================================================ Bucket
def _set_curve(d, name, kind, idx, value):
    a = d.attributes.get(name) or d.attributes.new(name, kind, 'CURVE')
    dt = {'INT': np.int32, 'BOOLEAN': bool, 'INT8': np.int8}[kind]
    arr = np.zeros(len(a.data), dt)
    a.data.foreach_get("value", arr)
    arr[idx] = value
    a.data.foreach_set("value", arr)


def _dup_curve(d, c, below):
    """a copy of curve c, right below (or above) it -> the copy's index"""
    D = cd.read(d)
    n = D.n_curves
    a, b = D.curve_range(c)
    order = []
    for k in range(n):
        rng = list(range(*D.curve_range(k)))
        if k == c and below:
            order.append((c, rng))
        order.append((k, rng))
        if k == c and not below:
            order.append((c, rng))
    N = D.take(order)
    cd.write(d, N)
    return c if below else c + 1


def _next_fill_id(d):
    a = d.attributes.get("fill_id")
    if a is None or not len(a.data):
        return 1
    arr = np.zeros(len(a.data), np.int32)
    a.data.foreach_get("value", arr)
    return int(arr.max()) + 1


def bucket_shape(context, ob, L, c, what, mode, unpainted=False):
    """give curve c of L the current material: its fill, its line, or both (a shape with line + fill is split
    in two so only the clicked part changes)"""
    m = ob.active_material
    if m is None or m.grease_pencil is None:
        return False
    mi = material_slot(ob, m)
    D0 = cd.read(L.current_frame().drawing)
    if unpainted and int(D0.c("fill_id", 0, 'INT')[c]) != 0 and mode != 'LINES':
        return False
    fr = split_here(context, L)
    d = fr.drawing
    D = cd.read(d)
    fid = D.c("fill_id", 0, 'INT')
    hide = D.c("hide_stroke", False, 'BOOLEAN')
    cyc = D.c("cyclic", False, 'BOOLEAN')
    has_line, has_fill = not bool(hide[c]), fid[c] != 0
    closed = bool(cyc[c]) or has_fill
    if unpainted and has_fill and mode != 'LINES':
        return False                                    # (Paint Unpainted: what has a fill stays as it is)
    if mode == 'BOTH':                                  # the whole shape takes it (a closed line gets its fill)
        _set_curve(d, "material_index", 'INT', c, mi)
        if what == 'fill' and closed and not has_fill:
            _set_curve(d, "fill_id", 'INT', c, _next_fill_id(d))
            if not m.grease_pencil.show_fill:
                m.grease_pencil.show_fill = True
    elif mode == 'FILLS':
        if not closed:
            return False
        if has_line:                                    # keep the line, the fill becomes its own shape below
            k = _dup_curve(d, c, below=True)
            line = k + 1
            _set_curve(d, "fill_id", 'INT', line, 0)
            _set_curve(d, "fill_id", 'INT', k, _next_fill_id(d))
            _set_curve(d, "hide_stroke", 'BOOLEAN', k, True)
            _set_curve(d, "material_index", 'INT', k, mi)
        else:
            _set_curve(d, "material_index", 'INT', c, mi)
        if not m.grease_pencil.show_fill:
            m.grease_pencil.show_fill = True            # (only fill shapes fill: lines of this material don't)
    elif mode == 'LINES':
        if has_line and has_fill:                       # keep the fill, the line becomes its own shape above
            k = _dup_curve(d, c, below=False)
            _set_curve(d, "hide_stroke", 'BOOLEAN', c, True)
            _set_curve(d, "fill_id", 'INT', k, 0)
            _set_curve(d, "material_index", 'INT', k, mi)
        elif has_line:
            _set_curve(d, "material_index", 'INT', c, mi)
        else:
            return False
    ob.data.update_tag()
    return True


def _stamp(grid, pts, r):
    """draw a thick polyline into a boolean grid (pts in cell units)"""
    h, w = grid.shape
    r = max(0.6, r)
    rr = int(math.ceil(r))
    offs = [(dx, dy) for dx in range(-rr, rr + 1) for dy in range(-rr, rr + 1) if dx * dx + dy * dy <= r * r + 0.25]
    if len(pts) == 1:
        pts = np.vstack([pts, pts])
    a, b = pts[:-1], pts[1:]
    seglen = np.hypot(*(b - a).T)
    k = np.maximum(1, (np.nan_to_num(seglen) * 2).astype(np.int64))     # (12-11: all segments at once - was 17 s)
    seg = np.repeat(np.arange(len(a)), k + 1)
    t = (np.arange(len(seg)) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
    S = np.rint(a[seg] + (b[seg] - a[seg]) * t[:, None])
    S = S[np.isfinite(S).all(1)]
    S = np.clip(S, -rr - 2, [w + rr + 1, h + rr + 1]).astype(np.int64)
    S = np.unique(S, axis=0)
    for dx, dy in offs:
        xs, ys = S[:, 0] + dx, S[:, 1] + dy
        ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        grid[ys[ok], xs[ok]] = True


def _dilate(m, k, square=False):
    """grow a mask k cells (square: 8 neighbours, so sharp corners fill too)"""
    out = m.copy()
    for _ in range(int(k)):
        g = out.copy()
        g[1:, :] |= out[:-1, :]
        g[:-1, :] |= out[1:, :]
        g[:, 1:] |= out[:, :-1]
        g[:, :-1] |= out[:, 1:]
        if square:
            g[1:, 1:] |= out[:-1, :-1]
            g[:-1, :-1] |= out[1:, 1:]
            g[1:, :-1] |= out[:-1, 1:]
            g[:-1, 1:] |= out[1:, :-1]
        out = g
    return out


def _flood(walls, sx, sy):
    """4-connected flood fill from (sx, sy) -> region mask, or None when it leaks to the border"""
    h, w = walls.shape
    if walls[sy, sx]:
        return None
    seen = bytearray(walls.astype(np.uint8).ravel().tobytes())
    from collections import deque
    q = deque([sy * w + sx])
    seen[sy * w + sx] = 2
    while q:
        i = q.popleft()
        y, x = divmod(i, w)
        if x == 0 or y == 0 or x == w - 1 or y == h - 1:
            return None                                 # open: the fill would run off the screen
        for j in (i - 1, i + 1, i - w, i + w):
            if seen[j] == 0:
                seen[j] = 2
                q.append(j)
    return np.frombuffer(bytes(seen), np.uint8).reshape(h, w) == 2


def _trace(mask):
    """the outer outline of a region (Moore neighbour tracing) -> Nx2 cell coordinates"""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    i = np.lexsort((xs, ys))[0]
    start = (int(xs[i]), int(ys[i]))
    h, w = mask.shape

    def on(x, y):
        return 0 <= x < w and 0 <= y < h and mask[y, x]
    dirs = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
    out = [start]
    cur, back = start, 4
    for _ in range(mask.size * 2):
        found = False
        for k in range(8):
            d = (back + 1 + k) % 8
            nx, ny = cur[0] + dirs[d][0], cur[1] + dirs[d][1]
            if on(nx, ny):
                back = (d + 4) % 8
                cur = (nx, ny)
                found = True
                break
        if not found or cur == start:
            break
        out.append(cur)
    return np.asarray(out, np.float64)


def visible_lines(context, ob, scope, skip=None):
    """screen polylines + their pixel widths of the lines that bound a fill (skip: a layer left out)"""
    if scope == 'ACTIVE':
        layers = [ob.data.layers.active] if ob.data.layers.active else []
    elif scope == 'SELECTED':
        layers = [L for L in ob.data.layers if L.select or L == ob.data.layers.active]
    elif scope == 'ABOVE':                              # Harmony colour art: the colour part + the line parts ABOVE
        allL = list(ob.data.layers)                     # it (bottom -> top); a sketch underneath never cuts a fill
        act = ob.data.layers.active
        layers = allL[allL.index(act):] if act in allL else allL
    else:
        layers = list(ob.data.layers)
    aux = core.aux_layer_names(ob)
    from . import masks
    for tw in masks.split_map(ob).values():             # lines twins carry the line art of their part
        T = ob.data.layers.get(tw)
        if T is not None and (scope == 'ALL' or any(masks.source_of(ob, T) == L for L in layers)):
            layers.append(T)
    out = []
    for L in dict.fromkeys(layers):
        if L is None or L == skip or core.hidden(L) or (L.name in aux and L.name not in masks.split_map(ob).values()):
            continue
        fr = L.current_frame()
        if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
            continue
        D = cd.read(fr.drawing)
        pos = D.p("position")
        M, _Mi = _mats(ob, L)
        hl, hr = D.p("handle_left"), D.p("handle_right")
        types = D.c("curve_type", 0, 'INT8')
        cyc = D.c("cyclic", False, 'BOOLEAN')
        hide = D.c("hide_stroke", False, 'BOOLEAN')
        rad = D.p("radius", 0.01, 'FLOAT')
        for c in range(D.n_curves):
            if hide[c]:
                continue
            a, b = D.curve_range(c)
            poly = sample_curve(pos, hl, hr, a, b, int(types[c]) == 2, bool(cyc[c]))
            W = cd.to_world(M, poly)
            scr = screen(context, W)
            if np.isnan(scr).any():
                continue
            r_world = float(np.median(rad[a:b])) if b > a else 0.01
            p0 = screen(context, W[:1])
            p1 = screen(context, W[:1] + np.array([[r_world, 0, 0]]))
            r_px = float(np.hypot(*(p1[0] - p0[0]))) if not np.isnan(p1).any() else 1.0
            out.append((scr, r_px))
    for B in _bucket["bounds"]:
        out.append((screen(context, B), 1.5))
    return out


def screen_fill(context, ob, mouse, scope='ACTIVE', extend=2, close_gaps=0, cell=2, unpainted=False, prev=None):
    """a new fill shape for the closed region around the mouse -> number of points, or a reason (str)"""
    region = context.region
    w, h = max(8, region.width // cell), max(8, region.height // cell)
    walls = np.zeros((h, w), bool)
    lines = visible_lines(context, ob, scope)
    if scope not in ('ALL', 'ABOVE') and len(lines) <= len(_bucket["bounds"]):
        lines = visible_lines(context, ob, 'ABOVE')     # (the picked parts have no lines: the lines above them)
    if scope != 'ALL' and len(lines) <= len(_bucket["bounds"]):
        lines = visible_lines(context, ob, 'ALL')       # (nothing above either: use what you see)
    for scr, r_px in lines:
        _stamp(walls, scr / cell, max(0.5, r_px / cell))
    gap = int(round(close_gaps / cell))
    closed = _dilate(walls, gap) if gap > 0 else walls
    sx, sy = int(mouse[0] // cell), int(mouse[1] // cell)
    if prev is not None and prev.shape == closed.shape and prev.any():
        # another frame of All Selected Frames: the closed area that overlaps the last frame's area the most
        cells = np.argwhere(prev)
        ys0, xs0 = cells[:, 0].mean(), cells[:, 1].mean()
        pick = cells[np.linspace(0, len(cells) - 1, min(24, len(cells))).astype(int)]
        seeds = [(int(round(xs0)), int(round(ys0)))] + [(int(x_), int(y_)) for y_, x_ in pick] + [(sx, sy)]
        best, seen = None, np.zeros_like(closed)
        for x_, y_ in seeds:
            if not (0 < x_ < w - 1 and 0 < y_ < h - 1) or closed[y_, x_] or seen[y_, x_]:
                continue
            r_ = _flood(closed, x_, y_)
            if r_ is None:
                continue
            seen |= r_
            score = int((r_ & prev).sum())
            if best is None or score > best[0]:
                best = (score, r_, x_, y_)
        if best is None or best[0] == 0:
            return "No closed area where it was on the frame before"
        _s, reg, sx, sy = best
        mouse = (sx * cell + cell / 2, sy * cell + cell / 2)
        if unpainted and _painted_at(context, ob, mouse, scope):
            return "Already painted (Paint Unpainted is on)"
    else:
        if not (0 < sx < w - 1 and 0 < sy < h - 1):
            return "Click inside the canvas"
        if closed[sy, sx]:
            return "That's on a line: click inside the area"
        if unpainted and _painted_at(context, ob, mouse, scope):
            return "Already painted (Paint Unpainted is on)"
        reg = _flood(closed, sx, sy)
        if reg is None:
            return "The area isn't closed: raise Close gaps or draw a boundary (Alt + drag)"
    _bucket["mask"] = reg
    ys_, xs_ = np.nonzero(reg)
    _bucket["centroid"] = (float(xs_.mean() * cell + cell / 2), float(ys_.mean() * cell + cell / 2))
    if gap > 0:                                         # where Close gaps bridged an opening: dots for a moment
        outside = ~closed & ~reg                         # (a real gap: the closing band touches the outside too)
        bridged = closed & ~walls & _dilate(reg, 1) & _dilate(outside, gap)
        by, bx = np.nonzero(bridged)
        if len(bx):
            keys = {}
            for x_, y_ in zip(bx // 6, by // 6):
                keys[(int(x_), int(y_))] = True
            pts = [((k[0] * 6 + 3) * cell, (k[1] * 6 + 3) * cell) for k in keys][:60]
            _bucket["gaps"] = (time.monotonic(), [mouse_world(context, ob, p) for p in pts])
    if not unpainted:                                   # a fill is already there: repaint it (a new fill went under it)
        layers = None if scope == 'ALL' else ([ob.data.layers.active] if scope in ('ACTIVE', 'ABOVE') else
                                              [L for L in ob.data.layers if L.select or L == ob.data.layers.active])
        seed = (sx * cell + cell / 2, sy * cell + cell / 2)
        hit = shape_under(context, ob, seed, 'FILLS', layers=layers)
        if hit is not None:
            L_, c_, _w = hit
            fa = L_.current_frame().drawing.attributes.get("fill_id")
            arr = np.zeros(len(fa.data), np.int32) if fa is not None else None
            if fa is not None:
                fa.data.foreach_get("value", arr)
            if arr is not None and int(arr[c_]) != 0:
                return 1 if bucket_shape(context, ob, L_, c_, 'fill', 'FILLS') else "Couldn't repaint that fill"
    grow = gap + int(round(extend / cell))
    if grow > 0:
        reg = _dilate(reg, grow, square=True)
    outline = _trace(reg)
    if outline is None or len(outline) < 3:
        return "Nothing to fill there"
    from .tools2d import _rdp
    keep = _rdp(np.c_[outline, np.zeros(len(outline))], 0.45)
    outline = outline[keep] * cell + cell * 0.5
    return make_fill(context, ob, outline)


def _poly_mask(shape, poly):
    """cells (h, w) whose centre is inside the polygon (even-odd) -> bool mask"""
    h, w = shape
    m = np.zeros(shape, bool)
    P = np.asarray(poly, np.float64)
    if len(P) < 3:
        return m
    x0, y0 = max(0, int(P[:, 0].min())), max(0, int(P[:, 1].min()))
    x1, y1 = min(w, int(P[:, 0].max()) + 2), min(h, int(P[:, 1].max()) + 2)
    if x1 <= x0 or y1 <= y0:
        return m
    X, Y = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
    inside = np.zeros(X.shape, bool)
    Q = np.roll(P, -1, 0)
    for (ax, ay), (bx, by) in zip(P, Q):
        if ay == by:
            continue
        cross = (ay > Y) != (by > Y)
        xi = ax + (Y - ay) * (bx - ax) / (by - ay)
        inside ^= cross & (X < xi)
    m[y0:y1, x0:x1] = inside
    return m


def _components(mask):
    """the 4-connected pieces of a mask -> list of masks"""
    from collections import deque
    h, w = mask.shape
    lab = bytearray((~mask).astype(np.uint8).ravel().tobytes())   # 1 = not in the mask / done
    out = []
    for start in np.flatnonzero(mask.ravel()):
        start = int(start)
        if lab[start]:
            continue
        lab[start] = 1
        q, got = deque([start]), [start]
        while q:
            i = q.popleft()
            y, x = divmod(i, w)
            for j, ok in ((i - 1, x > 0), (i + 1, x < w - 1), (i - w, y > 0), (i + w, y < h - 1)):
                if ok and not lab[j]:
                    lab[j] = 1
                    q.append(j)
                    got.append(j)
        m = np.zeros(h * w, bool)
        m[got] = True
        out.append(m.reshape(h, w))
    return out


def fill_to_outline(context, ob, cell=2):
    """(12-11) each colour shape of the active part (the selected ones in Edit Mode) snaps to the lines above it:
    the closed areas a rough blob mostly covers are filled right up under their lines, what spills over is cut.
    -> (shapes done, message)"""
    sc = context.scene
    L = ob.data.layers.active
    if L is None:
        return 0, "Pick the colour part first"
    fr = L.current_frame()
    if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
        return 0, "Paint a rough blob on the colour part first"
    region = context.region
    w, h = max(8, region.width // cell), max(8, region.height // cell)
    walls = np.zeros((h, w), bool)
    lines = visible_lines(context, ob, 'ABOVE', skip=L)
    if not lines:
        return 0, "No lines above this part to fit to"
    for scr, r_px in lines:
        _stamp(walls, scr / cell, max(0.5, r_px / cell))
    gap = int(round(sc.bh_bucket_gaps / cell))
    closed = _dilate(walls, gap) if gap > 0 else walls
    grow = gap + int(round(sc.bh_bucket_extend / cell))
    d = fr.drawing
    D = cd.read(d)
    pos = D.p("position")
    hl, hr = D.p("handle_left"), D.p("handle_right")
    types = D.c("curve_type", 0, 'INT8')
    cyc = D.c("cyclic", False, 'BOOLEAN')
    mats = D.c("material_index", 0, 'INT')
    M, _Mi = _mats(ob, L)
    sel = _point_selection(d) if context.mode == 'EDIT_GREASE_PENCIL' else None
    if sel is not None and not sel.any():
        sel = None
    todo = []
    for c in range(D.n_curves):
        a, b = D.curve_range(c)
        if b - a < 3 or (sel is not None and not sel[a:b].any()):
            continue
        poly = sample_curve(pos, hl, hr, a, b, int(types[c]) == 2, bool(cyc[c]))
        scr = screen(context, cd.to_world(M, poly))
        if np.isnan(scr).any():
            continue
        blob = _poly_mask((h, w), scr / cell)
        if blob.sum() < 4:
            continue
        keep = np.zeros_like(blob)
        seen = np.zeros_like(blob)
        for piece in _components(blob & ~closed):
            ys, xs = np.nonzero(piece)
            if seen[ys[0], xs[0]]:
                continue
            reg = _flood(closed, int(xs[0]), int(ys[0]))
            if reg is not None:
                seen |= reg
            if reg is None:                             # open to the outside: spill, cut it
                continue
            if (reg & blob).sum() >= 0.5 * reg.sum():   # the blob covers most of this closed area: fill all of it
                keep |= reg
        if not keep.any():
            continue
        if grow > 0:
            keep = _dilate(keep, grow, square=True)
        keep &= _dilate(blob, grow + 2, square=True) | keep
        outs = []
        for piece in _components(keep):
            if piece.sum() < 4:
                continue
            o = _trace(piece)
            if o is None or len(o) < 3:
                continue
            from .tools2d import _rdp
            k_ = _rdp(np.c_[o, np.zeros(len(o))], 0.45)
            o = o[k_] * cell + cell * 0.5
            W = np.array([mouse_world(context, ob, tuple(p)) for p in o])
            P = cd.to_local(M, W)
            P[:, 1] = 0.0
            outs.append(P)
        if outs:
            todo.append((c, outs))
    if not todo:
        return 0, "No closed area of the lines above is mostly covered by a blob"
    fr = split_here(context, L)                         # (a held drawing: this frame gets its own)
    d = fr.drawing
    D = cd.read(d)
    n0 = D.n_curves
    new_sizes = [len(P) for _c, outs in todo for P in outs]
    d.add_strokes(new_sizes)
    D = cd.read(d)
    pos = D.p("position")
    rad = D.p("radius", 0.01, 'FLOAT')
    op = D.p("opacity", 1.0, 'FLOAT')
    mi = D.c("material_index", 0, 'INT')
    cy = D.c("cyclic", False, 'BOOLEAN')
    ct = D.c("curve_type", 1, 'INT8')
    done = {c: [] for c, _o in todo}
    k = n0
    for c, outs in todo:
        for P in outs:
            a, b = D.curve_range(k)
            pos[a:b] = P
            rad[a:b] = 0.004
            op[a:b] = 1.0
            mi[k] = mats[c]
            cy[k] = True
            ct[k] = 1
            done[c].append(k)
            k += 1
    order = []
    for c in range(n0):                                 # each blob's new shapes take its place in the stack
        for k_ in done.get(c, [c]):
            order.append((k_, list(range(*D.curve_range(k_)))))
    N = D.take(order)
    cd.write(d, N)
    news = [i for i, (k_, _r) in enumerate(order) if k_ >= n0]
    core.style_curves(d, news, 'FILL')
    ob.data.update_tag()
    return len(todo), f"Fitted {len(todo)} shape(s) to the lines above"


class BH_OT_fill_to_outline(bpy.types.Operator):
    bl_idname = "bh.fill_to_outline"
    bl_label = "Fill to Outline"
    bl_description = ("Paint a rough colour blob over an area, then click: it fits the lines above exactly (the parts "
                      "it mostly covers fill right under the lines, what spills over is cut). Edit Mode: the selected "
                      "shapes only")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and core.get_character(context) is not None

    def execute(self, context):
        ob = core.get_character(context)
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        with context.temp_override(region=region):
            n, msg = fill_to_outline(bpy.context, ob)
        self.report({'INFO'} if n else {'WARNING'}, msg)
        return {'FINISHED'} if n else {'CANCELLED'}


def _painted_at(context, ob, mouse, scope):
    """is there already a fill under the mouse (Paint Unpainted)?"""
    layers = None if scope == 'ALL' else ([ob.data.layers.active] if scope == 'ACTIVE' else
                                          [L for L in ob.data.layers if L.select or L == ob.data.layers.active])
    hit = shape_under(context, ob, mouse, 'FILLS', layers=layers)
    if hit is None:
        return False
    L, c, _w = hit
    a = L.current_frame().drawing.attributes.get("fill_id")
    if a is None:
        return False
    arr = np.zeros(len(a.data), np.int32)
    a.data.foreach_get("value", arr)
    return int(arr[c]) != 0


def make_fill(context, ob, outline):
    """a fill shape (current material, under the lines) in the active part from a screen outline"""
    L = ob.data.layers.active
    if L is None:
        return "Pick a part first"
    fr = split_here(context, L)
    d = fr.drawing
    M, Mi = _mats(ob, L)
    W = np.array([mouse_world(context, ob, tuple(p)) for p in outline])
    P = cd.to_local(M, W)
    P[:, 1] = 0.0
    m = ob.active_material
    if m is None:
        return "No material"
    mi = material_slot(ob, m)
    n0 = len(d.curve_offsets) - 1
    d.add_strokes([len(P)])
    c = n0
    D = cd.read(d)
    a, b = D.curve_range(c)
    pos = D.p("position")
    pos[a:b] = P
    D.p("radius", 0.01, 'FLOAT')[a:b] = 0.004
    D.p("opacity", 1.0, 'FLOAT')[a:b] = 1.0
    D.c("material_index", 0, 'INT')[c] = mi
    D.c("cyclic", False, 'BOOLEAN')[c] = True
    D.c("curve_type", 1, 'INT8')[c] = 1                # POLY: straight between the traced points
    order = [(c, list(range(a, b)))] + [(k, list(range(*D.curve_range(k)))) for k in range(n0)]   # under the lines
    N = D.take(order)
    cd.write(d, N)
    # a fill with its traced corners (no smoothing: a rounded corner left a white gap under sharp lines)
    core.style_curves(d, [0], 'FILL', mi)
    if not m.grease_pencil.show_fill:
        m.grease_pencil.show_fill = True
    ob.data.update_tag()
    return len(P)


def selected_frames(context):
    """the frames picked in the timeline (any row)"""
    from .htimeline import _st as tl
    return sorted({f for rid, f in tl["sel"] if rid[0] == "draw"})


class BH_OT_bucket(bpy.types.Operator):
    bl_idname = "bh.bucket"
    bl_label = "Bucket"
    bl_description = "Give the region under the cursor the current material"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        sc = context.scene
        mouse = (event.mouse_region_x, event.mouse_region_y)
        frames = selected_frames(context) if sc.bh_tool_all_frames else []
        if frames:                                      # every picked frame of the timeline
            return self._frames(context, ob, mouse, frames)
        if sc.bh_bucket_source == 'SCREEN':
            r = screen_fill(context, ob, mouse, sc.bh_bucket_layers, sc.bh_bucket_extend, sc.bh_bucket_gaps,
                            unpainted=sc.bh_bucket_unpainted)
            if isinstance(r, str):
                self.report({'WARNING'}, r)
                return {'CANCELLED'}
            return {'FINISHED'}
        self.done = set()
        if not self._paint(context, ob, mouse):
            # no shape to recolour (an empty colour part...): one bucket, like Harmony - fill from the lines
            r = screen_fill(context, ob, mouse, sc.bh_bucket_layers, sc.bh_bucket_extend, sc.bh_bucket_gaps,
                            unpainted=sc.bh_bucket_unpainted)
            if isinstance(r, str):
                self.report({'WARNING'}, r)
                return {'CANCELLED'}
            return {'FINISHED'}
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _frames(self, context, ob, mouse, frames):
        """the same click on every picked frame; Screen mode follows the area from frame to frame (constant)"""
        sc = context.scene
        f0 = sc.frame_current
        done, missed = 0, []
        before = [f for f in frames if f < f0][::-1]
        after = [f for f in frames if f >= f0]
        for run_ in (after, before):                    # outward from the frame you are on
            prev = None
            for f in run_:
                sc.frame_set(f)
                if sc.bh_bucket_source == 'SCREEN':
                    r = screen_fill(context, ob, mouse, sc.bh_bucket_layers, sc.bh_bucket_extend, sc.bh_bucket_gaps,
                                    unpainted=sc.bh_bucket_unpainted, prev=prev)
                    if isinstance(r, str):
                        missed.append(f)
                        continue
                    prev = _bucket.get("mask")          # the next frame follows this frame's area (constant)
                else:
                    self.done = set()
                    if not self._paint(context, ob, mouse):
                        missed.append(f)
                        continue
                done += 1
        sc.frame_set(f0)
        msg = f"Filled {done} frame(s)" + (f" · nothing to fill on {missed}" if missed else "")
        self.report({'INFO'}, msg)
        return {'FINISHED'} if done else {'CANCELLED'}

    def _paint(self, context, ob, mouse):
        sc = context.scene
        layers = None if sc.bh_bucket_layers == 'ALL' else (
            [ob.data.layers.active] if sc.bh_bucket_layers in ('ACTIVE', 'ABOVE') else
            [L for L in ob.data.layers if L.select or L == ob.data.layers.active])
        hit = shape_under(context, ob, mouse, sc.bh_bucket_paint, layers=layers)
        if hit is None:
            return False
        L, c, what = hit
        key = (L.name, c)
        if key in self.done:
            return True
        self.done.add(key)
        return bucket_shape(context, ob, L, c, what, sc.bh_bucket_paint, unpainted=sc.bh_bucket_unpainted)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':                   # drag across several shapes: each one
            ob = core.get_character(context)
            if ob is not None:
                self._paint(context, ob, (event.mouse_region_x, event.mouse_region_y))
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'ESC'} and event.value in {'RELEASE', 'PRESS'}:
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


class BH_OT_bucket_lasso(bpy.types.Operator):
    bl_idname = "bh.bucket_lasso"
    bl_label = "Lasso Fill"
    bl_description = "Ctrl + drag: draw a closed shape, it becomes a fill (current material) under the lines"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        self.path = [(event.mouse_region_x, event.mouse_region_y)]
        _hover["lasso"] = self.path
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.path.append((event.mouse_region_x, event.mouse_region_y))
            _redraw_view(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _hover["lasso"] = None
            ob = core.get_character(context)
            if ob is None or len(self.path) < 6:
                return {'CANCELLED'}
            P = np.asarray(self.path, np.float64)
            from .tools2d import _rdp
            keep = _rdp(np.c_[P, np.zeros(len(P))], 1.5)
            r = make_fill(context, ob, P[keep])
            _redraw_view(context)
            if isinstance(r, str):
                self.report({'WARNING'}, r)
                return {'CANCELLED'}
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _hover["lasso"] = None
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_bucket_boundary(bpy.types.Operator):
    bl_idname = "bh.bucket_boundary"
    bl_label = "Boundary Line"
    bl_description = "Draw a temporary line that closes a gap for the Bucket (gone when you leave the tool)"

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        self.ob = ob
        self.pts = [mouse_world(context, ob, (event.mouse_region_x, event.mouse_region_y))]
        _bucket["live"] = self.pts
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.pts.append(mouse_world(context, self.ob, (event.mouse_region_x, event.mouse_region_y)))
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _bucket["live"] = None
            P = np.array(self.pts)
            moved = len(P) > 1 and float(np.abs(screen(context, P) - screen(context, P[:1])).max()) > 4
            if moved:
                _bucket["bounds"].append(P)
            else:                                       # Alt + click (no drag): sample a material
                bpy.ops.bh.eyedropper('INVOKE_DEFAULT', quick=True)
            context.area.tag_redraw()
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _bucket["live"] = None
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


# ================================================================ Eyedropper
def colour_under(context, mouse):
    """the colour of what is under the cursor (the shape's material: its fill, or its line when on the line):
    the character first, then the other drawn objects (backgrounds...) -> linear RGBA or None"""
    ch = core.get_character(context)
    obs = ([ch] if ch is not None else []) + [o for o in context.visible_objects
                                              if o.type == 'GREASEPENCIL' and o != ch]
    for o in obs:
        hit = shape_under(context, o, mouse, 'BOTH', radius=5)
        if hit is None:
            continue
        L, c, what = hit
        d = L.current_frame().drawing
        a = d.attributes.get("material_index")
        arr = np.zeros(len(d.strokes), np.int32)
        if a is not None:
            a.data.foreach_get("value", arr)
        i = int(arr[c])
        m = o.material_slots[i].material if i < len(o.material_slots) else None
        if m is None or m.grease_pencil is None:
            continue
        from . import localcol
        if localcol.is_none(m):                         # a None shape: its own colour
            st = localcol.read_local(d, c)
            return st["fill"] if what == 'fill' else st["line"]
        g = m.grease_pencil
        return tuple(g.fill_color) if what == 'fill' else tuple(g.color)
    return image_colour_under(context, mouse)


_img_cache = {}


def _image_pixels(img):
    key = (img.name, tuple(img.size), img.is_dirty)
    hit = _img_cache.get(img.name)
    if hit is None or hit[0] != key:
        w, h = img.size
        if not w or not h:
            return None
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
        hit = (key, px.reshape(h, w, 4))
        _img_cache.clear()                              # (one image at a time: they can be big)
        _img_cache[img.name] = hit
    return hit[1]


def _sample_image(img, u, v):
    px = _image_pixels(img)
    if px is None or not (0 <= u <= 1 and 0 <= v <= 1):
        return None
    h, w = px.shape[:2]
    c = px[min(h - 1, int(v * h)), min(w - 1, int(u * w))]
    if img.colorspace_settings.name in ('sRGB', 'Filmic sRGB') and not img.is_float:
        c = np.array([_to_linear(float(x)) for x in c[:3]] + [float(c[3])])
    return tuple(float(x) for x in c)


def image_colour_under(context, mouse):
    """the pixel of a reference image under the cursor (image empties, image planes) -> linear RGBA or None"""
    from bpy_extras import view3d_utils
    region, rv3d = _ctx_view(context)
    o_ = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    d_ = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    best = None
    for ob in context.visible_objects:
        if ob.type == 'EMPTY' and ob.empty_display_type == 'IMAGE' and ob.data is not None:
            Mi = ob.matrix_world.inverted()
            lo, ld = Mi @ o_, (Mi.to_3x3() @ d_)
            if abs(ld.z) < 1e-9:
                continue
            t = -lo.z / ld.z
            if t <= 0:
                continue
            p = lo + ld * t
            w, h = ob.data.size
            asp = (w / h) if h else 1.0
            sx, sy = (ob.empty_display_size, ob.empty_display_size / asp) if asp >= 1 else \
                (ob.empty_display_size * asp, ob.empty_display_size)
            u = (p.x - ob.empty_image_offset[0] * sx) / sx
            v = (p.y - ob.empty_image_offset[1] * sy) / sy
            dist = (ob.matrix_world @ p - o_).length
            c = _sample_image(ob.data, u, v)
            if c is not None and (best is None or dist < best[0]):
                best = (dist, c)
        elif ob.type == 'MESH' and ob.data.uv_layers.active is not None:
            img = None
            for slot in ob.material_slots:
                m = slot.material
                if m is not None and m.use_nodes:
                    img = next((n.image for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
                    if img:
                        break
            if img is None:
                continue
            Mi = ob.matrix_world.inverted()
            ok, loc, _n, fi = ob.ray_cast(Mi @ o_, Mi.to_3x3() @ d_)
            if not ok:
                continue
            me = ob.data
            poly = me.polygons[fi]
            uvl = me.uv_layers.active.data
            from mathutils.geometry import barycentric_transform
            vs = [me.vertices[me.loops[li].vertex_index].co for li in poly.loop_indices[:3]]
            uvs = [uvl[li].uv.to_3d() for li in poly.loop_indices[:3]]
            if len(poly.loop_indices) == 4:             # (a quad: the triangle the hit is in)
                v4 = me.vertices[me.loops[poly.loop_indices[3]].vertex_index].co
                from mathutils.geometry import intersect_point_tri
                if intersect_point_tri(loc, vs[0], vs[1], vs[2]) is None:
                    vs = [vs[0], vs[2], v4]
                    uvs = [uvs[0], uvs[2], uvl[poly.loop_indices[3]].uv.to_3d()]
            uv = barycentric_transform(loc, *vs, *uvs)
            dist = (ob.matrix_world @ loc - o_).length
            c = _sample_image(img, uv.x % 1.0, uv.y % 1.0)
            if c is not None and (best is None or dist < best[0]):
                best = (dist, c)
    return best[1] if best else None


def _to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class BH_OT_eyedropper(bpy.types.Operator):
    bl_idname = "bh.eyedropper"
    bl_label = "Eyedropper"
    bl_description = "Material: pick the material of a shape · Colour: the colour on screen into the current material"
    bl_options = {'REGISTER', 'UNDO'}

    quick: BoolProperty(default=False, options={'SKIP_SAVE', 'HIDDEN'})

    def invoke(self, context, event):
        self.mode = 'MATERIAL' if self.quick else context.scene.bh_eye_mode
        self.shift = event.shift
        self.ctrl = event.ctrl
        _eye["mouse"] = (event.mouse_region_x, event.mouse_region_y)
        _eye["active"] = True
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            _eye["mouse"] = (event.mouse_region_x, event.mouse_region_y)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _eye["active"] = False
            self.shift = self.shift or event.shift
            ok = self.sample(context, _eye["mouse"])
            context.area.tag_redraw()
            return {'FINISHED'} if ok else {'CANCELLED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _eye["active"] = False
            context.area.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def sample(self, context, mouse):
        ob = core.get_character(context)
        if ob is None:
            return False
        if self.mode == 'MATERIAL':
            hit = shape_under(context, ob, mouse, 'BOTH')
            if hit is None:
                self.report({'INFO'}, "No shape there")
                return False
            L, c, _w = hit
            d = L.current_frame().drawing
            a = d.attributes.get("material_index")
            arr = np.zeros(len(d.strokes), np.int32)
            if a is not None:
                a.data.foreach_get("value", arr)
            i = int(arr[c])
            if i >= len(ob.material_slots) or ob.material_slots[i].material is None:
                return False
            from . import materials
            src = ob.material_slots[i].material
            if self.ctrl:                               # Ctrl + click: a new material from that shape's material
                new = materials.copy_material(materials.parent_of(src) or src)
                materials.set_current(ob, new)
                materials.apply_width(new)
                materials.load_brush(context, new)
                self.report({'INFO'}, f"New material '{new.name}' from '{src.name}'")
                return True
            ob.active_material_index = i
            from . import localcol
            if localcol.is_none(src):                   # a None shape: its own look, for the next strokes
                st = localcol.read_local(d, c)
                sc = context.scene
                localcol._guard["load"] = True
                try:
                    sc.bh_loc_line, sc.bh_loc_fill = st["line"], st["fill"]
                    sc.bh_loc_lop, sc.bh_loc_fop, sc.bh_loc_lw = st["lop"], st["fop"], st["lw"]
                    sc["bh_loc_tip"] = src.get("bh_none", "")
                finally:
                    localcol._guard["load"] = False
            materials.load_brush(context, ob.material_slots[i].material)
            self.report({'INFO'}, f"Material: {ob.material_slots[i].material.name}")
            return True
        col = colour_under(context, mouse)
        m = ob.active_material
        if col is None or m is None or m.grease_pencil is None:
            self.report({'INFO'}, "No colour there")
            return False
        lin = list(col[:3])
        g = m.grease_pencil
        from . import materials, localcol
        to_line = materials.kind_of(m) == 'STROKE'      # (a lines-only material: the colour goes to its line)
        if self.shift:
            to_line = not to_line
        if localcol.is_none(m):                         # None: the selected shapes' / next strokes' own colour
            sc = context.scene
            if to_line:
                sc.bh_loc_line = (*lin, 1.0)
            else:
                sc.bh_loc_fill = (*lin, 1.0)
            self.report({'INFO'}, f"{'Line' if to_line else 'Fill'} colour picked (None)")
            return True
        if to_line:
            g.color = (*lin, g.color[3])
        else:
            g.fill_color = (*lin, g.fill_color[3])
        self.report({'INFO'}, f"{'Line' if to_line else 'Fill'} colour of '{m.name}' picked")
        from . import materials
        materials.sync_children(m)
        return True


# ================================================================ Sculpt
def _falloff(dist, R):
    x = np.clip(dist / max(R, 1e-6), 0, 1)
    return (1 - x * x) ** 2


def _path_dist(P, a, b):
    """screen distance of each point to the segment a-b (the mouse path since the last event)"""
    a = np.asarray(a, np.float64)
    ab = np.asarray(b, np.float64) - a
    L2 = float(ab @ ab)
    if L2 < 1e-9:
        return np.hypot(P[:, 0] - a[0], P[:, 1] - a[1])
    t = np.clip(((P - a) @ ab) / L2, 0, 1)
    Q = a + t[:, None] * ab
    return np.hypot(P[:, 0] - Q[:, 0], P[:, 1] - Q[:, 1])


def _point_selection(d):
    a = d.attributes.get(".selection")
    n = len(d.attributes["position"].data) if d.attributes.get("position") else 0
    if a is None:
        return np.zeros(n, bool)
    buf = np.zeros(len(a.data), bool)
    a.data.foreach_get("value", buf)
    if a.domain == 'CURVE':
        offs = np.zeros(len(d.curve_offsets), np.int32)
        d.curve_offsets.foreach_get("value", offs)
        return np.repeat(buf, np.diff(offs))
    return buf


def _write_point_selection(d, sel):
    a = d.attributes.get(".selection")
    if a is not None and a.domain != 'POINT':
        d.attributes.remove(a)
        a = None
    if a is None:
        a = d.attributes.new(".selection", 'BOOLEAN', 'POINT')
    a.data.foreach_set("value", np.ascontiguousarray(sel, bool))


class _Stale(Exception):
    """the drawing a tool was working on changed under it (undo, another mode...)"""


class _Target:
    """one layer's points while a tool works on them (layer space + world + canvas)"""

    def __init__(self, ob, L, d):
        self.L, self.d = L, d
        # (never keep the drawing between events: undo / a mode switch rebuilds it and writing to the old one
        # crashed Blender - it is found again by its object, layer and frame each time)
        self.ob_name, self.l_name = ob.name, L.name
        ptr = d.as_pointer()
        self.fnum = next((f.frame_number for f in L.frames if f.drawing is not None and f.drawing.as_pointer() == ptr),
                         None)
        self.M, self.Mi = _mats(ob, L)
        g = d.attributes
        n = len(g["position"].data)
        self.n = n
        self.pos = np.zeros((n, 3), np.float32)
        g["position"].data.foreach_get("vector", self.pos.ravel())
        self.hl = self.hr = None
        if g.get("handle_left") is not None and g.get("handle_right") is not None:
            self.hl = np.zeros((n, 3), np.float32)
            self.hr = np.zeros((n, 3), np.float32)
            g["handle_left"].data.foreach_get("vector", self.hl.ravel())
            g["handle_right"].data.foreach_get("vector", self.hr.ravel())
        self.rad = np.zeros(n, np.float32)
        if g.get("radius") is not None:
            g["radius"].data.foreach_get("value", self.rad)
        self.sel = _point_selection(d)
        self.pos0, self.hl0, self.hr0, self.rad0 = self.pos.copy(), \
            (None if self.hl is None else self.hl.copy()), (None if self.hr is None else self.hr.copy()), self.rad.copy()

    def world(self, P=None):
        return cd.to_world(self.M, self.pos if P is None else P)

    def drawing(self):
        """the drawing, looked up again -> None when it is gone or changed (other number of points)"""
        ob = bpy.data.objects.get(self.ob_name)
        L = ob.data.layers.get(self.l_name) if ob is not None and ob.type == 'GREASEPENCIL' else None
        if L is None or self.fnum is None:
            return None
        fr = next((f for f in L.frames if f.frame_number == self.fnum), None)
        d = fr.drawing if fr is not None else None
        a = d.attributes.get("position") if d is not None else None
        if a is None or len(a.data) != self.n:
            return None
        return d

    def write(self, pos=True, rad=False):
        d = self.drawing()
        if d is None:
            raise _Stale()
        self.d = d
        ob = bpy.data.objects.get(self.ob_name)
        Lr = ob.data.layers.get(self.l_name)
        was = Lr.lock                                    # (a part of a picked folder may be auto-locked)
        Lr.lock = False
        try:
            self._write(d, pos, rad)
        finally:
            Lr.lock = was

    def _write(self, d, pos, rad):
        g = d.attributes
        if pos:
            g["position"].data.foreach_set("vector", np.ascontiguousarray(self.pos, np.float32).ravel())
            if self.hl is not None:
                g["handle_left"].data.foreach_set("vector", np.ascontiguousarray(self.hl, np.float32).ravel())
                g["handle_right"].data.foreach_set("vector", np.ascontiguousarray(self.hr, np.float32).ravel())
        if rad and g.get("radius") is not None:
            g["radius"].data.foreach_set("value", np.ascontiguousarray(self.rad, np.float32))
        self.d.tag_positions_changed() if hasattr(self.d, "tag_positions_changed") else None


def _targets(context, ob, split=True):
    out = []
    for L in target_layers(context, ob):
        fr = split_here(context, L) if split else L.current_frame()
        if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
            continue
        out.append(_Target(ob, L, fr.drawing))
    return out


class BH_OT_sculpt(bpy.types.Operator):
    bl_idname = "bh.sculpt"
    bl_label = "Sculpt"
    bl_description = "Sculpt the lines of the active part"
    bl_options = {'REGISTER', 'UNDO'}

    brush: EnumProperty(items=[(k, n, d) for k, n, d, _i in SCULPT_BRUSHES] +
                        [('SMOOTH', "Smooth", "Shift + drag: calm the lines under the brush")], default='PULL')

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        self.ob = ob
        self.targets = None
        self.m0 = (event.mouse_region_x, event.mouse_region_y)
        self.last = self.m0
        self.ctrl = event.ctrl != context.scene.bh_sculpt_invert      # (Invert in the bar, or Ctrl)
        if event.shift:
            self.brush = 'SMOOTH'                       # (Shift: smooth, like Blender's sculpt mode)
        self.pr = event.pressure if event.pressure > 0 else 1.0
        _hover["mouse"] = self.m0
        _hover["stroke"] = True
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _centres(self, context, m):
        """the brush centre, and its mirror image across the character's middle (Mirror X)"""
        out = [m]
        if context.scene.bh_sculpt_mirror:
            uv, dep = to_uv(self.ob, mouse_world(context, self.ob, m)[None])
            uv[:, 0] *= -1
            sp = screen(context, from_uv(self.ob, uv, dep))[0]
            if not np.isnan(sp).any():
                out.append((float(sp[0]), float(sp[1])))
        return out

    def _start(self, context):
        self.targets = _targets(context, self.ob, split=True)
        sc = context.scene
        R = sc.bh_sculpt_size * (self.pr if sc.bh_sculpt_pressure_size else 1.0)
        c0 = self._centres(context, self.m0)
        for t in self.targets:
            scr = screen(context, t.world(t.pos0))
            t.w0 = []
            t.press_local = []
            for c in c0:
                dist = np.hypot(scr[:, 0] - c[0], scr[:, 1] - c[1])
                w = _falloff(np.nan_to_num(dist, nan=1e9), R)
                if sc.bh_sculpt_selected:
                    w = w * t.sel
                t.w0.append(w)
                t.press_local.append(cd.to_local(t.M, mouse_world(context, self.ob, c)[None])[0])
            offs = np.zeros(len(t.d.curve_offsets), np.int32)
            t.d.curve_offsets.foreach_get("value", offs)
            t.offs = offs
            cy = t.d.attributes.get("cyclic")
            t.cyc = np.zeros(len(offs) - 1, bool)
            if cy is not None and len(cy.data) == len(t.cyc):
                cy.data.foreach_get("value", t.cyc)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            mouse = (event.mouse_region_x, event.mouse_region_y)
            if event.pressure > 0:
                self.pr = event.pressure
            try:
                if self.targets is None:
                    self._start(context)
                self.apply(context, mouse)
            except (_Stale, ReferenceError):
                _hover["stroke"] = False
                return {'CANCELLED'}
            self.last = mouse
            _hover["mouse"] = mouse
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _hover["stroke"] = False
            self.ob.data.update_tag()
            return {'FINISHED'}
        if event.type == 'ESC':                        # (12-11: not RIGHTMOUSE - a pen's side button undid the stroke)
            for t in self.targets or []:
                t.pos[:], t.rad[:] = t.pos0, t.rad0
                if t.hl is not None:
                    t.hl[:], t.hr[:] = t.hl0, t.hr0
                try:
                    t.write(pos=True, rad=True)
                except (_Stale, ReferenceError):
                    pass
            _hover["stroke"] = False
            self.ob.data.update_tag()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def apply(self, context, mouse):
        sc = context.scene
        pr = self.pr
        R = sc.bh_sculpt_size * (pr if sc.bh_sculpt_pressure_size else 1.0)
        S = sc.bh_sculpt_strength * (pr if sc.bh_sculpt_pressure_strength else 1.0)
        cs, ls = self._centres(context, mouse), self._centres(context, self.last)
        for t in self.targets:
            if self.brush == 'PULL':
                move = np.zeros_like(t.pos0)
                for k, c in enumerate(cs[:len(t.w0)]):
                    here = cd.to_local(t.M, mouse_world(context, self.ob, c)[None])[0]
                    move += t.w0[k][:, None] * (here - t.press_local[k])[None] * min(1.0, S * 2)
                t.pos = t.pos0 + move
                if t.hl is not None:
                    t.hl, t.hr = t.hl0 + move, t.hr0 + move
                t.write()
                continue
            scr = screen(context, t.world())
            if self.brush == 'PUSH':                    # (12-11) caught points follow the cursor for the whole stroke
                if getattr(t, "cap", None) is None:
                    t.cap = [np.zeros(len(t.pos), np.float32) for _c in cs]
                f = min(1.0, S * 2)
                move = np.zeros_like(t.pos)
                for k, (c, cl) in enumerate(zip(cs, ls)):
                    if k >= len(t.cap):
                        break
                    dist = _path_dist(np.nan_to_num(scr[:, :2], nan=1e9), cl, c)
                    w = _falloff(dist, R) * f
                    if sc.bh_sculpt_selected:
                        w = w * t.sel
                    t.cap[k] = np.maximum(t.cap[k], w)  # (a point that fell behind the cursor is still carried)
                    if not t.cap[k].any():
                        continue
                    here = cd.to_local(t.M, mouse_world(context, self.ob, c)[None])[0]
                    prev = cd.to_local(t.M, mouse_world(context, self.ob, cl)[None])[0]
                    move += t.cap[k][:, None] * (here - prev)[None] * (-1.0 if self.ctrl else 1.0)
                move[:, 1] = 0.0
                if move.any():
                    t.pos = t.pos + move
                    if t.hl is not None:
                        t.hl, t.hr = t.hl + move, t.hr + move
                    t.write()
                continue
            for c, cl in zip(cs, ls):
                dist = np.hypot(scr[:, 0] - c[0], scr[:, 1] - c[1])
                w = _falloff(np.nan_to_num(dist, nan=1e9), R) * S
                if sc.bh_sculpt_selected:
                    w = w * t.sel
                if not w.any():
                    continue
                here = cd.to_local(t.M, mouse_world(context, self.ob, c)[None])[0]
                if self.brush == 'THICKNESS':
                    f = 1 + w * (-0.06 if self.ctrl else 0.06)
                    t.rad = np.maximum(t.rad * f, 1e-5)
                    t.write(pos=False, rad=True)
                    continue
                if self.brush == 'SMOOTH':              # each point toward the middle of its neighbours on the line
                    avg = t.pos.copy()
                    for ci in range(len(t.offs) - 1):
                        a_, b_ = int(t.offs[ci]), int(t.offs[ci + 1])
                        if b_ - a_ < 3:
                            continue
                        P = t.pos[a_:b_]
                        if t.cyc[ci]:
                            avg[a_:b_] = 0.5 * (np.roll(P, 1, 0) + np.roll(P, -1, 0))
                        else:
                            avg[a_ + 1:b_ - 1] = 0.5 * (P[:-2] + P[2:])
                    move = w[:, None] * (avg - t.pos) * 0.5
                else:
                    prev = cd.to_local(t.M, mouse_world(context, self.ob, cl)[None])[0]
                    if self.brush == 'PUSH':
                        move = w[:, None] * (here - prev)[None] * (-1.0 if self.ctrl else 1.0)
                    else:
                        towards = here[None] - t.pos
                        sign = 0.12 if self.brush == 'PINCH' else -0.12
                        if self.ctrl:
                            sign = -sign
                        move = w[:, None] * towards * sign
                move[:, 1] = 0.0
                t.pos = t.pos + move
                if t.hl is not None:
                    t.hl, t.hr = t.hl + move, t.hr + move
                t.write()


class BH_OT_sculpt_resize(bpy.types.Operator):
    bl_idname = "bh.sculpt_resize"
    bl_label = "Brush Size"
    bl_description = "F: move the mouse to size the brush, click to keep it"

    def invoke(self, context, event):
        self.x0, self.r0 = event.mouse_region_x, context.scene.bh_sculpt_size
        _hover["resize"] = True
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        sc = context.scene
        if event.type == 'MOUSEMOVE':
            sc.bh_sculpt_size = int(max(5, min(600, self.r0 + (event.mouse_region_x - self.x0))))
            _redraw_view(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            _hover["resize"] = False
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            sc.bh_sculpt_size = self.r0
            _hover["resize"] = False
            _redraw_view(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_sculpt_size_step(bpy.types.Operator):
    bl_idname = "bh.sculpt_size_step"
    bl_label = "Brush Size Step"
    bl_description = "[ smaller · ] bigger"

    step: IntProperty(default=1)

    def execute(self, context):
        sc = context.scene
        sc.bh_sculpt_size = int(max(5, min(600, round(sc.bh_sculpt_size * (1.15 if self.step > 0 else 1 / 1.15)))))
        _redraw_view(context)
        return {'FINISHED'}


class BH_OT_lasso_points(bpy.types.Operator):
    bl_idname = "bh.lasso_points"
    bl_label = "Lasso Select Points"
    bl_description = "Ctrl + drag: select points inside the lasso (Ctrl + Shift: deselect)"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        self.path = [(event.mouse_region_x, event.mouse_region_y)]
        self.remove = event.shift
        _hover["lasso"] = self.path
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.path.append((event.mouse_region_x, event.mouse_region_y))
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            _hover["lasso"] = None
            self.select(context)
            context.area.tag_redraw()
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _hover["lasso"] = None
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def select(self, context):
        ob = core.get_character(context)
        if ob is None or len(self.path) < 3:
            return
        try:
            context.tool_settings.gpencil_selectmode_edit = 'POINT'
        except (AttributeError, TypeError):
            pass
        poly = np.asarray(self.path, np.float64)
        found = False
        hits = []
        for L in target_layers(context, ob):
            fr = L.current_frame()
            if fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
                continue
            t = _Target(ob, L, fr.drawing)
            scr = screen(context, t.world())
            px, py = poly[:, 0], poly[:, 1]
            qx, qy = np.roll(px, 1), np.roll(py, 1)
            X, Y = scr[:, 0:1], scr[:, 1:2]
            dy = np.where(qy - py == 0, 1e-12, qy - py)
            inside = (((py > Y) != (qy > Y)) & (X < (qx - px) * (Y - py) / dy + px)).sum(1) % 2 == 1
            found = found or bool(inside.any())
            hits.append((fr.drawing, t.sel, inside))
        if not found and not self.remove:               # a lasso around nothing: no selection
            clear_points(ob)
        else:
            for d, sel0, inside in hits:
                _write_point_selection(d, sel0 & ~inside if self.remove else (sel0 | inside))
        ob.data.update_tag()
        _st_end(context, apply=True)                    # (a new selection: a Smart Transform starts again)


class BH_OT_tool_hover(bpy.types.Operator):
    """(mouse move inside our tools) where the cursor is: brush circle, swatch"""
    bl_idname = "bh.tool_hover"
    bl_label = "Hover"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        _hover["mouse"] = (event.mouse_region_x, event.mouse_region_y)
        _hover["t"] = time.monotonic()
        if context.area:
            context.area.tag_redraw()
        return {'PASS_THROUGH'}


# ================================================================ Smart Transform
_st = {"ses": None, "preview": None}


def picked_folders(ob):
    """the folders picked in the timeline (while that pick is still current), else Blender's active folder"""
    gp = ob.data
    act = gp.layers.active
    try:
        from . import htimeline as ht
        if ht._st.get("lsel_act") == (act.name if act else None):
            names = [n for k, n in ht._st.get("lsel", ()) if k == "folder" and gp.layer_groups.get(n) is not None]
            if names:
                return names
    except Exception:                                   # noqa: BLE001
        pass
    try:                                                # a folder node picked in the node editor (Rig Nodes)
        from . import nodes
        tree = nodes.tree_for(ob, create=False)
        n = tree.nodes.active if tree is not None else None
        f = n.get("bh_folder") if n is not None and n.select and n.bl_idname == "BH_SubCompositeNode" else None
        if f and gp.layer_groups.get(f) is not None and \
                not any(m.select for m in tree.nodes if m != n and m.bl_idname != "BH_SubCompositeNode"):
            return [f]
    except Exception:                                   # noqa: BLE001
        pass
    g = getattr(gp.layer_groups, "active", None)
    return [g.name] if g is not None and act is None else []


def folder_layers(ob, names):
    """every editable part inside these folders (folders inside them too). Auto Lock locks every part but the
    picked one: with a folder picked its parts count as picked (only a lock of your own, Auto Lock off, holds)"""
    if not names:
        return []
    aux = core.aux_layer_names(ob)
    try:
        from . import masks
        twins = set(masks.split_map(ob).values())
    except Exception:                                   # noqa: BLE001
        twins = set()
    auto = bool(getattr(bpy.context.scene, "bh_autolock", False))
    out = []
    for L in ob.data.layers:
        if L.name in aux or L.name in twins or core.hidden(L) or (L.lock and not auto) or L.current_frame() is None:
            continue
        g = L.parent_group
        while g is not None:
            if g.name in names:
                out.append(L)
                break
            g = g.parent_group
    return out


def _st_points(context, ob):
    """a picked folder: every point of its parts (12-03) · else the selected points of the editable parts at
    this frame, else every point of the active part"""
    fl = folder_layers(ob, picked_folders(ob))
    if fl:
        out = []
        for L in fl:
            d = L.current_frame().drawing
            n = len(d.attributes["position"].data) if d is not None and d.attributes.get("position") else 0
            if n:
                out.append((L, np.arange(n)))
        if out:
            return out
    tg = _targets(context, ob, split=False)
    any_sel = any(t.sel.any() for t in tg)
    sc = context.scene
    whole = sc.bh_st_mode != 'TRANSFORM' and not getattr(sc, "bh_st_sel_only", False)
    out = []
    for t in tg:
        if any_sel and whole:                            # (12-03: Warp / Puppet / Temp Rig bend WHOLE parts)
            if not t.sel.any():
                continue
            idx = np.arange(t.n)
        elif any_sel:
            idx = np.nonzero(t.sel)[0]
        elif t.L == ob.data.layers.active:
            idx = np.arange(t.n)
        else:
            continue
        if len(idx):
            out.append((t.L, idx))
    return out


def _bern(n, s):
    return np.stack([math.comb(n, i) * s ** i * (1 - s) ** (n - i) for i in range(n + 1)], 1)


class _Session:
    def __init__(self, context, ob):
        self.ob = ob
        self.parts = []                                  # (target, idx, uv, depth, (hl uv, depth), (hr uv, depth))
        self.hok = []                                    # per part: which of its points have curve handles (Puppet)
        for L, idx in _st_points(context, ob):
            was = L.lock
            L.lock = False                               # (auto-locked part of a picked folder: split it too)
            try:
                fr = split_here(context, L)
            finally:
                L.lock = was
            t = _Target(ob, L, fr.drawing)
            W = t.world()[idx]
            uv, dep = to_uv(ob, W)
            hl = hr = None
            if t.hl is not None:
                hl = to_uv(ob, cd.to_world(t.M, t.hl)[idx])
                hr = to_uv(ob, cd.to_world(t.M, t.hr)[idx])
            self.parts.append((t, idx, uv, dep, hl, hr))
            ok = None
            if hl is not None:
                offs = np.zeros(len(t.d.curve_offsets), np.int32)
                t.d.curve_offsets.foreach_get("value", offs)
                bez = np.repeat(core.curve_attr_array(t.d, "curve_type", np.int8) == 2, np.diff(offs))
                ok = (bez & ~core.no_handle_points(t.d, t.n))[idx]
            self.hok.append(ok)
        self.mode = context.scene.bh_st_mode
        self.frame = context.scene.frame_current
        act = ob.data.layers.active
        self.active = act.name if act else ""
        self.folders = picked_folders(ob)
        self.reset(context)

    def reset(self, context):
        """a fresh start on the shape as it is now (after a mode switch / new grid)"""
        pts = [p[2] for p in self.parts] + [h[0] for p in self.parts for h in (p[4], p[5]) if h is not None]
        allp = np.vstack(pts) if pts else np.zeros((1, 2))
        self.lo, self.hi = allp.min(0), allp.max(0)
        span = self.hi - self.lo
        span[span < 1e-6] = 1e-3
        self.hi = self.lo + span
        self.A = np.eye(3)                               # Transform: original uv -> now
        self.pivot = (self.lo + self.hi) / 2
        self.make_grid(context.scene.bh_st_div_x, context.scene.bh_st_div_y)
        self.pins, self.pin_sel = [], set()              # pins: [rest, now]
        self.nospin = set()                              # pins that move the drawing but never turn it
        self.pin_h = {}                                  # (12-05) pin -> its handle's lever (turn / scale around it)
        self.J, self.parent, self.ang = [], [], []       # rest joints, parent index (-1 root), turn per joint
        self.stretch = []                                # per joint: its bone's length (1 = as drawn)
        self.root = np.zeros(2)
        self.jsel = None
        self.jblend = {}                                 # joint -> its own Joint Blend (else jdef)
        self.jdef = float(getattr(bpy.context.scene, "bh_st_blend", 0.3))
        if not hasattr(self, "history"):
            self.history = []                            # earlier steps of this session (for other frames)

    def make_grid(self, nx, ny):
        span = self.hi - self.lo
        gx = self.lo[0] + np.linspace(0, 1, nx + 1) * span[0]
        gy = self.lo[1] + np.linspace(0, 1, ny + 1) * span[1]
        self.grid = np.stack(np.meshgrid(gx, gy, indexing='ij'), -1)
        self.grid_sel = set()

    # ---------------------------------------------------------------- the deformations
    def f(self, P):
        if self.mode == 'TRANSFORM':
            return (np.c_[P, np.ones(len(P))] @ self.A.T)[:, :2]
        if self.mode == 'WARP':
            nx, ny = self.grid.shape[0] - 1, self.grid.shape[1] - 1
            span = self.hi - self.lo
            s = np.clip((P[:, 0] - self.lo[0]) / span[0], 0, 1)
            t = np.clip((P[:, 1] - self.lo[1]) / span[1], 0, 1)
            return np.einsum('ki,kj,ijd->kd', _bern(nx, s), _bern(ny, t), self.grid)
        if self.mode == 'PUPPET':
            al = bpy.context.scene.bh_st_stiffness
            D2 = self.geo_d2(P)
            out = _mls_rigid(P, self.pins, alpha=al, nospin=getattr(self, "nospin", ()), D2=D2)
            return self._twist(P, out, D2, al)
        if self.mode == 'RIG':
            return self._rig(P)
        return P

    # ---------------------------------------------------------------- (12-05) Puppet: along the drawing + pin handles
    def geo_lines(self):
        """the parts' lines in uv: [(points, closed, (handles left, right) or None)]"""
        lines = []
        for (t, idx, uv, dep, hl, hr), ok in zip(self.parts, self.hok):
            try:
                offs = core.offsets(t.d)
                cyc = core.curve_attr_array(t.d, "cyclic", bool, False)
            except (ReferenceError, AttributeError):
                continue
            pos_of = {int(i): k for k, i in enumerate(idx)}
            for c in range(len(offs) - 1):
                a, b = int(offs[c]), int(offs[c + 1])
                ks = [pos_of[i] for i in range(a, b) if i in pos_of]
                if not ks:
                    continue
                whole = len(ks) == b - a
                H = None
                if hl is not None and ok is not None and whole and bool(np.all(ok[ks])):
                    H = (hl[0][ks], hr[0][ks])
                lines.append((uv[ks], bool(cyc[c]) and whole, H))
        return lines

    def _geo(self):
        key = (np.array([a for a, _b in self.pins]).round(6).tobytes(), id(self.parts))
        if getattr(self, "_geo_key", None) != key:
            from . import geodesic
            G = geodesic.build(self.geo_lines())
            self._geo_val = (G, geodesic.from_sources(G, [a for a, _b in self.pins]))
            self._geo_key = key
            self._geo_cache = {}
        return self._geo_val

    def geo_d2(self, P):
        """(N, K) squared distances ALONG the drawing from P to the pins (None: straight, the old way)"""
        if not self.pins or not getattr(bpy.context.scene, "bh_st_along", True):
            return None
        from . import geodesic
        G, D = self._geo()
        if len(G.nodes) == 0:
            return None
        k = hash(np.ascontiguousarray(P).tobytes())
        c = self._geo_cache.get(k)
        if c is None:
            if len(self._geo_cache) > 24:
                self._geo_cache.clear()
            c = self._geo_cache[k] = geodesic.query(G, D, P) ** 2
        return c

    def pin_base(self):
        return np.array([max(float((self.hi - self.lo).max()), 1e-3) * 0.125, 0.0])

    def pin_lever(self, k):
        v = getattr(self, "pin_h", {}).get(k)
        return np.asarray(v, float) if v is not None else self.pin_base()

    def _twist(self, P, out, D2, alpha):
        """a pin's handle turned / pulled: the drawing turns / scales around that pin, fading like its pull"""
        ph = getattr(self, "pin_h", {})
        if not ph or not self.pins:
            return out
        base = self.pin_base()
        rest = np.array([a for a, _b in self.pins])
        d2 = ((rest[None] - P[:, None]) ** 2).sum(-1) if D2 is None else D2
        w = 1.0 / (d2 ** alpha + 1e-12)
        w = w / w.sum(1, keepdims=True)
        for k, v in ph.items():
            if k >= len(self.pins):
                continue
            rot = math.atan2(v[1], v[0]) - math.atan2(base[1], base[0])
            scl = max(float(np.linalg.norm(v)), 1e-6) / max(float(np.linalg.norm(base)), 1e-6)
            if abs(rot) < 1e-9 and abs(scl - 1) < 1e-9:
                continue
            c = np.asarray(self.pins[k][1], float)
            a = w[:, k] * rot
            f = scl ** w[:, k]
            V = out - c
            ca, sa = np.cos(a), np.sin(a)
            out = c + f[:, None] * np.stack([ca * V[:, 0] - sa * V[:, 1], sa * V[:, 0] + ca * V[:, 1]], 1)
        return out

    def _st(self, i):
        while len(self.stretch) < len(self.J):
            self.stretch.append(1.0)
        return self.stretch[i]

    def joints_now(self):
        """(posed joint positions, accumulated turn per joint)"""
        Jn, acc = [], []
        for i, j in enumerate(self.J):
            p = self.parent[i]
            if p < 0:
                Jn.append(j + self.root)
                acc.append(0.0)
            else:
                a = acc[p] + self.ang[i]
                c, s = math.cos(a), math.sin(a)
                v = (j - self.J[p]) * self._st(i)
                Jn.append(Jn[p] + np.array([c * v[0] - s * v[1], s * v[0] + c * v[1]]))
                acc.append(a)
        return Jn, acc

    def bones(self):
        return [(self.parent[i], i) for i in range(len(self.J)) if self.parent[i] >= 0]

    def _rig(self, P):
        B = self.bones()
        if not B:
            return P + self.root
        Jn, acc = self.joints_now()
        if getattr(bpy.context.scene, "bh_st_bind", 'REGION') == 'CURVE':      # (12-05) along a curve (Bend Path)
            from .envelope import curve_deform
            return curve_deform(P, [np.asarray(j) for j in self.J], [np.asarray(j) for j in Jn], list(self.parent))
        out = []
        for p, i in B:
            a, b = self.J[p], self.J[i]
            ab = b - a
            c, s = math.cos(acc[i]), math.sin(acc[i])
            V = P - a
            k = self._st(i)
            if abs(k - 1.0) > 1e-9:                      # stretchy bone: along the bone the drawing stretches too
                u = ab / (np.linalg.norm(ab) or 1.0)
                V = V + (k - 1.0) * (V @ u)[:, None] * u[None]
            out.append(Jn[p] + V @ np.array([[c, -s], [s, c]]).T)
        from .envelope import bone_weights
        sc = bpy.context.scene
        Wt = bone_weights(P, [np.asarray(j) for j in self.J], B, self.blends(), getattr(sc, "bh_st_bind", 'REGION'),
                          self.radii())
        return np.einsum('kb,bkd->kd', Wt, np.stack(out, 0))

    def radii(self):
        """(12-05) per joint: its bone's region radius (uv), the rig's default x the bone's length unless set"""
        f = float(getattr(bpy.context.scene, "bh_st_region", 1.0))
        rr = getattr(self, "jradius", {})
        key = (tuple(np.round(np.array(self.J).ravel(), 6)) if self.J else (), tuple(self.parent), id(self.parts))
        if getattr(self, "_rad_key", None) != key:               # (big enough for the drawing each bone carries)
            from .envelope import auto_radii
            B = self.bones()
            P = np.vstack([uv for _t, _i, uv, *_r in self.parts]) if self.parts else np.zeros((0, 2))
            auto = auto_radii(P, [np.asarray(j) for j in self.J], B)
            self._rad_auto = {i: a for (_p, i), a in zip(B, auto)}
            self._rad_key = key
        out = []
        for i in range(len(self.J)):
            p = self.parent[i] if i < len(self.parent) else -1
            out.append(float(rr.get(i, f * self._rad_auto.get(i, 0.35))) if p >= 0 else None)
        return out

    def blends(self):
        """Joint Blend per joint (its own, else the rig's)"""
        jb, jd = getattr(self, "jblend", {}), float(getattr(self, "jdef", 0.3))
        return [float(jb.get(i, jd)) for i in range(len(self.J))]

    def posed(self):
        return (any(abs(a) > 1e-9 for a in self.ang) or bool(np.any(self.root))
                or any(abs(k - 1.0) > 1e-9 for k in self.stretch))

    def frozen(self):
        """this step's deformation, kept as it is (for the other frames of All Selected Frames)"""
        import copy
        snap = copy.copy(self)
        for k in ("A", "grid", "lo", "hi", "root"):
            setattr(snap, k, np.array(getattr(self, k), copy=True))
        snap.pins = [[np.array(a), np.array(b)] for a, b in self.pins]
        snap.nospin = set(getattr(self, "nospin", ()))
        snap.pin_h = {k: np.array(v) for k, v in getattr(self, "pin_h", {}).items()}
        snap.jblend = dict(getattr(self, "jblend", {}))
        snap.J = [np.array(j) for j in self.J]
        snap.parent, snap.ang, snap.stretch = list(self.parent), list(self.ang), list(self.stretch)
        return snap

    def full(self, P):
        """everything this session did, from its start: the earlier steps, then the current one"""
        for h in self.history:
            P = h.f(P)
        return self.f(P)

    def update(self, context):
        try:
            for t, idx, uv, dep, hl, hr in self.parts:
                t.pos[idx] = cd.to_local(t.M, from_uv(self.ob, self.f(uv), dep))
                if hl is not None:
                    t.hl[idx] = cd.to_local(t.M, from_uv(self.ob, self.f(hl[0]), hl[1]))
                    t.hr[idx] = cd.to_local(t.M, from_uv(self.ob, self.f(hr[0]), hr[1]))
                t.write()
        except (_Stale, ReferenceError):
            if _st["ses"] is self:                      # the drawing changed under us: this transform is over
                _st["ses"] = None
            return False
        self.ob.data.update_tag()
        return True

    def bake(self):
        """keep the result as the new start"""
        self.history.append(self.frozen())
        self.parts = [(t, idx, self.f(uv), dep,
                       (self.f(hl[0]), hl[1]) if hl is not None else None,
                       (self.f(hr[0]), hr[1]) if hr is not None else None)
                      for t, idx, uv, dep, hl, hr in self.parts]

    def restore(self):
        try:
            for t, idx, uv, dep, hl, hr in self.parts:
                t.pos[:] = t.pos0
                if t.hl is not None:
                    t.hl[:], t.hr[:] = t.hl0, t.hr0
                t.write()
            self.ob.data.update_tag()
        except (_Stale, ReferenceError):
            pass

    # ---------------------------------------------------------------- Puppet: the shape's own curve handles
    def curve_handles(self):
        """[(part, j, 'L' / 'R', handle now, its point now)] - the handles of the Bezier points (12-03)"""
        out = []
        for pi, (t, idx, uv, dep, hl, hr) in enumerate(self.parts):
            ok = self.hok[pi] if pi < len(self.hok) else None
            if hl is None or ok is None or not ok.any():
                continue
            J = np.nonzero(ok)[0]
            P, HL, HR = self.f(uv[J]), self.f(hl[0][J]), self.f(hr[0][J])
            for k, j in enumerate(J):
                out.append((pi, int(j), 'L', HL[k], P[k]))
                out.append((pi, int(j), 'R', HR[k], P[k]))
        return out

    def solve(self, Q, X0):
        """the rest positions X that the current bend takes to Q (Newton from X0): an edited handle keeps
        following the pins afterwards"""
        Q = np.asarray(Q, np.float64).reshape(-1, 2)
        X = np.array(X0, np.float64).reshape(-1, 2)
        e = max(float(np.max(self.hi - self.lo)), 1e-6) * 1e-4
        for _i in range(30):
            F = self.f(X)
            r = Q - F
            if np.abs(r).max() < e * 1e-3:
                break
            Jm = np.stack([(self.f(X + [e, 0.0]) - F) / e, (self.f(X + [0.0, e]) - F) / e], -1)
            try:
                X = X + np.linalg.solve(Jm, r[..., None])[..., 0]
            except np.linalg.LinAlgError:
                X = X + r
        return X

    # ---------------------------------------------------------------- what you see / grab
    def box_corners(self):
        lo, hi = self.lo, self.hi
        C = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])
        return (np.c_[C, np.ones(4)] @ self.A.T)[:, :2]

    def handles(self):
        """Transform: 8 handles (uv now, kind, uv at rest, anchor at rest)"""
        lo, hi = self.lo, self.hi
        mid = (lo + hi) / 2
        pts = [((lo[0], lo[1]), 'C', (hi[0], hi[1])), ((hi[0], lo[1]), 'C', (lo[0], hi[1])),
               ((hi[0], hi[1]), 'C', (lo[0], lo[1])), ((lo[0], hi[1]), 'C', (hi[0], lo[1])),
               ((mid[0], lo[1]), 'Y', (mid[0], hi[1])), ((hi[0], mid[1]), 'X', (lo[0], mid[1])),
               ((mid[0], hi[1]), 'Y', (mid[0], lo[1])), ((lo[0], mid[1]), 'X', (hi[0], mid[1]))]
        return [((np.array([*p, 1.0]) @ self.A.T)[:2], k, np.array(p), np.array(a)) for p, k, a in pts]


def _perp(v):
    return np.stack([-v[..., 1], v[..., 0]], -1)


_blend_guard = {"on": False}


def show_joint_blend(context, s):
    """the Joint Blend slider shows the picked joint's own value (no joint picked: the whole rig's)"""
    if s is None or s.mode != 'RIG':
        return
    v = s.jblend.get(s.jsel, s.jdef) if s.jsel is not None else s.jdef
    if abs(context.scene.bh_st_blend - v) > 1e-6:
        _blend_guard["on"] = True
        try:
            context.scene.bh_st_blend = v
        finally:
            _blend_guard["on"] = False


def _st_blend_update(self, context):
    s = _st["ses"]
    if _blend_guard["on"]:
        return
    if s is not None and s.mode == 'RIG':
        if not hasattr(s, "jblend"):
            s.jblend, s.jdef = {}, 0.3
        if s.jsel is not None:                          # a joint picked: only its bend
            s.jblend[s.jsel] = float(self.bh_st_blend)
        else:                                           # none: every joint without its own value
            s.jdef = float(self.bh_st_blend)
        try:
            s.update(context)
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: joint blend:", e)
        _redraw_view(context)


def _remap_gone(idx, gone):
    """pin numbers after the pins `gone` were removed"""
    out = set()
    for k in idx:
        if k in gone:
            continue
        out.add(k - sum(1 for g in gone if g < k))
    return out


def _mls_affine(V, p, q, w):
    """moving least squares, affine (Schaefer et al. 2006) with given weights (N, K). A direction the nearby pins
    don't span (two pins: across them) is left as it is."""
    ws = w.sum(1, keepdims=True)
    ps = (w[..., None] * p[None]).sum(1) / ws                      # (N, 2)
    qs = (w[..., None] * q[None]).sum(1) / ws
    ph = p[None] - ps[:, None]                                     # (N, K, 2)
    qh = q[None] - qs[:, None]
    A = np.einsum('nk,nki,nkj->nij', w, ph, ph)
    B = np.einsum('nk,nki,nkj->nij', w, ph, qh)
    tr = np.trace(A, axis1=1, axis2=2)[:, None, None]
    eps = 1e-3 * tr + 1e-12
    I2 = np.eye(2)[None]
    M = np.linalg.solve(A + eps * I2, B + eps * I2)
    return np.einsum('ni,nij->nj', V - ps, M) + qs


def _mls_rigid(V, pins, alpha=1.0, nospin=(), D2=None):
    """as-rigid-as-possible moving least squares (Schaefer et al. 2006): pins [(rest, now)].
    nospin: pins that only SHIFT the drawing near them, never turn it (eyelids, brows, a mouth: turning around
    close pins twisted the line into loops, user 2026-12-04) - near such a pin the result blends to the pins'
    weighted shift.
    D2: (N, K) squared distances to the pins to use instead of the straight ones (12-05: along the drawing)."""
    if not pins:
        return V
    if D2 is not None and np.shape(D2) != (len(V), len(pins)):
        D2 = None
    ns = [k for k in nospin if 0 <= k < len(pins)]
    if ns and len(pins) > 1:
        p = np.array([a for a, _b in pins], np.float64)
        q = np.array([b for _a, b in pins], np.float64)
        d2 = ((p[None] - V[:, None]) ** 2).sum(-1) if D2 is None else D2
        w = 1.0 / (d2 ** alpha + 1e-12)
        ws = w.sum(1, keepdims=True)
        # (12-05) near No Spin pins the drawing follows the pins' best AFFINE fit there: it moves and squashes / stretches
        # (an eye closes flat) but is never spun round by the rigid fit (the twist / figure 8)
        shift = _mls_affine(V, p, q, w)
        f = np.zeros(len(pins))
        f[ns] = 1.0
        k_ns = (w * f[None]).sum(1, keepdims=True) / ws                # how much the no-spin pins rule here
        rig = _mls_rigid(V, pins, alpha, D2=D2) if len(ns) < len(pins) else shift
        return k_ns * shift + (1 - k_ns) * rig
    p = np.array([a for a, _b in pins], np.float64)
    q = np.array([b for _a, b in pins], np.float64)
    if len(pins) == 1:
        return V + (q[0] - p[0])
    d2 = ((p[None] - V[:, None]) ** 2).sum(-1) if D2 is None else D2
    w = 1.0 / (d2 ** alpha + 1e-12)                                  # (N, K)
    ws = w.sum(1, keepdims=True)
    ps = (w[..., None] * p[None]).sum(1) / ws
    qs = (w[..., None] * q[None]).sum(1) / ws
    ph = p[None] - ps[:, None]
    qh = q[None] - qs[:, None]
    vp = V - ps
    a = (ph * vp[:, None]).sum(-1)
    b = (ph * _perp(-vp)[:, None]).sum(-1)
    c = (-_perp(ph) * vp[:, None]).sum(-1)
    dd = (-_perp(ph) * _perp(-vp)[:, None]).sum(-1)
    fx = (w * (qh[..., 0] * a + qh[..., 1] * c)).sum(1)
    fy = (w * (qh[..., 0] * b + qh[..., 1] * dd)).sum(1)
    fr = np.stack([fx, fy], 1)
    n = np.linalg.norm(fr, axis=1, keepdims=True)
    n[n < 1e-12] = 1
    return np.linalg.norm(vp, axis=1, keepdims=True) * fr / n + qs


def _rig_space(ob, name):
    """the part's matrix now (the rig is kept in the part's own space: it follows the part's peg)"""
    L = ob.data.layers.get(name) if ob is not None and name else None
    return _mats(ob, L) if L is not None else (np.eye(4), np.eye(4))


def _remember_rig(s, posed=True):
    """(12-11) a Temp Rig that ends: its bones (as posed) come back on the next frame of the same part"""
    if s is None or s.mode != 'RIG':
        return
    if not s.bones():
        if s.J == [] and _st.get("last_rig", {}).get("active") == s.active:
            _st.pop("last_rig", None)                   # (every bone deleted on purpose: forget the rig)
        return
    try:
        J = s.joints_now()[0] if posed else list(s.J)
        M, _Mi = _rig_space(s.ob, s.active)
        local = cd.to_local(M, from_uv(s.ob, np.array(J, np.float64), np.zeros(len(J))))
    except (ReferenceError, AttributeError):
        return
    _st["last_rig"] = {"ob": s.ob.name, "active": s.active, "folders": list(getattr(s, "folders", [])),
                       "local": local, "parent": list(s.parent), "jblend": dict(s.jblend),
                       "jradius": dict(getattr(s, "jradius", {})), "jdef": s.jdef}


def _rig_memory(ob, active, folders):
    r = _st.get("last_rig")
    if not r or ob is None or r["ob"] != ob.name or r["active"] != active or r["folders"] != list(folders):
        return None
    return r


def _recalled_joints(ob, r):
    M, _Mi = _rig_space(ob, r["active"])
    uv, _d = to_uv(ob, cd.to_world(M, r["local"]))
    return [np.array(j) for j in uv]


def _recall_rig(s):
    """a new Temp Rig with no bones yet: the last frame's rig of this part, ready to pose on"""
    if s.mode != 'RIG' or s.J:
        return
    r = _rig_memory(s.ob, s.active, getattr(s, "folders", []))
    if r is None:
        return
    s.J = _recalled_joints(s.ob, r)
    n = len(s.J)
    s.parent = list(r["parent"])[:n]
    s.ang, s.stretch, s.root = [0.0] * n, [1.0] * n, np.zeros(2)
    s.jblend, s.jradius, s.jdef = dict(r["jblend"]), dict(r["jradius"]), r["jdef"]


def _st_session(context, start=True):
    ob = core.get_character(context)
    s = _st["ses"]
    if s is not None and s.ob != ob:
        s = _st["ses"] = None
    if s is not None:                                    # another frame / part: that transform is done, start anew
        act = ob.data.layers.active if ob is not None else None
        if context.scene.frame_current != s.frame or (act.name if act else "") != s.active \
                or picked_folders(ob) != getattr(s, "folders", []):
            _remember_rig(s)
            _st["ses"] = s = None
    if s is None and start and ob is not None:
        s = _Session(context, ob)
        if not s.parts:
            return None
        _recall_rig(s)
        _st["ses"] = s
        for k, v in (("bh_st_angle", 0.0), ("bh_st_scale_x", 100.0), ("bh_st_scale_y", 100.0)):
            context.scene[k] = v                         # (as raw values: no update while a session starts)
    if s is None:
        return None
    sc = context.scene
    if s.mode != sc.bh_st_mode:                          # another mode: keep the result, start fresh on it
        _remember_rig(s)
        s.bake()
        s.mode = sc.bh_st_mode
        s.reset(context)
        _recall_rig(s)
    elif s.mode == 'WARP' and s.grid.shape[:2] != (sc.bh_st_div_x + 1, sc.bh_st_div_y + 1):
        s.bake()                                         # new divisions: the bend so far stays
        s.reset(context)
    return s


def _st_end(context, apply=True):
    s = _st["ses"]
    if s is None:
        return False
    _remember_rig(s, posed=apply)
    if not apply:
        s.restore()
    _st["ses"] = None
    return True


def _uv_screen(context, ob, UV):
    UV = np.asarray(UV, np.float64).reshape(-1, 2)
    return screen(context, from_uv(ob, UV, np.zeros(len(UV))))


def _st_hit(context, s, m, R=10):
    """what is under the mouse -> (kind, index / data)"""
    ob = s.ob
    if s.mode == 'TRANSFORM':
        for q, k, p, anchor in s.handles():
            if np.hypot(*(_uv_screen(context, ob, q)[0] - m)) <= R:
                return k, (p, anchor)
        if np.hypot(*(_uv_screen(context, ob, s.pivot)[0] - m)) <= 6:
            return 'PIVOT', None                         # (a small target: grabbing the middle moves the shape)
        C = _uv_screen(context, ob, s.box_corners())
        return ('MOVE', None) if _poly_inside(C, *m) else ('ROTATE', None)
    if s.mode == 'WARP':
        G = s.grid.reshape(-1, 2)
        sp = _uv_screen(context, ob, G)
        dd = np.hypot(sp[:, 0] - m[0], sp[:, 1] - m[1])
        k = int(np.argmin(dd))
        if dd[k] <= R * 1.4:
            return 'GRID', tuple(int(x) for x in np.unravel_index(k, s.grid.shape[:2]))
        return None, None
    if s.mode == 'PUPPET':
        for i, (_a, b) in enumerate(s.pins):
            if np.hypot(*(_uv_screen(context, ob, b)[0] - m)) <= R:
                return 'PIN', i
        for i in sorted(s.pin_sel):                     # (12-05) a picked pin's handle: turn / scale around it
            if i < len(s.pins) and np.hypot(*(_uv_screen(context, ob, s.pins[i][1] + s.pin_lever(i))[0] - m)) <= R:
                return 'PINH', i
        if bpy.context.scene.bh_st_handles:
            H = s.curve_handles()
            if H:
                sp = _uv_screen(context, ob, np.array([h[3] for h in H]))
                dd = np.hypot(sp[:, 0] - m[0], sp[:, 1] - m[1])
                dd[np.isnan(dd)] = np.inf
                k = int(np.argmin(dd))
                if dd[k] <= R - 2:
                    return 'HANDLE', H[k][:3]
        return None, None
    if s.mode == 'RIG':
        Jn, _acc = s.joints_now()
        for i, j in enumerate(Jn):
            if np.hypot(*(_uv_screen(context, ob, j)[0] - m)) <= R:
                return 'JOINT', i
        if getattr(bpy.context.scene, "bh_st_bind", 'REGION') == 'REGION':
            dot = _rig_rad_dot(s, s.jsel)
            if dot is not None and np.hypot(*(_uv_screen(context, ob, dot)[0] - m)) <= R:
                return 'JRAD', s.jsel
        return None, None
    return None, None


def _redraw_view(context):
    if context.area is not None:
        context.area.tag_redraw()


class BH_OT_st_press(bpy.types.Operator):
    bl_idname = "bh.st_press"
    bl_label = "Smart Transform"
    bl_description = ("Drag a handle / grid point / pin / joint · Shift + click: pick several · "
                      "Ctrl + click: add a pin / a bone (Puppet, Temp Rig) · Ctrl + drag: lasso select points")
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        sc = context.scene
        if event.ctrl and sc.bh_st_mode in ('TRANSFORM', 'WARP'):
            bpy.ops.bh.lasso_points('INVOKE_DEFAULT')              # (Ctrl + drag there: select points)
            return {'FINISHED'}
        s = _st_session(context)
        if s is None:
            self.report({'INFO'}, "Nothing to transform: select points (Ctrl + drag) or pick a part")
            return {'CANCELLED'}
        ob = s.ob
        m = np.array((event.mouse_region_x, event.mouse_region_y), float)
        uv = to_uv(ob, mouse_world(context, ob, tuple(m))[None])[0][0]
        self.s, self.start = s, uv
        kind, data = _st_hit(context, s, m)
        self.kind = kind
        if s.mode == 'TRANSFORM':
            if kind in ('C', 'X', 'Y'):
                self.p, self.anchor = data
                if event.alt:
                    self.anchor = (s.lo + s.hi) / 2
            self.A0, self.pivot0 = s.A.copy(), s.pivot.copy()
        elif s.mode == 'WARP':
            if kind != 'GRID':
                s.grid_sel = set()
                _redraw_view(context)
                return {'FINISHED'}
            if event.shift:
                s.grid_sel ^= {data}
                if data not in s.grid_sel:
                    _redraw_view(context)
                    return {'FINISHED'}
            elif data not in s.grid_sel:
                s.grid_sel = {data}
            self.g0 = {k: s.grid[k].copy() for k in s.grid_sel}
        elif s.mode == 'PUPPET':
            if kind == 'HANDLE' and event.ctrl:
                kind = None                              # (Ctrl + click on a handle: still a new pin)
            if kind == 'HANDLE':                         # the shape's own curve handle (12-03)
                from .point_edit import _get_type
                pi, j, side = data
                t, idx, puv, dep, hl, hr = s.parts[pi]
                mine, other = (hl, hr) if side == 'L' else (hr, hl)
                self.h = (pi, j, side)
                self.h_rest = (hl[0][j].copy(), hr[0][j].copy())
                self.h_grab = s.f(mine[0][j][None])[0] - uv
                self.h_len = float(np.linalg.norm(s.f(other[0][j][None])[0] - s.f(puv[j][None])[0]))
                d = t.drawing()
                sd = ('left', 'right') if side == 'L' else ('right', 'left')
                self.h_types0 = (_get_type(d, sd[0], int(idx[j])), _get_type(d, sd[1], int(idx[j]))) \
                    if d is not None else (3, 3)
                s.pin_sel = set()
                context.window_manager.modal_handler_add(self)
                _redraw_view(context)
                return {'RUNNING_MODAL'}
            if kind == 'PINH':                           # (12-05) a pin's handle: turn / scale the drawing there
                self.kind = 'PINH'
                self.ph = data
                self.ph0 = getattr(s, "pin_h", {}).get(data)
                context.window_manager.modal_handler_add(self)
                _redraw_view(context)
                return {'RUNNING_MODAL'}
            if kind == 'PIN' and event.alt:
                s.bake()
                s.pins = [[b.copy(), b.copy()] for k, (_a, b) in enumerate(s.pins) if k != data]
                s.pin_h = {}
                s.nospin = _remap_gone(s.nospin, {data})
                s.pin_sel = set()
                s.update(context)
                _redraw_view(context)
                return {'FINISHED'}
            if kind is None:
                if not event.ctrl:
                    s.pin_sel = set()                    # a click on empty space: nothing picked
                    _redraw_view(context)
                    return {'FINISHED'}
                s.bake()                                 # Ctrl + click: a new pin (the shape as it is = rest)
                s.pins = [[b.copy(), b.copy()] for _a, b in s.pins]
                s.pins.append([uv.copy(), uv.copy()])
                s.pin_h = {}
                data = len(s.pins) - 1
                s.pin_sel = {data}
                if getattr(context.scene, "bh_st_nospin_new", True):
                    s.nospin = set(getattr(s, "nospin", set())) | {data}   # (12-05) No Spin by default
            elif event.shift:
                s.pin_sel ^= {data}
                if data not in s.pin_sel:
                    _redraw_view(context)
                    return {'FINISHED'}
            elif data not in s.pin_sel:
                s.pin_sel = {data}
            self.kind = 'PIN'
            self.q0 = {k: s.pins[k][1].copy() for k in s.pin_sel}
        elif s.mode == 'RIG':
            if kind == 'JRAD':                           # (12-05) drag the region's edge: its radius
                self.kind = 'JRAD'
                self.jr0 = dict(getattr(s, "jradius", {}))
                context.window_manager.modal_handler_add(self)
                _redraw_view(context)
                return {'RUNNING_MODAL'}
            if kind is None:
                if not event.ctrl:
                    s.jsel = None
                    _redraw_view(context)
                    return {'FINISHED'}
                if s.posed():                            # posed already: the new bone starts from the pose
                    Jn, _acc = s.joints_now()
                    s.bake()
                    s.J = [np.array(j) for j in Jn]
                    s.ang = [0.0] * len(s.J)
                    s.stretch = [1.0] * len(s.J)
                    s.root = np.zeros(2)
                par = s.jsel if s.jsel is not None else -1   # nothing picked: a new bone of its own (no parent)
                s.J.append(uv.copy())
                s.parent.append(par)
                s.ang.append(0.0)
                s.stretch.append(1.0)
                s.jsel = len(s.J) - 1                    # the next Ctrl + click grows from this joint
                show_joint_blend(context, s)
                _redraw_view(context)
                return {'FINISHED'}
            if event.alt:                               # Alt + click a joint: it goes
                _rig_delete(s, [data])
                s.update(context)
                _redraw_view(context)
                return {'FINISHED'}
            s.jsel = data
            show_joint_blend(context, s)
            self.ang0, self.root0 = list(s.ang), s.root.copy()
        context.window_manager.modal_handler_add(self)
        _redraw_view(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        s = self.s
        if event.type == 'MOUSEMOVE':
            m = (event.mouse_region_x, event.mouse_region_y)
            _hover["mouse"] = m
            if _st["ses"] is not s:
                return {'FINISHED'}
            uv = to_uv(s.ob, mouse_world(context, s.ob, m)[None])[0][0]
            self.drag(uv, event)
            if not s.update(context):
                return {'FINISHED'}
            _redraw_view(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if self.kind == 'JRAD' and _st["ses"] is s:
                s.jradius = self.jr0
                s.update(context)
                _redraw_view(context)
                return {'FINISHED'}
            if self.kind == 'PINH' and _st["ses"] is s:     # the pin's handle goes back
                if self.ph0 is None:
                    s.pin_h.pop(self.ph, None)
                else:
                    s.pin_h[self.ph] = self.ph0
                s.update(context)
                _redraw_view(context)
                return {'FINISHED'}
            if self.kind == 'HANDLE' and _st["ses"] is s:   # a handle goes back where it was
                pi, j, side = self.h
                t, idx, puv, dep, hl, hr = s.parts[pi]
                hl[0][j], hr[0][j] = self.h_rest
                self._handle_types(self.h_types0)
                s.update(context)
                _redraw_view(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _handle_types(self, types):
        from .point_edit import _set_type
        pi, j, side = self.h
        t, idx = self.s.parts[pi][:2]
        d = t.drawing()
        if d is None:
            return
        sd = ('left', 'right') if side == 'L' else ('right', 'left')
        _set_type(d, sd[0], int(idx[j]), types[0])
        _set_type(d, sd[1], int(idx[j]), types[1])

    def drag(self, uv, event):
        s = self.s
        k = self.kind
        d = uv - self.start
        if s.mode == 'TRANSFORM':
            T = lambda v: np.array([[1, 0, v[0]], [0, 1, v[1]], [0, 0, 1.0]])   # noqa: E731
            if k == 'MOVE':
                s.A = T(d) @ self.A0
                s.pivot = self.pivot0 + d
            elif k == 'PIVOT':
                s.pivot = uv
            elif k == 'ROTATE':
                a0 = math.atan2(*(self.start - self.pivot0)[::-1])
                a1 = math.atan2(*(uv - self.pivot0)[::-1])
                ang = a1 - a0
                if event.ctrl:
                    ang = round(ang / math.radians(15)) * math.radians(15)
                c, si = math.cos(ang), math.sin(ang)
                Rm = np.array([[c, -si, 0], [si, c, 0], [0, 0, 1.0]])
                s.A = T(self.pivot0) @ Rm @ T(-self.pivot0) @ self.A0
            elif k in ('C', 'X', 'Y'):
                loc = (np.array([*uv, 1.0]) @ np.linalg.inv(self.A0).T)[:2]
                a, p = self.anchor, self.p
                sx = (loc[0] - a[0]) / (p[0] - a[0]) if k in ('C', 'X') and abs(p[0] - a[0]) > 1e-9 else 1.0
                sy = (loc[1] - a[1]) / (p[1] - a[1]) if k in ('C', 'Y') and abs(p[1] - a[1]) > 1e-9 else 1.0
                if k == 'C' and event.shift:
                    sx = sy = (sx + sy) / 2
                S = np.array([[sx, 0, a[0] - sx * a[0]], [0, sy, a[1] - sy * a[1]], [0, 0, 1.0]])
                s.A = self.A0 @ S
        elif s.mode == 'WARP':
            for g, g0 in self.g0.items():
                s.grid[g] = g0 + d
        elif s.mode == 'PUPPET' and k == 'HANDLE':
            FREE, ALIGN = 0, 3
            pi, j, side = self.h
            t, idx, puv, dep, hl, hr = s.parts[pi]
            mi_, ot_ = (0, 1) if side == 'L' else (1, 0)
            rest = list(self.h_rest)
            want = uv + self.h_grab
            types = list(self.h_types0)
            if event.alt:                                # Alt: a sharp corner (the other handle stays)
                types = [FREE, FREE]
            elif event.shift or types[0] != FREE or types[1] != FREE:
                types = [ALIGN, ALIGN]                   # smooth: the other handle turns with it
            if types[0] == ALIGN:
                A = s.f(puv[j][None])[0]
                v = A - want
                ln = float(np.linalg.norm(v))
                opp = A + v / ln * (self.h_len if self.h_len > 1e-9 else ln) if ln > 1e-9 \
                    else s.f(rest[ot_][None])[0]
                X = s.solve([want, opp], [rest[mi_], rest[ot_]])
                new = [None, None]
                new[mi_], new[ot_] = X[0], X[1]
            else:
                new = list(rest)
                new[mi_] = s.solve([want], [rest[mi_]])[0]
            hl[0][j], hr[0][j] = new[0], new[1]
            self._handle_types(types)
        elif s.mode == 'PUPPET' and k == 'PINH':
            v = uv - s.pins[self.ph][1]
            if event.shift:                              # Shift: turn only (the length stays)
                b = s.pin_lever(self.ph) if self.ph0 is None else np.asarray(self.ph0, float)
                v = v / (np.linalg.norm(v) or 1.0) * float(np.linalg.norm(b))
            s.pin_h[self.ph] = v
        elif s.mode == 'PUPPET':
            for i, q0 in self.q0.items():
                s.pins[i][1] = q0 + d
        elif s.mode == 'RIG' and k == 'JRAD':
            i = s.jsel
            Jn, _acc = s.joints_now()
            a, b = Jn[s.parent[i]], Jn[i]
            ab = b - a
            t = float(np.clip(((uv - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1))
            if not hasattr(s, "jradius"):
                s.jradius = {}
            s.jradius[i] = max(float(np.linalg.norm(uv - (a + t * ab))), 1e-4)
        elif s.mode == 'RIG' and k == 'JOINT':
            i = s.jsel
            if s.parent[i] < 0:
                s.root = self.root0 + d                  # the root joint moves the whole chain
                return
            s.ang = list(self.ang0)
            Jn, _acc = s.joints_now()
            p = s.parent[i]
            want = math.atan2(*(uv - Jn[p])[::-1])
            have = math.atan2(*(Jn[i] - Jn[p])[::-1])
            s.ang[i] += want - have
            if bpy.context.scene.bh_st_stretch:          # stretchy bones: the joint lands where you drop it
                rest = float(np.linalg.norm(s.J[i] - s.J[p])) or 1e-6
                s._st(i)
                s.stretch[i] = max(0.05, float(np.linalg.norm(uv - Jn[p])) / rest)


def _heat_map(context, ob, s):
    """(12-05) the picked bone's pull on every point of the drawing: blue = none .. red = all of it"""
    from .envelope import bone_weights
    B = s.bones()
    try:
        k = [i for _p, i in B].index(s.jsel)
    except ValueError:
        return
    P = np.vstack([uv for _t, _i, uv, *_r in s.parts]) if s.parts else np.zeros((0, 2))
    if not len(P):
        return
    W = bone_weights(P, [np.asarray(j) for j in s.J], B, s.blends(), getattr(context.scene, "bh_st_bind", 'REGION'),
                     s.radii())[:, k]
    sp = _uv_screen(context, ob, s.f(P))
    sh = gpu.shader.from_builtin('FLAT_COLOR')
    cols = [(float(w), 0.25 + 0.3 * (1 - abs(2 * w - 1)), float(1 - w), 0.9) for w in W]
    gpu.state.point_size_set(6.0)
    batch_for_shader(sh, 'POINTS', {"pos": [(float(x), float(y), 0.0) for x, y in sp], "color": cols}).draw(sh)
    gpu.state.point_size_set(1.0)


def capsule(a, b, r, k=12):
    """(12-05) a bone's region outline: a capsule of radius r round the segment a-b (2D)"""
    a, b = np.asarray(a, float), np.asarray(b, float)
    v = b - a
    ang = math.atan2(v[1], v[0]) if np.hypot(*v) > 1e-12 else 0.0
    out = []
    for t in np.linspace(-math.pi / 2, math.pi / 2, k):
        out.append(b + r * np.array([math.cos(ang + t), math.sin(ang + t)]))
    for t in np.linspace(math.pi / 2, 3 * math.pi / 2, k):
        out.append(a + r * np.array([math.cos(ang + t), math.sin(ang + t)]))
    return np.array(out)


def _rig_rad_dot(s, i):
    """the dot on joint i's bone region edge (uv, now), or None"""
    if i is None or i >= len(s.parent) or s.parent[i] < 0:
        return None
    Jn, _acc = s.joints_now()
    a, b = Jn[s.parent[i]], Jn[i]
    v = b - a
    L = float(np.hypot(*v)) or 1.0
    return (a + b) / 2 + np.array([-v[1], v[0]]) / L * s.radii()[i]


def _rig_delete(s, idx):
    """remove joints: their child bones hang on the joint above (the pose so far is kept)"""
    if s.posed():
        Jn, _acc = s.joints_now()
        s.bake()
        s.J = [np.array(j) for j in Jn]
        s.ang = [0.0] * len(s.J)
        s.stretch = [1.0] * len(s.J)
        s.root = np.zeros(2)
    gone = set(idx)
    newpar = list(s.parent)
    for i in range(len(s.J)):                           # children of a removed joint: to its parent
        p = newpar[i]
        while p in gone:
            p = s.parent[p]
        newpar[i] = p
    keep = [i for i in range(len(s.J)) if i not in gone]
    remap = {old: k for k, old in enumerate(keep)}
    s.J = [s.J[i] for i in keep]
    s.ang = [s.ang[i] for i in keep]
    s.stretch = [1.0 for _i in keep]
    s.parent = [remap.get(newpar[i], -1) if newpar[i] >= 0 else -1 for i in keep]
    s.jsel = None


class BH_OT_st_delete(bpy.types.Operator):
    bl_idname = "bh.st_delete"
    bl_label = "Delete"
    bl_description = "Delete the picked joint (Temp Rig) or pins (Puppet)  ·  X / Delete, or Alt + click"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _st["ses"]
        if s is None:
            return {'CANCELLED'}
        if s.mode == 'RIG' and s.jsel is not None:
            _rig_delete(s, [s.jsel])
        elif s.mode == 'PUPPET' and s.pin_sel:
            s.bake()
            s.pins = [[b.copy(), b.copy()] for k, (_a, b) in enumerate(s.pins) if k not in s.pin_sel]
            s.nospin = _remap_gone(s.nospin, s.pin_sel)
            s.pin_sel = set()
        else:
            return {'CANCELLED'}
        s.update(context)
        _redraw_view(context)
        return {'FINISHED'}


def clear_points(ob):
    """deselect every point of the character at its current frames"""
    if ob is None:
        return
    for L in ob.data.layers:
        fr = L.current_frame()
        d = fr.drawing if fr is not None else None
        a = d.attributes.get(".selection") if d is not None else None
        if a is not None and len(a.data):
            a.data.foreach_set("value", np.zeros(len(a.data), bool))
    ob.data.update_tag()
    _st["preview"] = None


def watch_tool(context, win=None):
    """(watcher) leaving Smart Transform or the Sculpt brushes for another tool: the transform is kept and the
    selection cleared (switching between the sculpt brushes keeps it)"""
    try:
        t = (win.workspace if win is not None else context.workspace).tools.from_space_view3d_mode(context.mode,
                                                                                                    create=False)
        tool = t.idname if t else ""
    except Exception:                                   # noqa: BLE001
        return
    last = _st.get("last_tool")
    _st["last_tool"] = tool
    def group(t):                                       # (the 5 sculpt brushes count as one tool)
        return "sculpt" if t in SCULPT_IDS else t
    if last in (set(SCULPT_IDS) | {"bh.smart_transform"}) and group(tool) != group(last):
        _st["ses"] = None                               # leaving Smart Transform / Sculpt: selection cleared
        clear_points(core.get_character(context))


class BH_OT_points_clear(bpy.types.Operator):
    bl_idname = "bh.points_clear"
    bl_label = "Clear Selection"
    bl_description = "Deselect every point: the tools work on the whole part again  ·  Alt+A"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        _st_end(context, apply=True)                    # (a transform in progress is kept)
        clear_points(ob)
        _redraw_view(context)
        return {'FINISHED'}


def _split_open(context, L):
    """split_here, also on an auto-locked part of a picked folder"""
    was = L.lock
    L.lock = False
    try:
        return split_here(context, L)
    finally:
        L.lock = was


def _apply_to_frames(context, s):
    """the same change on every other frame picked in the timeline (each frame's own selection, else the part)"""
    sc = context.scene
    f0 = sc.frame_current
    layers = list(dict.fromkeys(t.l_name for t, *_r in s.parts))
    n = 0
    sc.frame_set(s.frame)
    done = {(name, s.ob.data.layers[name].current_frame().frame_number) for name in layers
            if s.ob.data.layers.get(name) is not None and s.ob.data.layers[name].current_frame() is not None}
    for f in selected_frames(context):
        if f == s.frame:
            continue
        sc.frame_set(f)
        for name in layers:
            L = s.ob.data.layers.get(name)
            if L is None or L.current_frame() is None:
                continue
            key = (name, L.current_frame().frame_number)
            if key in done:                             # it shows a drawing already changed: split, nothing more
                _split_open(context, L)
                continue
            done.add(key)
            fr = _split_open(context, L)
            t = _Target(s.ob, L, fr.drawing)
            idx = np.nonzero(t.sel)[0] if t.sel.any() else np.arange(t.n)
            if not len(idx):
                continue
            uv, dep = to_uv(s.ob, t.world()[idx])
            t.pos[idx] = cd.to_local(t.M, from_uv(s.ob, s.full(uv), dep))
            if t.hl is not None:
                for H_ in (t.hl, t.hr):
                    huv, hdep = to_uv(s.ob, cd.to_world(t.M, H_)[idx])
                    H_[idx] = cd.to_local(t.M, from_uv(s.ob, s.full(huv), hdep))
            try:
                t.write()
                n += 1
            except _Stale:
                pass
    sc.frame_set(f0)
    s.ob.data.update_tag()
    return n


def _st_numeric(self, context):
    """typed angle / scale: the transform about the pivot becomes exactly that"""
    s = _st_session(context)
    if s is None or s.mode != 'TRANSFORM':
        return
    sc = context.scene
    pr = (np.array([*s.pivot, 1.0]) @ np.linalg.inv(s.A).T)[:2]          # the pivot at rest
    a = math.radians(sc.bh_st_angle)
    c, si = math.cos(a), math.sin(a)
    T = lambda v: np.array([[1, 0, v[0]], [0, 1, v[1]], [0, 0, 1.0]])   # noqa: E731
    R = np.array([[c, -si, 0], [si, c, 0], [0, 0, 1.0]])
    S = np.diag([sc.bh_st_scale_x / 100.0, sc.bh_st_scale_y / 100.0, 1.0])
    s.A = T(s.pivot) @ R @ S @ T(-pr)
    s.update(context)
    _redraw_view(context)


class BH_OT_st_flip(bpy.types.Operator):
    bl_idname = "bh.st_flip"
    bl_label = "Flip"
    bl_description = "Flip the selection (or the part) about the pivot"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(items=[('H', "Horizontal", ""), ('V', "Vertical", "")])

    def execute(self, context):
        context.scene.bh_st_mode = 'TRANSFORM'
        s = _st_session(context)
        if s is None:
            return {'CANCELLED'}
        p = s.pivot
        T = lambda v: np.array([[1, 0, v[0]], [0, 1, v[1]], [0, 0, 1.0]])   # noqa: E731
        F = np.diag([-1.0, 1.0, 1.0]) if self.axis == 'H' else np.diag([1.0, -1.0, 1.0])
        s.A = T(p) @ F @ T(-p) @ s.A
        s.update(context)
        _redraw_view(context)
        return {'FINISHED'}


def _hull(P):
    """convex hull (counter-clockwise) of 2D points"""
    P = np.unique(np.round(P, 7), axis=0)
    if len(P) < 3:
        return P
    P = P[np.lexsort((P[:, 1], P[:, 0]))]

    def half(pts):
        out = []
        for p_ in pts:
            while len(out) >= 2 and np.cross(out[-1] - out[-2], p_ - out[-2]) <= 0:
                out.pop()
            out.append(p_)
        return out
    lo, up = half(P), half(P[::-1])
    return np.array(lo[:-1] + up[:-1])


def _resample(poly, n):
    seg = np.linalg.norm(np.roll(poly, -1, 0) - poly, axis=1)
    cum = np.r_[0, np.cumsum(seg)]
    t = np.linspace(0, cum[-1], n, endpoint=False)
    out = []
    for x in t:
        k = min(int(np.searchsorted(cum, x, side='right') - 1), len(poly) - 1)
        f = (x - cum[k]) / max(seg[k], 1e-12)
        out.append(poly[k] + (poly[(k + 1) % len(poly)] - poly[k]) * f)
    return np.array(out)


def make_deformer(context, s):
    """Puppet / Temp Rig -> a permanent deformer on the parts (keys like the Envelope) -> deformer or a reason"""
    from . import envelope as env, masks
    ob = s.ob
    names = list(dict.fromkeys(t.l_name for t, *_r in s.parts))
    parts = [ob.data.layers[n] for n in names if n in ob.data.layers]
    if not parts:
        return "No part"
    for L in parts:
        if env.envelope_of(ob, L) is not None:
            return f"'{L.name}' has a deformer already"
    if s.mode == 'PUPPET':
        if not s.pins:
            return "Add pins first (Ctrl + click)"
        hand_rest = [np.array(a) for a, _b in s.pins]
        hand_now = [np.array(b) for _a, b in s.pins]
        par = []
    elif s.mode == 'RIG':
        if len(s.J) < 2:
            return "Add at least one bone first (Ctrl + click twice)"
        Jn, _acc = s.joints_now()
        hand_rest = [np.array(j) for j in s.J]
        hand_now = [np.array(j) for j in Jn]
        par = list(s.parent)
    else:
        return "Make Deformer works in Puppet and Temp Rig"
    # the drawings back at rest (earlier steps of this session stay in them)
    keep = (s.pins, s.ang, s.stretch, s.root)
    s.pins = [[a, a] for a, _b in s.pins]
    s.ang, s.stretch, s.root = [0.0] * len(s.J), [1.0] * len(s.J), np.zeros(2)
    s.update(context)
    s.pins, s.ang, s.stretch, s.root = keep
    # the mesh: an outline around every drawing of the parts (all frames), inner points on a grid, the handles
    allp = []
    for L in parts:
        M = np.array(core.layer_world_matrix(ob, L))
        for fr in L.frames:
            a = fr.drawing.attributes.get("position") if fr.drawing is not None else None
            if a is None or not len(a.data):
                continue
            P = np.zeros((len(a.data), 3), np.float32)
            a.data.foreach_get("vector", P.ravel())
            allp.append(to_uv(ob, cd.to_world(M, P))[0])
    allp.append(np.array(hand_rest))
    U = np.vstack(allp)
    H = _hull(U)
    c = U.mean(0)
    span = float(max(np.ptp(U[:, 0]), np.ptp(U[:, 1]), 1e-3))
    H = c + (H - c) * 1.12 + (H - c) / np.maximum(np.linalg.norm(H - c, axis=1, keepdims=True), 1e-9) * span * 0.04
    outline = _resample(H, 48)
    step = span / (16.0 if s.mode == 'PUPPET' else 12.0)      # (Puppet: finer - eyelids close together)
    gx = np.arange(U[:, 0].min(), U[:, 0].max() + step, step)
    gy = np.arange(U[:, 1].min(), U[:, 1].max() + step, step)
    grid = [np.array([x, y]) for x in gx for y in gy if _poly_inside(outline, x, y)]
    HR = np.array(hand_rest)
    grid = [g for g in grid if np.min(np.linalg.norm(HR - g, axis=1)) > step * 0.45
            and np.min(np.linalg.norm(outline - g, axis=1)) > step * 0.45]
    extra = []                                           # (where it bends most: along the bones, around joints)
    for k in range(len(HR)):
        for ang_ in np.linspace(0, 2 * math.pi, 8, endpoint=False):
            extra.append(HR[k] + step * 0.7 * np.array([math.cos(ang_), math.sin(ang_)]))
        if par and par[k] >= 0:
            a_, b_ = HR[par[k]], HR[k]
            nseg = max(2, int(np.linalg.norm(b_ - a_) / (step * 0.5)))
            for t in np.linspace(0, 1, nseg + 1)[1:-1]:
                for off in (-0.6, 0.0, 0.6):
                    d_ = b_ - a_
                    nrm = np.array([-d_[1], d_[0]]) / (np.linalg.norm(d_) or 1.0)
                    extra.append(a_ + d_ * t + nrm * step * off)
    pool = np.array(grid) if grid else np.zeros((0, 2))
    for q in extra:                                      # (inside the outline, not on top of another point)
        if not _poly_inside(outline, q[0], q[1]):
            continue
        near = [HR] + ([pool] if len(pool) else [])
        if min(float(np.min(np.linalg.norm(x - q, axis=1))) for x in near) > step * 0.25:
            pool = np.vstack([pool, q[None]]) if len(pool) else q[None]
    # (12-05) the mesh also follows the drawing itself (like Toon Boom's Shape-Aware mesh): points along its
    # lines, so the drawing bends with the bones / pins exactly, not through a coarse grid
    # (Bones only: a Puppet's eyelids closing onto each other need the even grid - line points there let the
    # closing lid cross itself, test_eye_user)
    lines_uv = []
    for P_, closed_, H_ in (s.geo_lines() if s.mode == 'RIG' else []):
        if len(P_) > 1:
            from .geodesic import _bezier_poly
            lines_uv.append(_bezier_poly(P_, H_[0], H_[1], closed_) if H_ is not None else np.asarray(P_))
        elif len(P_):
            lines_uv.append(np.asarray(P_))
    if lines_uv:
        gap_ = step * 0.4
        cand = []
        for Lq in lines_uv:
            acc_ = None
            for q in Lq:
                if acc_ is None or np.linalg.norm(q - acc_) >= gap_:
                    cand.append(q)
                    acc_ = q
        near0 = [HR] + ([pool] if len(pool) else [])
        for q in cand:
            if not _poly_inside(outline, q[0], q[1]):
                continue
            if min(float(np.min(np.linalg.norm(x - q, axis=1))) for x in near0) > gap_ * 0.6:
                pool = np.vstack([pool, q[None]]) if len(pool) else q[None]
                near0 = [HR, pool]
    grid = list(pool)
    mesh_uv = np.vstack([outline, HR] + ([np.array(grid)] if grid else []))
    nc = len(outline)
    hidx = list(range(nc, nc + len(HR)))
    dep = float(np.mean([to_uv(ob, cd.to_world(np.array(core.layer_world_matrix(ob, L)), np.zeros((1, 3))))[1][0]
                         for L in parts]))
    L0 = parts[0]
    kind = 'PUPPET' if s.mode == 'PUPPET' else 'BONES'
    e = env.new_deformer(context, ob, f"{'Puppet' if kind == 'PUPPET' else 'Bones'} {L0.name}",
                         peg=core.layer_peg(L0), below=L0)
    DL = env.layer_of(ob, e)
    Mi = np.linalg.inv(np.array(core.layer_world_matrix(ob, DL)))

    def local(UV):
        W = from_uv(ob, np.asarray(UV, np.float64).reshape(-1, 2), np.full(len(np.asarray(UV).reshape(-1, 2)), dep))
        P = cd.to_world(Mi, W)
        P[:, 1] = 0.0
        return P
    Pm = local(mesh_uv)
    T = env.triangulate(Pm, nc)
    if T is None:
        env.remove(ob, e)
        return "Couldn't build the deformer's mesh"
    env.set_targets(ob, e, names)
    e["bh_drive"] = kind
    e["bh_handles"] = hidx
    e["bh_parents"] = par
    e["bh_stretch"] = bool(context.scene.bh_st_stretch) or (s.mode == 'RIG' and any(abs(x - 1.0) > 1e-4 for x in s.stretch))
    e["bh_stiffness"] = float(context.scene.bh_st_stiffness)
    e["bh_nospin"] = [1 if k in getattr(s, "nospin", ()) else 0 for k in range(len(hidx))] if s.mode == 'PUPPET' else []
    e["bh_blend"] = s.blends() if s.mode == 'RIG' and hasattr(s, "blends") else float(context.scene.bh_st_blend)
    if kind == 'BONES':                                  # (12-05) Region binding: each bone's capsule, in its units
        e["bh_bind"] = getattr(context.scene, "bh_st_bind", 'REGION')
        sc_ = None
        try:                                             # uv -> deformer units (the rig's scale)
            a_, b_ = local(np.array([[0.0, 0.0], [1.0, 0.0]]))
            sc_ = float(np.linalg.norm(b_ - a_))
        except Exception:                                # noqa: BLE001
            sc_ = 1.0
        e["bh_radius"] = [float(r) * sc_ if r is not None else 0.0 for r in s.radii()]
    if kind == 'PUPPET' and getattr(context.scene, "bh_st_along", True) and len(HR):
        try:                                             # (12-05) the pins' pull measured ALONG the drawing
            from . import geodesic
            G_ = geodesic.build(s.geo_lines())
            if len(G_.nodes):
                Dm = geodesic.from_sources(G_, HR)
                e["bh_geo"] = [float(x) for x in geodesic.query(G_, Dm, mesh_uv).ravel()]
        except Exception as ex:                          # noqa: BLE001
            print("Blender Harmony: along the drawing:", ex)
    env.set_mesh(ob, e, Pm, nc, T)
    # at rest: the pose you tried while setting it up is dropped (the pins / joints stay where you put them);
    # pose it afterwards with the Animate tool
    env.reset_pose(context, ob, e, key=False)
    masks._rebuild_tree(ob)
    e.data.update_tag()
    ob.data.update_tag()
    context.scene.frame_set(context.scene.frame_current)     # (shows the pose right away, not at rest)
    return e


class BH_OT_st_pin_spin(bpy.types.Operator):
    bl_idname = "bh.st_pin_spin"
    bl_label = "No Spin"
    bl_description = ("The picked pins move the drawing near them without turning it (square pins). For eyelids, "
                      "brows, a mouth: pins pulled close together no longer twist the line")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _st["ses"]
        if s is None or s.mode != 'PUPPET' or not s.pin_sel:
            self.report({'INFO'}, "Pick pins first (click a pin, Shift + click for more)")
            return {'CANCELLED'}
        cur = getattr(s, "nospin", set())
        s.nospin = (cur - s.pin_sel) if s.pin_sel <= cur else (cur | s.pin_sel)
        s.update(context)
        _redraw_view(context)
        return {'FINISHED'}


class BH_OT_st_make_deformer(bpy.types.Operator):
    bl_idname = "bh.st_make_deformer"
    bl_label = "Make Deformer"
    bl_description = ("Turn these pins / bones into a permanent deformer on the part: it bends every drawing, "
                      "has its node and timeline row, and is animated with keys")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _st["ses"]
        if s is None or s.mode not in ('PUPPET', 'RIG'):
            self.report({'INFO'}, "Set pins (Puppet) or bones (Temp Rig) first")
            return {'CANCELLED'}
        prev_mode = context.mode
        if context.mode != 'OBJECT':                    # an undo step with the pose, out of edit mode: one Ctrl+Z
            try:                                        # then takes back exactly this (mixed edit / object
                bpy.ops.object.mode_set(mode='OBJECT')  # steps left the deformer behind)
                bpy.ops.ed.undo_push(message="Smart Transform")
            except RuntimeError:
                pass
        r = make_deformer(context, s)
        if isinstance(r, str):
            self.report({'WARNING'}, r)
            return {'CANCELLED'}
        _st["ses"] = None
        ob = core.get_character(context)
        clear_points(ob)
        back = {'EDIT_GREASE_PENCIL': 'EDIT', 'PAINT_GREASE_PENCIL': 'PAINT_GREASE_PENCIL',
                'SCULPT_GREASE_PENCIL': 'SCULPT_GREASE_PENCIL'}.get(prev_mode)
        if back is not None and context.mode != prev_mode:    # back to the mode you were in
            try:
                bpy.ops.object.mode_set(mode=back)
            except RuntimeError as e:
                print("Blender Harmony: make deformer, mode back:", e)
        _redraw_view(context)
        self.report({'INFO'}, f"Deformer '{r.name.replace('Deformer · ', '')}' made, at rest: pose its "
                               f"{'pins' if s.mode == 'PUPPET' else 'joints'} with the Animate tool")
        return {'FINISHED'}


class BH_OT_st_apply(bpy.types.Operator):
    bl_idname = "bh.st_apply"
    bl_label = "Apply"
    bl_description = "Keep the change (Enter)"
    bl_options = {'REGISTER'}                           # (no undo step of its own: Ctrl+Z after Enter undoes the change)

    def execute(self, context):
        s = _st["ses"]
        n = 0
        if s is not None and context.scene.bh_tool_all_frames:
            n = _apply_to_frames(context, s)
        _st_end(context, apply=True)
        clear_points(core.get_character(context))      # (applied: the next transform starts on the whole part)
        if n:
            self.report({'INFO'}, f"Also applied on {n} other frame(s)")
        _redraw_view(context)
        return {'FINISHED'}


class BH_OT_st_cancel(bpy.types.Operator):
    bl_idname = "bh.st_cancel"
    bl_label = "Cancel"
    bl_description = "Drop the change (Esc)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        _st_end(context, apply=False)
        _redraw_view(context)
        return {'FINISHED'}


# ================================================================ overlay
def _active_tool_id(context):
    try:
        t = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        return t.idname if t else ""
    except Exception:                                   # noqa: BLE001
        return ""


def _lines(pts, col, width=1.5, loop=False):
    pts = [tuple(p) for p in pts]
    if len(pts) < 2:
        return
    if loop:
        pts = pts + [pts[0]]
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    reg = bpy.context.region
    sh.uniform_float("viewportSize", (reg.width, reg.height))
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'LINE_STRIP', {"pos": pts}).draw(sh)


def _dashed(pts, col, width=1.5, dash=6):
    pts = np.asarray(pts, np.float64)
    segs = []
    acc, on = 0.0, True
    for a, b in zip(pts[:-1], pts[1:]):
        L = float(np.hypot(*(b - a)))
        t = 0.0
        while t < L:
            step = min(dash - acc, L - t)
            p0 = a + (b - a) * (t / max(L, 1e-9))
            p1 = a + (b - a) * ((t + step) / max(L, 1e-9))
            if on:
                segs += [tuple(p0), tuple(p1)]
            acc += step
            t += step
            if acc >= dash:
                acc, on = 0.0, not on
    if not segs:
        return
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    reg = bpy.context.region
    sh.uniform_float("viewportSize", (reg.width, reg.height))
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'LINES', {"pos": segs}).draw(sh)


def _circle(c, r, n=40):
    return [(c[0] + r * math.cos(t), c[1] + r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]


def _square(c, r, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    x, y = c
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'TRI_FAN', {"pos": [(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)]}).draw(sh)


def _disc(c, r, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'TRI_FAN', {"pos": [tuple(c)] + _circle(c, r, 20) + [_circle(c, r, 20)[0]]}).draw(sh)


def _draw_overlay():
    context = bpy.context
    ob = core.get_character(context)
    if ob is None or context.region_data is None:
        return
    tool = _active_tool_id(context)
    if tool != "bh.bucket" and _bucket["bounds"]:
        _bucket["bounds"] = []                           # boundaries go when you leave the Bucket
    if tool != "bh.smart_transform" and _st["ses"] is not None:
        _st_end(context, apply=True)                     # another tool: the transform is kept
    gpu.state.blend_set('ALPHA')
    try:
        if tool == "bh.bucket":
            g = _bucket.get("gaps")
            if g is not None and time.monotonic() - g[0] < 3.0:     # the gaps Close gaps bridged, for 3 s
                for p in screen(context, np.array(g[1])):
                    if not np.isnan(p).any():
                        _disc(p, 5.5, (0.1, 0.1, 0.1, 0.9))
                        _disc(p, 4, (1.0, 0.45, 0.2, 1.0))
                _redraw_view(context)
            if _hover.get("lasso"):
                _dashed(list(_hover["lasso"]) + [_hover["lasso"][0]], (*ACCENT, 1.0), 1.5, 5)
            for B in _bucket["bounds"] + ([np.array(_bucket["live"])] if _bucket.get("live") else []):
                if len(B) > 1:
                    _dashed(screen(context, B), (*ACCENT, 1.0), 2.0)
        elif tool == "bh.eyedropper" or _eye.get("active"):
            m = _eye.get("mouse") if _eye.get("active") else _hover.get("mouse")
            if m is not None and context.scene.bh_eye_mode == 'COLOUR':
                key = (int(m[0]) // 3, int(m[1]) // 3)
                if _eye.get("key") != key:              # (looked up again only when the mouse moved)
                    _eye["key"] = key
                    _eye["colour"] = colour_under(context, m)
                col = _eye.get("colour")
                x, y = m[0] + 24, m[1] + 16
                _square((x, y), 11, (0.1, 0.1, 0.1, 1.0))
                if col is None:
                    _lines([(x - 7, y - 7), (x + 7, y + 7)], (0.9, 0.3, 0.3, 1.0), 2.0)
                else:                                   # (material colours are linear: shown as on screen)
                    srgb = [(1.055 * max(0.0, v) ** (1 / 2.4) - 0.055) if v > 0.0031308 else 12.92 * v for v in col[:3]]
                    _square((x, y), 9, (*srgb, 1.0))
        elif tool in SCULPT_IDS:
            m = _hover.get("mouse")
            if m is not None:
                R = context.scene.bh_sculpt_size
                _lines(_circle(m, R), (0, 0, 0, 0.5), 3.0, loop=True)
                _lines(_circle(m, R), (1, 1, 1, 0.9), 1.4, loop=True)
                _lines(_circle(m, R * 0.55), (1, 1, 1, 0.35), 1.0, loop=True)
                if context.scene.bh_sculpt_mirror:      # the mirrored brush, dashed
                    uv, dep = to_uv(ob, mouse_world(context, ob, m)[None])
                    uv[:, 0] *= -1
                    mm = screen(context, from_uv(ob, uv, dep))[0]
                    if not np.isnan(mm).any():
                        _dashed(_circle(mm, R) + [_circle(mm, R)[0]], (1, 1, 1, 0.8), 1.3, 5)
            if context.scene.bh_sculpt_selected and context.mode == 'EDIT_GREASE_PENCIL':
                for t in _targets(context, ob, split=False):
                    if t.sel.any():
                        for p in screen(context, t.world()[t.sel])[:400]:
                            if not np.isnan(p).any():
                                _disc(p, 3.2, (*ACCENT, 1.0))
        if tool in SCULPT_IDS or tool == "bh.smart_transform":
            if _hover.get("lasso"):
                _dashed(list(_hover["lasso"]) + [_hover["lasso"][0]], (*ACCENT, 1.0), 1.5, 5)
        if tool == "bh.smart_transform":
            _draw_st(context, ob)
    finally:
        gpu.state.blend_set('NONE')


def _hint(m, text):
    return                                              # user 12-11: no help text on the canvas (only in Help)
    try:
        from .shell import tips
        if not tips():                                  # (the cursor hints follow Show Tips in the panel header)
            return
    except Exception:                                   # noqa: BLE001
        pass
    import blf
    blf.size(0, 12)
    blf.enable(0, blf.SHADOW)
    blf.shadow(0, 3, 0, 0, 0, 0.9)
    blf.color(0, 1, 1, 1, 0.92)
    blf.position(0, m[0] + 18, m[1] - 24, 0)
    blf.draw(0, text)
    blf.disable(0, blf.SHADOW)


def _rotate_cue(m):
    """a curved double arrow next to the cursor: dragging here turns"""
    c = (m[0] + 16, m[1] + 16)
    arc = [(c[0] + 9 * math.cos(t), c[1] + 9 * math.sin(t)) for t in np.linspace(0.3, 2.6, 14)]
    _lines(arc, (0, 0, 0, 0.6), 4.0)
    _lines(arc, (*ACCENT, 1.0), 2.0)
    for (x, y), ang in ((arc[0], 0.3 - 1.6), (arc[-1], 2.6 + 1.6)):
        a1, a2 = ang + 0.5, ang - 0.5
        _lines([(x + 5 * math.cos(a1), y + 5 * math.sin(a1)), (x, y), (x + 5 * math.cos(a2), y + 5 * math.sin(a2))],
               (*ACCENT, 1.0), 2.0)


def _move_cue(m):
    c = (m[0] + 16, m[1] + 16)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip = (c[0] + 9 * dx, c[1] + 9 * dy)
        _lines([c, tip], (*ACCENT, 1.0), 2.0)
        _lines([(tip[0] - 3 * dx - 3 * dy, tip[1] - 3 * dy - 3 * dx), tip,
                (tip[0] - 3 * dx + 3 * dy, tip[1] - 3 * dy + 3 * dx)], (*ACCENT, 1.0), 2.0)


def _draw_st(context, ob):
    s = _st["ses"]
    if s is not None:
        act = ob.data.layers.active
        if context.scene.frame_current != s.frame or (act.name if act else "") != s.active:
            _remember_rig(s)
            _st["ses"] = s = None                        # (another frame / part: the box follows what you see)
    m = _hover.get("mouse")
    mode = context.scene.bh_st_mode
    if s is None:                                       # not started: the box of what it would work on
        now = time.monotonic()
        if _st["preview"] is None or now - _st["preview"][0] > 0.4:
            pts = []
            for L, idx in _st_points(context, ob):
                t = _Target(ob, L, L.current_frame().drawing)
                pts.append(to_uv(ob, t.world()[idx])[0])
            _st["preview"] = (now, np.vstack(pts) if pts else None)
        P = _st["preview"][1]
        if P is not None and len(P):
            lo, hi = P.min(0), P.max(0)
            C = _uv_screen(context, ob, [(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])])
            _dashed(list(C) + [C[0]], (1, 1, 1, 0.7), 1.2, 5)
        act = ob.data.layers.active
        r = _rig_memory(ob, act.name if act else "", picked_folders(ob)) if mode == 'RIG' else None
        if r is not None:                               # (12-11) the last frame's rig, faint: drag a joint to pose
            try:
                sj = _uv_screen(context, ob, np.array(_recalled_joints(ob, r)))
                for i, p in enumerate(r["parent"]):
                    if p >= 0 and i < len(sj) and p < len(sj):
                        _lines([tuple(sj[p]), tuple(sj[i])], (*VIOLET, 0.45), 2.0)
                for q in sj:
                    _disc(q, 3.5, (*VIOLET, 0.6))
            except (ReferenceError, AttributeError, ValueError):
                pass
            if m is not None:
                _hint(m, "The last frame's rig: drag a joint to pose · Ctrl + click: add a bone")
            return
        if m is not None:
            _hint(m, {"PUPPET": "Ctrl + click: add a pin", "RIG": "Ctrl + click: add a bone",
                      "WARP": "Click: the warp grid appears", "TRANSFORM": "Drag: move · corners: scale"}[mode])
        return
    if context.scene.bh_st_ghost:                       # the original, faint
        for t, *_r in s.parts:
            d = t.drawing()
            if d is None:
                continue
            offs = np.zeros(len(d.curve_offsets), np.int32)
            d.curve_offsets.foreach_get("value", offs)
            scr0 = screen(context, t.world(t.pos0))
            for ci in range(len(offs) - 1):
                seg = scr0[offs[ci]:offs[ci + 1]]
                if len(seg) > 1 and not np.isnan(seg).any():
                    _lines(seg, (0.6, 0.75, 1.0, 0.45), 1.5)
    hot_kind, hot = _st_hit(context, s, np.array(m, float)) if m is not None else (None, None)
    if s.mode == 'TRANSFORM':
        C = _uv_screen(context, ob, s.box_corners())
        _lines(C, (0, 0, 0, 0.5), 3.0, loop=True)
        _lines(C, (1, 1, 1, 0.95), 1.3, loop=True)
        for q, k, p, _a in s.handles():
            sp = _uv_screen(context, ob, q)[0]
            on = hot_kind == k and hot is not None and np.allclose(hot[0], p)
            _square(sp, 6 if on else 5, (0.1, 0.1, 0.1, 1))
            _square(sp, 4.6 if on else 3.6, (*ACCENT, 1) if on else (1, 1, 1, 1))
        pv = _uv_screen(context, ob, s.pivot)[0]
        w = 3.0 if hot_kind == 'PIVOT' else 2.0
        _lines([(pv[0] - 9, pv[1]), (pv[0] + 9, pv[1])], (*ACCENT, 1.0), w)
        _lines([(pv[0], pv[1] - 9), (pv[0], pv[1] + 9)], (*ACCENT, 1.0), w)
        if m is not None:
            if hot_kind == 'ROTATE':
                _rotate_cue(m)
            elif hot_kind == 'MOVE':
                _move_cue(m)
            elif hot_kind == 'PIVOT':
                _hint(m, "Drag: move the pivot")
    elif s.mode == 'WARP':
        nx, ny = s.grid.shape[0] - 1, s.grid.shape[1] - 1
        span = s.hi - s.lo
        ts = np.linspace(0, 1, 24)
        for i in range(nx + 1):
            P = s.lo + np.stack([np.full_like(ts, i / nx), ts], 1) * span
            _lines(_uv_screen(context, ob, s.f(P)), (1, 1, 1, 0.55), 1.0)
        for j in range(ny + 1):
            P = s.lo + np.stack([ts, np.full_like(ts, j / ny)], 1) * span
            _lines(_uv_screen(context, ob, s.f(P)), (1, 1, 1, 0.55), 1.0)
        for i in range(nx + 1):
            for j in range(ny + 1):
                sp = _uv_screen(context, ob, s.grid[i, j])[0]
                picked = (i, j) in s.grid_sel
                on = hot_kind == 'GRID' and hot == (i, j)
                _square(sp, 5.5 if (on or picked) else 4.5, (0.1, 0.1, 0.1, 1))
                _square(sp, 4.2 if (on or picked) else 3.2, (*ACCENT, 1) if picked else ((1, 0.85, 0.4, 1) if on else (1, 1, 1, 1)))
        if m is not None and hot_kind is None:
            _hint(m, "Shift + click: several handles")
    elif s.mode == 'PUPPET':
        if context.scene.bh_st_handles:                  # the shape's own curve handles
            H = s.curve_handles()
            if H:
                sh_ = _uv_screen(context, ob, np.array([h[3] for h in H]))
                sp_ = _uv_screen(context, ob, np.array([h[4] for h in H]))
                for k_, (h, a_, b_) in enumerate(zip(H, sp_, sh_)):
                    if np.isnan(a_).any() or np.isnan(b_).any():
                        continue
                    on = hot_kind == 'HANDLE' and hot == h[:3]
                    _lines([a_, b_], (1, 1, 1, 0.9) if on else (0.85, 0.87, 0.9, 0.6), 1.5 if on else 1.0)
                    _disc(b_, 5 if on else 4, (0.1, 0.1, 0.1, 1))
                    _disc(b_, 3.8 if on else 2.8, (1, 0.85, 0.4, 1) if on else (1, 1, 1, 1))
        for i, (_a, b) in enumerate(s.pins):
            sp = _uv_screen(context, ob, b)[0]
            picked = i in s.pin_sel
            on = hot_kind == 'PIN' and hot == i
            shape = _square if i in getattr(s, "nospin", ()) else _disc     # a square pin: No Spin
            shape(sp, 8.5 if picked or on else 7, (0.1, 0.1, 0.1, 1))
            shape(sp, 7 if picked or on else 5.5, (*ACCENT, 1.0) if picked else ((1, 0.85, 0.4, 1) if on else (0.85, 0.87, 0.9, 1)))
            if picked:                                   # (12-05) its handle: turn / scale the drawing around it
                hp_ = _uv_screen(context, ob, b + s.pin_lever(i))[0]
                onh = hot_kind == 'PINH' and hot == i
                _lines([sp, hp_], (1.0, 0.62, 0.25, 1.0), 1.5 if onh else 1.1)
                _disc(hp_, 5.5 if onh else 4.6, (0.1, 0.1, 0.1, 1))
                _disc(hp_, 4.2 if onh else 3.2, (1.0, 0.62, 0.25, 1.0))
        if m is not None and hot_kind is None:
            _hint(m, "Ctrl + click: add a pin · Shift: several · Alt + click: remove")
        elif m is not None and hot_kind == 'HANDLE':
            _hint(m, "Drag: shape the curve · Alt: sharp corner · Shift: smooth")
        elif m is not None and hot_kind == 'PINH':
            _hint(m, "Drag: turn / scale the drawing around this pin · Shift: turn only")
    elif s.mode == 'RIG':
        Jn, _acc = s.joints_now()
        if Jn:
            sj = _uv_screen(context, ob, np.array(Jn))
            for p, i in s.bones():                     # a bone: a long diamond from its parent joint
                a, b = sj[p], sj[i]
                v = b - a
                L = float(np.hypot(*v)) or 1.0
                nrm = np.array([-v[1], v[0]]) / L * min(9.0, L * 0.18)
                mid = a + v * 0.2
                shape = [tuple(a), tuple(mid + nrm), tuple(b), tuple(mid - nrm)]
                sh = gpu.shader.from_builtin('UNIFORM_COLOR')
                sh.uniform_float("color", (*VIOLET, 0.35))
                batch_for_shader(sh, 'TRI_FAN', {"pos": shape}).draw(sh)
                _lines(shape, (*VIOLET, 1.0), 2.0, loop=True)
            if getattr(context.scene, "bh_st_bind", 'REGION') == 'CURVE':       # (12-05) the curve the drawing follows
                from .envelope import _spine, _chains
                for ch in _chains(list(s.parent)):
                    C = _uv_screen(context, ob, _spine([np.asarray(Jn[i]) for i in ch]))
                    _lines(list(C), (1.0, 0.62, 0.25, 0.9), 2.0)
            if getattr(context.scene, "bh_st_bind", 'REGION') == 'REGION':      # (12-05) each bone's region
                rad = s.radii()
                for p, i in s.bones():
                    mine = i == s.jsel
                    C = _uv_screen(context, ob, capsule(Jn[p], Jn[i], rad[i]))
                    _lines(list(C), (*VIOLET, 0.9 if mine else 0.3), 1.6 if mine else 1.0, loop=True)
                dot = _rig_rad_dot(s, s.jsel)
                if dot is not None:
                    dp = _uv_screen(context, ob, dot)[0]
                    on_ = hot_kind == 'JRAD'
                    _disc(dp, 6 if on_ else 5, (0.1, 0.1, 0.1, 1))
                    _disc(dp, 4.6 if on_ else 3.6, (1.0, 0.62, 0.25, 1.0))
            if getattr(context.scene, "bh_st_heat", False) and s.jsel is not None and s.parent[s.jsel] >= 0:
                _heat_map(context, ob, s)
            for i, p in enumerate(sj):
                picked = i == s.jsel
                on = hot_kind == 'JOINT' and hot == i
                _disc(p, 8 if picked or on else 6.5, (0.1, 0.1, 0.1, 1))
                _disc(p, 6.5 if picked or on else 4.5, (*ACCENT, 1.0) if picked else ((1, 0.85, 0.4, 1) if on else (*VIOLET, 1.0)))
        if m is not None and hot_kind is None:
            _hint(m, ("Ctrl + click: a bone from the picked joint" if s.jsel is not None else
                      "Ctrl + click: a new bone of its own (no parent) · click a joint to grow from it")
                  if Jn else "Ctrl + click: the first joint")


# ================================================================ tool settings (the bar above the canvas)
def _ts_bucket(context, layout, tool):
    sc = context.scene
    layout.prop(sc, "bh_bucket_source", expand=True)
    layout.separator()
    layout.prop(sc, "bh_bucket_paint", expand=True)
    layout.separator()
    layout.prop(sc, "bh_bucket_layers", text="Layers")
    layout.prop(sc, "bh_bucket_unpainted", text="Unpainted only", toggle=True)
    layout.prop(sc, "bh_tool_all_frames", text="All Selected Frames", toggle=True, icon='KEYFRAME')
    if sc.bh_bucket_source == 'SCREEN':
        layout.prop(sc, "bh_bucket_extend", text="Extend")
        layout.prop(sc, "bh_bucket_gaps", text="Close gaps")
        layout.label(text="Alt + drag: boundary · Ctrl + drag: lasso fill")
        if _bucket["bounds"]:
            layout.operator("bh.bucket_clear_bounds", text="Clear Boundaries", icon='X')
    layout.separator()
    layout.operator("bh.fill_to_outline", text="Fill to Outline", icon='MOD_SHRINKWRAP')


def _ts_eye(context, layout, tool):
    sc = context.scene
    layout.prop(sc, "bh_eye_mode", expand=True)
    if sc.bh_eye_mode == 'COLOUR':
        layout.label(text="Into the current material's fill · Shift + click: the line")
    else:
        layout.label(text="Click a shape: its material becomes current")


def _ts_sculpt(context, layout, tool):
    sc = context.scene
    name = {f"bh.sculpt_{k.lower()}": n for k, n, *_r in SCULPT_BRUSHES}.get(tool.idname, "Sculpt")
    layout.label(text=name)
    r = layout.row(align=True)
    r.prop(sc, "bh_sculpt_size", text="Size", slider=True)
    r.prop(sc, "bh_sculpt_pressure_size", text="", icon='STYLUS_PRESSURE')
    r = layout.row(align=True)
    r.prop(sc, "bh_sculpt_strength", text="Strength", slider=True)
    r.prop(sc, "bh_sculpt_pressure_strength", text="", icon='STYLUS_PRESSURE')
    layout.prop(sc, "bh_sculpt_mirror", text="Mirror X", toggle=True, icon='MOD_MIRROR')
    layout.prop(sc, "bh_sculpt_invert", text="Invert", toggle=True, icon='ARROW_LEFTRIGHT')
    layout.prop(sc, "bh_sculpt_selected", text="Selected only", toggle=True)
    layout.operator("bh.points_clear", text="Clear Selection", icon='RESTRICT_SELECT_ON')
    layout.label(text="Shift: smooth · F / [ ]: size · Ctrl + drag: lasso")


def _ts_transform(context, layout, tool):
    sc = context.scene
    layout.prop(sc, "bh_st_mode", expand=True)
    if sc.bh_st_mode != 'TRANSFORM':
        layout.prop(sc, "bh_st_sel_only", text="Only Selected Points", toggle=True, icon='RESTRICT_SELECT_OFF')
    if sc.bh_st_mode == 'WARP':
        layout.label(text="Divisions")
        layout.prop(sc, "bh_st_div_x", text="X")
        layout.prop(sc, "bh_st_div_y", text="Y")
    if sc.bh_st_mode == 'PUPPET':
        layout.prop(sc, "bh_st_stiffness", text="Stiffness", slider=True)
        if sc.bh_st_mode == 'PUPPET':
            layout.prop(sc, "bh_st_along", text="Along the Drawing", toggle=True, icon='CURVE_PATH')
            layout.prop(sc, "bh_st_nospin_new", text="New Pins: No Spin", toggle=True, icon='UNLOCKED')
        s_ = _st["ses"]
        on = bool(s_ is not None and s_.pin_sel and s_.pin_sel <= getattr(s_, "nospin", set()))
        layout.operator("bh.st_pin_spin", text="No Spin", icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT', depress=on)
        layout.prop(sc, "bh_st_handles", text="Curve Handles", toggle=True, icon='HANDLE_ALIGNED')
    if sc.bh_st_mode == 'RIG':
        layout.prop(sc, "bh_st_stretch", text="Stretchy Bones", toggle=True)
        s_ = _st["ses"]
        js = getattr(s_, "jsel", None) if s_ is not None else None
        layout.prop(sc, "bh_st_blend", text=f"Joint Blend · joint {js + 1}" if js is not None else "Joint Blend · all",
                    slider=True)
        layout.prop(sc, "bh_st_bind", expand=True)
        if sc.bh_st_bind == 'REGION':
            layout.prop(sc, "bh_st_region", text="Region", slider=True)
        layout.prop(sc, "bh_st_heat", text="Heat Map", toggle=True, icon='COLOR')
    if sc.bh_st_mode == 'TRANSFORM':
        layout.prop(sc, "bh_st_numeric", text="", icon='PREFERENCES', toggle=True)
        if sc.bh_st_numeric:
            r = layout.row(align=True)
            r.operator("bh.st_flip", text="Flip H").axis = 'H'
            r.operator("bh.st_flip", text="Flip V").axis = 'V'
            layout.prop(sc, "bh_st_angle", text="Angle")
            layout.prop(sc, "bh_st_scale_x", text="X %")
            layout.prop(sc, "bh_st_scale_y", text="Y %")
    layout.prop(sc, "bh_st_ghost", text="Ghost", toggle=True, icon='GHOST_ENABLED')
    layout.prop(sc, "bh_tool_all_frames", text="All Selected Frames", toggle=True, icon='KEYFRAME')
    if sc.bh_st_mode == 'RIG':
        layout.operator("bh.st_delete", text="Delete Joint", icon='X')
    elif sc.bh_st_mode == 'PUPPET':
        layout.operator("bh.st_delete", text="Delete Pins", icon='X')
    if sc.bh_st_mode in ('RIG', 'PUPPET'):
        layout.operator("bh.st_make_deformer", text="Make Deformer", icon='MOD_LATTICE')
    layout.operator("bh.points_clear", text="Clear Selection", icon='RESTRICT_SELECT_ON')
    layout.operator("bh.st_apply", text="Apply", icon='CHECKMARK')
    layout.operator("bh.st_cancel", text="Cancel", icon='X')


SHORTCUTS = """BLENDER HARMONY - SHORTCUTS

TOOLS (Draw room)
  Q            Select (Q again: back to the tool before)
  P / B / E    Pen / Brush / Eraser
  I            Bucket
  G            Sculpt (from the Brush; in Shape mode G moves)
  Ctrl+T       Smart Transform
  Ctrl+N       New part
  Alt + right click    pick the part under the cursor
  Ctrl+Shift+C show / hide points

BRUSH
  F            brush size
  Alt + click  pick the material under the cursor

BUCKET
  click        fill (Shapes: the shape under the cursor / Screen: the area)
  drag         paint several shapes
  Alt + drag   a boundary line (gone when you leave the tool)
  Alt + click  pick a material
  Ctrl + drag  lasso fill

EYEDROPPER
  click        Material: its material / Colour: its colour into the fill
  Shift+click  Colour: into the line
  Ctrl+click   a new material from that shape

SCULPT (Pull, Push, Inflate, Pinch, Thickness)
  drag         sculpt        Ctrl+drag  lasso select points
  Shift+drag   smooth        Ctrl       the opposite (or Invert in the bar)
  F / [ ]      brush size    Alt+A      clear the selection

SMART TRANSFORM
  Transform    drag inside: move · corners / sides: scale (Shift: even, Alt: from the middle)
               outside a corner: turn (Ctrl: 15 degree steps) · the + : the pivot
  Warp         drag a grid point · Shift+click: several
  Puppet       Ctrl+click: a pin · drag: bend · Shift+click: several · Alt+click / X: remove
               drag a curve handle: shape the curve (Alt: sharp corner, Shift: smooth)
  Temp Rig     Ctrl+click: a bone from the picked joint · drag a joint: pose · X / Alt+click: delete
  Enter        apply          Esc   cancel          Alt+A   clear the selection
  Ctrl+drag    lasso select points (Transform, Warp)

TIMELINE
  click / drag       pick / move drawings and keys      Ctrl+click   add to the pick (no drag)
  drag an edge       the exposure (stops at the next drawing)
  drag the end of a picked run   stretch its timing
  drag a loop bracket end        more / fewer repeats
  Backspace    a blank from here (on a first frame: clears it)       K   split here
  X / Delete   delete          Ctrl+C / Ctrl+V   copy / paste         + / -   longer / shorter
  right click  the frame menu: Hold, Loop, Reverse, Ping-pong, Insert Blank, Make Independent
  Ctrl+G       a folder        double click   rename
"""


class BH_OT_shortcuts(bpy.types.Operator):
    bl_idname = "bh.shortcuts"
    bl_label = "Shortcuts"
    bl_description = "Every Blender Harmony shortcut, in a window of its own"

    def execute(self, context):
        txt = bpy.data.texts.get("Harmony Shortcuts") or bpy.data.texts.new("Harmony Shortcuts")
        txt.clear()
        txt.write(SHORTCUTS)
        wm = context.window_manager
        before = set(w.as_pointer() for w in wm.windows)
        try:
            bpy.ops.screen.info_log_show()              # (a temporary window: no layout added to your rooms)
        except RuntimeError as e:
            self.report({'WARNING'}, f"Couldn't open the window: {e}")
            return {'CANCELLED'}
        new = [w for w in wm.windows if w.as_pointer() not in before]
        if not new:
            return {'FINISHED'}
        area = max(new[0].screen.areas, key=lambda a: a.width * a.height)
        area.type = 'TEXT_EDITOR'
        sp = area.spaces.active
        sp.text = txt
        sp.show_line_numbers = False
        sp.show_word_wrap = True
        sp.top = 0
        return {'FINISHED'}


class BH_OT_bucket_clear_bounds(bpy.types.Operator):
    bl_idname = "bh.bucket_clear_bounds"
    bl_label = "Clear Boundaries"
    bl_description = "Remove the temporary boundary lines"

    def execute(self, context):
        _bucket["bounds"] = []
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


# ================================================================ the tool definitions (tools2d puts them in)
def _km(label):
    return f"3D View Tool: Harmony {label}"


_defs = {"defs": None}


def tool_defs():
    """{idname: ToolDef}"""
    if _defs["defs"] is not None:
        return _defs["defs"]
    from bl_ui.space_toolsystem_common import ToolDef
    out = {}

    def make(idname, label, desc, ic, km, settings, cursor='DEFAULT'):
        out[idname] = ToolDef(idname=idname, label=label, description=desc, icon=ic, cursor=cursor,
                              widget_properties=None, widget=None, keymap=[km], brush_type=None, data_block=None,
                              operator=None, draw_settings=settings, draw_cursor=None, options=None)
    make("bh.bucket", "Bucket", "Click a region: it takes the current material  ·  I",
         icon("bucket", "brush.gpencil_draw.fill"), _km("Bucket"), _ts_bucket, 'PAINT_BRUSH')
    make("bh.eyedropper", "Eyedropper", "Pick a material (or a colour) from the canvas  ·  Alt + click",
         icon("eyedropper", "ops.paint.eyedropper_add"), _km("Eyedropper"), _ts_eye, 'EYEDROPPER')
    for k, n, d, ic in SCULPT_BRUSHES:
        make(f"bh.sculpt_{k.lower()}", n, d + "  ·  G", icon(SCULPT_ICON[k], ic), _km(f"Sculpt {n}"),
             _ts_sculpt, 'CROSSHAIR')
    make("bh.smart_transform", "Smart Transform", "Transform · Warp · Puppet · Temp Rig  ·  Ctrl+T",
         icon("freetransform", "ops.transform.resize.cage"), _km("Smart Transform"), _ts_transform, 'DEFAULT')
    _defs["defs"] = out
    return out


def toolbar_groups():
    d = tool_defs()
    return [(d["bh.bucket"], d["bh.eyedropper"]),
            tuple(d[f"bh.sculpt_{k.lower()}"] for k, *_r in SCULPT_BRUSHES),
            d["bh.smart_transform"]]


# ================================================================ keymaps
_keymaps = []


def add_keys(add):
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon
    if not kc:
        return
    # a tool's keymap is looked up in Blender's default key configuration: ours live there
    kt = wm.keyconfigs.default or kc
    _new = kt.keymaps.new
    km = _new(name=_km("Bucket"), space_type='VIEW_3D', region_type='WINDOW')
    add(km, "bh.bucket", 'LEFTMOUSE', 'PRESS')
    add(km, "bh.bucket_boundary", 'LEFTMOUSE', 'PRESS', alt=True)
    add(km, "bh.bucket_lasso", 'LEFTMOUSE', 'PRESS', ctrl=True)
    add(km, "bh.tool_hover", 'MOUSEMOVE', 'ANY')
    km = _new(name=_km("Eyedropper"), space_type='VIEW_3D', region_type='WINDOW')
    add(km, "bh.eyedropper", 'LEFTMOUSE', 'PRESS', any=True)
    add(km, "bh.tool_hover", 'MOUSEMOVE', 'ANY')
    for k, n, *_r in SCULPT_BRUSHES:
        km = _new(name=_km(f"Sculpt {n}"), space_type='VIEW_3D', region_type='WINDOW')
        add(km, "bh.sculpt", 'LEFTMOUSE', 'PRESS', props={"brush": k})
        add(km, "bh.sculpt", 'LEFTMOUSE', 'PRESS', alt=True, props={"brush": k})
        add(km, "bh.lasso_points", 'LEFTMOUSE', 'PRESS', ctrl=True)
        add(km, "bh.lasso_points", 'LEFTMOUSE', 'PRESS', ctrl=True, shift=True)
        add(km, "bh.tool_hover", 'MOUSEMOVE', 'ANY')
        add(km, "bh.sculpt_resize", 'F', 'PRESS')
        add(km, "bh.points_clear", 'A', 'PRESS', alt=True)
        add(km, "bh.sculpt_size_step", 'LEFT_BRACKET', 'PRESS', props={"step": -1})
        add(km, "bh.sculpt_size_step", 'RIGHT_BRACKET', 'PRESS', props={"step": 1})
        add(km, "bh.sculpt", 'LEFTMOUSE', 'PRESS', shift=True, props={"brush": 'SMOOTH'})
    km = _new(name=_km("Smart Transform"), space_type='VIEW_3D', region_type='WINDOW')
    add(km, "bh.st_press", 'LEFTMOUSE', 'PRESS')
    add(km, "bh.st_press", 'LEFTMOUSE', 'PRESS', shift=True)
    add(km, "bh.st_press", 'LEFTMOUSE', 'PRESS', alt=True)
    add(km, "bh.st_press", 'LEFTMOUSE', 'PRESS', ctrl=True)          # add a pin / bone (lasso in Transform, Warp)
    add(km, "bh.lasso_points", 'LEFTMOUSE', 'PRESS', ctrl=True, shift=True)
    add(km, "bh.tool_hover", 'MOUSEMOVE', 'ANY')
    add(km, "bh.st_apply", 'RET', 'PRESS')
    add(km, "bh.st_apply", 'NUMPAD_ENTER', 'PRESS')
    add(km, "bh.st_cancel", 'ESC', 'PRESS')
    add(km, "bh.st_delete", 'X', 'PRESS')
    add(km, "bh.st_delete", 'DEL', 'PRESS')
    add(km, "bh.points_clear", 'A', 'PRESS', alt=True)
    # shortcuts: I = Bucket, G = Sculpt (from Draw mode: G is Move while editing shapes), Ctrl+T = Smart Transform,
    # Alt + click in the Brush = quick material sample
    km = kc.keymaps.new(name="Grease Pencil Draw Mode", space_type='EMPTY')
    add(km, "bh.pick_tool", 'I', 'PRESS', props={"tool": "bh.bucket"})
    add(km, "bh.pick_tool", 'G', 'PRESS', props={"tool": "bh.sculpt_pull"})
    add(km, "bh.pick_tool", 'T', 'PRESS', ctrl=True, props={"tool": "bh.smart_transform"})
    km = kc.keymaps.new(name="Grease Pencil Brush Stroke", space_type='EMPTY')
    add(km, "bh.eyedropper", 'LEFTMOUSE', 'PRESS', alt=True, props={"quick": True})
    km = kc.keymaps.new(name="Grease Pencil Edit Mode", space_type='EMPTY')
    add(km, "bh.pick_tool", 'I', 'PRESS', props={"tool": "bh.bucket"})
    add(km, "bh.pick_tool", 'T', 'PRESS', ctrl=True, props={"tool": "bh.smart_transform"})


@bpy.app.handlers.persistent
def _forget(*_a):
    """undo / redo / a file load rebuild the drawings: an open Smart Transform is dropped (kept as it is)"""
    _st["ses"] = None
    _st["preview"] = None


def _redraw_all(self, context):
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()


# ================================================================ register
classes = (BH_OT_bucket, BH_OT_fill_to_outline, BH_OT_bucket_lasso, BH_OT_bucket_boundary, BH_OT_bucket_clear_bounds, BH_OT_eyedropper, BH_OT_sculpt,
           BH_OT_sculpt_resize, BH_OT_sculpt_size_step, BH_OT_st_delete, BH_OT_points_clear, BH_OT_st_flip,
           BH_OT_shortcuts, BH_OT_st_pin_spin, BH_OT_st_make_deformer,
           BH_OT_lasso_points, BH_OT_tool_hover, BH_OT_st_press, BH_OT_st_apply, BH_OT_st_cancel)
_h = {"draw": None}


def register():
    for c in classes:
        bpy.utils.register_class(c)
    S = bpy.types.Scene
    S.bh_bucket_source = EnumProperty(name="Source", default='SHAPES', items=[
        ('SHAPES', "Shapes", "Recolour the shape under the cursor"),
        ('SCREEN', "Screen", "A new fill from the lines you see (open line art, lines on other layers)")])
    S.bh_bucket_paint = EnumProperty(name="Paint", default='FILLS', items=[
        ('FILLS', "Fills", "A click repaints fills"), ('LINES', "Lines", "A click repaints lines"),
        ('BOTH', "Both", "Whatever is under the cursor")])
    S.bh_bucket_layers = EnumProperty(name="Layers", default='ABOVE', items=[
        ('ABOVE', "Lines Above", "The active part + the visible parts above it: paint a colour part under its "
                                 "line part (a sketch underneath doesn't cut the fill)"),
        ('ACTIVE', "Active", "Only the active part"), ('SELECTED', "Selected", "The active + selected parts"),
        ('ALL', "All Visible", "Every visible part")])
    S.bh_bucket_extend = IntProperty(name="Extend", default=3, min=0, max=30, subtype='PIXEL',
                                     description="The fill grows this far under the lines (no white slivers)")
    S.bh_bucket_gaps = IntProperty(name="Close Gaps", default=4, min=0, max=40, subtype='PIXEL',
                                   description="Openings in the lines up to this size count as closed")
    S.bh_bucket_unpainted = BoolProperty(name="Paint Unpainted", default=False,
                                         description="Only fill what has no colour yet (what is painted stays)")
    S.bh_tool_all_frames = BoolProperty(name="All Selected Frames", default=False,
                                        description="The Bucket / Smart Transform work on every frame picked in "
                                                    "the timeline at once")
    S.bh_eye_mode = EnumProperty(name="Sample", default='MATERIAL', items=[
        ('MATERIAL', "Material", "The material of the shape you click"),
        ('COLOUR', "Colour", "The colour on screen, into the current material")])
    S.bh_sculpt_size = IntProperty(name="Size", default=60, min=5, max=600, subtype='PIXEL')
    S.bh_sculpt_strength = FloatProperty(name="Strength", default=0.5, min=0.01, max=1.0, subtype='FACTOR')
    S.bh_sculpt_selected = BoolProperty(name="Selected Only", default=False,
                                        description="The brush moves only the selected points")
    S.bh_st_mode = EnumProperty(name="Mode", default='TRANSFORM', update=_redraw_all, items=[
        ('TRANSFORM', "Transform", "Move, scale, rotate with handles; the + is the pivot"),
        ('WARP', "Warp", "Bend with a grid of handles"),
        ('PUPPET', "Puppet", "Click to pin, drag a pin: the others hold (Alt + click removes)"),
        ('RIG', "Temp Rig", "Click to draw bones, drag a joint to pose; Enter bakes and deletes them")])
    S.bh_st_div_x = IntProperty(name="Divisions X", default=3, min=1, max=8, update=_redraw_all,
                                description="Warp grid cells across (more = a more local bend)")
    S.bh_st_div_y = IntProperty(name="Divisions Y", default=3, min=1, max=8, update=_redraw_all,
                                description="Warp grid cells up (more = a more local bend)")
    S.bh_sculpt_mirror = BoolProperty(name="Mirror X", default=False,
                                      description="The brush works on both sides of the character at once")
    S.bh_sculpt_pressure_size = BoolProperty(name="Pressure: Size", default=False,
                                             description="Pen pressure changes the brush size")
    S.bh_sculpt_pressure_strength = BoolProperty(name="Pressure: Strength", default=True,
                                                 description="Pen pressure changes the brush strength")
    S.bh_sculpt_invert = BoolProperty(name="Invert", default=False,
                                      description="The opposite action: thinner, inflate <-> pinch, push back (Ctrl too)")
    S.bh_st_blend = FloatProperty(name="Joint Blend", default=0.3, min=0.0, max=1.0, update=_st_blend_update,
                                  description="How wide the bones share the drawing around a joint: the line "
                                              "bends round instead of in a kink (0 = sharp)")
    S.bh_st_stretch = BoolProperty(name="Stretchy Bones", default=False,
                                   description="Dragging a joint also makes its bone longer / shorter")
    S.bh_st_numeric = BoolProperty(name="Flip / Values", default=False,
                                   description="Show Flip and typed angle / scale in the bar")
    S.bh_st_angle = FloatProperty(name="Angle", default=0.0, soft_min=-360, soft_max=360, update=_st_numeric,
                                  description="Turn about the pivot (degrees)")
    S.bh_st_scale_x = FloatProperty(name="Scale X", default=100.0, soft_min=-400, soft_max=400, update=_st_numeric,
                                    description="Width, % of the original")
    S.bh_st_scale_y = FloatProperty(name="Scale Y", default=100.0, soft_min=-400, soft_max=400, update=_st_numeric,
                                    description="Height, % of the original")
    S.bh_st_ghost = BoolProperty(name="Ghost", default=False, update=_redraw_all,
                                 description="Show the original faintly while you transform")
    S.bh_st_sel_only = BoolProperty(name="Only Selected Points", default=False, update=_redraw_all,
                                    description="Warp / Puppet / Temp Rig: bend only the selected points. Off: the "
                                                "whole parts you picked points on (or the active part)")
    S.bh_st_handles = BoolProperty(name="Curve Handles", default=True, update=_redraw_all,
                                   description="Puppet: show the shape's curve handles - drag one to shape a curve "
                                               "(it keeps following the pins)")
    S.bh_st_heat = BoolProperty(
        name="Heat Map", default=False, update=_redraw_all,
        description="Show how much the picked bone pulls each point of the drawing (red = all, blue = nothing)")
    S.bh_st_bind = EnumProperty(
        name="Binding", default='REGION', update=_redraw_all,
        items=[('REGION', "Region", "Each bone pulls only what is inside its region (a capsule round it, fading to "
                "its edge) - like Moho's Region binding. A point in no region follows the nearest bone"),
               ('FLEXI', "Flexi", "Every bone pulls every point, the nearest most (the old way)"),
               ('CURVE', "Curve", "The drawing bends along a smooth curve through the joints, keeping how far along "
                "and across it each point is (like Inkscape's Bend Path) - for eyelids, a mouth, brows, hair")],
        description="How the bones share the drawing")
    S.bh_st_region = FloatProperty(
        name="Region", default=1.0, min=0.2, max=3.0, update=_redraw_all,
        description="(Region binding) the bones' regions: 1 = just big enough for the drawing each bone carries; "
                    "smaller / bigger. A picked joint can have its own: drag the orange dot on its region's edge")
    S.bh_st_along = BoolProperty(
        name="Along the Drawing", default=True,
        description="(Puppet) a pin pulls what is near it ALONG the lines, not across empty space (like Toon Boom's "
                    "Shape-Aware): two eyelids that meet only at the corners don't drag each other")
    S.bh_st_nospin_new = BoolProperty(
        name="New Pins: No Spin", default=True,
        description="(Puppet) new pins only move the drawing near them, never turn it (turn it with the pin's "
                    "handle instead). Untick for pins that turn the drawing as they move")
    S.bh_st_stiffness = FloatProperty(name="Stiffness", default=1.0, min=0.3, max=2.5,
                                      description="Low = soft rubber, high = stiff limb")
    _h["draw"] = bpy.types.SpaceView3D.draw_handler_add(_draw_overlay, (), 'WINDOW', 'POST_PIXEL')
    for hl in (bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre, bpy.app.handlers.load_pre):
        if _forget not in hl:
            hl.append(_forget)


def unregister():
    for hl in (bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre, bpy.app.handlers.load_pre):
        if _forget in hl:
            hl.remove(_forget)
    if _h["draw"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_h["draw"], 'WINDOW')
        _h["draw"] = None
    for n in ("bh_bucket_source", "bh_bucket_paint", "bh_bucket_layers", "bh_bucket_extend", "bh_bucket_gaps",
              "bh_bucket_unpainted", "bh_tool_all_frames", "bh_eye_mode", "bh_sculpt_size", "bh_sculpt_strength", "bh_sculpt_selected", "bh_st_mode",
              "bh_st_div_x", "bh_st_div_y", "bh_st_stiffness", "bh_st_along", "bh_st_nospin_new", "bh_st_bind", "bh_st_region", "bh_st_heat", "bh_sculpt_invert", "bh_sculpt_mirror",
              "bh_sculpt_pressure_size", "bh_sculpt_pressure_strength", "bh_st_stretch", "bh_st_blend", "bh_st_numeric",
              "bh_st_angle", "bh_st_scale_x", "bh_st_scale_y", "bh_st_ghost", "bh_st_handles", "bh_st_sel_only"):
        if hasattr(bpy.types.Scene, n):
            delattr(bpy.types.Scene, n)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    _defs["defs"] = None
