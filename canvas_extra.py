"""Canvas / timeline helpers:

* Alt + right click a part (Draw / Shape): it becomes the selected part and flashes briefly.
  Again on the same spot: the part underneath.
* Light Table: the parts you are not working on fade (button + strength next to Tween).
* Keyframe All: a key on every peg of the character on this frame.
* Peg keys in the timeline: while drawing, the frames where pegs have keys are marked (orange).
* Pivot gizmo: Move Pivot shows a ring + two arrows on the pivot; drag them to move the pivot.
"""
import time
import bpy
import gpu
import blf
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix
from . import core

# ================================================================ Alt + right click: pick a part + flash
FLASH_SEC = 0.55
_flash = {"layer": None, "ob": None, "t0": 0.0, "tint": None, "label_at": None, "handle": None}


def _flash_tick():
    ob = bpy.data.objects.get(_flash["ob"] or "")
    L = ob.data.layers.get(_flash["layer"]) if ob and ob.type == 'GREASEPENCIL' else None
    t = time.monotonic() - _flash["t0"]
    if L is None or t >= FLASH_SEC:
        _flash_stop()
        return None
    k = 1.0 - t / FLASH_SEC
    L.tint_factor = 0.85 * k * (0.6 + 0.4 * abs(((t * 6) % 2) - 1))     # two quick pulses, fading out
    _redraw_views()
    return 0.03


def _flash_stop():
    ob = bpy.data.objects.get(_flash["ob"] or "")
    L = ob.data.layers.get(_flash["layer"]) if ob and ob.type == 'GREASEPENCIL' else None
    if L is not None and _flash["tint"] is not None:
        L.tint_color, L.tint_factor = _flash["tint"]
    _flash.update(layer=None, ob=None, tint=None, label_at=None)
    _redraw_views()


def flash_layer(ob, L, at=None):
    if _flash["layer"] is not None:
        _flash_stop()
    _flash.update(ob=ob.name, layer=L.name, t0=time.monotonic(), tint=(tuple(L.tint_color), L.tint_factor),
                  label_at=at)
    L.tint_color = (1.0, 0.85, 0.35)
    if not bpy.app.timers.is_registered(_flash_tick):
        bpy.app.timers.register(_flash_tick, first_interval=0.0)


def _draw_flash_label():
    if _flash["layer"] is None or _flash["label_at"] is None:
        return
    t = time.monotonic() - _flash["t0"]
    a = max(0.0, 1.0 - t / (FLASH_SEC + 0.3))
    x, y = _flash["label_at"]
    font = 0
    blf.size(font, 15)
    blf.color(font, 1.0, 0.85, 0.35, a)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0, 0, 0, a)
    blf.position(font, x + 16, y + 10, 0)
    blf.draw(font, f"→ {_flash['layer']}")
    blf.disable(font, blf.SHADOW)


def _redraw_views():
    wm = bpy.context.window_manager
    for w in wm.windows:
        for a in w.screen.areas:
            if a.type in {'VIEW_3D', 'DOPESHEET_EDITOR'}:
                a.tag_redraw()


class BH_OT_pick_part_flash(bpy.types.Operator):
    bl_idname = "bh.pick_part_flash"
    bl_label = "Pick Part"
    bl_description = "Alt + right click a part: work on it (it flashes). Again on the same spot: the part underneath"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None or context.region is None or context.region.type != 'WINDOW':
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        L = core.pick_cycle(context, ob, context.region, context.region_data, mouse, mattes=True)
        if L is None:
            self.report({'INFO'}, "No part there")
            return {'CANCELLED'}
        from .ops import select_part
        if context.mode == 'EDIT_GREASE_PENCIL':
            try:
                bpy.ops.grease_pencil.select_all(action='DESELECT')
            except RuntimeError:
                pass
        select_part(context, ob, L)
        flash_layer(ob, L, mouse)
        return {'FINISHED'}


