"""The Draw room's toolbar (harmony mode): Select · Pen | Brush · Eraser | Cutter · Animate, with the user's icons.

- Pen: points and curves that build a shape (Shape mode, Blender's Pen).
- Brush: paint freely; every stroke becomes ITS OWN shape (a smooth Bezier line with editable points, the pressure
  width kept). Brush shape: Stroke (default) · Fill · Stroke + Fill.
- Eraser: erases what you paint over. Cutter: cuts lines where they cross (Blender's Trim).
Picking a tool switches the mode by itself (no Draw / Shape / Animate buttons any more)."""
import os
import bpy
import numpy as np
from . import core, curvedata

ICON_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")
OURS = {"builtin.pen": ("Bezier", "pen"), "builtin.brush": ("Pencil", "pencil"),
        "builtin_brush.Erase": ("Eraser", "eraser"), "builtin.trim": ("Cutter", "cutter")}
EDIT_ONLY = {"builtin.pen", "builtin.select", "builtin.select_box", "builtin.select_circle", "builtin.select_lasso",
             "bh.sculpt_pull", "bh.sculpt_push", "bh.sculpt_inflate", "bh.sculpt_pinch", "bh.sculpt_thickness",
             "bh.smart_transform"}
PLAIN = "bh.plain_brush"         # (round 2) B = Brush: Blender's own Grease Pencil drawing, strokes stay as drawn
PAINT_ONLY = {"builtin.brush", PLAIN, "builtin_brush.Erase", "builtin.trim", "bh.bucket", "bh.eyedropper"}
OBJECT_ONLY = {"bh.animate_tool"}
MODES = {"PAINT_GREASE_PENCIL", "EDIT_GREASE_PENCIL", "OBJECT"}

_st = {"orig": None, "defs": None, "counts": {}, "want": None}


def request_tool(tool):
    """pick `tool` a moment from now (after a mode switch). A newer request replaces an older one, and the mode
    watcher waits while one is pending (else B right after E ended on the Eraser)"""
    _st["want"] = tool
    bpy.app.timers.register(lambda: set_tool(tool), first_interval=0.05)


def _panel_cls():
    from bl_ui.space_toolsystem_toolbar import VIEW3D_PT_tools_active
    return VIEW3D_PT_tools_active


def _flat(items):
    for it in items:
        if it is None:
            continue
        if hasattr(it, "idname"):
            yield it
        elif isinstance(it, (tuple, list)):
            yield from _flat(it)


def _ours_here(context, mode, win=None):
    try:
        from .shell import harmony_mode
        w = win or context.window
        return (mode in MODES and harmony_mode() and w is not None and w.workspace.name == "Harmony Draw"
                and core.get_character(context) is not None)
    except Exception:                                   # noqa: BLE001
        return False


def _expand(items, context):
    for it in items:
        if it is not None and not hasattr(it, "idname") and callable(it):
            yield from it(context)
        else:
            yield it


def _our_defs(context):
    """the toolbar list: Blender's own tool definitions with our labels and icons"""
    if _st["defs"] is not None:
        return _st["defs"]
    found = {}
    for mode in ("EDIT_GREASE_PENCIL", "PAINT_GREASE_PENCIL", "OBJECT"):
        src = _st["orig"].get(mode) or _panel_cls()._tools.get(mode, [])
        try:
            for t in _flat(_expand(src, context)):
                found.setdefault(t.idname, t)
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: tools:", e)
    if any(n not in found for n in OURS) or "builtin.select_box" not in found:
        return None                                     # (not all there yet: try again next redraw)

    def ours(idname):
        label, icon = OURS[idname]
        return found[idname]._replace(label=label, icon=os.path.join(ICON_DIR, icon))
    select = tuple(found[n] for n in ("builtin.select_box", "builtin.select_lasso", "builtin.select_circle",
                                      "builtin.select") if n in found)
    b = found["builtin.brush"]                         # (round 2) the plain Brush: Blender's own drawing
    ic = os.path.join(ICON_DIR, "brush")
    plain = b._replace(idname=PLAIN, label="Brush",
                       description="Brush (B): Blender's own Grease Pencil drawing - each stroke stays as you "
                                   "drew it (the Pencil, P, turns strokes into shapes)",
                       icon=ic if os.path.exists(ic + ".dat") else b.icon)
    defs = [select, None, ours("builtin.pen"), ours("builtin.brush"), plain,
            (ours("builtin_brush.Erase"), ours("builtin.trim"))]
    try:
        from . import harmony_tools                     # Bucket · Eyedropper | Sculpt (5) | Smart Transform
        defs += harmony_tools.toolbar_groups()
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: new tools:", e)
    if "bh.animate_tool" in found:
        defs += [None, found["bh.animate_tool"]]
    _st["defs"] = defs
    return defs


def _for_mode(defs, mode):
    """a tool of another mode is only a switch here: no brush / data set-up in this mode (that errors)"""
    def fix(t):
        if t is None:
            return None
        if isinstance(t, tuple) and not hasattr(t, "idname"):
            return tuple(fix(x) for x in t)
        if mode != 'PAINT_GREASE_PENCIL' and t.idname in PAINT_ONLY:
            return t._replace(brush_type=None, data_block=None, keymap=None, widget=None, draw_settings=None)
        return t
    return [fix(t) for t in defs]


def _switch_for(mode):
    """stands in for a mode's tool list: ours in the Draw room (harmony mode), Blender's everywhere else"""
    def switch(context):
        if context is not None and _ours_here(context, mode):
            defs = _our_defs(context)
            if defs is not None:
                return _for_mode(defs, mode)
        return list(_expand(_st["orig"].get(mode, []), context))
    return switch


