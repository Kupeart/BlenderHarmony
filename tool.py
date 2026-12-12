"""The Animate tool (toolbar) and its on-canvas overlay: pivots, selection box, handles."""
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from . import core

TOOL_ID = "bh.animate_tool"
_handle = None
hover = {"mode": None, "mouse": (0, 0),     # filled by bh.animate_hover on every mouse move
         "drag": None, "snap_layer": None, "pick_label": None, "pick_peg": None}

COL_HOT = (1.0, 0.85, 0.2, 1.0)
COL_ROT = (0.25, 0.6, 1.0, 0.75)
LABELS = {'MOVE': "Move", 'ROTATE': "Rotate", 'SCALE': "Scale", 'PIVOT': "Alt+drag: move the pivot  ·  snaps to the orange dots  ·  Ctrl: to the drawing",
          'PICK': "Select  (click again: the part underneath  ·  Alt+click: the peg inside)",
          'SCALE_X': "Width  (Shift: both)", 'SCALE_Y': "Height  (Shift: both)",
          'SMART': "Drag the controller  (Rec: keyed  ·  Esc: back)"}
COL_EDGE = (1.0, 0.82, 0.25, 1.0)
COL_SNAP = (1.0, 0.45, 0.1, 0.7)
COL_LINK = (1.0, 0.55, 0.2, 0.55)

COL_BOX = (0.25, 0.6, 1.0, 1.0)
COL_HANDLE = (1.0, 1.0, 1.0, 1.0)
COL_PIVOT = (1.0, 0.45, 0.1, 1.0)
COL_PIVOT_DIM = (1.0, 0.6, 0.3, 0.55)


