"""Tween Machine: one very long slider along the bottom of the canvas, right above the timeline.

Animate: the selected pegs get a pose between their previous and next key (0% = previous, 100% = next,
         below 0 / above 100 = overshoot). Apply sets a key on the current frame.
Shape / Draw: every unlocked part's drawing on this frame becomes an inbetween of the drawings before and after
         (the two drawings need the same shapes / points — e.g. the second one made from a copy of the first).

Drag the slider (live preview) · Enter or Apply = keep it · Esc / right click = cancel.
"""
import bpy
import gpu
import blf
import numpy as np
from gpu_extras.batch import batch_for_shader
from . import core

LO, HI = -0.25, 1.25
TICKS = (0.0, 0.25, 0.333, 0.5, 0.667, 0.75, 1.0)
_ui = {"op": None}


# ---------------------------------------------------------------- what is tweened
def _peg_channels(peg):
    out = []
    for path, n in (("location", 3), ("rotation_euler", 3), ("scale", 3)):
        for i in range(n):
            out.append((path, i))
    return out


def _fcurve(peg, path, i):
    ad = peg.animation_data
    if not ad or not ad.action:
        return None
    from .nodes import _fcurves
    for fc in _fcurves(ad.action):
        if fc.data_path == path and fc.array_index == i:
            return fc
    return None


def _peg_neighbours(peg, frame):
    keys = set()
    for path, i in _peg_channels(peg):
        fc = _fcurve(peg, path, i)
        if fc:
            keys |= {k.co.x for k in fc.keyframe_points}
    before = [k for k in keys if k < frame - 1e-4]
    after = [k for k in keys if k > frame + 1e-4]
    if not before or not after:
        return None
    return max(before), min(after)


class PegTween:
    def __init__(self, context, pegs):
        self.frame = context.scene.frame_current
        self.items = []
        for p in pegs:
            nb = _peg_neighbours(p, self.frame)
            if nb is None:
                continue
            a, b = nb
            chans = []
            for path, i in _peg_channels(p):
                fc = _fcurve(p, path, i)
                cur = getattr(p, path)[i]
                va = fc.evaluate(a) if fc else cur
                vb = fc.evaluate(b) if fc else cur
                chans.append((path, i, va, vb, cur))
            self.items.append((p, chans))
        self.ok = bool(self.items)
        self.problem = "" if self.ok else "Select a peg that has a key before and after this frame"

    def preview(self, t):
        for p, chans in self.items:
            for path, i, va, vb, cur in chans:
                getattr(p, path)[i] = va + (vb - va) * t

    def cancel(self):
        for p, chans in self.items:
            for path, i, va, vb, cur in chans:
                getattr(p, path)[i] = cur

    def apply(self, context):
        for p, chans in self.items:
            core.key_peg(p)
            from . import shape_watch
            shape_watch.rebase_peg(p)


class EnvTween:
    """Animate: the selected part's envelope between its keys (points and handles)."""

    def __init__(self, context, e):
        from .nodes import _fcurves
        self.e = e
        self.frame = context.scene.frame_current
        ad = e.data.animation_data
        self.chans = []
        if not ad or not ad.action:
            self.ok = False
            return
        keys = set()
        fcs = _fcurves(ad.action)
        for fc in fcs:
            keys |= {k.co.x for k in fc.keyframe_points}
        before = [k for k in keys if k < self.frame - 1e-4]
        after = [k for k in keys if k > self.frame + 1e-4]
        self.ok = bool(before and after)
        if not self.ok:
            return
        a, b = max(before), min(after)
        for fc in fcs:
            self.chans.append((fc.data_path, fc.array_index, fc.evaluate(a), fc.evaluate(b),
                               e.data.path_resolve(fc.data_path)[fc.array_index]))

    def _set(self, path, i, v):
        self.e.data.path_resolve(path)[i] = v

    def preview(self, t):
        for path, i, va, vb, cur in self.chans:
            self._set(path, i, va + (vb - va) * t)
        self.e.data.update_tag() if hasattr(self.e.data, "update_tag") else None

    def cancel(self):
        for path, i, va, vb, cur in self.chans:
            self._set(path, i, cur)

    def apply(self, context):
        from . import envelope
        ob = bpy.data.objects.get(self.e.get("bh_character", ""))
        if ob is not None:
            envelope.key_current(context, ob, self.e, force=True)