# ---------------------------------------------------------------- picking a tool switches the mode
def _active_tool(context, mode, win=None):
    try:
        ws = win.workspace if win is not None else context.workspace
        t = ws.tools.from_space_view3d_mode(mode, create=False)
        return t.idname if t else None
    except Exception:                                   # noqa: BLE001
        return None


def follow_tool(context, win):
    """called often (shape_watch): a tool of another mode was picked in the toolbar -> go to its mode"""
    mode = context.mode
    if not _ours_here(context, mode, win):
        return
    from .shape_watch import _modal_busy
    if _modal_busy(win):
        return
    if _st.get("want"):
        return                                          # a tool pick is on its way: don't fight it
    tool = _active_tool(context, mode, win)
    if tool is None:
        return
    target = ('EDIT' if tool in EDIT_ONLY and mode != 'EDIT_GREASE_PENCIL' else
              'PAINT' if tool in PAINT_ONLY and mode != 'PAINT_GREASE_PENCIL' else
              'OBJECT' if tool in OBJECT_ONLY and mode != 'OBJECT' else None)
    if target is None:
        return
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
    if area is None:
        return
    region = next(r for r in area.regions if r.type == 'WINDOW')
    try:
        with context.temp_override(window=win, screen=win.screen, area=area, region=region):
            if target == 'EDIT':
                bpy.ops.bh.mode_shape()
            elif target == 'PAINT':
                bpy.ops.bh.mode_draw()
            else:
                bpy.ops.bh.mode_animate()
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: tool switch:", e)
        return
    if target != 'OBJECT':
        request_tool(tool)


def set_tool(tool):
    """pick a tool in the big 3D view of the active window (from a timer, once the mode is right)"""
    if _st.get("want") != tool:
        return None                                     # a newer pick replaced this one (or it was picked directly)
    _st["want"] = None
    ctx = bpy.context
    win = ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)
    if win is None:
        return None
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
    if area is None:
        return None
    region = next(r for r in area.regions if r.type == 'WINDOW')
    try:
        with ctx.temp_override(window=win, screen=win.screen, area=area, region=region):
            bpy.ops.wm.tool_set_by_id(name=tool)
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: tool:", e)
    return None


# ---------------------------------------------------------------- Q: points, from any tool (Q again: back)
SELECT_TOOLS = ("builtin.select_box", "builtin.select_lasso", "builtin.select_circle", "builtin.select")


class BH_OT_quick_edit(bpy.types.Operator):
    bl_idname = "bh.quick_edit"
    bl_label = "Edit Points (Q)"
    bl_description = "Q: edit the points, from any tool. Q again: back to the tool you were on"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == 'GREASEPENCIL' and context.mode in {'PAINT_GREASE_PENCIL',
                                                                                 'EDIT_GREASE_PENCIL'}

    def execute(self, context):
        mode = context.mode
        tool = _active_tool(context, mode)
        if mode == 'EDIT_GREASE_PENCIL' and tool in SELECT_TOOLS:
            back = _st.get("prev_tool") or "builtin.pen"
            _st["prev_tool"] = None
            if back in PAINT_ONLY:
                bpy.ops.bh.mode_draw()
                request_tool(back)
            else:
                bpy.ops.wm.tool_set_by_id(name=back)
            return {'FINISHED'}
        _st["prev_tool"] = tool
        from .ops import remembered_select_tool
        sel = remembered_select_tool(context)
        if mode != 'EDIT_GREASE_PENCIL':
            bpy.ops.bh.mode_shape()
            request_tool(sel)
        else:
            bpy.ops.wm.tool_set_by_id(name=sel)
        return {'FINISHED'}


class BH_OT_pick_tool(bpy.types.Operator):
    bl_idname = "bh.pick_tool"
    bl_label = "Pick Tool"
    bl_description = "B = Brush · P = Pencil · Shift+P = Bezier · E = Eraser (Draw room)"
    tool: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return _ours_here(context, context.mode)

    def execute(self, context):
        mode = context.mode
        if self.tool in PAINT_ONLY and mode != 'PAINT_GREASE_PENCIL':
            bpy.ops.bh.mode_draw()
        elif self.tool in EDIT_ONLY and mode != 'EDIT_GREASE_PENCIL':
            bpy.ops.bh.mode_shape()
        else:
            _st["want"] = None                          # (cancels a pick still on its way)
            bpy.ops.wm.tool_set_by_id(name=self.tool)
            return {'FINISHED'}
        request_tool(self.tool)
        return {'FINISHED'}


# ---------------------------------------------------------------- frames like TVPaint (before each stroke)
def prepare_frame(context, L, f):
    """drawing at frame f: a held drawing is split there (a copy to draw on, nothing erased); where nothing
    shows, a new drawing that lasts one frame (stretch it in the timeline)"""
    frames = sorted(fr.frame_number for fr in L.frames)
    end = context.scene.frame_end

    def empty(n):
        fr = next((x for x in L.frames if x.frame_number == n), None)
        return fr is None or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1
    loose = core.layer_peg(L) is None                    # rig parts (with a peg) hold their drawings

    def end_mark(n):
        if loose and n not in frames and n <= end:
            fr = L.frames.new(n)
            try:
                fr.keyframe_type = core.END_MARK            # (tagged: dropped when the part gets a peg)
            except (AttributeError, TypeError):
                pass
    made = []
    if f in frames:
        fr = next(x for x in L.frames if x.frame_number == f)
        try:
            if fr.keyframe_type == core.END_MARK:
                fr.keyframe_type = 'KEYFRAME'               # drawing on an end mark: it's a drawing now
        except (AttributeError, TypeError):
            pass
        if empty(f) and f == frames[-1]:
            end_mark(f + 1)                                 # a fresh drawing: one frame long
        return None
    prev = [n for n in frames if n < f]
    if prev and not empty(prev[-1]):
        core.frame_copy(L, prev[-1], f)                     # split the exposure (TVPaint): same picture from here
        return ("split", prev[-1], [f])
    if prev and core.is_end_mark(L, prev[-1]) and len(prev) > 1 and not empty(prev[-2]):
        # a new drawing after a drawing that ended: the previous one stretches up to it (no gap)
        was = L.lock
        L.lock = False
        try:
            L.frames.remove(prev[-1])
        finally:
            L.lock = was
        frames = sorted(x.frame_number for x in L.frames)
    L.frames.new(f)
    end_mark(f + 1)
    return ("new", None, [n for n in (f, f + 1) if n not in frames and any(x.frame_number == n for x in L.frames)])