# ================================================================ Light Table
def apply_light_table(context=None):
    context = context or bpy.context
    sc = context.scene
    on = bool(getattr(sc, "bh_lighttable", False))
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type != 'VIEW_3D':
                continue
            ov = a.spaces.active.overlay
            try:
                ov.use_gpencil_fade_layers = on
                ov.gpencil_fade_layer = sc.bh_lighttable_opacity
            except AttributeError:
                pass
            a.tag_redraw()


def _lt_update(self, context):
    apply_light_table(context)


class BH_PT_light_table(bpy.types.Panel):
    bl_space_type = 'DOPESHEET_EDITOR'
    bl_region_type = 'HEADER'
    bl_label = "Light Table"

    def draw(self, context):
        col = self.layout.column()
        col.label(text="Light Table")
        col.prop(context.scene, "bh_lighttable_opacity", text="Other parts", slider=True)


def _key_drawings(ob, f):
    """a key (a copy of the drawing shown) on frame f, on every visible part that holds an older one"""
    aux = core.aux_layer_names(ob)
    n = 0
    for L in ob.data.layers:
        if L.name in aux or L.hide:                    # (locked too: Auto Lock locks every other part)
            continue
        nums = [fr.frame_number for fr in L.frames]
        if f in nums:
            continue
        prev = [x for x in nums if x < f]
        if not prev:
            continue
        try:
            core.frame_copy(L, max(prev), f)            # (unlocks around it: Blender ignores a locked layer)
            n += 1
        except Exception as ex:                         # noqa: BLE001
            print("Blender Harmony: key drawing:", L.name, ex)
    if n:
        ob.data.update_tag()
    return n


class BH_OT_paste_points(bpy.types.Operator):
    """Ctrl+V in Edit Mode: Blender's paste, with an honest message (it said "1 object(s) pasted")"""
    bl_idname = "bh.paste_points"
    bl_label = "Paste"
    bl_description = "Paste the copied lines / points"
    bl_options = {'REGISTER', 'UNDO'}
    type: bpy.props.EnumProperty(name="Type", items=(('ACTIVE', "Paste to Active", ""),
                                                      ('LAYER', "Paste by Layer", "")), default='ACTIVE')

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        try:
            r = bpy.ops.grease_pencil.paste(type=self.type)
        except (RuntimeError, TypeError) as ex:
            self.report({'WARNING'}, f"Nothing to paste ({ex})")
            return {'CANCELLED'}
        if 'FINISHED' not in r:
            self.report({'INFO'}, "Nothing to paste")
            return {'CANCELLED'}
        n = 0
        ob = context.active_object
        try:
            import numpy as np
            for L in ob.data.layers:
                fr = L.current_frame()
                d = fr.drawing if fr is not None else None
                a = d.attributes.get(".selection") if d is not None else None
                if a is not None and a.domain == 'POINT':
                    S = np.zeros(len(a.data), bool)
                    a.data.foreach_get("value", S)
                    n += int(S.sum())
        except Exception:                               # noqa: BLE001
            n = 0
        self.report({'INFO'}, f"{n} points pasted" if n else "Pasted")
        return {'FINISHED'}