class ControllerTween:
    """(12-12, n3) Smart Action controllers (Slider / 2D Pad / Dial) between their keys: the actions they play -
    peg moves, replacements and POINT KEYS - follow, so a head turn or a mouth shape gets its inbetween too"""

    def __init__(self, context, ob):
        from . import smart
        self.ob, self.frame, self.items = ob, context.scene.frame_current, []
        try:
            ctrls = smart.peek(ob)["controllers"]
        except Exception:                                   # noqa: BLE001
            ctrls = []
        for c in ctrls:
            for ax in (("X", "Y") if c.get("type") == 'PAD' else ("X",)):
                fc = smart._fcurve(ob, f'["{smart.prop_name(c["id"], ax)}"]', 0)
                if fc is None:
                    continue
                ks = [k.co.x for k in fc.keyframe_points]
                before = [k for k in ks if k < self.frame - 1e-4]
                after = [k for k in ks if k > self.frame + 1e-4]
                if before and after:
                    self.items.append((c["id"], ax, fc.evaluate(max(before)), fc.evaluate(min(after))))
        self.ok = bool(self.items)
        self.problem = "" if self.ok else "No animated controller has a key before and after this frame"

    def _play(self):
        from . import smart
        smart.apply(self.ob)

    def preview(self, t):
        from . import smart
        for cid, ax, va, vb in self.items:
            smart._st["live"][(self.ob.as_pointer(), cid, ax)] = float(va + (vb - va) * t)
        self._play()

    def _drop_live(self):
        from . import smart
        for cid, ax, va, vb in self.items:
            smart._st["live"].pop((self.ob.as_pointer(), cid, ax), None)

    def cancel(self):
        self._drop_live()
        self._play()

    def apply(self, context):
        from . import smart
        for cid, ax, va, vb in self.items:
            v = smart._st["live"].get((self.ob.as_pointer(), cid, ax))
            if v is None:
                continue
            nm = smart.prop_name(cid, ax)
            self.ob[nm] = v
            self.ob.keyframe_insert(f'["{nm}"]', frame=self.frame)
        self._drop_live()
        self._play()


class _Both:
    def __init__(self, jobs):
        self.jobs = [j for j in jobs if j is not None and j.ok]
        self.ok = bool(self.jobs)
        self.items = getattr(jobs[0], "items", []) if jobs and jobs[0] is not None else []
        self.problem = next((j.problem for j in jobs if j is not None and getattr(j, "problem", "")), "")

    def preview(self, t):
        for j in self.jobs:
            j.preview(t)

    def cancel(self):
        for j in self.jobs:
            j.cancel()

    def apply(self, context):
        for j in self.jobs:
            j.apply(context)


_POINT_ATTRS_VEC = ("position", "handle_left", "handle_right")
_POINT_ATTRS_F = ("radius", "opacity")


def _arr(d, name, vec):
    a = d.attributes.get(name)
    n = len(d.attributes["position"].data)
    if a is None or len(a.data) != n:
        return None
    buf = np.zeros(n * (3 if vec else 1), dtype=np.float32)
    a.data.foreach_get("vector" if vec else "value", buf)
    return buf.reshape(-1, 3) if vec else buf


def _offs(d):
    o = core.offsets(d)
    return o


class DrawingTween:
    def __init__(self, context, ob, layer):
        self.ob, self.layer = ob, layer
        self.frame = context.scene.frame_current
        self.ok, self.problem = False, ""
        frames = sorted(f.frame_number for f in layer.frames)
        before = [f for f in frames if f < self.frame]
        after = [f for f in frames if f > self.frame]
        if not before or not after:
            self.problem = f"'{layer.name}' needs a drawing before and after this frame"
            return
        fa, fb = max(before), min(after)
        da = next(f for f in layer.frames if f.frame_number == fa).drawing
        db = next(f for f in layer.frames if f.frame_number == fb).drawing
        if not np.array_equal(_offs(da), _offs(db)):
            self.problem = ("The drawings before and after don't have the same shapes / points "
                            "(make the second one from a copy of the first)")
            return
        self.created = self.frame not in frames
        if self.created:
            core.frame_copy(layer, fa, self.frame)
        self.d = next(f for f in layer.frames if f.frame_number == self.frame).drawing
        if not np.array_equal(_offs(self.d), _offs(da)):
            if self.created:
                layer.frames.remove(self.frame)
            self.problem = "This frame's drawing has different shapes than the ones around it"
            return
        self.data = []
        for name in _POINT_ATTRS_VEC + _POINT_ATTRS_F:
            vec = name in _POINT_ATTRS_VEC
            A, B, C = _arr(da, name, vec), _arr(db, name, vec), _arr(self.d, name, vec)
            if A is not None and B is not None and C is not None:
                self.data.append((name, vec, A, B, C.copy()))
        self.ok = True

    def _write(self, name, vec, arr):
        self.d.attributes[name].data.foreach_set("vector" if vec else "value",
                                                 np.ascontiguousarray(arr, dtype=np.float32).ravel())

    def preview(self, t):
        for name, vec, A, B, C in self.data:
            self._write(name, vec, A + (B - A) * t)
        if hasattr(self.d, "tag_positions_changed"):
            self.d.tag_positions_changed()
        self.ob.data.update_tag()

    def cancel(self):
        if self.created:
            self.layer.frames.remove(self.frame)
        else:
            for name, vec, A, B, C in self.data:
                self._write(name, vec, C)
        self.ob.data.update_tag()

    def apply(self, context):
        self.ob.data.update_tag()