class BH_AnimateTool(bpy.types.WorkSpaceTool):
    bl_space_type = 'VIEW_3D'
    bl_context_mode = 'OBJECT'
    bl_idname = TOOL_ID
    bl_label = "Harmony Animate"
    bl_description = ("Click a part to select its peg (click again: the part underneath).\n"
                      "Move / rotate / scale it with the gizmo (keys are set for you).\n"
                      "Alt+drag: move the pivot · P: hang on a part · Shift+P: share its peg · "
                      "B / Shift+B / [ ]: walk the tree")
    bl_icon = "ops.transform.transform"
    # (add-on keymap items are tried last-added first: the envelope items are at the end, so they come first)
    bl_keymap = (
                 # R / G / S stay in the part's own plane (2D): the character can sit a little turned to the view
                 # (Face Camera, 3D shots), and Blender's R would turn the part around the VIEW axis = out of plane
                 ("transform.rotate", {"type": 'R', "value": 'PRESS'},
                  {"properties": [("orient_axis", 'Y'), ("orient_type", 'LOCAL'), ("constraint_axis", (False, True, False))]}),
                 ("transform.translate", {"type": 'G', "value": 'PRESS'},
                  {"properties": [("orient_type", 'LOCAL'), ("constraint_axis", (True, False, True))]}),
                 ("transform.resize", {"type": 'S', "value": 'PRESS'},
                  {"properties": [("orient_type", 'LOCAL'), ("constraint_axis", (True, False, True))]}),
                 ("bh.animate_drag", {"type": 'LEFTMOUSE', "value": 'PRESS', "any": True}, None),   # (Shift / Alt / Ctrl inside)
                 # Blender's move / rotate gizmo swallows Shift / Ctrl clicks anywhere: it steps aside while held
                 ("bh.animate_mod", {"type": 'LEFT_SHIFT', "value": 'ANY', "any": True}, None),
                 ("bh.animate_mod", {"type": 'RIGHT_SHIFT', "value": 'ANY', "any": True}, None),
                 ("bh.animate_mod", {"type": 'LEFT_CTRL', "value": 'ANY', "any": True}, None),
                 ("bh.animate_mod", {"type": 'RIGHT_CTRL', "value": 'ANY', "any": True}, None),
                 # the pick happened on PRESS: Blender's own click-select must not then re-select the whole
                 # character (R / G / S turned the character instead of the picked peg)
                 ("bh.eat_click", {"type": 'LEFTMOUSE', "value": 'CLICK', "any": True}, None),
                 ("bh.eat_click", {"type": 'LEFTMOUSE', "value": 'DOUBLE_CLICK', "any": True}, None),
                 ("bh.animate_hover", {"type": 'MOUSEMOVE', "value": 'ANY', "any": True}, None),
                 ("bh.pick_target", {"type": 'P', "value": 'PRESS'}, {"properties": [("action", 'HANG')]}),
                 ("bh.pick_target", {"type": 'P', "value": 'PRESS', "shift": True}, {"properties": [("action", 'SHARE')]}),
                 ("wm.call_menu", {"type": 'D', "value": 'PRESS'}, {"properties": [("name", 'BH_MT_redraw')]}),   # redraw the part here
                 ("bh.navigate", {"type": 'B', "value": 'PRESS'}, {"properties": [("direction", 'PARENT')]}),
                 ("bh.navigate", {"type": 'B', "value": 'PRESS', "shift": True}, {"properties": [("direction", 'CHILD')]}),
                 ("bh.navigate", {"type": 'LEFT_BRACKET', "value": 'PRESS'}, {"properties": [("direction", 'PREV')]}),
                 ("bh.navigate", {"type": 'RIGHT_BRACKET', "value": 'PRESS'}, {"properties": [("direction", 'NEXT')]}),
                 ("bh.pick_matte", {"type": 'M', "value": 'PRESS'}, {"properties": [("invert", False)]}),
                 ("bh.pick_matte", {"type": 'M', "value": 'PRESS', "shift": True}, {"properties": [("invert", True)]}),
                 ("bh.shape_order", {"type": 'PAGE_UP', "value": 'PRESS'}, {"properties": [("direction", 'UP')]}),
                 ("bh.shape_order", {"type": 'PAGE_DOWN', "value": 'PRESS'}, {"properties": [("direction", 'DOWN')]}),
                 ("bh.shape_order", {"type": 'PAGE_UP', "value": 'PRESS', "shift": True},
                  {"properties": [("direction", 'TOP')]}),
                 ("bh.shape_order", {"type": 'PAGE_DOWN', "value": 'PRESS', "shift": True},
                  {"properties": [("direction", 'BOTTOM')]}),
                 ("bh.env_toggle", {"type": 'TAB', "value": 'PRESS'}, None),
                 ("bh.env_leave", {"type": 'ESC', "value": 'PRESS'}, None),
                 ("bh.env_transform", {"type": 'R', "value": 'PRESS'}, {"properties": [("mode", 'ROTATE')]}),
                 ("bh.env_transform", {"type": 'S', "value": 'PRESS'}, {"properties": [("mode", 'SCALE')]}),
                 ("bh.env_drag", {"type": 'LEFTMOUSE', "value": 'PRESS', "ctrl": True}, None),
                 ("bh.env_drag", {"type": 'LEFTMOUSE', "value": 'PRESS', "shift": True}, None),
                 ("bh.env_drag", {"type": 'LEFTMOUSE', "value": 'PRESS'}, None),
                 ("bh.env_drag", {"type": 'LEFTMOUSE', "value": 'DOUBLE_CLICK'}, None))   # its island


class BH_OT_animate_mod(bpy.types.Operator):
    bl_idname = "bh.animate_mod"
    bl_label = "(gizmo steps aside)"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        try:
            areas = [a for a in context.screen.areas if a.type == 'VIEW_3D']
            if event.value == 'PRESS':
                for a in areas:
                    sp = a.spaces.active
                    if sp.show_gizmo:
                        sp.show_gizmo = False
                        _gizmo_off.add(a.as_pointer())
                        a.tag_redraw()
            elif event.value == 'RELEASE':
                for a in areas:
                    if a.as_pointer() in _gizmo_off:
                        a.spaces.active.show_gizmo = True
                        a.tag_redraw()
                _gizmo_off.clear()
        except Exception:                           # noqa: BLE001
            pass
        return {'PASS_THROUGH'}