# ================================================================ Keyframe All
class BH_OT_key_all(bpy.types.Operator):
    bl_idname = "bh.key_all"
    bl_label = "Keyframe All"
    bl_description = ("Key the pegs you changed on this frame (moved away from their keys / rest pose). "
                      "Shift+click: a key on EVERY peg (locks the whole pose)")
    bl_options = {'REGISTER', 'UNDO'}
    every: bpy.props.BoolProperty(name="Every Peg", default=False, options={'SKIP_SAVE'},
                                  description="Key every peg, also the ones you didn't touch")

    def invoke(self, context, event):
        if event.shift:
            self.every = True
        return self.execute(context)

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        from . import shape_watch
        f = context.scene.frame_current
        if f < context.scene.frame_start:               # a key before Start: let it through, just say so
            self.report({'WARNING'}, f"Frame {f} is before the Start frame ({context.scene.frame_start}) - "
                        "the character may not show there")
        pegs = core.all_pegs(ob)
        if not self.every:
            def changed(p):
                if core.peg_is_animated(p):
                    return not core.pose_is_animation(p, f)
                rest = p.get(core.REST_KEY)
                now = [v for row in core.basis(p) for v in row]
                return rest is None or any(abs(a - b) > 1e-5 for a, b in zip(rest, now))
            pegs = [p for p in pegs if changed(p)]
            if not pegs:
                self.report({'INFO'}, "Nothing changed on this frame (Shift+click: key every peg)")
        for p in pegs:
            core.key_peg(p)
            shape_watch.rebase_peg(p)
        from . import envelope
        for e in envelope.envelopes(ob):
            if not envelope.is_empty(e):
                envelope.key_current(context, ob, e, force=True)
        if not core.all_pegs(ob):                   # no pegs: Key All keys the drawings here (user 12-11)
            n = _key_drawings(ob, f)
            self.report({'INFO'}, f"Keyed {n} drawing(s) on frame {f}" if n else
                        f"Every part already has a key on frame {f}")
            _redraw_views()
            return {'FINISHED'}
        self.report({'INFO'}, f"Keyed {len(pegs)} pegs on frame {context.scene.frame_current}")
        _redraw_views()
        return {'FINISHED'}


# ================================================================ peg keys shown in the drawing timeline
def _peg_key_frames(ob):
    from .nodes import _fcurves
    act = core.layer_peg(ob.data.layers.active) if ob.data.layers.active else None
    mine, others = set(), set()
    from . import envelope
    act_env = envelope.envelope_of(ob, ob.data.layers.active)
    for e in envelope.envelopes(ob):
        ad = e.data.animation_data
        if ad and ad.action:
            for fc in _fcurves(ad.action):
                for k in fc.keyframe_points:
                    (mine if e == act_env else others).add(round(k.co.x))
    for p in core.all_pegs(ob):
        ad = p.animation_data
        if not ad or not ad.action:
            continue
        for fc in _fcurves(ad.action):
            for k in fc.keyframe_points:
                (mine if p == act else others).add(round(k.co.x))
    return mine, others - mine


def _draw_peg_keys():
    ctx = bpy.context
    sp, region = ctx.space_data, ctx.region
    if sp is None or region is None or sp.type != 'DOPESHEET_EDITOR':
        return
    area = ctx.area
    if not (area.ui_type == 'TIMELINE' or (area.ui_type == 'DOPESHEET' and sp.mode == 'GPENCIL')):
        return
    ob = core.get_character(ctx)
    if ob is None:
        return
    mine, others = _peg_key_frames(ob)
    if not mine and not others:
        return
    scale = ctx.preferences.system.ui_scale
    top = region.height - 24 * scale
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    v2d = region.view2d
    for frames, col in ((others, (1.0, 0.55, 0.15, 0.45)), (mine, (1.0, 0.55, 0.15, 1.0))):
        lines, tris = [], []
        for f in frames:
            x, _ = v2d.view_to_region(f, 0, clip=False)
            if x < -10 or x > region.width + 10:
                continue
            lines += [(x, 0), (x, top)]
            s = 5 * scale
            tris += [(x - s, top), (x + s, top), (x, top - 1.6 * s)]
        if lines:
            sh.uniform_float("color", (col[0], col[1], col[2], col[3] * 0.25))
            batch_for_shader(sh, 'LINES', {"pos": lines}).draw(sh)
            sh.uniform_float("color", col)
            batch_for_shader(sh, 'TRIS', {"pos": tris}).draw(sh)
    gpu.state.blend_set('NONE')


# ================================================================ pivot gizmo
def pivot_peg(context):
    ob = core.get_character(context)
    if ob is None:
        return None, None
    peg = core.selected_peg(context, ob) or core.layer_peg(core.active_layer(ob))
    if peg is None:
        return ob, None
    return ob, peg


_piv = {"base": None, "values": {}, "dragging": False, "want": None}