class MultiTween:
    """Shape / Draw: every unlocked, visible part that has drawings before and after this frame."""

    def __init__(self, context, ob):
        self.jobs, problems = [], []
        act = ob.data.layers.active
        from . import masks
        twins = core.aux_layer_names(ob)
        # (12-11) with Auto Lock on every lock is Auto Lock's (all but the picked part): those don't stop a tween
        auto = bool(getattr(context.scene, "bh_autolock", False)) and \
            context.mode in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'}
        for L in ob.data.layers:
            if core.hidden(L) or (L.lock and not auto) or L.name in twins:
                continue
            frames = [f.frame_number for f in L.frames]
            fc = context.scene.frame_current
            if not any(f < fc for f in frames) or not any(f > fc for f in frames):
                continue                                  # a part that doesn't change here: leave it
            j = DrawingTween(context, ob, L)
            if j.ok:
                self.jobs.append(j)
            else:
                problems.append(f"{L.name}: {j.problem}")
        self.skipped = problems
        self.ok = bool(self.jobs)
        self.problem = "" if self.ok else (problems[0] if problems else
                                           "No unlocked part has drawings before and after this frame")
        names = [j.layer.name for j in self.jobs]
        self.what = "drawing: " + ", ".join(names)[:50] + (f"  ({len(problems)} skipped)" if problems else "")

    def preview(self, t):
        for j in self.jobs:
            j.preview(t)

    def cancel(self):
        for j in self.jobs:
            j.cancel()

    def apply(self, context):
        for j in self.jobs:
            j.apply(context)


# ---------------------------------------------------------------- the slider (drawn over the timeline)
def _geom(region):
    """The bar along the bottom of the canvas, right above the timeline."""
    w = region.width
    h = 60
    y0 = 10
    x0, x1 = 30, max(160, w - 160)
    apply_box = (w - 145, y0 + 12, w - 20, y0 + h - 12)
    return x0, x1, y0, h, apply_box


def _rect(sh, x0, y0, x1, y1, col):
    b = batch_for_shader(sh, 'TRIS', {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]})
    sh.uniform_float("color", col)
    b.draw(sh)