class BH_OT_prepare_frame(bpy.types.Operator):
    bl_idname = "bh.prepare_frame"
    bl_label = "Prepare Frame"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.mode in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'} and _ours_here(context, context.mode)

    def invoke(self, context, event):
        ob = context.active_object
        L = ob.data.layers.active if ob is not None and ob.type == 'GREASEPENCIL' else None
        if L is not None and not L.lock and _st.get("pending_split") is None:
            try:
                f = context.scene.frame_current
                got = prepare_frame(context, L, f)
                if got is not None:
                    import time
                    kind, src, made = got
                    srcfr = next((x for x in L.frames if x.frame_number == src), None) if src else None
                    _st["pending_split"] = {"ob": ob.name, "layer": L.name, "f": f, "made": made, "t": time.monotonic(),
                                            "sig": _look_sig(srcfr.drawing) if srcfr else (0,)}
            except Exception as e:                      # noqa: BLE001
                print("Blender Harmony: frame:", e)
        prime_counts(ob)
        if context.mode == 'PAINT_GREASE_PENCIL' and ob is not None:
            try:
                from . import materials
                materials.ensure_tip(context, ob)       # (the brush lost the material's tip look)
            except Exception as e:                      # noqa: BLE001
                print("Blender Harmony: tip:", e)
        return {'PASS_THROUGH'}                         # the stroke / edit itself goes on as usual


def prime_counts(ob):
    """remember how many curves the drawing about to be painted on has BEFORE the stroke: a stroke on a frame
    the watcher hadn't seen yet (a new frame, a split, another part) was otherwise left a raw line - no fill"""
    try:
        L = ob.data.layers.active if ob is not None and ob.type == 'GREASEPENCIL' else None
        fr = L.current_frame() if L else None
        if fr is None or fr.drawing is None:
            return
        # (setdefault: a stroke the watcher hasn't converted yet - fast strokes - must stay counted as new)
        _st["counts"].setdefault((ob.name, L.name, fr.frame_number), max(0, len(fr.drawing.curve_offsets) - 1))
    except (AttributeError, ReferenceError):
        pass


def _look_sig(d):
    """what the drawing LOOKS like (fill numbers may be renumbered without any visible change: only filled / not)"""
    from .masks import _drawing_sig
    sig = list(_drawing_sig(d))
    if len(sig) == 5:
        fid = d.attributes.get("fill_id")
        n = 0
        if fid is not None and len(fid.data):
            buf = np.zeros(len(fid.data), np.int32)
            fid.data.foreach_get("value", buf)
            n = int((buf != 0).sum())
        extra = list(sig[4])
        if extra:
            extra = extra[:-1] if fid is not None else extra
        sig[4] = tuple(extra) + (n,)
    return tuple(sig)


def check_split(context, win):
    """after the stroke / edit: if the drawing on this frame didn't really change (a click that only selected,
    an eraser that hit nothing), the split / new frame made for it is taken back"""
    p = _st.get("pending_split")
    if p is None:
        return
    import time
    from .shape_watch import _modal_busy
    if _modal_busy(win) or time.monotonic() - p["t"] < 0.3:
        return
    _st["pending_split"] = None
    ob = bpy.data.objects.get(p["ob"])
    L = ob.data.layers.get(p["layer"]) if ob is not None else None
    if L is None:
        return
    fr = next((x for x in L.frames if x.frame_number == p["f"]), None)
    if fr is None:
        return
    now = _look_sig(fr.drawing)
    if now == p["sig"] or now == (0,):
        was = L.lock
        L.lock = False
        try:
            for n in p["made"]:
                if any(x.frame_number == n for x in L.frames):
                    L.frames.remove(n)
        finally:
            L.lock = was
        ob.data.update_tag()


def _layers_at(ob, tl, f):
    """the layers the timeline selection picks AT frame f (a picked drawing whose exposure covers f), else the
    active part - an old selection elsewhere must not decide (Backspace blanked another layer)"""
    out = []
    for rid, s0 in tl["sel"]:
        if rid[0] != "draw" or rid[1] in out:
            continue
        L = ob.data.layers.get(rid[1])
        if L is None:
            continue
        later = [x.frame_number for x in L.frames if x.frame_number > s0]
        end = min(later) - 1 if later else 10 ** 9
        if s0 <= f <= end:
            out.append(rid[1])
    act = ob.data.layers.active
    if act is not None and act.name not in out:
        out = [act.name]                                # (the part you are on is not in that selection: just it)
    return out