def _apply_pivot():
    world = _piv.get("want")
    _piv["want"] = None
    if world is not None:
        try:
            ctx = bpy.context
            v = None
            for w in ctx.window_manager.windows:
                for a in w.screen.areas:
                    if a.type == 'VIEW_3D' and (v is None or a.width * a.height > v[1].width * v[1].height):
                        r = next((r for r in a.regions if r.type == 'WINDOW'), None)
                        if r is not None:
                            v = (w, a, r)
            if v is None:
                _set_pivot(ctx, world)
            else:                                   # in the 3D view (snapping needs it)
                with ctx.temp_override(window=v[0], area=v[1], region=v[2]):
                    _set_pivot(bpy.context, world)
        except Exception as e:
            print("Blender Harmony: move pivot:", e)
    return None


def _snap(context, ob, peg, world):
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None or region.type != 'WINDOW':
        return world
    s = core.to_screen(region, rv3d, world)
    if s is None:
        return world
    return core.snap_point(context, ob, peg, region, rv3d, (s.x, s.y), world)


def _set_pivot(context, world):
    ob, peg = pivot_peg(context)
    if peg is None:
        return
    n = core.plane_normal(ob)
    o = ob.matrix_world.translation
    world = world - n * (world - o).dot(n)               # stay on the drawing plane
    world = _snap(context, ob, peg, world)
    if (peg.matrix_world.translation - world).length > 1e-7:
        core.move_pivot(context, ob, peg, world)


class BH_GGT_pivot(bpy.types.GizmoGroup):
    bl_idname = "BH_GGT_pivot"
    bl_label = "Harmony Pivot"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        return getattr(context.scene, "bh_pivot_edit", False) and pivot_peg(context)[1] is not None

    def _handlers(self, gz, axis=None):
        key = "ring" if axis is None else id(axis)           # each gizmo keeps its own offset (a vector / a number)

        def get():
            v = _piv["values"].get(key)
            if v is None or not _piv["dragging"]:
                return 0.0 if axis is not None else (0.0, 0.0, 0.0)
            return v

        def set_(value):
            if _piv["base"] is None:
                return
            try:
                if not gz.is_modal:              # Blender sets the value once more after the drag: applied already
                    return
            except ReferenceError:
                return
            _piv["dragging"] = True
            if axis is None:
                v = tuple(value)
                world = _piv["base"] + Vector(v)
            else:
                v = float(value)
                world = _piv["base"] + axis() * v
            _piv["values"][key] = v
            # never move the peg (and re-evaluate the scene) from inside the gizmo: do it right after, in the
            # main loop (moves arriving meanwhile are merged into the last one)
            _piv["want"] = world.copy()
            if not bpy.app.timers.is_registered(_apply_pivot):
                bpy.app.timers.register(_apply_pivot, first_interval=0.0)
        gz.target_set_handler("offset", get=get, set=set_)

    def setup(self, context):
        ring = self.gizmos.new("GIZMO_GT_move_3d")
        ring.draw_style = 'RING_2D'
        ring.draw_options = {'ALIGN_VIEW', 'FILL_SELECT'}
        ring.color = (1.0, 0.45, 0.1)
        ring.color_highlight = (1.0, 0.8, 0.3)
        ring.alpha, ring.alpha_highlight = 0.8, 1.0
        ring.scale_basis = 0.22
        try:
            ring.select_bias = 2.0                 # the ring wins over the arrows at the centre
        except AttributeError:
            pass
        self._handlers(ring)
        self.ring = ring
        self.arrows = []
        for i, col in ((0, (1.0, 0.25, 0.3)), (2, (0.3, 0.5, 1.0))):
            ar = self.gizmos.new("GIZMO_GT_arrow_3d")
            ar.color = col
            ar.color_highlight = (1.0, 0.85, 0.4)
            ar.alpha, ar.alpha_highlight = 0.9, 1.0
            ar.scale_basis = 0.9
            ar.matrix_offset = Matrix.Translation((0.0, 0.0, 0.085))   # starts outside the ring (not over it)

            def axis(i=i):
                ob, peg = pivot_peg(bpy.context)
                m = (peg or ob).matrix_world.to_3x3()
                return (m @ Vector((1, 0, 0) if i == 0 else (0, 0, 1))).normalized()
            self._handlers(ar, axis)
            self.arrows.append((ar, axis))

    def draw_prepare(self, context):
        ob, peg = pivot_peg(context)
        if peg is None:
            return
        busy = self.ring.is_modal or any(a.is_modal for a, _ in self.arrows)
        if busy:
            return
        if _piv["dragging"]:                       # a drag just ended
            if _piv.get("want") is not None and not bpy.app.timers.is_registered(_apply_pivot):
                bpy.app.timers.register(_apply_pivot, first_interval=0.0)     # (never from inside a draw)
            _piv["dragging"] = False
            _piv["values"] = {}
            bpy.app.timers.register(_undo_push, first_interval=0.0)
        p = peg.matrix_world.translation.copy()
        _piv["base"] = p
        self.ring.matrix_basis = Matrix.Translation(p)
        for ar, axis in self.arrows:
            z = axis()
            rot = Vector((0, 0, 1)).rotation_difference(z).to_matrix().to_4x4()
            ar.matrix_basis = Matrix.Translation(p) @ rot