def _draw():
    op = _ui["op"]
    ctx = bpy.context
    if op is None or ctx.area is None or ctx.area.as_pointer() != op.area_ptr:
        return
    region = ctx.region
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    x0, x1, y0, h, ab = _geom(region)
    _rect(sh, 6, y0 - 4, region.width - 6, y0 + h + 4, (0.08, 0.08, 0.1, 0.92))
    ty = y0 + 26
    _rect(sh, x0, ty - 3, x1, ty + 3, (0.32, 0.32, 0.36, 1))

    def X(v):
        return x0 + (v - LO) / (HI - LO) * (x1 - x0)
    _rect(sh, X(0.0), ty - 3, X(1.0), ty + 3, (0.25, 0.55, 0.95, 1))      # the normal 0..100 range
    font = 0
    blf.size(font, 11)
    for v in TICKS + (LO, HI):
        x = X(v)
        _rect(sh, x - 1, ty - 9, x + 1, ty + 9, (0.85, 0.85, 0.9, 0.9))
        lab = f"{round(v * 100)}%"
        wv, _ = blf.dimensions(font, lab)
        blf.color(font, 0.75, 0.75, 0.8, 1)
        blf.position(font, x - wv / 2, ty - 22, 0)
        blf.draw(font, lab)
    kx = X(op.value)
    _rect(sh, kx - 7, ty - 12, kx + 7, ty + 12, (0, 0, 0, 0.9))
    _rect(sh, kx - 5, ty - 10, kx + 5, ty + 10, (1.0, 0.75, 0.2, 1))
    blf.size(font, 13)
    blf.color(font, 1, 1, 1, 1)
    blf.position(font, x0, y0 + h - 14, 0)
    blf.draw(font, f"Tween {round(op.value * 100)}%   ·   {op.what}   ·   Enter / Apply = keep · Esc = cancel")
    _rect(sh, ab[0], ab[1], ab[2], ab[3], (0.25, 0.6, 0.3, 1))
    blf.size(font, 13)
    wv, _ = blf.dimensions(font, "Apply")
    blf.position(font, (ab[0] + ab[2]) / 2 - wv / 2, (ab[1] + ab[3]) / 2 - 5, 0)
    blf.draw(font, "Apply")
    gpu.state.blend_set('NONE')


def _timeline_area(context):
    """The canvas the slider is drawn on (its bottom edge sits right above the timeline)."""
    areas = [a for a in context.screen.areas if a.type == 'VIEW_3D']
    return max(areas, key=lambda a: a.width * a.height, default=None)