class BH_OT_split_here(bpy.types.Operator):
    bl_idname = "bh.split_here"
    bl_label = "Split Here"
    bl_description = ("Cut the drawing at the current frame: from here on it's its own copy (change it without "
                      "touching the frames before)  ·  K in the timeline")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        from .htimeline import _st as tl
        f = context.scene.frame_current
        names = _layers_at(ob, tl, f)
        n = 0
        for name in dict.fromkeys(names):
            L = ob.data.layers.get(name)
            if L is None or any(x.frame_number == f for x in L.frames):
                continue
            prev = [x.frame_number for x in L.frames if x.frame_number < f]
            if prev:
                core.frame_copy(L, max(prev), f)
                n += 1
        self.report({'INFO'}, f"Split {n} drawing(s) at frame {f}" if n else "Nothing to split here")
        from .htimeline import _redraw
        _redraw(context)
        return {'FINISHED'}


class BH_OT_insert_blank(bpy.types.Operator):
    bl_idname = "bh.insert_blank"
    bl_label = "Insert Blank"
    bl_description = ("Empty from here to the end of this exposure (for inbetweens). On the first frame of a drawing: "
                      "its content is cleared, the exposure stays  ·  Backspace in the timeline")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        from .htimeline import _st as tl, _redraw
        f = context.scene.frame_current
        names = _layers_at(ob, tl, f)
        n = 0
        for name in dict.fromkeys(names):
            L = ob.data.layers.get(name)
            if L is None:
                continue
            was = L.lock
            L.lock = False
            try:
                fr = next((x for x in L.frames if x.frame_number == f), None)
                if fr is not None:                       # the first frame of a drawing: clear it, keep its length
                    d = fr.drawing
                    if d is not None and len(d.strokes):
                        d.remove_strokes()
                        n += 1
                elif any(x.frame_number < f for x in L.frames):
                    L.frames.new(f)                      # empty from here until the next drawing
                    n += 1
            finally:
                L.lock = was
        ob.data.update_tag()
        self.report({'INFO'}, f"Blank at frame {f} on {n} layer(s)" if n else "Nothing to blank here")
        _redraw(context)
        return {'FINISHED'}