_gizmo_off = set()


class BH_OT_eat_click(bpy.types.Operator):
    bl_idname = "bh.eat_click"
    bl_label = "(click handled)"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return {'FINISHED'}


def current_tool_id(context):
    try:
        t = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except Exception:
        return None
    return t.idname if t else None


def tool_active(context):
    try:
        t = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except Exception:
        return False
    return t is not None and t.idname == TOOL_ID


def _lines(shader, pts, color, width, region, loop=False):
    if loop:
        pts = pts + [pts[0]]
    seg = []
    for a, b in zip(pts[:-1], pts[1:]):
        seg += [a, b]
    batch = batch_for_shader(shader, 'LINES', {"pos": seg})
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _square(shader, c, r, color):
    pts = [(c.x - r, c.y - r), (c.x + r, c.y - r), (c.x + r, c.y + r),
           (c.x - r, c.y - r), (c.x + r, c.y + r), (c.x - r, c.y + r)]
    batch = batch_for_shader(shader, 'TRIS', {"pos": pts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _circle(c, r, n=24):
    import math
    return [(c.x + r * math.cos(i / n * 6.2832), c.y + r * math.sin(i / n * 6.2832)) for i in range(n)]


def _arc(c, r, a0, a1, n=10):
    import math
    return [(c.x + r * math.cos(a0 + (a1 - a0) * i / n), c.y + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def _rotate_icon(line, flat, corner, centre, color, region):
    """Curved double arrow just outside a corner = 'drag here to rotate'."""
    import math
    out = corner - centre
    if out.length < 1e-3:
        return
    out.normalize()
    c = corner + out * 16
    base = math.atan2(out.y, out.x)
    a0, a1 = base - 0.9, base + 0.9
    pts = _arc(corner, 16, a0, a1)
    _lines(line, pts, color, 2.0, region)
    for a, sign in ((a0, -1), (a1, 1)):          # arrow heads
        tip = Vector((corner.x + 16 * math.cos(a), corner.y + 16 * math.sin(a)))
        tang = Vector((-math.sin(a), math.cos(a))) * sign
        rad = Vector((math.cos(a), math.sin(a)))
        tri = [tuple(tip + tang * 6), tuple(tip - tang * 1 + rad * 4), tuple(tip - tang * 1 - rad * 4)]
        b = batch_for_shader(flat, 'TRIS', {"pos": tri})
        flat.uniform_float("color", color)
        b.draw(flat)


def _move_icon(line, c, color, region):
    r = 9
    for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        tip = Vector((c.x + d[0] * r, c.y + d[1] * r))
        _lines(line, [(c.x, c.y), tuple(tip)], color, 1.5, region)
        side = Vector((d[1], -d[0])) * 3
        back = Vector(d) * -3
        _lines(line, [tuple(tip + back + side), tuple(tip), tuple(tip + back - side)], color, 1.5, region)


def _dashed(shader, a, b, color, width, region, dash=6, gap=4):
    d = b - a
    L = d.length
    if L < 1:
        return
    u = d / L
    t = 0.0
    seg = []
    while t < L:
        e = min(t + dash, L)
        seg += [tuple(a + u * t), tuple(a + u * e)]
        t = e + gap
    batch = batch_for_shader(shader, 'LINES', {"pos": seg})
    shader.uniform_float("viewportSize", (region.width, region.height))
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _points(pts, size, color):
    if not len(pts):
        return
    sh = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    gpu.state.point_size_set(size)
    b = batch_for_shader(sh, 'POINTS', {"pos": [tuple(p) for p in pts]})
    sh.uniform_float("color", color)
    b.draw(sh)


def _temp_rig_on(context):
    """Smart Transform's Temp Rig is in use (its bones are on the canvas)"""
    try:
        from . import harmony_tools as ht
        return context.scene.bh_st_mode == 'RIG' and (ht._st.get("ses") is not None
                                                       or ht._active_tool_id(context) == "bh.smart_transform")
    except Exception:                                   # noqa: BLE001
        return False


def _hierarchy_lines(line, region, rv3d, ob, sel_peg):
    """Dashed line from every pivot to its parent's pivot; the selected chain is brighter."""
    chain = set()
    p = sel_peg
    while p is not None and core.is_peg(p):
        chain.add(p)
        p = p.parent
    for peg in core.all_pegs(ob):
        par = peg.parent
        if not core.is_peg(par):
            continue
        a = core.to_screen(region, rv3d, peg.matrix_world.translation)
        b = core.to_screen(region, rv3d, par.matrix_world.translation)
        if a and b:
            hot = peg in chain
            _dashed(line, a, b, COL_PIVOT if hot else COL_LINK, 1.8 if hot else 1.2, region)


def _snap_dots(line, region, rv3d, context, ob, layer_name):
    L = ob.data.layers.get(layer_name) if layer_name else None
    if L is None:
        return
    for w in core.box_snap_points(context, ob, L):
        s = core.to_screen(region, rv3d, w)
        if s:
            _lines(line, _circle(s, 3.5, 10), COL_SNAP, 2.0, region, loop=True)


# ---------------------------------------------------------------- Shape mode: points you can see on any line
def draw_shape_points(context, ob, region, rv3d):
    import numpy as np
    pts_n, pts_s, handles, hpts, pts_dim = [], [], [], [], []
    pen = current_tool_id(context) == "builtin.pen"
    for L in ob.data.layers:
        if core.hidden(L) or L.lock:              # locked parts (Auto Lock) can't be edited: no points
            continue
        fr = L.current_frame()
        d = fr.drawing if fr else None
        if d is None:
            continue
        pos = d.attributes.get("position")
        n = len(pos.data) if pos else 0
        if n == 0:
            continue
        m = np.array(core.layer_world_matrix(ob, L))

        def get(name, comps=1, dtype=np.float32):
            a = d.attributes.get(name)
            if a is None or len(a.data) != n:
                return None
            buf = np.zeros(n * comps, dtype=dtype)
            a.data.foreach_get("vector" if comps == 3 else "value", buf)
            return buf.reshape(-1, comps) if comps == 3 else buf

        p = get("position", 3)
        w = (np.c_[p, np.ones(n)] @ m.T)[:, :3]
        scr = core.project_points(region, rv3d, w)
        sel = get(".selection", 1, bool)
        sel = sel if sel is not None else np.zeros(n, bool)
        offs_ = core.offsets(d)
        if pen and sel.any():
            # drawing a shape: the other shapes' points are small and grey (the Pen won't grab them)
            live = np.zeros(n, bool)
            for c in range(len(offs_) - 1):
                if sel[offs_[c]:offs_[c + 1]].any():
                    live[offs_[c]:offs_[c + 1]] = True
            pts_dim.append(scr[~live])
            pts_n.append(scr[live & ~sel])
        else:
            pts_n.append(scr[~sel])
        pts_s.append(scr[sel])
        hl, hr = get("handle_left", 3), get("handle_right", 3)
        if hl is not None and hr is not None:
            offs = core.offsets(d)
            ctype = np.zeros(len(offs) - 1, dtype=np.int32)
            ct = d.attributes.get("curve_type")
            if ct is not None and len(ct.data) == len(ctype):
                ct.data.foreach_get("value", ctype)
            bare = core.no_handle_points(d, n)
            for c in range(len(offs) - 1):
                a, b = offs[c], offs[c + 1]
                if ctype[c] != 2 or not sel[a:b].any():      # bezier curves with a selection only
                    continue
                keep = ~bare[a:b]                            # corner / helper points: no handles
                for H in (hl[a:b], hr[a:b]):
                    hw = (np.c_[H, np.ones(len(H))] @ m.T)[:, :3]
                    hs = core.project_points(region, rv3d, hw)
                    for i in range(b - a):
                        if keep[i]:
                            handles += [tuple(scr[a + i]), tuple(hs[i])]
                    hpts.append(hs[keep])
    if handles:
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        bt = batch_for_shader(sh, 'LINES', {"pos": handles})
        sh.uniform_float("viewportSize", (region.width, region.height))
        sh.uniform_float("lineWidth", 1.4)
        sh.uniform_float("color", (0.35, 0.78, 1.0, 1.0))
        bt.draw(sh)
    allp = np.vstack(pts_n) if pts_n else np.zeros((0, 2))
    alls = np.vstack(pts_s) if pts_s else np.zeros((0, 2))
    allp = allp[~np.isnan(allp).any(1)]
    alls = alls[~np.isnan(alls).any(1)]
    dim = np.vstack(pts_dim) if pts_dim else np.zeros((0, 2))
    dim = dim[~np.isnan(dim).any(1)]
    _points(dim, 6, (0, 0, 0, 0.6))
    _points(dim, 3.5, (0.75, 0.75, 0.75, 0.8))
    big = len(allp) + len(alls) < 4000
    # (user 2026-11-29: the point boxes hid the drawing) smaller and see-through, selected ones a bit stronger
    r_out, r_in = (8, 5) if big else (5, 3)
    _points(allp, r_out, (0, 0, 0, 0.35))
    _points(allp, r_in, (1, 1, 1, 0.45))
    _points(alls, r_out + 1, (0, 0, 0, 0.55))
    _points(alls, r_in + 1, (1.0, 0.6, 0.18, 0.75))
    if hpts:
        hp = np.vstack(hpts)
        hp = hp[~np.isnan(hp).any(1)]
        _points(hp, 8, (0.04, 0.24, 0.34, 1))
        _points(hp, 5.5, (0.35, 0.78, 1.0, 1))
    gpu.state.point_size_set(1)


def _label(text, mouse):
    import blf
    font = 0
    blf.size(font, 13)
    blf.color(font, 1, 1, 1, 0.95)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0, 0, 0, 0.9)
    blf.position(font, mouse[0] + 16, mouse[1] - 22, 0)
    blf.draw(font, text)
    blf.disable(font, blf.SHADOW)


def _pivot(line, flat, region, s, col, r=9, arm=14, width=2.2):
    """A pivot you can see on any colour: black outline under a coloured ring + cross, filled centre."""
    outline = (0, 0, 0, 0.85)
    _lines(line, _circle(s, r), outline, width + 2.6, region, loop=True)
    _lines(line, [(s.x - arm, s.y), (s.x - r, s.y)], outline, width + 2.0, region)
    _lines(line, [(s.x + r, s.y), (s.x + arm, s.y)], outline, width + 2.0, region)
    _lines(line, [(s.x, s.y - arm), (s.x, s.y - r)], outline, width + 2.0, region)
    _lines(line, [(s.x, s.y + r), (s.x, s.y + arm)], outline, width + 2.0, region)
    _lines(line, _circle(s, r), col, width, region, loop=True)
    _lines(line, [(s.x - arm, s.y), (s.x - r, s.y)], col, width, region)
    _lines(line, [(s.x + r, s.y), (s.x + arm, s.y)], col, width, region)
    _lines(line, [(s.x, s.y - arm), (s.x, s.y - r)], col, width, region)
    _lines(line, [(s.x, s.y + r), (s.x, s.y + arm)], col, width, region)
    _square(flat, s, 2.6, outline)
    _square(flat, s, 1.6, (1, 1, 1, 1))


def _small_pivot(line, region, s, col):
    _lines(line, _circle(s, 5), (0, 0, 0, 0.7), 3.6, region, loop=True)
    _lines(line, _circle(s, 5), col, 1.6, region, loop=True)


def _box_label(text, at):
    import blf
    font = 0
    blf.size(font, 12)
    blf.color(font, 1, 1, 1, 0.9)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0, 0, 0, 0.9)
    blf.position(font, at.x, at.y + 8, 0)
    blf.draw(font, text)
    blf.disable(font, blf.SHADOW)


def draw_overlay():
    from .tween import _ui as _tween_ui
    if _tween_ui.get("op") is not None:          # the Tween slider is open: keep the view clean
        return
    context = bpy.context
    ob = core.get_character(context)
    region, rv3d = context.region, context.region_data
    if ob is None or rv3d is None:
        return
    line = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    flat = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    if context.mode == 'EDIT_GREASE_PENCIL' and context.active_object == ob and not context.scene.bh_hide_points:
        draw_shape_points(context, ob, region, rv3d)
    from . import masks, envelope_ui
    masks.draw_mattes(context, ob, region, rv3d, line)
    envelope_ui.draw(context, ob, region, rv3d, line)
    if hover.get("snap_layer"):
        _snap_dots(line, region, rv3d, context, ob, hover["snap_layer"])
    if hover.get("pick_label"):
        _label(hover["pick_label"], hover["mouse"])
    if not tool_active(context):
        # outside the Animate tool: still show where every peg (pivot) is
        for p in core.all_pegs(ob):
            s = core.to_screen(region, rv3d, p.matrix_world.translation)
            if s:
                _small_pivot(line, region, s, COL_PIVOT_DIM)
        gpu.state.blend_set('NONE')
        return
    sel_peg = core.selected_peg(context, ob)

    if not _temp_rig_on(context):                       # (12-12: the peg links cluttered the Temp Rig bones)
        _hierarchy_lines(line, region, rv3d, ob, sel_peg)
    hot = hover["mode"]
    pick_peg = hover.get("pick_peg")
    # every other pivot, so the user sees where parts turn (and can click it to select that peg)
    extra = set(core.extra_pegs(context, ob))
    for p in core.all_pegs(ob):
        if p == sel_peg:
            continue
        s = core.to_screen(region, rv3d, p.matrix_world.translation)
        if s:
            if p in extra:                               # picked along (Shift+click): a full pivot, lit
                _pivot(line, flat, region, s, COL_HOT, r=7, arm=11, width=2.0)
                continue
            _small_pivot(line, region, s, COL_HOT if (hot == 'PICK' and pick_peg == p.name) else COL_PIVOT_DIM)

    if sel_peg is not None:
        corners = core.peg_box_corners(context, ob, sel_peg)
        scr = [core.to_screen(region, rv3d, c) for c in corners] if corners else []
        if scr and all(scr):
            pts = [(s.x, s.y) for s in scr]
            _lines(line, pts, (0, 0, 0, 0.5), 3.5, region, loop=True)
            _lines(line, pts, COL_BOX, 1.5, region, loop=True)
            top = max(scr, key=lambda v: v.y)
            left = min(scr, key=lambda v: v.x)
            _box_label("Peg · " + core.peg_short_label(ob, sel_peg), Vector((left.x, top.y)))
        if hot == 'PIVOT' or hover.get("drag") == 'PIVOT':
            for w in core.box_snap_points(context, ob, sel_peg):
                s = core.to_screen(region, rv3d, w)
                if s:
                    _lines(line, _circle(s, 3.5, 10), COL_SNAP, 2.0, region, loop=True)
        s = core.to_screen(region, rv3d, sel_peg.matrix_world.translation)
        if s and (hot == 'PIVOT' or hover.get("drag") == 'PIVOT'):
            _pivot(line, flat, region, s, COL_HOT, r=11, arm=17)   # otherwise the gizmo marks the pivot
    # (user 12-11: no cursor help text on the canvas - it covered the art; the Help section has it)
    gpu.state.blend_set('NONE')


def register():
    global _handle
    bpy.utils.register_class(BH_OT_eat_click)
    bpy.utils.register_class(BH_OT_animate_mod)
    try:
        bpy.utils.register_tool(BH_AnimateTool, separator=True, group=False)
    except Exception as e:   # background mode has no toolbar
        print("Blender Harmony: tool not registered:", e)
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw_overlay, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _handle
    for c in (BH_OT_eat_click, BH_OT_animate_mod):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
    try:
        bpy.utils.unregister_tool(BH_AnimateTool)
    except Exception:
        pass