class BH_OT_tween(bpy.types.Operator):
    bl_idname = "bh.tween"
    bl_label = "Tween"
    bl_description = ("Tween Machine: a long slider over the timeline. Animate: the selected pegs between their "
                      "keys. Shape: an inbetween drawing. Enter / Apply = keep · Esc = cancel")
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            self.report({'WARNING'}, "Pick a character first")
            return {'CANCELLED'}
        # one Tween for everything (pegs, deformers, drawings): the selected ones - or the whole character when
        # a Master-row key is picked or nothing is
        from . import envelope, htimeline
        tsel = htimeline._st.get("sel", set())
        everything = any(rid[0] == "master" for rid, _f in tsel)
        pegs = [] if everything else [o for o in context.selected_objects if core.is_peg(o)]
        if not everything:
            for p in core.selected_pegs(context, ob):
                if p not in pegs:
                    pegs.append(p)
            pegs += [bpy.data.objects[rid[1]] for rid, _f in tsel if rid[0] == "peg"
                     and bpy.data.objects.get(rid[1]) is not None and bpy.data.objects[rid[1]] not in pegs]
        if not pegs:
            pegs = core.all_pegs(ob)
            everything = True
        jobs = [PegTween(context, pegs)]
        envs = envelope.envelopes(ob) if everything else \
            [e for e in [envelope.envelope_of(ob, core.active_layer(ob))] if e is not None and context.scene.bh_part_selected]
        for e in envs:
            jobs.append(EnvTween(context, e))
        if everything:                                  # Smart Action controllers: their actions (and point keys)
            jobs.append(ControllerTween(context, ob))
        if everything or context.mode != 'OBJECT':
            mt = MultiTween(context, ob)
            if mt.ok:
                jobs += mt.jobs
        else:
            L = core.active_layer(ob)
            if L is not None:
                dj = DrawingTween(context, ob, L)
                if dj.ok:
                    jobs.append(dj)
        good = [j for j in jobs if j is not None and j.ok]
        self.job = _Both(good) if good else jobs[0]
        n_p = len(jobs[0].items) if jobs[0].ok else 0
        n_e = sum(1 for j in good if isinstance(j, EnvTween))
        n_d = sum(1 for j in good if isinstance(j, DrawingTween))
        n_c = sum(len(j.items) for j in good if isinstance(j, ControllerTween))
        self.what = ", ".join(x for x in (f"{n_p} peg(s)" if n_p else "", f"{n_e} deformer(s)" if n_e else "",
                                          f"{n_d} drawing(s)" if n_d else "",
                                          f"{n_c} controller(s)" if n_c else "") if x) or "nothing"
        if self.job is None or not self.job.ok:
            self.report({'WARNING'}, self.job.problem if self.job else "Select a part")
            return {'CANCELLED'}
        area = _timeline_area(context)
        if area is None:
            self.report({'WARNING'}, "No 3D view to show the Tween slider in")
            self.job.cancel()
            return {'CANCELLED'}
        self.area_ptr = area.as_pointer()
        self.area = area
        self.region = next(r for r in area.regions if r.type == 'WINDOW')
        self.value = 0.5
        self.dragging = False
        self.job.preview(self.value)
        # a clean view while tweening: no points, handles, gizmos or labels until Enter / Esc
        self._views = []
        for a in context.screen.areas:
            if a.type == 'VIEW_3D':
                sp = a.spaces.active
                self._views.append((sp, sp.overlay.show_overlays, sp.show_gizmo))
                sp.overlay.show_overlays = False
                sp.show_gizmo = False
        _ui["op"] = self
        self._handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self._redraw(context)
        return {'RUNNING_MODAL'}

    def _redraw(self, context):
        for a in context.screen.areas:
            if a.type in {'DOPESHEET_EDITOR', 'VIEW_3D'}:
                a.tag_redraw()

    def _local(self, event):
        r = self.region
        return event.mouse_x - r.x, event.mouse_y - r.y

    def _on_bar(self, event):
        x, y = self._local(event)
        x0, x1, y0, h, ab = _geom(self.region)
        return 0 <= x <= self.region.width and y0 - 4 <= y <= y0 + h + 4

    def _on_apply(self, event):
        x, y = self._local(event)
        x0, x1, y0, h, ab = _geom(self.region)
        return ab[0] <= x <= ab[2] and ab[1] <= y <= ab[3]

    def _set_from_mouse(self, context, event):
        x, _ = self._local(event)
        x0, x1, y0, h, ab = _geom(self.region)
        v = LO + (x - x0) / max(1, (x1 - x0)) * (HI - LO)
        v = min(HI, max(LO, v))
        if event.ctrl:                              # Ctrl: snap to the marks
            v = min(TICKS + (LO, HI), key=lambda t: abs(t - v))
        self.value = v
        self.job.preview(v)
        self._redraw(context)

    def _finish(self, context):
        for sp, ov, gz in getattr(self, "_views", []):
            try:
                sp.overlay.show_overlays = ov
                sp.show_gizmo = gz
            except ReferenceError:
                pass
        bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
        _ui["op"] = None
        self._redraw(context)

    def modal(self, context, event):
        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            self.job.apply(context)
            self._finish(context)
            return {'FINISHED'}
        if event.type == 'ESC' and event.value == 'PRESS' or (event.type == 'RIGHTMOUSE' and event.value == 'PRESS'
                                                              and self._on_bar(event)):
            self.job.cancel()
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'PRESS' and self._on_bar(event):
                if self._on_apply(event):
                    self.job.apply(context)
                    self._finish(context)
                    return {'FINISHED'}
                self.dragging = True
                self._set_from_mouse(context, event)
                return {'RUNNING_MODAL'}
            if event.value == 'RELEASE' and self.dragging:
                self.dragging = False
                return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE' and self.dragging:
            self._set_from_mouse(context, event)
            return {'RUNNING_MODAL'}
        if self._on_bar(event) and event.type in {'LEFTMOUSE', 'MOUSEMOVE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'RUNNING_MODAL'}                 # the slider covers that strip of the timeline
        return {'PASS_THROUGH'}                     # navigate the view etc. while the slider is open


def draw_header(self, context):
    if context.space_data is None or context.space_data.type != 'DOPESHEET_EDITOR':
        return
    if core.get_character(context) is None:
        return
    from .shell import in_room
    if in_room(context, 'DRAW') or in_room(context, 'RIG') or in_room(context, '3D'):   # the rooms have these centred in their header
        return
    from .canvas_extra import draw_header_extra
    row = self.layout.row(align=False)
    sc = context.scene
    row.operator("bh.toggle_points", text="", icon='VERTEXSEL' if not sc.bh_hide_points else 'HIDE_ON',
                 depress=not sc.bh_hide_points)
    row.operator("bh.toggle_onion", text="", icon='ONIONSKIN_ON' if sc.bh_onion else 'ONIONSKIN_OFF',
                 depress=sc.bh_onion)
    row.operator("bh.tween", text="Tween", icon='IPO_EASE_IN_OUT')
    draw_header_extra(row, context)


classes = (BH_OT_tween,)


def register():
    bpy.types.DOPESHEET_HT_header.append(draw_header)


def unregister():
    try:
        bpy.types.DOPESHEET_HT_header.remove(draw_header)
    except Exception:
        pass