def add_keys(add):
    """Q in Draw and Shape (also inside the tools' own keymaps, which are checked first)"""
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    for name in ("Grease Pencil Draw Mode", "Grease Pencil Edit Mode"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        for key, tool, sh in (('B', PLAIN, False), ('P', "builtin.brush", False), ('P', "builtin.pen", True),
                              ('E', "builtin_brush.Erase", False)):
            add(km, "bh.pick_tool", key, 'PRESS', shift=sh, props={"tool": tool})
    for name in ("Grease Pencil Brush Stroke", "Grease Pencil Draw Mode"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        add(km, "bh.prepare_frame", 'LEFTMOUSE', 'PRESS', any=True)
        add(km, "bh.prepare_frame", 'PEN', 'PRESS', any=True)
    # Shape mode: the Pen, dragging points, the select tools' drags (taken back when nothing changed)
    for name in ("3D View Tool: Edit Grease Pencil, Pen", "3D View Tool: Tweak", "3D View Tool: Select Box",
                 "3D View Tool: Select Circle", "3D View Tool: Select Lasso"):
        km = kc.keymaps.new(name=name, space_type='VIEW_3D', region_type='WINDOW')
        add(km, "bh.prepare_frame", 'LEFTMOUSE', 'PRESS', any=True)
    km = kc.keymaps.new(name="Grease Pencil Edit Mode", space_type='EMPTY')
    for key in ('G', 'R', 'S', 'X', 'DEL', 'W'):
        add(km, "bh.prepare_frame", key, 'PRESS', any=True)
    add(km, "bh.paste_points", 'V', 'PRESS', ctrl=True)             # (honest "N points pasted", user 12-11)
    add(km, "bh.deformer_menu", 'RIGHTMOUSE', 'PRESS')               # (editing a deformer: a short menu, 12-12)
    for name in ("Grease Pencil Draw Mode", "Grease Pencil Edit Mode"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        add(km, "bh.quick_edit", 'Q', 'PRESS').repeat = False
    for name in ("3D View Tool: Edit Grease Pencil, Pen", "3D View Tool: Tweak", "3D View Tool: Select Box",
                 "3D View Tool: Select Circle", "3D View Tool: Select Lasso",
                 "3D View Tool: Paint Grease Pencil, Trim"):
        km = kc.keymaps.new(name=name, space_type='VIEW_3D', region_type='WINDOW')
        add(km, "bh.quick_edit", 'Q', 'PRESS').repeat = False


# ---------------------------------------------------------------- Brush: each stroke becomes its own shape
def _rdp(P, tol):
    """indices kept by Ramer-Douglas-Peucker (always the ends)"""
    n = len(P)
    if n < 3:
        return list(range(n))
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = P[b] - P[a]
        ln = np.linalg.norm(seg)
        mid = P[a + 1:b]
        if ln < 1e-12:
            d = np.linalg.norm(mid - P[a], axis=1)
        else:
            d = np.linalg.norm(np.cross(mid - P[a], seg / ln), axis=1)
        i = int(np.argmax(d))
        if d[i] > tol:
            k = a + 1 + i
            keep[k] = True
            stack += [(a, k), (k, b)]
    return list(np.nonzero(keep)[0])


def _make_fill_visible(ob, mat_index, skip=None):
    """a fill needs its colour's fill switched on (only shapes with a fill number get filled, the rest stay lines)"""
    if mat_index >= len(ob.data.materials):
        return
    m = ob.data.materials[mat_index]
    if m is not None and m.grease_pencil is not None and not m.grease_pencil.show_fill:
        m.grease_pencil.show_fill = True


def brush_smooth(context=None):
    """the brush's Active Smooth (0 = keep every point: no smoothing) - the same slider as Blender's"""
    ctx = context or bpy.context
    try:
        sc = ctx.scene
        return float(sc.bh_smooth) if sc.bh_smooth_on else 0.0
    except (AttributeError, TypeError):
        pass
    try:
        br = ctx.tool_settings.gpencil_paint.brush
        return float(br.gpencil_settings.active_smooth_factor)
    except (AttributeError, TypeError):
        return 0.1


def brush_to_shapes(ob, d, curves, kind='STROKE', smooth=0.35):
    """turn freshly painted strokes into shapes: simplified Bezier curves with smooth (auto) handles"""
    D = curvedata.read(d)
    if D.n_curves == 0:
        return
    types = D.c("curve_type", 1, 'INT8')
    # only fresh brush strokes (plain point lines); shapes that are already curves (pasted, from the shape
    # library, Symmetrize, the Pen…) are left exactly as they are
    new = set(c for c in curves if 0 <= c < D.n_curves and int(types[c]) in (0, 1))
    if not new:
        return
    pos = D.p("position")
    rad = D.p("radius", 0.01, 'FLOAT')
    pieces = []
    swept = {}
    for c in range(D.n_curves):
        a, b = D.curve_range(c)
        if c in new and kind == 'FILL' and b - a > 1 and smooth <= 1e-4 and _open_stroke(pos[a:b], rad[a:b]):
            swept[c] = b - a                                # (smoothing off: the swept area of the raw points)
            pieces.append((c, list(range(a, b)) + list(range(b - 1, a - 1, -1))))
            continue
        if c in new and b - a > 2 and smooth > 1e-4:
            if kind != 'KEEP':                          # (12-12 rq3) a fast start's hook knotted the shape
                a, b = _dehook(pos, a, b)
            # (user: "much smoother") the points are smoothed first (more passes the higher Active Smooth is),
            # then simplified harder - fewer, rounder points, the auto handles make the curve smooth through them
            P = pos[a:b].astype(np.float64)
            passes = int(round(smooth * 24)) if kind != 'KEEP' else 0   # (converting a finished drawing: no
                                                                         #  smoothing, only fewer points)
            if len(P) > 4 and passes:
                closed = np.linalg.norm(P[0] - P[-1]) < 1e-6
                for _ in range(passes):
                    Q = P.copy()
                    Q[1:-1] = 0.25 * P[:-2] + 0.5 * P[1:-1] + 0.25 * P[2:]
                    if closed:
                        Q[0] = Q[-1] = 0.25 * P[-2] + 0.5 * P[0] + 0.25 * P[1]
                    P = Q
                pos[a:b] = P
            tol = max(0.004 * smooth / 0.35, 3.0 * smooth * float(np.median(rad[a:b])))
            if kind == 'KEEP':                          # a finished drawing: stay within a hair of it
                tol = max(0.0015, 0.5 * float(np.median(rad[a:b])))
            keep = _rdp(P, tol)
            idx = [a + k for k in keep]
            if kind == 'FILL' and _open_stroke(P, rad[a:b]) and len(idx) > 1:
                # Fill-only material (user 12-11): the paint is the area the brush swept, like Harmony's paint
                # brush - not the thin polygon of the centre line (that showed almost nothing)
                swept[c] = len(idx)
                idx = idx + idx[::-1]
            pieces.append((c, idx))
        else:
            pieces.append((c, list(range(a, b))))
    N = D.take(pieces)
    if swept:
        _sweep(N, swept)
    ct = N.c("curve_type", 1, 'INT8')
    cyc = N.c("cyclic", False, 'BOOLEAN')
    p = N.p("position")
    if N.p("handle_left") is None:
        N.set_p("handle_left", p.copy(), 'FLOAT_VECTOR')
    if N.p("handle_right") is None:
        N.set_p("handle_right", p.copy(), 'FLOAT_VECTOR')
    tl = N.p("handle_type_left", 0, 'INT8')
    tr = N.p("handle_type_right", 0, 'INT8')
    ht = 1 if smooth > 1e-4 else 2                      # Smooth off (user 2026-12-02: it still rounded the
    for c in new:                                       # line): VECTOR handles = straight through each point,
        a, b = N.curve_range(c)                         # exactly as drawn; on: AUTO = smooth through them
        ct[c] = 2
        tl[a:b] = ht
        tr[a:b] = ht
        if kind != 'KEEP':                              # (Convert to Curves keeps open / closed as it was)
            cyc[c] = kind in ('FILL', 'BOTH')
    curvedata.bake_auto_handles(N)
    curvedata.write(d, N)
    if kind == 'KEEP':
        return
    # line / fill / both the way the Pen's shapes do it (Blender 5: fill_id + hide_stroke)
    core.style_curves(d, sorted(new), kind)
    if kind in ('FILL', 'BOTH'):
        mi = N.c("material_index", 0, 'INT')
        for c in new:
            _make_fill_visible(ob, int(mi[c]), set())


def send_to_back(d, curves):
    """curves `curves` become the first ones of the drawing (drawn first = under everything else)"""
    D = curvedata.read(d)
    back = [c for c in curves if 0 <= c < D.n_curves]
    if not back or back == list(range(len(back))):
        return
    rest = [c for c in range(D.n_curves) if c not in set(back)]
    curvedata.write(d, D.take([(c, list(range(*D.curve_range(c)))) for c in back + rest]))


def _dehook(pos, a, b, frac=0.12):
    """points a..b of a fresh stroke -> (a, b) without the hooks at its ends: a fast, jittery start (or flick at
    the end) runs against the stroke's own direction for a moment; smoothed and closed that became a knot
    (12-12, user: "a Bezier that starts fast makes complicated lines"). Only a short piece (<= frac of the
    length) is ever cut, and only where it really turns back."""
    P = pos[a:b].astype(np.float64)
    n = len(P)
    if n < 8:
        return a, b
    seg = np.diff(P, axis=0)
    sl = np.linalg.norm(seg, axis=1)
    cum = np.r_[0.0, np.cumsum(sl)]
    total = cum[-1]
    if total <= 1e-9:
        return a, b
    w = frac * total

    def cut_start(cum_, seg_, sl_):
        j1 = int(np.searchsorted(cum_, w))              # the stroke's own direction just after the window
        j2 = int(np.searchsorted(cum_, 2.5 * w))
        if j2 <= j1 + 1 or j2 >= len(cum_):
            return 0
        d = P_[j2] - P_[j1]
        dl = np.linalg.norm(d)
        if dl <= 1e-9:
            return 0
        d /= dl
        last = 0
        for i in range(j1):                             # segments inside the window that run backwards
            if sl_[i] > 1e-12 and float(seg_[i] @ d) < -0.5 * sl_[i]:     # (turns back > 120°)
                last = i + 1
        return last

    P_ = P
    s0 = cut_start(cum, seg, sl)
    P_ = P[::-1]
    segr = np.diff(P_, axis=0)
    slr = np.linalg.norm(segr, axis=1)
    cumr = np.r_[0.0, np.cumsum(slr)]
    e0 = cut_start(cumr, segr, slr)
    if s0 + e0 >= n - 4:
        return a, b
    return a + s0, b - e0


def _open_stroke(P, R):
    """a line, not a closed blob: its ends are apart (a blob drawn as a loop keeps filling its inside)"""
    if len(P) < 2:
        return False
    length = float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())
    gap = float(np.linalg.norm(P[0] - P[-1]))
    r = float(np.median(R)) if len(R) else 0.01
    return gap > max(3.0 * r, 0.15 * length)


def _sweep(N, swept):
    """curves listed in `swept` hold their centre line forward then backward: push the two sides apart by the
    point radius -> the outline of the painted band (round enough with the auto handles)"""
    pos = N.p("position")
    rad = N.p("radius", 0.01, 'FLOAT')
    up = np.array([0.0, 1.0, 0.0])                      # (parts are drawn on the XZ sheet)
    for c, m in swept.items():
        a, b = N.curve_range(c)
        P = pos[a:a + m].astype(np.float64)
        R = rad[a:a + m].astype(np.float64)
        T = np.gradient(P, axis=0) if m > 1 else np.array([[1.0, 0.0, 0.0]])
        Nn = np.cross(T, up)
        ln = np.linalg.norm(Nn, axis=1, keepdims=True)
        Nn = np.where(ln > 1e-12, Nn / np.maximum(ln, 1e-12), np.array([0.0, 0.0, 1.0]))
        left = P + Nn * R[:, None]
        right = (P - Nn * R[:, None])[::-1]
        pos[a:b] = np.vstack([left, right]).astype(pos.dtype)
        rad[a:b] = np.minimum(rad[a:b], 0.002)          # (the outline itself is hidden: a hair line)
    N.set_p("position", pos)


def brush_kind(ob):
    """Stroke / Fill / Stroke + Fill: the Type of the material drawn with"""
    from . import materials, localcol
    m = ob.active_material if ob is not None else None
    if m is not None and localcol.is_none(m):             # None (any tip): the kind picked under None counts -
        b = localcol.base()                               # a tip's own copy was stale ('Both' -> a Stroke-only
        if b is not None:                                 # line closed itself, user 12-05)
            return materials.kind_of(b)
    return materials.kind_of(m)


def watch_brush(context, win):
    """after each Brush stroke (paint mode, Brush tool): make it a shape"""
    if context.mode != 'PAINT_GREASE_PENCIL':
        _st["counts"].clear()
        return
    ob = context.active_object
    if ob is None or ob.type != 'GREASEPENCIL':
        return
    if _active_tool(context, 'PAINT_GREASE_PENCIL', win) != "builtin.brush":
        _st["counts"].clear()
        return
    from .shell import harmony_mode
    if not harmony_mode():
        return
    from .shape_watch import _modal_busy
    if _modal_busy(win):
        return                                          # still painting
    L = ob.data.layers.active
    fr = L.current_frame() if L else None
    d = fr.drawing if fr else None
    if d is None:
        return
    key = (ob.name, L.name, fr.frame_number)
    n = max(0, len(d.curve_offsets) - 1)
    before = _st["counts"].get(key)
    _st["counts"][key] = n
    if before is None or n <= before:
        return
    try:
        brush_to_shapes(ob, d, range(before, n), brush_kind(ob), brush_smooth(context))
        if getattr(context.scene, "bh_paint_behind", False):
            send_to_back(d, range(before, n))           # (Behind Lines: the paint goes under the line art)
        ob.data.update_tag()
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: brush shape:", e)


@bpy.app.handlers.persistent
def _after_undo(*_args):
    """Ctrl+Z / Ctrl+Shift+Z return to the moment a brush stroke was still a raw line (the shape conversion runs
    after the stroke, outside undo): make those strokes shapes again, so one Ctrl+Z = one whole stroke"""
    ctx = bpy.context
    try:
        if ctx.mode != 'PAINT_GREASE_PENCIL':
            return
        win = ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)
        if win is None or not _ours_here(ctx, ctx.mode, win):
            return
        if _active_tool(ctx, 'PAINT_GREASE_PENCIL', win) != "builtin.brush":
            return
        ob = ctx.active_object
        L = ob.data.layers.active if ob is not None and ob.type == 'GREASEPENCIL' else None
        fr = L.current_frame() if L else None
        if fr is None:
            return
        d = fr.drawing
        n = max(0, len(d.curve_offsets) - 1)
        if n:
            brush_to_shapes(ob, d, range(n), brush_kind(ob), brush_smooth(ctx))   # (only raw lines are touched)
            ob.data.update_tag()
        _st["counts"][(ob.name, L.name, fr.frame_number)] = n
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: brush after undo:", e)


# ---------------------------------------------------------------- register
def to_curves(ob, L, frames=None, smooth=0.35):
    """old drawings made of plain point lines -> curves (few points with smooth handles, like the Pen's), so the
    deformers bend smooth curves. Curves already are left alone. -> how many lines changed"""
    n = 0
    for f in L.frames:
        if frames is not None and f.frame_number not in frames:
            continue
        d = f.drawing
        D = curvedata.read(d)
        if D.n_curves == 0:
            continue
        types = D.c("curve_type", 1, 'INT8')
        todo = [c for c in range(D.n_curves) if int(types[c]) in (0, 1)
                and D.curve_range(c)[1] - D.curve_range(c)[0] > 2]
        if todo:
            was = L.lock
            L.lock = False
            try:
                brush_to_shapes(ob, d, todo, 'KEEP', smooth)
            finally:
                L.lock = was
            n += len(todo)
    if n:
        ob.data.update_tag()
    return n


def simplify_drawing(d, amount):
    """(12-11) fewer points on dense lines, same look: a point goes when it lies within `amount` x the line's
    half width of the straight way between its neighbours (Bezier curves are left as they are) -> (before, after)"""
    from . import curvedata as cd
    D = cd.read(d)
    n0 = D.n_points
    if n0 == 0:
        return 0, 0
    pos = D.p("position")
    rad = D.p("radius", 0.01, 'FLOAT')
    types = D.c("curve_type", 0, 'INT8')
    cyc = D.c("cyclic", False, 'BOOLEAN')
    pieces = []
    for c in range(D.n_curves):
        a, b = D.curve_range(c)
        idx = list(range(a, b))
        if b - a > 3 and int(types[c]) != 2:
            tol = amount * max(float(np.median(rad[a:b])), 1e-5)
            keep = _rdp(pos[a:b], tol)
            if bool(cyc[c]) and len(keep) < 3:
                keep = sorted(set(keep) | {(b - a) // 3, 2 * (b - a) // 3})
            idx = [a + int(k) for k in keep]
        pieces.append((c, idx))
    N = D.take(pieces)
    if N.n_points == n0:
        return n0, n0
    cd.write(d, N)
    return n0, N.n_points


class BH_OT_simplify_drawing(bpy.types.Operator):
    bl_idname = "bh.simplify_drawing"
    bl_label = "Simplify Drawing"
    bl_description = ("Dense lines (a bristle brush, hair) make the deformers and the view slow: take out the points "
                      "that add nothing - the lines look the same, with far fewer points")
    bl_options = {'REGISTER', 'UNDO'}
    amount: bpy.props.FloatProperty(name="Strength", default=0.3, min=0.05, max=3.0,
                                    description="How far (x the line's half width) a point may be off the simplified "
                                                "line and still go. Higher = fewer points")
    all_frames: bpy.props.BoolProperty(name="Every Drawing of the Part", default=False,
                                       description="All the part's drawings, not only this frame's")

    def execute(self, context):
        from . import core
        ob = core.get_character(context)
        L = ob.data.layers.active if ob is not None else None
        if L is None:
            return {'CANCELLED'}
        if self.all_frames:
            ds = list({f.drawing.as_pointer(): f.drawing for f in L.frames if f.drawing is not None}.values())
        else:
            fr = L.current_frame()
            ds = [fr.drawing] if fr is not None and fr.drawing is not None else []
        was = L.lock
        L.lock = False
        try:
            b = a = 0
            for d in ds:
                x, y = simplify_drawing(d, self.amount)
                b, a = b + x, a + y
        finally:
            L.lock = was
        ob.data.update_tag()
        if b == a:
            self.report({'INFO'}, "Nothing to simplify")
        else:
            self.report({'INFO'}, f"{L.name}: {b:,} -> {a:,} points ({100 - 100 * a // max(b, 1)}% fewer)")
        return {'FINISHED'}


def _selected_curves(d, D):
    """the curves (lines) that have a selected point (or are selected as a whole)"""
    a = d.attributes.get(".selection")
    if a is None:
        return []
    v = np.zeros(len(a.data), bool)
    a.data.foreach_get("value", v)
    if a.domain == 'CURVE':
        return [c for c in range(D.n_curves) if c < len(v) and v[c]]
    return [c for c in range(D.n_curves) if v[slice(*D.curve_range(c))].any()]


def clean_lines(d, curves, mode, amount):
    """(12-12, ri4) one line at a time: SMOOTH evens out its wobbles (the ends stay put), SIMPLIFY drops the points
    that add nothing. -> (points before, points after)"""
    from . import curvedata as cd
    D = cd.read(d)
    n0 = D.n_points
    if not curves:
        return n0, n0
    pos = D.p("position").copy()
    if mode == 'SMOOTH':
        cyc = D.c("cyclic", False, 'BOOLEAN')
        hl, hr = D.p("handle_left"), D.p("handle_right")
        hl = hl.copy() if hl is not None else None
        hr = hr.copy() if hr is not None else None
        its = max(1, int(round(amount * 10)))
        for c in curves:
            a, b = D.curve_range(c)
            if b - a < 3:
                continue
            P = pos[a:b].copy()
            for _ in range(its):
                if bool(cyc[c]):
                    Q = (np.roll(P, 1, 0) + np.roll(P, -1, 0)) * 0.5
                    P = P + (Q - P) * 0.5
                else:
                    Q = P.copy()
                    Q[1:-1] = (P[:-2] + P[2:]) * 0.5
                    P = P + (Q - P) * 0.5
            dlt = P - pos[a:b]
            pos[a:b] = P
            if hl is not None:
                hl[a:b] += dlt
            if hr is not None:
                hr[a:b] += dlt
        D.set_p("position", pos, 'FLOAT_VECTOR')
        if hl is not None:
            D.set_p("handle_left", hl, 'FLOAT_VECTOR')
        if hr is not None:
            D.set_p("handle_right", hr, 'FLOAT_VECTOR')
        cd.write(d, D)
        return n0, n0
    rad = D.p("radius", 0.01, 'FLOAT')
    types = D.c("curve_type", 0, 'INT8')
    cyc = D.c("cyclic", False, 'BOOLEAN')
    pieces = []
    for c in range(D.n_curves):
        a, b = D.curve_range(c)
        idx = list(range(a, b))
        if c in curves and b - a > 3 and int(types[c]) != 2:
            keep = _rdp(pos[a:b], amount * 3 * max(float(np.median(rad[a:b])), 1e-5))
            if bool(cyc[c]) and len(keep) < 3:
                keep = sorted(set(keep) | {(b - a) // 3, 2 * (b - a) // 3})
            idx = [a + int(k) for k in keep]
        pieces.append((c, idx))
    N = D.take(pieces)
    if N.n_points != n0:
        cd.write(d, N)
    return n0, N.n_points


class BH_OT_clean_line(bpy.types.Operator):
    bl_idname = "bh.clean_line"
    bl_label = "Clean Line"
    bl_description = "Smooth or simplify only the selected line(s) - no need to erase and redraw"
    bl_options = {'REGISTER', 'UNDO'}
    mode: bpy.props.EnumProperty(items=(('SMOOTH', "Smooth", "Even out the wobbles of the selected line(s); the ends "
                                                             "stay where they are"),
                                        ('SIMPLIFY', "Simplify", "Fewer points on the selected line(s), same look")))
    amount: bpy.props.FloatProperty(name="Strength", default=0.5, min=0.05, max=3.0)

    @classmethod
    def description(cls, context, props):
        return {"SMOOTH": "Smooth the selected line(s): evens out wobbles, the ends stay put",
                "SIMPLIFY": "Simplify the selected line(s): fewer points, same look"}[props.mode]

    def execute(self, context):
        from . import core
        from . import curvedata as cd
        ob = core.get_character(context)
        L = ob.data.layers.active if ob is not None else None
        fr = L.current_frame() if L is not None else None
        d = fr.drawing if fr is not None else None
        if d is None:
            return {'CANCELLED'}
        curves = _selected_curves(d, cd.read(d))
        if not curves:
            self.report({'WARNING'}, "Select a point of the line first (Shape tool / Edit)")
            return {'CANCELLED'}
        was = L.lock
        L.lock = False
        try:
            b, a = clean_lines(d, curves, self.mode, self.amount)
        finally:
            L.lock = was
        ob.data.update_tag()
        if self.mode == 'SIMPLIFY':
            self.report({'INFO'}, f"{len(curves)} line(s): {b:,} -> {a:,} points")
        else:
            self.report({'INFO'}, f"{len(curves)} line(s) smoothed")
        return {'FINISHED'}


class BH_OT_to_curves(bpy.types.Operator):
    bl_idname = "bh.to_curves"
    bl_label = "Convert to Curves"
    bl_description = ("Turn this part's old point lines (drawn before, or with Blender's own tools) into curves: "
                      "few points with smooth handles, like the Pen's - the deformers bend them smoothly. "
                      "Every frame of the part; curves already are left as they are")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import core
        ob = core.get_character(context)
        L = ob.data.layers.active if ob is not None else None
        if L is None:
            return {'CANCELLED'}
        n = to_curves(ob, L, smooth=brush_smooth(context))
        self.report({'INFO'}, f"{n} line(s) turned into curves" if n else "Nothing to convert: already curves")
        return {'FINISHED'}


def register():
    for c in (BH_OT_quick_edit, BH_OT_pick_tool, BH_OT_prepare_frame, BH_OT_split_here, BH_OT_insert_blank,
              BH_OT_to_curves, BH_OT_simplify_drawing, BH_OT_clean_line):
        bpy.utils.register_class(c)
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _after_undo not in h:
            h.append(_after_undo)
    P = _panel_cls()
    _st["orig"] = {}
    for mode in ("PAINT_GREASE_PENCIL", "EDIT_GREASE_PENCIL"):
        if mode in P._tools:
            _st["orig"][mode] = P._tools[mode]
            P._tools[mode] = [_switch_for(mode)]
    bpy.types.Scene.bh_brush_shape = bpy.props.EnumProperty(
        name="Brush Shape", default='STROKE',
        items=[('STROKE', "Stroke", "Each brush stroke becomes a line shape"),
               ('FILL', "Fill", "Each brush stroke becomes a filled shape (no line)"),
               ('BOTH', "Stroke + Fill", "Each brush stroke becomes a filled shape with its line")])


def unregister():
    if _st["orig"]:
        P = _panel_cls()
        for mode, lst in _st["orig"].items():
            P._tools[mode] = lst
        _st["orig"] = None
    _st["defs"] = None
    if hasattr(bpy.types.Scene, "bh_brush_shape"):
        del bpy.types.Scene.bh_brush_shape
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _after_undo in h:
            h.remove(_after_undo)
    for c in (BH_OT_clean_line, BH_OT_simplify_drawing, BH_OT_to_curves, BH_OT_insert_blank, BH_OT_split_here, BH_OT_prepare_frame, BH_OT_pick_tool,
              BH_OT_quick_edit):
        bpy.utils.unregister_class(c)