def _undo_push():
    try:
        bpy.ops.ed.undo_push(message="Move Pivot")
    except Exception:
        pass
    return None


def set_pivot_edit(context, on):
    sc = context.scene
    sc.bh_pivot_edit = on
    from .ops import set_view_gizmos
    from .tool import tool_active
    # Blender's own move / rotate / scale gizmo sits on the same spot: off while the pivot is edited
    set_view_gizmos(context, (not on) and context.mode == 'OBJECT' and tool_active(context))
    for a in context.screen.areas:
        if a.type == 'VIEW_3D':
            a.header_text_set("Move Pivot: drag the orange ring (or an arrow) · snaps to the box dots · "
                              "click Move Pivot again when done" if on else None)


class BH_OT_pivot_edit(bpy.types.Operator):
    bl_idname = "bh.pivot_edit"
    bl_label = "Move Pivot"
    bl_description = ("Show a gizmo on the selected part's pivot: drag the ring (or an arrow) to move the pivot. "
                      "Click again when done")

    def execute(self, context):
        ob, peg = pivot_peg(context)
        if not context.scene.bh_pivot_edit:
            if peg is None:
                self.report({'WARNING'}, "Select a part with a peg (+ Peg) first")
                return {'CANCELLED'}
            set_pivot_edit(context, True)
        else:
            set_pivot_edit(context, False)
        return {'FINISHED'}


# ================================================================ show / hide points (Ctrl+Shift+C, like Moho)
def apply_points(context=None):
    context = context or bpy.context
    hide = bool(getattr(context.scene, "bh_hide_points", False))
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type != 'VIEW_3D':
                continue
            ov = a.spaces.active.overlay
            try:
                ov.vertex_opacity = 0.0 if hide else 1.0
                ov.display_handle = 'NONE' if hide else 'SELECTED'
            except (AttributeError, TypeError):
                pass
            a.tag_redraw()


class BH_OT_toggle_points(bpy.types.Operator):
    bl_idname = "bh.toggle_points"
    bl_label = "Show / Hide Points"
    bl_description = "Hide the points and handles of the shapes to see the drawing clean (Ctrl+Shift+C)"

    def execute(self, context):
        sc = context.scene
        sc.bh_hide_points = not sc.bh_hide_points
        apply_points(context)
        self.report({'INFO'}, "Points hidden" if sc.bh_hide_points else "Points shown")
        return {'FINISHED'}


# ================================================================ onion skin (off by default)
def apply_onion(context=None, strong=False):
    """Onion on / off: every part of the character and the 3D views of EVERY room (a room opened later used
    to keep its onion overlay off - the onion was invisible there)"""
    context = context or bpy.context
    on = bool(getattr(context.scene, "bh_onion", False))
    ob = core.get_character(context)
    if ob is not None:
        aux = core.aux_layer_names(ob)
        for L in ob.data.layers:
            want = on and L.name not in aux
            if L.use_onion_skinning != want:
                L.use_onion_skinning = want
        if on and strong:                               # visible ghosts: red before, green after, stronger
            gp = ob.data
            try:
                if gp.onion_factor < 0.7:
                    gp.onion_factor = 0.75
                gp.before_color = (1.0, 0.25, 0.25)
                gp.after_color = (0.2, 0.85, 0.35)
            except (AttributeError, TypeError):
                pass
    for scr in bpy.data.screens:
        for a in scr.areas:
            if a.type == 'VIEW_3D':
                for sp in a.spaces:
                    if sp.type == 'VIEW_3D':
                        try:
                            if sp.overlay.use_gpencil_onion_skin != on:
                                sp.overlay.use_gpencil_onion_skin = on
                        except AttributeError:
                            pass
                a.tag_redraw()


def keep_onion(context):
    """(watcher) onion on: parts added later (duplicates, splits, Blender's own Add) get it too"""
    if not getattr(context.scene, "bh_onion", False):
        return
    ob = core.get_character(context)
    if ob is None:
        return
    aux = core.aux_layer_names(ob)
    off_view = any(sp.type == 'VIEW_3D' and not sp.overlay.use_gpencil_onion_skin
                   for w in context.window_manager.windows for a in w.screen.areas if a.type == 'VIEW_3D'
                   for sp in a.spaces)
    if off_view or any(not L.use_onion_skinning and L.name not in aux for L in ob.data.layers):
        apply_onion(context)


class BH_OT_toggle_onion(bpy.types.Operator):
    bl_idname = "bh.toggle_onion"
    bl_label = "Onion Skin"
    bl_description = "Onion skin on / off for every part of the character (off by default)"

    def execute(self, context):
        sc = context.scene
        sc.bh_onion = not sc.bh_onion
        apply_onion(context, strong=True)
        return {'FINISHED'}


# ================================================================ timeline header
def draw_header_extra(layout, context):
    sc = context.scene
    r = layout.row(align=True)
    r.prop(sc, "bh_lighttable", text="Light Table", icon='OUTLINER_OB_LIGHT' if sc.bh_lighttable else 'LIGHT')
    r.popover(panel="BH_PT_light_table", text="")
    layout.operator("bh.key_all", text="Key All", icon='DECORATE_KEYFRAME')


_handles = []


def register_props():
    S = bpy.types.Scene
    S.bh_lighttable = bpy.props.BoolProperty(
        name="Light Table", default=False, update=_lt_update,
        description="Fade the parts you are not working on")
    S.bh_lighttable_opacity = bpy.props.FloatProperty(
        name="Other Parts", default=0.25, min=0.0, max=1.0, subtype='FACTOR', update=_lt_update,
        description="How visible the other parts stay while the Light Table is on")
    S.bh_pivot_edit = bpy.props.BoolProperty(default=False)
    S.bh_hide_points = bpy.props.BoolProperty(default=False)
    S.bh_onion = bpy.props.BoolProperty(default=False)


def unregister_props():
    for p in ("bh_lighttable", "bh_lighttable_opacity", "bh_pivot_edit", "bh_hide_points", "bh_onion"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)


classes = (BH_OT_pick_part_flash, BH_PT_light_table, BH_OT_key_all, BH_OT_paste_points, BH_GGT_pivot, BH_OT_pivot_edit,
           BH_OT_toggle_points, BH_OT_toggle_onion)


def register():
    register_props()
    _handles.append((bpy.types.SpaceDopeSheetEditor,
                     bpy.types.SpaceDopeSheetEditor.draw_handler_add(_draw_peg_keys, (), 'WINDOW', 'POST_PIXEL')))
    _handles.append((bpy.types.SpaceView3D,
                     bpy.types.SpaceView3D.draw_handler_add(_draw_flash_label, (), 'WINDOW', 'POST_PIXEL')))


def unregister():
    for space, h in _handles:
        try:
            space.draw_handler_remove(h, 'WINDOW')
        except Exception:
            pass
    _handles.clear()
    if _flash["layer"] is not None:
        _flash_stop()
    if bpy.app.timers.is_registered(_flash_tick):
        bpy.app.timers.unregister(_flash_tick)
    unregister_props()
