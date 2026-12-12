"""Operators: rigging (pegs, hierarchy, rest) and the Animate drag."""
import math
import bpy
import numpy as np
from mathutils import Matrix, Vector
from . import core


def _view3d(context):
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None or region.type != 'WINDOW':
        return None, None
    return region, rv3d


def select_part(context, ob, layer):
    """Make `layer` the selected part: active layer + its peg selected (so the timeline shows its keys)."""
    context.scene["bh_peg_pick"] = False
    if layer is not None:
        ob.data.layers.active = layer
    peg = core.layer_peg(layer) if layer else None
    _mark_selected(context, ob, layer, peg)


def select_peg(context, ob, peg):
    """Select a peg directly (also a group peg with no drawing of its own)."""
    users = core.peg_users(ob, peg)
    if users:
        ob.data.layers.active = users[-1]
    _mark_selected(context, ob, ob.data.layers.active, peg)
    context.scene["bh_peg_pick"] = True


def _mark_selected(context, ob, layer, peg, keep_extra=False):
    sc = context.scene
    if not keep_extra and sc.get("bh_sel_pegs"):
        core.set_extra_pegs(context, [])         # a plain pick = one peg again
    sc.bh_part_selected = layer is not None or peg is not None
    sc[core.SEL_PEG] = peg.name if peg else ""
    sc[core.SEL_LAYER] = ob.data.layers.active.name if ob.data.layers.active else ""
    for o in context.view_layer.objects:
        if core.is_peg(o):
            o.select_set(False)
    if peg:
        try:
            peg.select_set(True)
        except RuntimeError:
            pass
    from .tool import tool_active
    if context.mode == 'OBJECT' and tool_active(context):
        # Animate: only the peg is SELECTED (Blender's move / rotate / scale gizmo sits on it) but the
        # character stays the ACTIVE object, so Blender's mode menu and Tab still go to Draw / Edit
        try:
            ob.select_set(False)
            if context.view_layer.objects.active != ob:
                context.view_layer.objects.active = ob
        except (RuntimeError, AttributeError):
            pass
        if peg is not None:                      # (Blender's own click-select runs after our pick: say it again)
            name, oname = peg.name, ob.name
            for dt in (0.02, 0.15):
                bpy.app.timers.register(lambda n=name, o=oname: _only_peg_selected(n, o), first_interval=dt)
    apply_autolock(context, ob)


def _only_peg_selected(peg_name, ob_name):
    ctx = bpy.context
    try:
        if ctx.mode != 'OBJECT' or ctx.scene.get(core.SEL_PEG, "") != peg_name:
            return None
        ob, peg = bpy.data.objects.get(ob_name), bpy.data.objects.get(peg_name)
        if ob is None or peg is None:
            return None
        vl = ctx.view_layer
        keep = {peg} | set(core.extra_pegs(ctx, ob))
        for o in vl.objects:
            if o.select_get() and o not in keep:
                o.select_set(False)
        for o in keep:
            if not o.select_get():
                o.select_set(True)
        if not peg.select_get():
            peg.select_set(True)
        if vl.objects.active != ob:
            vl.objects.active = ob
    except (RuntimeError, AttributeError, ReferenceError):
        pass
    return None


_GIZMO_ATTRS = ("show_gizmo_object_translate", "show_gizmo_object_rotate", "show_gizmo_object_scale")


def set_view_gizmos(context, on, screen=None):
    for area in (screen or context.screen).areas:
        if area.type != 'VIEW_3D':
            continue
        sp = area.spaces.active
        for attr in _GIZMO_ATTRS:
            try:
                setattr(sp, attr, on)
            except (AttributeError, TypeError):
                pass
        if on:
            sp.show_gizmo = True
        area.tag_redraw()


def animate_setup(context, screen=None):
    """Animate: gizmo on the selected peg (peg's own axes), Blender's auto-key follows our Auto Key."""
    sc = context.scene
    set_view_gizmos(context, not getattr(sc, "bh_pivot_edit", False), screen)   # (Move Pivot has its own gizmo)
    slot = sc.transform_orientation_slots[0]
    if slot.type != 'LOCAL':
        sc["bh_prev_orient"] = slot.type
        slot.type = 'LOCAL'


def animate_teardown(context, screen=None):
    sc = context.scene
    set_view_gizmos(context, False, screen)
    prev = sc.get("bh_prev_orient")
    if prev:
        try:
            sc.transform_orientation_slots[0].type = prev
        except TypeError:
            pass
        del sc["bh_prev_orient"]


def apply_autolock(context, ob):
    """Auto Lock: while drawing / editing shapes only the selected part can be touched."""
    sc = context.scene
    if not sc.bh_autolock or context.mode not in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'}:
        return
    act = ob.data.layers.active
    from . import masks
    from . import reference
    twins = set(masks.split_map(ob).values()) | reference.ref_layer_names(ob)
    for L in ob.data.layers:
        want = (L != act and not L.select) or L.name in twins
        if L.lock != want:
            L.lock = want


def unlock_all(ob):
    from . import masks
    from . import reference
    twins = set(masks.split_map(ob).values()) | reference.ref_layer_names(ob)
    for L in ob.data.layers:
        if L.lock and L.name not in twins:
            L.lock = False


# ---------------------------------------------------------------- timeline <-> dope sheet
_bottom_prev = {}     # area pointer -> what the bottom editor showed before Animate


def _dope_space(area):
    return next((sp for sp in area.spaces if sp.type == 'DOPESHEET_EDITOR'), None)


TWIN_FILTER = " · Lines"


def hide_twin_rows(context):
    """Timeline / Dope Sheet: a part's lines twin follows its part by itself, so its row is hidden (like Toon Boom:
    line and colour art are one drawing). Done with the channel name filter, inverted; a search the user typed
    is left alone. Deformer rows stay (their keys are moved there)."""
    from . import masks
    ob = core.get_character(context)
    want = bool(ob is not None and masks.split_map(ob))
    for w in context.window_manager.windows:
        for area in w.screen.areas:
            if area.type != 'DOPESHEET_EDITOR':
                continue
            for sp in area.spaces:
                if sp.type != 'DOPESHEET_EDITOR':
                    continue
                ds = sp.dopesheet
                if want and ds.filter_text in ("", TWIN_FILTER):
                    if ds.filter_text != TWIN_FILTER or not ds.use_filter_invert:
                        ds.filter_text = TWIN_FILTER
                        ds.use_filter_invert = True
                        area.tag_redraw()
                elif not want and ds.filter_text == TWIN_FILTER:
                    ds.filter_text = ""
                    ds.use_filter_invert = False
                    area.tag_redraw()


def bottom_to_dopesheet(context, screen=None):
    """Animate: the Timeline / Grease Pencil sheet becomes a Dope Sheet with every peg's keys."""
    col = bpy.data.collections.get(core.PEG_COLLECTION)
    for area in (screen or context.screen).areas:
        if area.type != 'DOPESHEET_EDITOR' or area.ui_type not in {'TIMELINE', 'DOPESHEET'}:
            continue
        sp = _dope_space(area)
        if sp is None:
            continue
        key = area.as_pointer()
        if key not in _bottom_prev:
            ds = sp.dopesheet
            _bottom_prev[key] = (area.ui_type, sp.mode, ds.filter_collection, ds.show_only_selected)
        if area.ui_type != 'DOPESHEET':
            area.ui_type = 'DOPESHEET'
        sp = _dope_space(area)
        if sp.mode != 'DOPESHEET':
            sp.mode = 'DOPESHEET'
        ds = sp.dopesheet
        ds.show_only_selected = False
        ds.filter_collection = col
        try:
            ds.show_hidden = True                      # envelopes are hidden curves: show their keys too
        except AttributeError:
            pass
        ds.show_summary = True
        area.tag_redraw()


def bottom_to_timeline(context, screen=None):
    """Draw / Shape: the bottom editor goes back to what it was (Timeline or the Grease Pencil sheet
    with the layers). Without a memory, a peg-only Dope Sheet becomes the Grease Pencil sheet."""
    col = bpy.data.collections.get(core.PEG_COLLECTION)
    for area in (screen or context.screen).areas:
        if area.type != 'DOPESHEET_EDITOR':
            continue
        key = area.as_pointer()
        prev = _bottom_prev.pop(key, None)
        sp = _dope_space(area)
        if sp is None:
            continue
        if prev is not None:
            ui, mode, filt, only_sel = prev
            if area.ui_type != ui:
                area.ui_type = ui
            sp = _dope_space(area)
            if ui == 'DOPESHEET' and sp.mode != mode:
                sp.mode = mode
            sp.dopesheet.filter_collection = filt
            sp.dopesheet.show_only_selected = only_sel
        elif area.ui_type == 'DOPESHEET' and col is not None and sp.dopesheet.filter_collection == col:
            sp.mode = 'GPENCIL'
            sp.dopesheet.filter_collection = None
        area.tag_redraw()


# ---------------------------------------------------------------- modes
def _end_pivot_edit(context):
    from .envelope_ui import on_mode_change
    on_mode_change(context)                 # editing / testing a deformer ends with a mode button
    if getattr(context.scene, "bh_pivot_edit", False):
        from .canvas_extra import set_pivot_edit
        set_pivot_edit(context, False)


def _next_lines_look(context):
    """Draw = the drawing brush's look, Shape = the contour brush's look"""
    try:
        from . import materials
        materials.update_drawing_colour(context)
    except Exception as e:                      # noqa: BLE001 - never block a mode switch
        print("Blender Harmony: brush look:", e)


class BH_OT_mode_draw(bpy.types.Operator):
    bl_idname = "bh.mode_draw"
    bl_label = "Draw"
    bl_description = "Draw on the selected part's layer"

    def execute(self, context):
        from .canvas_extra import apply_onion
        apply_onion(context)
        _end_pivot_edit(context)
        ob = core.get_character(context)
        if not ob:
            self.report({'WARNING'}, "Pick a Grease Pencil character first")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')
        animate_teardown(context)
        apply_autolock(context, ob)
        bottom_to_timeline(context)
        _next_lines_look(context)
        return {'FINISHED'}


class BH_OT_mode_animate(bpy.types.Operator):
    bl_idname = "bh.mode_animate"
    bl_label = "Animate"
    bl_description = ("Click a part to select its peg, then move / rotate / scale it with the gizmo "
                      "(keys are set for you). Alt+drag: move the pivot")

    def execute(self, context):
        from .canvas_extra import apply_onion
        apply_onion(context)
        _end_pivot_edit(context)
        ob = core.get_character(context)
        if not ob:
            self.report({'WARNING'}, "Pick a Grease Pencil character first")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        context.scene.bh_character = ob
        bpy.ops.wm.tool_set_by_id(name="bh.animate_tool")
        bottom_to_dopesheet(context)
        animate_setup(context)
        peg = core.selected_peg(context, ob)
        _mark_selected(context, ob, ob.data.layers.active if peg else None, peg)
        return {'FINISHED'}



class BH_OT_redraw_part(bpy.types.Operator):
    bl_idname = "bh.redraw_part"
    bl_label = "Redraw This Part"
    bl_description = ("Draw on the picked part right here, while animating (a new nose, a mouth shape...). "
                      "Tab / Esc: back to Animate, same peg")
    bl_options = {'REGISTER', 'UNDO'}
    mode: bpy.props.EnumProperty(items=(
        ('HERE_ON', "From Here On", "A copy to draw over; it holds until the part's next drawing"),
        ('THIS', "This Frame Only", "A copy to draw over on this frame; the next frame shows the old drawing again"),
        ('BLANK', "New Blank Drawing", "An empty drawing from here (until the part's next drawing)")))

    def execute(self, context):
        ob = core.get_character(context)
        L = core.active_layer(ob) if ob is not None else None
        if L is None or L.name in core.aux_layer_names(ob):
            self.report({'INFO'}, "Click a part first")
            return {'CANCELLED'}
        f = context.scene.frame_current
        keys = sorted(fr.frame_number for fr in L.frames)
        src = max((k for k in keys if k <= f), default=None)
        nxt = min((k for k in keys if k > f), default=None)
        was = L.lock
        L.lock = False
        try:
            if self.mode == 'BLANK':
                if f in keys:
                    self.report({'INFO'}, "There is a drawing on this frame already: draw over it, or clear it")
                else:
                    L.frames.new(f)
            elif src is not None and src != f:
                if self.mode == 'THIS' and (nxt is None or nxt > f + 1):
                    L.frames.copy(src, f + 1, instance_drawing=True)     # the old drawing again right after
                L.frames.copy(src, f, instance_drawing=False)            # your own copy to draw on
            elif src is None:
                L.frames.new(f)
        finally:
            L.lock = was
        peg = core.selected_peg(context, ob)
        context.scene["bh_redraw_back"] = peg.name if peg is not None else "-"
        ob.data.layers.active = L
        bpy.ops.bh.mode_draw()
        self.report({'INFO'}, f"Drawing on '{L.name}' · Tab / Esc: back to Animate")
        return {'FINISHED'}


class BH_OT_redraw_back(bpy.types.Operator):
    bl_idname = "bh.redraw_back"
    bl_label = "Back to Animate"
    bl_description = "Back to Animate, with the peg you were on"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(context.scene.get("bh_redraw_back")) and context.mode == 'PAINT_GREASE_PENCIL'

    def execute(self, context):
        name = context.scene.get("bh_redraw_back", "")
        del context.scene["bh_redraw_back"]
        ob = core.get_character(context)
        bpy.ops.bh.mode_animate()
        peg = bpy.data.objects.get(name) if name and name != "-" else None
        if ob is not None and peg is not None and core.is_peg(peg):
            select_peg(context, ob, peg)
        return {'FINISHED'}


class BH_MT_redraw(bpy.types.Menu):
    bl_idname = "BH_MT_redraw"
    bl_label = "Redraw This Part"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'EXEC_DEFAULT'
        lay.operator("bh.redraw_part", text="From Here On", icon='GREASEPENCIL').mode = 'HERE_ON'
        lay.operator("bh.redraw_part", text="This Frame Only", icon='KEYFRAME').mode = 'THIS'
        lay.operator("bh.redraw_part", text="New Blank Drawing", icon='FILE_NEW').mode = 'BLANK'


def stroke_type_for(mat):
    """The material's Line / Fill ticks decide whether shapes get a line, a fill, or both."""
    g = mat.grease_pencil if mat else None
    if g is None:
        return 'BOTH'
    k = mat.get("bh_kind")                      # the material's Type (Stroke / Fill / Stroke + Fill)
    if k in ('STROKE', 'FILL', 'BOTH'):
        return k
    if g.show_fill and g.show_stroke:
        return 'BOTH'
    if g.show_fill:
        return 'FILL'
    return 'STROKE'


def paint_selected(context):
    """Give the selected shapes the active colour + its line/fill setting (5.1+ needs a fill id to fill)."""
    ob = context.active_object
    mat = ob.active_material if ob else None
    if mat is not None:
        bpy.ops.grease_pencil.stroke_material_set()
    try:
        bpy.ops.grease_pencil.set_stroke_type(type=stroke_type_for(mat))
    except (AttributeError, RuntimeError, TypeError):
        pass


def set_pen_size(context):
    """New Pen points get the panel's Width."""
    try:
        tool = context.workspace.tools.from_space_view3d_mode('EDIT_GREASE_PENCIL', create=True)
        tool.operator_properties("grease_pencil.pen").size = context.scene.bh_shape_width
    except Exception:
        pass


def apply_shape_settings(context, width=True, smooth=True):
    """Give the selected shapes the panel's Width and Smoothness."""
    if context.mode != 'EDIT_GREASE_PENCIL':
        return
    sc = context.scene
    try:
        if width:
            bpy.ops.grease_pencil.set_uniform_thickness(thickness=sc.bh_shape_width)
        if smooth:
            bpy.ops.grease_pencil.set_curve_resolution(resolution=sc.bh_shape_smooth)
    except RuntimeError:
        pass

class BH_OT_mode_shape(bpy.types.Operator):
    bl_idname = "bh.mode_shape"
    bl_label = "Shape"
    bl_description = ("Vector shapes with the Pen (like Moho): click to add points, drag for curves, "
                      "then Close Shape to fill it")

    def execute(self, context):
        from .canvas_extra import apply_onion
        apply_onion(context)
        _end_pivot_edit(context)
        ob = core.get_character(context)
        if not ob:
            self.report({'WARNING'}, "Pick a Grease Pencil character first")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.grease_pencil.select_all(action='DESELECT')   # next click starts a new shape
        bpy.ops.wm.tool_set_by_id(name="builtin.pen")
        animate_teardown(context)
        show_edit_gizmo(context, False)
        set_pen_size(context)
        apply_autolock(context, ob)
        bottom_to_timeline(context)
        from . import shape_watch
        shape_watch.set_point_select(context)
        shape_watch.reset()
        _next_lines_look(context)
        return {'FINISHED'}


SELECT_TOOLS = ("builtin.select_box", "builtin.select_lasso", "builtin.select_circle", "builtin.select")


def remembered_select_tool(context):
    t = context.scene.get("bh_select_tool", "builtin.select_box")
    return t if t in SELECT_TOOLS else "builtin.select_box"


class BH_OT_shape_tool(bpy.types.Operator):
    bl_idname = "bh.shape_tool"
    bl_label = "Shape Tool"
    bl_description = ("Pen: draw shapes · Select: edit points and handles (drag them, box / lasso / circle on "
                      "empty space, gizmo for the selection)  ·  Q switches between the two")
    tool: bpy.props.EnumProperty(items=(('PEN', "Pen", ""), ('SELECT', "Select", ""), ('TOGGLE', "Toggle", ""),
                                        ('BOX', "Box", ""), ('LASSO', "Lasso", ""), ('CIRCLE', "Circle", "")),
                                 default='TOGGLE')

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        from .tool import current_tool_id
        cur = current_tool_id(context)
        if cur in SELECT_TOOLS:                    # remember the type the user picked in the toolbar
            context.scene["bh_select_tool"] = cur
        t = self.tool
        if t in {'BOX', 'LASSO', 'CIRCLE'}:
            context.scene["bh_select_tool"] = {"BOX": "builtin.select_box", "LASSO": "builtin.select_lasso",
                                               "CIRCLE": "builtin.select_circle"}[t]
            t = 'SELECT'
        if t == 'TOGGLE':
            t = 'SELECT' if cur == "builtin.pen" else 'PEN'
        want = "builtin.pen" if t == 'PEN' else remembered_select_tool(context)
        if cur != want:
            bpy.ops.wm.tool_set_by_id(name=want)
        if want == "builtin.pen":
            show_edit_gizmo(context, False)      # in Select mode the watcher shows it for 2+ points
        return {'FINISHED'}


def show_edit_gizmo(context, on):
    """Select mode: Blender's move / rotate / scale gizmo on the selected points. Pen: hidden."""
    sp = context.space_data
    if sp is None or sp.type != 'VIEW_3D':
        return
    for attr in ("show_gizmo_object_translate", "show_gizmo_object_rotate", "show_gizmo_object_scale"):
        try:
            setattr(sp, attr, on)
        except (AttributeError, TypeError):
            pass


class BH_OT_point_handles(bpy.types.Operator):
    bl_idname = "bh.point_handles"
    bl_label = "Point Handles"
    bl_options = {'REGISTER', 'UNDO'}
    mode: bpy.props.EnumProperty(items=(('NONE', "No Handles", ""), ('SMOOTH', "Smooth", "")), default='NONE')

    @classmethod
    def description(cls, context, props):
        return ("The selected points become corners without handles (straight into the next points); easier "
                "for hidden / see-through lines" if props.mode == 'NONE'
                else "The selected points get smooth (automatic) handles again")

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        import numpy as np
        ob = context.active_object
        for L in ob.data.layers:                       # handles follow the point selection (a missing handle
            fr = L.current_frame() if not (core.hidden(L) or L.lock) else None    # selection = all of them selected)
            d = fr.drawing if fr else None
            sel = d.attributes.get(".selection") if d is not None else None
            if sel is None or sel.domain != 'POINT':
                continue
            v = np.zeros(len(sel.data), bool)
            sel.data.foreach_get("value", v)
            for nm in (".selection_handle_left", ".selection_handle_right"):
                a = d.attributes.get(nm) or d.attributes.new(nm, 'BOOLEAN', 'POINT')
                a.data.foreach_set("value", v)
        try:
            bpy.ops.grease_pencil.set_handle_type(type='VECTOR' if self.mode == 'NONE' else 'AUTO')
        except RuntimeError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        context.active_object.data.update_tag()
        return {'FINISHED'}


class BH_OT_new_shape(bpy.types.Operator):
    bl_idname = "bh.new_shape"
    bl_label = "New Shape"
    bl_description = "Start a new shape (the next click doesn't continue the selected one)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        bpy.ops.grease_pencil.select_all(action='DESELECT')
        return {'FINISHED'}


class BH_OT_close_shape(bpy.types.Operator):
    bl_idname = "bh.close_shape"
    bl_label = "Close Shape"
    bl_description = "Close the selected shape and fill it with the current colour, then get ready for the next one"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        bpy.ops.grease_pencil.cyclical_set(type='CLOSE')
        paint_selected(context)        # like Moho: closing a shape paints it with the current colour
        apply_shape_settings(context, width=False)
        bpy.ops.grease_pencil.select_all(action='DESELECT')
        return {'FINISHED'}


def _editable_drawings(ob):
    out = []
    for L in ob.data.layers:
        if core.hidden(L) or L.lock:
            continue
        fr = L.current_frame()
        if fr and fr.drawing:
            out.append(fr.drawing)
    return out


def selected_radii(ob):
    """[(drawing, index_array, radius_array)] for selected points of the visible frames."""
    import numpy as np
    res = []
    for d in _editable_drawings(ob):
        sel = d.attributes.get(".selection")
        n = len(d.attributes["position"].data)
        if sel is None or n == 0:
            continue
        mask = np.zeros(n, dtype=bool)
        if sel.domain == 'POINT':
            sel.data.foreach_get("value", mask)
        else:                                   # stroke selection -> all its points
            cm = np.zeros(len(sel.data), dtype=bool)
            sel.data.foreach_get("value", cm)
            for ci, st in enumerate(d.strokes):
                if cm[ci]:
                    mask[st.points[0].index:st.points[0].index + len(st.points)] = True
        if not mask.any():
            continue
        ra = d.attributes.get("radius") or d.attributes.new("radius", 'FLOAT', 'POINT')
        r = np.zeros(n, dtype=np.float32)
        ra.data.foreach_get("value", r)
        res.append((d, mask, r))
    return res


def set_radii(ob, saved, factor):
    for d, mask, r in saved:
        new = r.copy()
        new[mask] = r[mask] * factor
        d.attributes["radius"].data.foreach_set("value", new)
    ob.data.update_tag()


class BH_OT_width_drag(bpy.types.Operator):
    bl_idname = "bh.width_drag"
    bl_label = "Width"
    bl_description = "Hold W and move the mouse left/right to make the selected lines thinner/thicker"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        self.ob = context.active_object
        self.saved = selected_radii(self.ob)
        self.start_x = event.mouse_x
        self.start_width = context.scene.bh_shape_width
        self.factor = 1.0
        context.window.cursor_modal_set('SCROLL_X')
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        what = "selected lines" if self.saved else "new lines (nothing selected)"
        txt = f"Width ×{self.factor:.2f}  ({what})   ← thinner · thicker →   let go of W to apply · Esc cancel"
        context.area.header_text_set(txt)

    def _finish(self, context):
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.factor = max(0.02, 2 ** ((event.mouse_x - self.start_x) / 150.0))
            if self.saved:
                set_radii(self.ob, self.saved, self.factor)
            else:
                context.scene.bh_shape_width = self.start_width * self.factor
            self._header(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if (event.type == 'W' and event.value == 'RELEASE') or (event.type == 'LEFTMOUSE' and event.value == 'PRESS'):
            self._finish(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if self.saved:
                set_radii(self.ob, self.saved, 1.0)
            else:
                context.scene.bh_shape_width = self.start_width
            self._finish(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_select_shape(bpy.types.Operator):
    bl_idname = "bh.select_shape"
    bl_label = "Select Whole Shape"
    bl_description = "Shift + double-click a point: select the whole shape it belongs to"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        loc = (event.mouse_region_x, event.mouse_region_y)
        ob = core.get_character(context)
        region, rv3d = _view3d(context)
        if ob and region:                       # first switch part (Auto Lock would block the click)
            L = core.pick_layer(context, ob, region, rv3d, loc)
            if L is not None:
                select_part(context, ob, L)
        try:
            bpy.ops.view3d.select(extend=True, location=loc)
        except RuntimeError:
            pass
        bpy.ops.grease_pencil.select_linked()
        return {'FINISHED'}


class BH_OT_pen_new_shape(bpy.types.Operator):
    bl_idname = "bh.pen_new_shape"
    bl_label = "Pen: New Shape Here"
    bl_description = "Ctrl+Shift+click: always start a new shape, even on top of another shape's line or points"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        # clear the selection, then let the same click go on to the Pen (next keymap item),
        # which now starts a fresh shape instead of grabbing what is under the mouse
        bpy.ops.grease_pencil.select_all(action='DESELECT')
        set_pen_size(context)
        return {'PASS_THROUGH'}


class BH_OT_new_part(bpy.types.Operator):
    bl_idname = "bh.new_part"
    bl_label = "New Part"
    bl_description = "Add a new part (a layer to draw on) above the selected part  ·  Ctrl+N in Draw / Shape"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(default="")

    def invoke(self, context, event):
        # (12-12: typing a name right after New Part used to fall into Blender's own F3 search instead of
        # renaming anything - a name field, focused immediately, is what the user is actually reaching for)
        if not self.name:
            ob = core.get_character(context)
            if ob is None:
                self.report({'WARNING'}, "Pick a character first")
                return {'CANCELLED'}
            self.name = next_part_name(ob.data)
        return context.window_manager.invoke_props_dialog(self, title="New Part", confirm_text="Create")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            self.report({'WARNING'}, "Pick a character first")
            return {'CANCELLED'}
        L = new_part(context, ob, self.name or None)
        self.report({'INFO'}, f"New part '{L.name}'")
        return {'FINISHED'}


def next_part_name(gp):
    i = 1
    while gp.layers.get(f"Part {i}"):
        i += 1
    return f"Part {i}"


def new_part(context, ob, name=None, with_peg=False):
    """New layer right above the active part, with a frame to draw on.
    No peg by default (pegs are added separately with + Peg / Peg All Parts)."""
    gp = ob.data
    act = gp.layers.active
    if not name:
        name = next_part_name(gp)
    L = gp.layers.new(name, set_active=True)
    L.use_onion_skinning = bool(getattr(context.scene, "bh_onion", False))
    if act is not None:                         # right above `act`, in act's folder
        from .masks import split_map
        from .htimeline import place_above
        anchor = gp.layers.get(split_map(ob).get(act.name, "")) or act     # (above its lines twin too)
        place_above(gp, L, anchor)
    L.frames.new(context.scene.frame_current)
    made_peg = None
    try:
        from .htimeline import nest_new_layer
        made_peg = nest_new_layer(context, ob, L, act)  # where you stand: folder / peg / under the part's peg
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: new layer:", e)
    if with_peg and made_peg is None and core.layer_peg(L) is None:
        peg = core.create_peg(context, ob, L, ob.matrix_world.translation.copy())
        act_peg = core.layer_peg(act) if act else None
        if act_peg is not None and core.is_peg(act_peg.parent):
            core.set_peg_parent(context, peg, act_peg.parent)
    select_part(context, ob, L)
    return L


def copy_layer_data(gp, S, name):
    """a new layer `name` with S's settings and every drawing frame (frames sharing a drawing - linked loop
    repeats - share it in the copy too). Not placed, not parented."""
    from . import curvedata as cd
    N = gp.layers.new(name, set_active=False)
    for attr in ("opacity", "blend_mode", "use_lights", "use_onion_skinning", "use_masks", "tint_color",
                 "tint_factor", "translation", "rotation", "scale", "hide", "lock", "channel_color"):
        try:
            setattr(N, attr, getattr(S, attr))
        except Exception:                   # noqa: BLE001 - not every layer setting exists in every version
            pass
    lock = N.lock
    N.lock = False
    first = {}
    for f in S.frames:
        ptr = f.drawing.as_pointer() if f.drawing is not None else None
        if ptr is not None and ptr in first:
            N.frames.copy(first[ptr], f.frame_number, instance_drawing=True)
            g = next(x for x in N.frames if x.frame_number == f.frame_number)
        else:
            g = N.frames.new(f.frame_number)
            if f.drawing is not None:
                cd.write(g.drawing, cd.read(f.drawing))
            if ptr is not None:
                first[ptr] = f.frame_number
        try:
            g.keyframe_type = f.keyframe_type
        except Exception:                   # noqa: BLE001
            pass
    N.lock = lock
    return N


def same_peg_relation(X, S, peg):
    """X hangs on `peg` the way S hangs on its peg, on EVERY frame: parent_inverse @ local stays equal
    (worked out from the matrices, so it doesn't matter where the pegs are right now)"""
    from mathutils import Matrix
    local_s = Matrix.LocRotScale(S.translation, S.rotation, S.scale)
    X.parent = peg
    want = S.matrix_parent_inverse @ local_s
    local_x = X.matrix_parent_inverse.inverted() @ want
    t, r, s_ = local_x.decompose()
    X.translation, X.rotation, X.scale = t, r.to_euler('XYZ'), s_


def _rename_split(old, new):
    """(common prefix, old token, common suffix, new token) - what changed between `old` and `new`."""
    import os
    for suf in (" group", " Group"):                 # 'Feye group' -> 'Beye': the parts change F -> B
        old = old[:-len(suf)] if old.endswith(suf) else old
        new = new[:-len(suf)] if new.endswith(suf) else new
    a = os.path.commonprefix([old, new])
    b = os.path.commonprefix([old[::-1], new[::-1]])[::-1]
    room = min(len(old), len(new)) - len(a)
    if len(b) > room:
        b = b[len(b) - room:] if room > 0 else ""
    return a, old[len(a):len(old) - len(b)], b, new[len(a):len(new) - len(b)]


def rename_tokens(old, new):
    """what changed between `old` and `new` (at the start / end / middle) -> (old token, new token)."""
    _a, oc, _b, nc = _rename_split(old, new)
    return oc, nc


def rename_rule(old, new):
    """'Feye' -> 'Beye' gives a rule for the parts: 'Fpupil' -> 'Bpupil' (what changed at the start / end /
    middle of the folder's name changes the same way in the parts' names) -> fn(name) -> new name or None"""
    a, oc, b, nc = _rename_split(old, new)
    if not oc:
        return None

    def f(name):
        if not a and name.startswith(oc):
            return nc + name[len(oc):]
        if not b and name.endswith(oc):
            return name[:len(name) - len(oc)] + nc
        if a and b and oc in name:
            return name.replace(oc, nc, 1)
        return None
    return f


def copy_deformer(context, ob, e, lmap, pmap_obj):
    """a copy of deformer `e` on the copied parts (lmap: old -> new layer names), on the copied peg when its
    peg was copied, with its mesh, Puppet / Bones handles and every key. -> the new deformer or None"""
    from . import envelope as env, curvedata as cd
    names = [lmap[n] for n in env.env_layers(e) if n in lmap]
    DL = env.layer_of(ob, e)
    if not names or DL is None or env.is_empty(e):
        return None
    gp = ob.data
    peg = core.layer_peg(DL)
    e2 = env.new_deformer(context, ob, names[0], peg=pmap_obj.get(peg, peg), below=gp.layers[names[0]])
    DL2 = env.layer_of(ob, e2)
    if DL2 is not None and DL.parent is not None:
        same_peg_relation(DL2, DL, pmap_obj.get(DL.parent, DL.parent))
    env.set_targets(ob, e2, names)
    env.set_mesh(ob, e2, env.rest_array(e), env.loops_of(e), env.tris(e), env.rest_bends(e))
    for k in ("bh_drive", "bh_handles", "bh_parents", "bh_stretch", "bh_stiffness", "bh_soft", "bh_width",
              "bh_bendcols", "bh_blend", "bh_nospin", "bh_ride", "bh_reach", "bh_geo"):
        if k in e:
            e2[k] = e[k]
    if DL2 is None or len(DL.frames) < 1:                # (its edge bends: with the keys below, or as they are)
        env.set_bends(e2, *env.bends(e))
    if DL2 is not None:                               # every key = every frame of its layer
        lock = DL2.lock
        DL2.lock = False
        for f in list(DL2.frames):
            DL2.frames.remove(f.frame_number)
        for f in DL.frames:
            g = DL2.frames.new(f.frame_number)
            if f.drawing is not None:
                cd.write(g.drawing, cd.read(f.drawing))
        DL2.lock = lock
        env.rebuild_keys(ob, e2, force=True)
    env.ensure_modifier(ob, e2)
    return e2


def _mirror_matrix(ob, cx):
    """world reflection left <-> right (the character's own X) about the vertical line through world x = cx"""
    from mathutils import Matrix
    xa = (ob.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
    n = Matrix(((xa.x * xa.x, xa.x * xa.y, xa.x * xa.z),
                (xa.y * xa.x, xa.y * xa.y, xa.y * xa.z),
                (xa.z * xa.x, xa.z * xa.y, xa.z * xa.z)))
    Rf = (Matrix.Identity(3) - 2 * n).to_4x4()
    c = ob.matrix_world.translation.copy()
    c += xa * (cx - c.dot(xa))                           # a point on the mirror line
    return Matrix.Translation(c) @ Rf @ Matrix.Translation(-c)


def _mirror_points(d, R):
    """a drawing's points (and handles) through R (affine 4x4, in the drawing's own space)"""
    Ra = np.array(R)
    for att in ("position", "handle_left", "handle_right"):
        a = d.attributes.get(att)
        if a is None or not len(a.data):
            continue
        P = np.zeros(len(a.data) * 3, np.float32)
        a.data.foreach_get("vector", P)
        P = P.reshape(-1, 3) @ Ra[:3, :3].T + Ra[:3, 3]
        a.data.foreach_set("vector", P.astype(np.float32).ravel())
    if hasattr(d, "tag_positions_changed"):
        d.tag_positions_changed()


def mirror_rig(context, ob, layer_names, pegs, cx):
    """FLIP: mirror these parts left <-> right about world x = cx - the drawings themselves, their pegs (with
    every key, exact between keys too) and their deformers; no negative scale anywhere.
    Inside the mirrored subtree every local space is mirrored by F (its own X): a peg's keys become F B F
    (X position and turn change sign, channel by channel), every point x becomes F x. At the top, the mirror
    M (world) goes into the parent inverse: O Pinv' = M O Pinv F, so world = M world on every frame."""
    from mathutils import Matrix, Euler
    from . import envelope as env
    gp = ob.data
    M = _mirror_matrix(ob, cx)
    F = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))
    pset = set(pegs)
    SIGN = {"location": (-1, 1, 1), "rotation_euler": (1, -1, -1), "scale": (1, 1, 1)}
    context.view_layer.update()

    def owner_world(x):
        return x.parent.matrix_world.copy() if x.parent is not None else None

    def remap_keys(P, g):
        """every key of P's location / rotation / scale through g(basis matrix) (channel-wise)"""
        fcs = [c for c in core.anim_fcurves(P) if c.data_path in SIGN]
        frames = sorted({int(round(kp.co.x)) for fc in fcs for kp in fc.keyframe_points})
        new = {}
        for f in frames:
            def ev(path, i, dflt, f=f):
                fc = next((c for c in fcs if c.data_path == path and c.array_index == i), None)
                return fc.evaluate(f) if fc is not None else dflt
            loc = Vector([ev("location", i, P.location[i]) for i in range(3)])
            rot = Euler([ev("rotation_euler", i, P.rotation_euler[i]) for i in range(3)], 'XYZ')
            scl = Vector([ev("scale", i, P.scale[i]) for i in range(3)])
            t, q, sc_ = g(Matrix.LocRotScale(loc, rot, scl)).decompose()
            new[f] = {"location": t, "rotation_euler": q.to_euler('XYZ', rot), "scale": sc_}
        for fc in fcs:
            sg = SIGN[fc.data_path][fc.array_index]
            for kp in fc.keyframe_points:
                f = int(round(kp.co.x))
                v = new[f][fc.data_path][fc.array_index]
                hl, hr = kp.handle_left.y - kp.co.y, kp.handle_right.y - kp.co.y
                kp.co.y = v
                kp.handle_left.y = v + sg * hl
                kp.handle_right.y = v + sg * hr
            fc.update()
        if frames:                                   # channels without keys: their (constant) new value
            have = {(fc.data_path, fc.array_index) for fc in fcs}
            first = new[frames[0]]
            for path in SIGN:
                vec = getattr(P, path)
                for i in range(3):
                    if (path, i) not in have:
                        vec[i] = first[path][i]
        return bool(frames)

    for P in pegs:
        top = not (core.is_peg(P.parent) and P.parent in pset)
        if top and P.parent is not None:
            O = owner_world(P)
            P.matrix_parent_inverse = O.inverted() @ M @ O @ P.matrix_parent_inverse @ F
            g = lambda B: F @ B @ F                       # noqa: E731
        elif top:
            g = lambda B: M @ B @ F                       # noqa: E731  (no parent: the basis is the world)
        else:
            P.matrix_parent_inverse = F @ P.matrix_parent_inverse @ F
            g = lambda B: F @ B @ F                       # noqa: E731
        keyed = remap_keys(P, g)
        if not keyed:
            t, q, sc_ = g(core.basis(P)).decompose()
            P.location, P.rotation_euler, P.scale = t, q.to_euler('XYZ', P.rotation_euler), sc_
        if core.REST_KEY in P:
            r = P[core.REST_KEY]
            B0 = Matrix([r[0:4], r[4:8], r[8:12], r[12:16]])
            P[core.REST_KEY] = [v for row in g(B0) for v in row]
    # layers (and the deformers' own layers): their transform and every drawing (each shared drawing once)
    names = list(layer_names)
    envs = [e for e in env.envelopes(ob) if set(env.env_layers(e)) & set(names)]
    for e in envs:
        DL = env.layer_of(ob, e)
        if DL is not None and DL.name not in names:
            names.append(DL.name)
    done = set()
    for n in names:
        L = gp.layers.get(n)
        if L is None:
            continue
        lock = L.lock
        L.lock = False
        inside = core.is_peg(L.parent) and L.parent in pset
        if L.parent is not None:
            Pi = L.matrix_parent_inverse
            rel = Pi @ L.matrix_local
            if inside:
                rel2 = F @ rel @ F
            else:
                O = L.parent.matrix_world
                rel2 = O.inverted() @ M @ O @ rel @ F
            loc_new = Pi.inverted() @ rel2
        else:
            W0 = ob.matrix_world
            loc_new = W0.inverted() @ M @ W0 @ L.matrix_local @ F
        t, q, sc_ = loc_new.decompose()
        L.translation, L.rotation, L.scale = t, q.to_euler('XYZ'), sc_
        for fr in L.frames:
            d = fr.drawing
            if d is None or d.as_pointer() in done:
                continue
            done.add(d.as_pointer())
            _mirror_points(d, F)
        L.lock = lock
    for e in envs:                                       # their cache curve: rest / live in the layer's space
        for sp in e.data.splines:
            for bp in sp.bezier_points:
                bp.co = F @ bp.co
                bp.handle_left = F @ bp.handle_left
                bp.handle_right = F @ bp.handle_right
        # (12-05) the edge bends keyed on its drawings: mirrored too. A Puppet pin's handle rests along +X on both
        # sides, so its turn mirrors as (x, -z) instead
        Bm = np.diag([-1.0, 1.0, 1.0])
        RL_, RR_ = env.rest_bends(e)                     # (the rest outline's own bends: mirrored too)
        if np.abs(RL_).max(initial=0.0) + np.abs(RR_).max(initial=0.0) > 0:
            env.set_rest_bends(e, RL_ @ Bm.T, RR_ @ Bm.T)
        if env.drive_kind(e) == 'PUPPET':
            Bm = np.diag([1.0, 1.0, -1.0])
            BL, BR = env.bends(e)                        # (rest handles got F above: F then this = (x, -z))
            G = np.diag([-1.0, 1.0, -1.0])
            env.set_bends(e, BL @ G.T, BR @ G.T)
        DL = env.layer_of(ob, e)
        n = env.n_points(e)
        seen = set()
        for fr in (DL.frames if DL is not None else []):
            d = fr.drawing
            if d is None or d.as_pointer() in seen:
                continue
            seen.add(d.as_pointer())
            bl, br = env._bend_attrs(d, n)
            if max(np.abs(bl).max(initial=0.0), np.abs(br).max(initial=0.0)) > 1e-12:
                env._write_bend_attrs(d, bl @ Bm.T, br @ Bm.T)
        env.sync_space(ob, e)
        env.rebuild_keys(ob, e, force=True)
        env.bake(ob, e, force=True)
    context.scene.frame_set(context.scene.frame_current)     # (keyed pegs: show this frame's pose again)
    context.view_layer.update()
    core.refresh_deps(ob)
    ob.data.update_tag()


def folder_private_pegs(ob, layer_names):
    """the pegs only these parts use (and their parents when those serve only them too)"""
    pegs = core.all_pegs(ob)
    names = set(layer_names)
    private = set()
    changed = True
    while changed:
        changed = False
        for p_ in pegs:
            if p_ in private or p_.get("bh_switch"):
                continue
            us = [L.name for L in core.peg_users(ob, p_)]
            kids = [q for q in pegs if q.parent == p_]
            if (us or kids) and all(u in names for u in us) and all(q in private for q in kids):
                private.add(p_)
                changed = True
    return private


def folder_layers(ob, gname):
    """the parts inside folder gname (nested too; no lines twins, deformer rows, helpers)"""
    gp = ob.data
    aux = core.aux_layer_names(ob)

    def inside(x):
        g = x.parent_group
        while g is not None:
            if g.name == gname:
                return True
            g = g.parent_group
        return False
    return [L for L in gp.layers if inside(L) and L.name not in aux]


def folder_top_peg(context, ob, gname, create=True):
    """(alpha, user: "moving a whole folder must move its pegs") the ONE peg that carries everything in the
    folder: its private top peg, or a new folder peg (at the folder's middle) that the folder's top pegs and
    loose parts hang on. Moving / turning it moves the drawings, their pegs and deformers together."""
    from mathutils import Vector
    parts = folder_layers(ob, gname)
    if not parts:
        return None
    from . import masks as _mk
    sm = _mk.split_map(ob)
    names = [L.name for L in parts] + [sm[L.name] for L in parts if L.name in sm]   # (+ their lines twins)
    private = folder_private_pegs(ob, names)
    roots = [p for p in private if p.parent not in private]
    loose = [L for L in parts if core.layer_peg(L) not in private]
    if len(roots) == 1 and not loose:
        return roots[0]
    for p in core.all_pegs(ob):                       # made before
        if p.get("bh_folder_peg") == gname and p in private:
            return p
    if not create:
        return None
    context.view_layer.update()
    pts = [core.points_world(ob, L, context) for L in parts]
    pts = [P for P in pts if len(P)]
    if not pts:
        return None
    allp = np.concatenate(pts)
    mid = Vector(((allp[:, 0].min() + allp[:, 0].max()) / 2, float(allp[:, 1].mean()),
                  (allp[:, 2].min() + allp[:, 2].max()) / 2))
    ups = {p.parent for p in roots if core.is_peg(p.parent)} | \
          {core.layer_peg(L) for L in loose if core.layer_peg(L) is not None}
    up = next(iter(ups)) if len(ups) == 1 else None
    anchor = loose[0] if loose else parts[0]
    own = core.layer_peg(anchor)
    F = core.create_peg(context, ob, anchor, mid)
    F["bh_folder_peg"] = gname
    F.name = f"{ob.name} · {gname} (folder)"
    if up is not None and up != F:
        core.set_peg_parent(context, F, up)
    for p in roots:
        core.set_peg_parent(context, p, F)
    if not loose and own is not None:
        core.attach_layer_to_peg(context, ob, anchor, own)
    for L in loose:
        if core.layer_peg(L) != F and (core.layer_peg(L) is None or core.layer_peg(L) == up):
            core.attach_layer_to_peg(context, ob, L, F)
    core.store_rest(F)
    context.view_layer.update()
    core.refresh_deps(ob)
    return F


class BH_OT_pick_folder(bpy.types.Operator):
    bl_idname = "bh.pick_folder"
    bl_label = "Pick Folder"
    bl_description = ("Pick the whole folder: its top peg (made if the folder has none). Move / turn / scale it "
                      "and everything inside goes along - drawings, pegs, deformers")
    bl_options = {'REGISTER', 'UNDO'}
    folder: bpy.props.StringProperty()

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None or ob.data.layer_groups.get(self.folder) is None:
            return {'CANCELLED'}
        P = folder_top_peg(context, ob, self.folder)
        if P is None:
            self.report({'WARNING'}, "Nothing in that folder")
            return {'CANCELLED'}
        select_peg(context, ob, P)
        self.report({'INFO'}, f"Folder '{self.folder}': moves on '{core.peg_short_name(ob, P)}'")
        return {'FINISHED'}


def flip_folder(context, ob, gname):
    """mirror a folder's rig in place, left <-> right about its own middle"""
    gp = ob.data
    G = gp.layer_groups.get(gname)
    if G is None:
        return False
    aux = set(core.deformer_layer_names(ob))
    from . import masks
    holes = set(masks.holes_map(ob))

    def inside(x):
        g = x.parent_group
        while g is not None:
            if g.name == gname:
                return True
            g = g.parent_group
        return False
    names = [L.name for L in gp.layers if inside(L) and L.name not in aux and L.name not in holes]
    if not names:
        return False
    context.view_layer.update()
    pts = [core.points_world(ob, gp.layers[n], context) for n in names]
    pts = [P for P in pts if len(P)]
    if not pts:
        return False
    xa = (ob.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
    allp = np.concatenate(pts)
    proj = allp @ np.array(xa)
    cx = (proj.min() + proj.max()) / 2
    mirror_rig(context, ob, names, folder_private_pegs(ob, names), cx)
    masks.sync_all(ob)
    return True


def _flip_copy(context, ob, lmap, pmap_obj):
    """mirror the copy left <-> right: it goes on a new peg at its middle with X scale -1 (drawings, pegs,
    deformers and keys under it all flip together)"""
    gp = ob.data
    new_layers = [gp.layers[n] for n in lmap.values()]
    copies = set(pmap_obj.values())
    roots, loose = [], []
    for L in new_layers:
        p = core.layer_peg(L)
        if p is not None and p in copies:
            while core.is_peg(p.parent) and p.parent in copies:
                p = p.parent
            if p not in roots:
                roots.append(p)
        else:
            loose.append(L)
    context.view_layer.update()
    pts = [core.points_world(ob, L, context) for L in new_layers]
    pts = [P for P in pts if len(P)]
    if not pts:
        return None
    allp = np.concatenate(pts)
    mid = Vector(((allp[:, 0].min() + allp[:, 0].max()) / 2, float(allp[:, 1].mean()),
                  (allp[:, 2].min() + allp[:, 2].max()) / 2))
    up = roots[0].parent if roots else None
    shared = next((core.layer_peg(L) for L in loose if core.layer_peg(L) is not None), None)
    up = up if core.is_peg(up) else shared
    anchor = loose[0] if loose else new_layers[0]
    own = core.layer_peg(anchor)
    F = core.create_peg(context, ob, anchor, mid)       # (creates it and hangs `anchor` on it)
    if up is not None:
        core.set_peg_parent(context, F, up)
    for p in roots:
        core.set_peg_parent(context, p, F)
    if not loose and own is not None:
        core.attach_layer_to_peg(context, ob, anchor, own)      # (anchor back on its own copied peg)
    for L in loose:
        if core.layer_peg(L) != F:
            core.attach_layer_to_peg(context, ob, L, F)
    F.scale.x *= -1
    core.store_rest(F)
    F.name = f"{ob.name} · {anchor.parent_group.name if anchor.parent_group else anchor.name} (flipped)"
    context.view_layer.update()
    core.refresh_deps(ob)
    return F


def duplicate_folder(context, ob, gname, new_name, rename=True, find="", replace="", flip=False):
    """A full copy of a folder (Sub-Composite) right above it: every part inside (drawings, Line / Colour,
    masks among them, matte-only parts, loops), nested folders, and the pegs only these parts use (with their
    animation; pegs shared with other parts stay shared). Parts are renamed like the folder ('Feye' -> 'Beye':
    'Fpupil' -> 'Bpupil') when `rename`. -> (new folder name, {old layer: new}, {old peg: new peg}, skipped deformers, {old folder: new})"""
    import json
    from . import masks
    gp = ob.data
    G = gp.layer_groups.get(gname)
    if G is None:
        return None, {}, {}, 0, {}
    smap = masks.split_map(ob)
    holes = masks.holes_map(ob)
    defs = core.deformer_layer_names(ob)
    src_of = {t: s_ for s_, t in smap.items()}
    if rename and find:                              # batch rename: 'front' -> 'back' in every name
        def rule(nm, _f=find, _r=replace):
            return nm.replace(_f, _r) if _f in nm else None
    else:
        rule = rename_rule(gname, new_name) if rename else None
    used = set()

    def free(nm, kind):                          # (a folder and a part can't share a name)
        return bool(nm) and gp.layers.get(nm) is None and gp.layer_groups.get(nm) is None and nm not in used

    def name_for(nm, kind, lmap):
        base = None
        if kind == "layer" and nm in src_of and src_of[nm] in lmap and nm == src_of[nm] + masks.TWIN_SUFFIX:
            base = lmap[src_of[nm]] + masks.TWIN_SUFFIX
        if base is None and rule is not None:
            base = rule(nm)
        if not free(base, kind):
            b0, i = base or nm, 1
            while not free(f"{b0}.{i:03d}", kind):
                i += 1
            base = f"{b0}.{i:03d}"
        used.add(base)
        return base

    lmap, gmap = {}, {}
    want = new_name.strip() or gname
    if rule is not None:                             # a part will be renamed to this name: the folder steps aside
        inside_names = [L.name for L in gp.layers if _in_folder(L, gname)]
        if any(rule(x) == want for x in inside_names):
            alt = rule(gname)
            want = alt if alt and alt != want and not any(rule(x) == alt for x in inside_names) else want + " group"
    top_name = free_folder_name(gp, want)
    used.add(top_name)
    parent = G.parent_group
    NG = gp.layer_groups.new(top_name, parent_group=parent) if parent is not None else gp.layer_groups.new(top_name)
    gmap[gname] = NG.name
    for _ in range(len(gp.layers) + len(gp.layer_groups) + 4):       # right above the original
        pv = NG.prev_node
        if pv is None or (isinstance(pv, bpy.types.GreasePencilLayerGroup) and pv.name == gname):
            break
        gp.layer_groups.move(NG, 'DOWN')
    skipped = 0

    def copy_into(src_name, dst_name):
        nonlocal skipped
        src_g = gp.layer_groups[src_name]
        for attr in ("color_tag", "hide", "lock", "is_expanded", "use_masks", "use_onion_skinning"):
            try:
                setattr(gp.layer_groups[dst_name], attr, getattr(src_g, attr))
            except Exception:                   # noqa: BLE001
                pass
        kids = [(isinstance(c, bpy.types.GreasePencilLayerGroup), c.name) for c in src_g.children]
        for is_g, nm in kids:                    # bottom first: each lands on top -> same order
            if is_g:
                sub_name = name_for(nm, "group", lmap)
                gp.layer_groups.new(sub_name, parent_group=gp.layer_groups[dst_name])
                gmap[nm] = sub_name
                copy_into(nm, sub_name)
                continue
            if nm in holes:
                continue                             # helpers: made again by the chains below
            if nm in defs:
                continue                             # (its deformer is copied below, with a layer of its own)
            N = copy_layer_data(gp, gp.layers[nm], name_for(nm, "layer", lmap))
            gp.layers.move_to_layer_group(N, gp.layer_groups[dst_name])
            lmap[nm] = N.name
    copy_into(gname, NG.name)
    # Line / Colour, kept apart, matte-only, masks, chains, loops
    m = dict(smap)
    for s_, t in smap.items():
        if s_ in lmap and t in lmap:
            m[lmap[s_]] = lmap[t]
    masks._save_split(ob, m)
    apart = [x for x in gp.get("bh_split_apart", "").split("\n") if x]
    gp["bh_split_apart"] = "\n".join(sorted(set(apart) | {lmap[x] for x in apart if x in lmap}))
    only = masks.matte_only(ob)
    gp["bh_matte_only"] = "\n".join(sorted(only | {lmap[x] for x in only if x in lmap}))
    for old, new in lmap.items():                  # each copy: its OWN masks (a folder's come from the folder)
        S, N = gp.layers[old], gp.layers[new]
        masks.set_masks(ob, N, [(lmap.get(mt, mt), inv) for mt, inv in masks.own_masks(ob, S) if mt not in holes])
    fm = masks.folder_masks(ob)                       # (alpha) the copied folders get the folders' masks
    if any(g_ in fm for g_ in gmap):
        for g_, ng_ in gmap.items():
            if g_ in fm:
                fm[ng_] = [(lmap.get(mt, mt), inv) for mt, inv in fm[g_]]
        masks.set_folder_masks(ob, fm)
        masks.apply_folder_masks(ob)
    ch = masks.chains(ob)
    for t, ps in list(ch.items()):
        if t in lmap:
            ch[lmap[t]] = [lmap.get(p_, p_) for p_ in ps]
    masks.set_chains(ob, ch)
    try:
        loops = json.loads(gp.get("bh_loops", "[]"))
        loops += [dict(lp, layer=lmap[lp["layer"]]) for lp in loops if lp.get("layer") in lmap]
        gp["bh_loops"] = json.dumps(loops)
    except (ValueError, TypeError):
        pass
    # pegs: copy the ones only these parts use (and their parent pegs when those serve only them too)
    pegs = core.all_pegs(ob)
    private = set()
    changed = True
    while changed:
        changed = False
        for p_ in pegs:
            if p_ in private or p_.get("bh_switch"):     # (a Switch Peg is never copied with a slot)
                continue
            us = [L.name for L in core.peg_users(ob, p_)]
            kids = [q for q in pegs if q.parent == p_]
            if (us or kids) and all(u in lmap for u in us) and all(q in private for q in kids):
                private.add(p_)
                changed = True

    def depth(p_):
        d, q = 0, p_.parent
        while core.is_peg(q):
            d, q = d + 1, q.parent
        return d
    pmap = {}
    for p_ in sorted(private, key=depth):
        P2 = p_.copy()
        if p_.animation_data and p_.animation_data.action:
            P2.animation_data_create()
            P2.animation_data.action = p_.animation_data.action.copy()
        if p_.get("bh_named"):                       # a peg you named: the same name, changed like the parts
            P2.name = (rule(p_.name) if rule else None) or f"{p_.name}.001"
        else:
            short = core.peg_short_name(ob, p_)
            new_short = (rule(short) if rule else None) or lmap.get(short) or f"{short}.001"
            P2.name = f"{ob.name} · {new_short}"
        for col in p_.users_collection:
            col.objects.link(P2)
        if p_.parent in pmap:
            pinv = P2.matrix_parent_inverse.copy()   # (Blender 5.2: setting .parent resets the parent inverse;
            P2.parent = pmap[p_.parent]              #  the same one again = the copy sits where the original is)
            P2.matrix_parent_inverse = pinv
        pmap[p_] = P2
    context.view_layer.update()
    for old, new in lmap.items():
        S, N = gp.layers[old], gp.layers[new]
        peg = core.layer_peg(S)
        if peg is not None:
            same_peg_relation(N, S, pmap.get(peg, peg))
        else:
            N.parent = S.parent
    from . import envelope
    emap = {}
    for e in list(envelope.envelopes(ob)):            # deformers of the copied parts: copied too, with keys
        if any(n in lmap for n in envelope.env_layers(e)):
            try:
                e2 = copy_deformer(context, ob, e, lmap, pmap)
                if e2 is not None:
                    emap[e.name] = e2
                    D2 = envelope.layer_of(ob, e2)
                    first = gp.layers.get(lmap[next(n for n in envelope.env_layers(e) if n in lmap)])
                    if D2 is not None and first is not None and first.parent_group is not None:
                        gp.layers.move_to_layer_group(D2, first.parent_group)
                        masks.place_above(gp, D2, first)
                else:
                    skipped += 1
            except Exception as ex:                   # noqa: BLE001
                print("Blender Harmony: deformer copy:", ex)
                skipped += 1
    for e2 in emap.values():                          # a copied rider rides on the copied parent (if copied too)
        p_ = e2.get("bh_ride", "")
        if p_ in emap:
            envelope.set_ride(ob, e2, emap[p_])
        elif p_:
            envelope.set_ride(ob, e2, bpy.data.objects.get(p_))
    masks.update_chains(context, ob)
    masks.update_matte_visibility(context, ob)
    if flip:                                     # the drawings themselves, mirrored (no negative-scale peg)
        flip_folder(context, ob, NG.name)
    core.refresh_deps(ob)
    ob.data.update_tag()
    return NG.name, lmap, {p_.name: q.name for p_, q in pmap.items()}, skipped, gmap


def _in_folder(L, gname):
    g = L.parent_group
    while g is not None:
        if g.name == gname:
            return True
        g = g.parent_group
    return False


def free_folder_name(gp, base):
    """a folder name no part / folder has ('Feye' is taken by the part -> 'Feye group')"""
    base = base.strip() or "Group"
    taken = lambda x: gp.layers.get(x) is not None or gp.layer_groups.get(x) is not None
    if not taken(base):
        return base
    if base.lower() != "group" and not base.endswith(" group") and not taken(base + " group"):
        return base + " group"                          # ('Lear' is a part -> folder 'Lear group')
    i = 2                                               # ('Group' taken -> 'Group 2', not 'Group group')
    while taken(f"{base} {i}"):
        i += 1
    return f"{base} {i}"


def duplicate_part(context, ob, L):
    """A full copy of part L right above it: every drawing frame, its place, its peg (with the peg's animation)
    and its Lines / Colour twin when the part is split. Used when a part's node is duplicated (Shift+D)."""
    from . import curvedata as cd
    from .masks import place_above, split_map, _save_split
    gp = ob.data
    smap = split_map(ob)

    def unique(base):
        i = 1
        while gp.layers.get(f"{base}.{i:03d}"):
            i += 1
        return f"{base}.{i:03d}"

    def copy_layer(S, anchor):
        N = copy_layer_data(gp, S, unique(S.name))
        place_above(gp, N, anchor)
        return N

    top = gp.layers.get(smap.get(L.name, "")) or L          # above the part's lines twin too
    N = copy_layer(L, top)
    twin = None
    if L.name in smap:
        twin = copy_layer(gp.layers[smap[L.name]], N)
        m = dict(smap)
        m[N.name] = twin.name
        _save_split(ob, m)
    peg = core.layer_peg(L)
    if peg is not None:
        P2 = peg.copy()                                     # same pivot, same parent peg, same custom data
        if peg.animation_data and peg.animation_data.action:
            P2.animation_data_create()
            P2.animation_data.action = peg.animation_data.action.copy()
        P2.name = f"{ob.name} · {N.name}"
        for col in peg.users_collection:
            col.objects.link(P2)
        context.view_layer.update()
        from mathutils import Matrix
        for X, S in ((N, L), (twin, gp.layers.get(smap.get(L.name, "")))):
            if X is None or S is None:
                continue
            # same peg -> part relation as the original on EVERY frame: parent_inverse @ local stays equal
            # (worked out from the matrices, so it doesn't matter where the pegs are right now)
            same_peg_relation(X, S, P2)
        core.refresh_deps(ob)
    else:
        for X in (N, twin):
            if X is not None:
                X.parent = L.parent
    # (alpha) the copy is a whole part: its own masks, and its deformers copied onto it (on its own peg)
    from . import masks as _mk, envelope as _env
    _mk.set_masks(ob, N, [e_ for e_ in _mk.own_masks(ob, L)])
    if twin is not None:
        _mk.set_masks(ob, twin, [e_ for e_ in _mk.own_masks(ob, gp.layers[smap[L.name]])])
    lm = {L.name: N.name}
    if twin is not None:
        lm[smap[L.name]] = twin.name
    pm = {peg: P2} if peg is not None else {}
    for e in list(_env.envelopes(ob)):
        if any(n in lm for n in _env.env_layers(e)):
            try:
                copy_deformer(context, ob, e, lm, pm)
            except Exception as ex:                     # noqa: BLE001
                print("Blender Harmony: deformer copy:", ex)
    _mk.apply_folder_masks(ob)
    select_part(context, ob, N)
    return N


class BH_OT_layer_order(bpy.types.Operator):
    bl_idname = "bh.layer_order"
    bl_label = "Move Part Up / Down"
    bl_description = "Draw this part in front of / behind the part next to it"
    bl_options = {'REGISTER', 'UNDO'}
    layer: bpy.props.StringProperty()
    direction: bpy.props.EnumProperty(items=(('UP', "Up", "In front"), ('DOWN', "Down", "Behind")))

    def execute(self, context):
        ob = core.get_character(context)
        tree = context.space_data.node_tree if (context.space_data and context.space_data.type == 'NODE_EDITOR') else None
        if tree is not None and getattr(tree, "character", None) is not None:
            ob = tree.character
        L = ob.data.layers.get(self.layer) if ob else None
        if L is None:
            return {'CANCELLED'}
        from . import depth
        if depth.is_on(ob):
            depth.nudge(ob, L, self.direction)      # 3D Order: ▲▼ move the part in depth
            return {'FINISHED'}
        if not move_unit(ob, L, self.direction):
            ob.data.layers.move(L, self.direction)
        return {'FINISHED'}


def order_units(ob, group):
    """the layers of one folder level as the units ▲▼ move, top first. A unit = a part + the hidden layers that
    belong to it (its deformer layer above it, its lines twin), or a whole colour / masked parts / lines block
    (12-03, user: 'can't move the hair under the head without harming the eye')."""
    from . import masks
    gp = ob.data
    names = [x.name for x in reversed(gp.layers) if x.parent_group == group]
    aux = set(core.aux_layer_names(ob)) | set(masks.holes_map(ob))
    block_of = {}
    for blk in masks.stacks(ob):
        for nm in blk:
            block_of[nm] = tuple(blk)
    units, pending, done = [], [], set()
    for nm in names:                                     # top -> bottom
        if nm in done:
            continue
        blk = block_of.get(nm)
        if blk is not None:
            u = [x for x in names if x in blk]
            done |= set(u)
            units.append(pending + u)
            pending = []
        elif nm in aux:
            pending.append(nm)                           # (a hidden helper goes with the part below it)
            done.add(nm)
        else:
            done.add(nm)
            units.append(pending + [nm])
            pending = []
    if pending:
        if units:
            units[-1] += pending
        else:
            units.append(pending)
    return units


def move_unit(ob, L, direction):
    """▲▼: L's unit past the next VISIBLE unit. A part masked inside a block moves within it. -> done?"""
    from .masks import place_above, stacks
    gp = ob.data
    units = order_units(ob, L.parent_group)
    i = next((k for k, u in enumerate(units) if L.name in u), None)
    if i is None:
        return False
    U = units[i]
    blk = next((b for b in stacks(ob) if L.name in b), None)
    if blk is not None and L.name != blk[0] and L.name != blk[-1] and len(blk) > 3:
        inner = [x for x in reversed(blk[1:-1])]         # (riders, top first: move among them)
        k = inner.index(L.name) if L.name in inner else -1
        j = k - 1 if direction == 'UP' else k + 1
        if k < 0 or not (0 <= j < len(inner)):
            return True
        other = gp.layers.get(inner[j])
        if direction == 'UP':
            place_above(gp, L, other)
        else:
            place_above(gp, other, L)
        return True
    j = i - 1 if direction == 'UP' else i + 1
    if not (0 <= j < len(units)):
        return True
    upper, lower = (units[j], U) if direction == 'UP' else (U, units[j])
    anchor = gp.layers.get(upper[-1])                    # the lower unit goes right above the upper one
    for nm in reversed(lower):                           # (its bottom first)
        X = gp.layers.get(nm)
        if X is not None and anchor is not None:
            place_above(gp, X, anchor)
            anchor = X
    return True


class BH_OT_new_color(bpy.types.Operator):
    bl_idname = "bh.new_color"
    bl_label = "New Material"
    bl_description = "A new material (black line, white fill) for the whole file"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        return bpy.ops.bh.new_material()


class BH_OT_duplicate_color(bpy.types.Operator):
    bl_idname = "bh.duplicate_color"
    bl_label = "Duplicate Material"
    bl_description = "Copy the selected material into a new material"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        return bpy.ops.bh.duplicate_material()


class BH_OT_apply_color(bpy.types.Operator):
    bl_idname = "bh.apply_color"
    bl_label = "Apply to Selected"
    bl_description = "Give the selected shapes the current colour (line / fill as ticked)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        ob = context.active_object
        if ob is None or ob.active_material is None:
            return {'CANCELLED'}
        paint_selected(context)
        return {'FINISHED'}


# ---------------------------------------------------------------- pegs
class BH_OT_add_peg(bpy.types.Operator):
    bl_idname = "bh.add_peg"
    bl_label = "Add Peg"
    bl_description = "Click in the viewport where the selected part should pivot (e.g. the shoulder)"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        self.ob = core.get_character(context)
        self.layer = core.active_layer(self.ob)
        if not self.layer:
            self.report({'WARNING'}, "Select a part (layer) first")
            return {'CANCELLED'}
        # several parts / folders picked in the timeline: one new peg for all of them
        from . import htimeline as ht
        aux = core.aux_layer_names(self.ob)
        picks = ht.picked_nodes(self.ob) if self.ob else []
        many = []
        for x in picks:
            for L in (_layers_in(self.ob, x) if ht._is_group(x) else [x]):
                if L.name not in aux and L not in many:
                    many.append(L)
        self.many = many if len(many) >= 2 else []
        if self.many and self.layer not in self.many:
            self.layer = self.many[0]
        peg = core.layer_peg(self.layer)
        self.area = None
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                self.area = area
                break
        if not self.area:
            return {'CANCELLED'}
        context.window.cursor_modal_set('CROSSHAIR')
        from . import tool
        tool.hover["snap_layer"] = self.layer.name
        self.area.tag_redraw()
        who = f"{len(self.many)} parts (one shared peg)" if self.many else f"'{self.layer.name}'"
        self.area.header_text_set(f"Click the pivot for {who}   ·   snaps to the orange dots   ·   "
                                  f"Ctrl: snap to the drawing   ·   Esc: cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        from . import tool
        tool.hover["snap_layer"] = None
        context.window.cursor_modal_restore()
        self.area.header_text_set(None)
        self.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
            mx, my = event.mouse_x - region.x, event.mouse_y - region.y
            if not (0 <= mx < region.width and 0 <= my < region.height):
                return {'RUNNING_MODAL'}
            rv3d = self.area.spaces.active.region_3d
            pivot = core.mouse_on_plane(region, rv3d, (mx, my), self.ob.matrix_world.translation,
                                        core.plane_normal(self.ob))
            pivot = core.snap_point(context, self.ob, self.layer, region, rv3d, (mx, my), pivot,
                                    use_drawing=event.ctrl)
            if self.many:
                P = _peg_for_many(context, self.ob, self.many, pivot)
                if P is not None:
                    select_peg(context, self.ob, P)
                    self.report({'INFO'}, f"One peg for {len(self.many)} parts")
                self._finish(context)
                return {'FINISHED'} if P is not None else {'CANCELLED'}
            peg = core.layer_peg(self.layer)
            if peg and core.rides_shared_peg(self.ob, self.layer):
                owner = core.peg_owner(self.ob, peg)            # (don't move the other part's pivot)
                P = core.own_peg(context, self.ob, self.layer, pivot)
                select_peg(context, self.ob, P)
                self.report({'INFO'}, f"'{self.layer.name}' has its own peg now (it still hangs on "
                                      f"'{owner.name if owner else peg.name}')")
            elif peg:
                core.move_pivot(context, self.ob, peg, pivot)
                select_part(context, self.ob, self.layer)
            else:
                P = core.create_peg(context, self.ob, self.layer, pivot)
                select_peg(context, self.ob, P)          # (the new peg is what's selected, not its part)
            self._finish(context)
            return {'FINISHED'}
        return {'RUNNING_MODAL'} if event.type not in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} else {'PASS_THROUGH'}


def _peg_for_many(context, ob, layers, pivot):
    """one new peg for several parts (like Toon Boom's peg over a selection): parts without a peg go straight on
    it; a part that has its own peg keeps it, and that peg hangs on the new one (its animation stays)"""
    loose = [L for L in layers if core.layer_peg(L) is None]
    own = []
    for L in layers:
        p = core.layer_peg(L)
        if p is not None and p not in own:
            own.append(p)
    first = loose[0] if loose else layers[0]
    if loose:
        P = core.create_peg(context, ob, first, pivot)
        for L in loose[1:]:
            core.attach_layer_to_peg(context, ob, L, P)
    else:                                               # every part has a peg: a new peg above them
        P = core.new_peg_object(context, ob, f"{first.name} +{len(layers) - 1}", pivot)
        core.store_rest(P)
    # the pegs of the other parts hang on the new one - only top ones (a peg already under another picked
    # part's peg stays where it is), and the new peg takes the place of the old common parent
    owned = set(own)
    tops = [p for p in own if p != P and not any(q in owned for q in _ancestors(p))]
    common = tops[0].parent if tops and all(p.parent == tops[0].parent for p in tops) else None
    if common is not None and core.is_peg(common):
        core.set_peg_parent(context, P, common)
    for p in tops:
        core.set_peg_parent(context, p, P)
    return P


def _layers_in(ob, grp):
    """every layer inside a folder (also in its sub-folders)"""
    out = []
    for L in ob.data.layers:
        g = L.parent_group
        while g is not None and g.name != grp.name:
            g = g.parent_group
        if g is not None:
            out.append(L)
    return out


def _ancestors(p):
    out = []
    q = p.parent
    while q is not None:
        out.append(q)
        q = q.parent
    return out


class BH_OT_peg_all(bpy.types.Operator):
    bl_idname = "bh.peg_all"
    bl_label = "Peg All Parts"
    bl_description = "Give every part without a peg its own peg (pivot at its centre — drag the pivot afterwards)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if not ob:
            return {'CANCELLED'}
        n = 0
        for L in ob.data.layers:
            if core.layer_peg(L):
                continue
            pts = core.points_world(ob, L, context)
            if len(pts) == 0:
                continue
            centre = Vector(((pts.min(0) + pts.max(0)) * 0.5).tolist())
            core.create_peg(context, ob, L, centre)
            n += 1
        self.report({'INFO'}, f"{n} pegs added")
        return {'FINISHED'}


class BH_OT_remove_peg(bpy.types.Operator):
    bl_idname = "bh.remove_peg"
    bl_label = "Remove Peg"
    bl_description = "Remove the selected part's peg (the drawing stays where it is)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        L = core.active_layer(ob)
        peg = core.layer_peg(L)
        if not peg:
            return {'CANCELLED'}
        core.remove_peg(context, ob, peg)
        return {'FINISHED'}


def _peg_items(self, context):
    ob = core.get_character(context)
    items = [("__NONE__", "— none (top level) —", "")]
    if ob:
        L = core.active_layer(ob)
        mine = core.layer_peg(L)
        for L2 in ob.data.layers:
            p = core.layer_peg(L2)
            if p and p != mine:
                items.append((p.name, L2.name, f"Hang this part from '{L2.name}'"))
    return core.keep_items("peg_parent", items)


class BH_OT_set_parent(bpy.types.Operator):
    bl_idname = "bh.set_parent"
    bl_label = "Hang From"
    bl_description = "Choose which part this part hangs from (e.g. forearm hangs from upper arm)"
    bl_options = {'REGISTER', 'UNDO'}
    bl_property = "target"

    target: bpy.props.EnumProperty(items=_peg_items)

    def execute(self, context):
        ob = core.get_character(context)
        L = core.active_layer(ob)
        peg = core.layer_peg(L)
        if not peg:
            self.report({'WARNING'}, "Add a peg to this part first")
            return {'CANCELLED'}
        parent = None if self.target == "__NONE__" else bpy.data.objects.get(self.target)
        if core.rides_shared_peg(ob, L):                         # re-hang this part, not the peg it shares
            peg = core.own_peg(context, ob, L)
        if not core.set_peg_parent(context, peg, parent):
            self.report({'WARNING'}, "That would make a loop")
            return {'CANCELLED'}
        return {'FINISHED'}


# ---------------------------------------------------------------- rest pose
class BH_OT_set_rest(bpy.types.Operator):
    bl_idname = "bh.set_rest"
    bl_label = "Set Rest Pose"
    bl_description = "Remember the current pose of every peg as the rest pose"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        for p in core.all_pegs(ob) if ob else []:
            core.store_rest(p)
        return {'FINISHED'}


class BH_OT_make_rest(bpy.types.Operator):
    bl_idname = "bh.make_rest"
    bl_label = "Make Rest Pose"
    bl_description = ("Keep the peg where it is now as its rest pose and clear its keys "
                      "(for keys made by mistake while building)")
    bl_options = {'REGISTER', 'UNDO'}
    all: bpy.props.BoolProperty(default=False, description="Every peg of the character")

    def execute(self, context):
        ob = core.get_character(context)
        if not ob:
            return {'CANCELLED'}
        if self.all:
            pegs = core.all_pegs(ob)
        else:
            p = core.selected_peg(context, ob) or core.layer_peg(core.active_layer(ob))
            pegs = [p] if p else []
        n = 0
        for p in pegs:
            M = core.basis(p)
            if p.animation_data is not None and p.animation_data.action is not None:
                p.animation_data.action = None
                n += 1
            core.set_basis(p, M)
            core.store_rest(p)
            from .shape_watch import rebase_peg
            rebase_peg(p)
        self.report({'INFO'}, f"Rest pose kept, keys cleared on {n} peg(s)")
        return {'FINISHED'}


class BH_OT_reset_pose(bpy.types.Operator):
    bl_idname = "bh.reset_pose"
    bl_label = "Reset"
    bl_description = "Put pegs back to their rest pose"
    bl_options = {'REGISTER', 'UNDO'}

    all: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        ob = core.get_character(context)
        if not ob:
            return {'CANCELLED'}
        pegs = core.all_pegs(ob) if self.all else [p for p in [core.layer_peg(core.active_layer(ob))] if p]
        for p in pegs:
            core.reset_to_rest(p, key=context.scene.bh_autokey)
        from . import envelope
        envs = envelope.envelopes(ob) if self.all else [e for e in [envelope.envelope_of(ob, core.active_layer(ob))] if e]
        for e in envs:                                   # the envelope back to its rest shape
            envelope.reset_pose(context, ob, e, key=context.scene.bh_autokey)
        ob.data.update_tag()
        return {'FINISHED'}


class BH_OT_reset(bpy.types.Operator):
    bl_idname = "bh.reset"
    bl_label = "Reset"
    bl_description = "Back to the rest pose on this frame (a key with Rec on), or clear the keys"
    bl_options = {'REGISTER', 'UNDO'}

    what: bpy.props.EnumProperty(items=(('DEFORMERS', "Deformers", ""), ('PEGS', "Pegs", ""),
                                        ('ALL', "Everything", "")), default='ALL', options={'SKIP_SAVE'})
    scope: bpy.props.EnumProperty(items=(('SELECTED', "Selected Part", ""), ('CHARACTER', "Whole Character", "")),
                                  default='CHARACTER', options={'SKIP_SAVE'})
    clear: bpy.props.BoolProperty(name="Clear Keys", default=False, options={'SKIP_SAVE'},
                                  description="Remove every key of these (back to rest on all frames)")

    @classmethod
    def description(cls, context, props):
        what = {'DEFORMERS': "deformers", 'PEGS': "pegs", 'ALL': "pegs and deformers"}[props.what]
        who = "of the selected part" if props.scope == 'SELECTED' else "of the whole character"
        if props.clear:
            return f"Delete every key on the {what} {who}: they stay at rest on all frames"
        return f"Put the {what} {who} back to rest on this frame (keyed when Rec is on)"

    def execute(self, context):
        from . import envelope
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        key = context.scene.bh_autokey and not self.clear
        if self.scope == 'CHARACTER':
            pegs = core.all_pegs(ob)
            envs = envelope.envelopes(ob)
        else:
            L = core.active_layer(ob)
            p = core.selected_peg(context, ob) or core.layer_peg(L)
            pegs = [p] if p else []
            envs = [e for e in [envelope.envelope_of(ob, L)] if e is not None] if L is not None else []
        n = 0
        if self.what in {'PEGS', 'ALL'}:
            for p in pegs:
                if self.clear and p.animation_data is not None and p.animation_data.action is not None:
                    p.animation_data.action = None
                core.reset_to_rest(p, key=key)
                n += 1
        if self.what in {'DEFORMERS', 'ALL'}:
            for e in envs:
                if self.clear:
                    envelope.clear_keys(ob, e)
                envelope.reset_pose(context, ob, e, key=key)
                n += 1
        ob.data.update_tag()
        context.view_layer.update()
        self.report({'INFO'}, (f"Keys cleared on {n}" if self.clear else f"{n} back to rest") +
                    (" (nothing selected)" if not n and self.scope == 'SELECTED' else ""))
        return {'FINISHED'}


class _ResetMenu:
    what = 'ALL'

    def draw(self, context):
        lay = self.layout
        for scope, label in (('SELECTED', "Selected Part"), ('CHARACTER', "Whole Character")):
            op = lay.operator("bh.reset", text=label, icon='LOOP_BACK')
            op.what, op.scope = self.what, scope
        lay.separator()
        for scope, label in (('SELECTED', "Clear Keys: Selected Part"), ('CHARACTER', "Clear Keys: Whole Character")):
            op = lay.operator("bh.reset", text=label, icon='KEYFRAME')
            op.what, op.scope, op.clear = self.what, scope, True


class BH_MT_reset_deformers(_ResetMenu, bpy.types.Menu):
    bl_idname = "BH_MT_reset_deformers"
    bl_label = "Deformers"
    what = 'DEFORMERS'


class BH_MT_reset_pegs(_ResetMenu, bpy.types.Menu):
    bl_idname = "BH_MT_reset_pegs"
    bl_label = "Pegs"
    what = 'PEGS'


class BH_MT_reset_all(_ResetMenu, bpy.types.Menu):
    bl_idname = "BH_MT_reset_all"
    bl_label = "Everything"
    what = 'ALL'


class BH_MT_reset(bpy.types.Menu):
    bl_idname = "BH_MT_reset"
    bl_label = "Reset"

    def draw(self, context):
        lay = self.layout
        lay.menu("BH_MT_reset_deformers", icon='MOD_LATTICE')
        lay.menu("BH_MT_reset_pegs", icon='PIVOT_CURSOR')
        lay.menu("BH_MT_reset_all", icon='LOOP_BACK')


# ---------------------------------------------------------------- Animate drag (the tool's click)
HANDLE_PX = 9
PIVOT_PX = 14
ROTATE_PX = 30
ROTATE_TIGHT_PX = 20


def _inside(poly, p):
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi, xj, yj = poly[i].x, poly[i].y, poly[j].x, poly[j].y
        if (yi > p.y) != (yj > p.y) and p.x < (xj - xi) * (p.y - yi) / ((yj - yi) or 1e-9) + xi:
            inside = not inside
        j = i
    return inside


def hit_handles(context, ob, region, rv3d, mouse):
    """Which handle of the selected peg is under the mouse: PIVOT / SCALE / SCALE_X / SCALE_Y / MOVE / ROTATE."""
    peg = core.selected_peg(context, ob)
    if not peg:
        return None
    m = Vector(mouse)
    piv = core.to_screen(region, rv3d, peg.matrix_world.translation)
    if piv and (piv - m).length <= PIVOT_PX:
        return 'PIVOT'
    corners = core.peg_box_corners(context, ob, peg)
    if not corners:
        return None
    scr = [core.to_screen(region, rv3d, c) for c in corners]
    if any(s is None for s in scr):
        return None
    for s in scr:
        if (s - m).length <= HANDLE_PX:
            return 'SCALE'
    for i, axis in ((0, 'SCALE_Y'), (1, 'SCALE_X'), (2, 'SCALE_Y'), (3, 'SCALE_X')):
        mid = (scr[i] + scr[(i + 1) % 4]) * 0.5
        if (mid - m).length <= HANDLE_PX:
            return axis
    if _inside(scr, m):
        return 'MOVE'
    for s in scr:
        if (s - m).length <= ROTATE_PX:
            return 'ROTATE'
    return None


def _corner_dist(context, ob, region, rv3d, peg, mouse):
    corners = core.peg_box_corners(context, ob, peg) if peg else None
    if not corners:
        return 1e9
    m = Vector(mouse)
    return min(((core.to_screen(region, rv3d, c) or Vector((1e9, 1e9))) - m).length for c in corners)


def hit_other_pivot(context, ob, region, rv3d, mouse):
    """A pivot (of a peg that is not selected) right under the mouse — clicking it selects that peg."""
    sel = core.selected_peg(context, ob)
    m = Vector(mouse)
    best, bd = None, PIVOT_PX
    for p in core.all_pegs(ob):
        if p == sel:
            continue
        s = core.to_screen(region, rv3d, p.matrix_world.translation)
        if s is not None and (s - m).length <= bd:
            best, bd = p, (s - m).length
    return best


def resolve_click(context, ob, region, rv3d, mouse):
    """What a press in Animate selects. Moving / rotating / scaling is done with the gizmo.
    Returns (mode, what): SELECT_PEG (a pivot), SELECT (parts under the mouse), ON_SELECTED, NONE."""
    other = hit_other_pivot(context, ob, region, rv3d, mouse)
    if other is not None:
        return 'SELECT_PEG', other
    hits = core.pick_layers(context, ob, region, rv3d, mouse)
    sel = core.selected_peg(context, ob)
    mine = set(core.peg_box_layers(ob, sel)) if sel else set()
    if hits:
        if hits[0] in mine:
            return 'ON_SELECTED', None
        if mine.intersection(hits) and core.same_spot_as_last_pick(mouse, hits):
            return 'ON_SELECTED', None                   # clicking again here steps down (on release)
        return 'SELECT', hits
    return 'NONE', None


HOVER_CURSOR = {'MOVE': 'SCROLL_XY', 'ROTATE': 'HAND', 'SCALE': 'SCROLL_XY', 'PIVOT': 'CROSSHAIR',
                'SCALE_X': 'MOVE_X', 'SCALE_Y': 'MOVE_Y',
                'PICK': 'EYEDROPPER', None: 'DEFAULT'}


class BH_OT_animate_hover(bpy.types.Operator):
    """Tracks what is under the mouse so the overlay can highlight it (runs on mouse move)."""
    bl_idname = "bh.animate_hover"
    bl_label = "Harmony Hover"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        from . import tool
        region, rv3d = _view3d(context)
        ob = core.get_character(context)
        if not ob or region is None:
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        from . import envelope_ui, smart
        on_ctrl = smart.set_hover(context, ob, mouse) is not None
        envelope_ui.smart_hover(context, on_ctrl)        # (the peg's gizmo would take the drag: it steps aside)
        if on_ctrl:                                      # a Smart Action controller: a hand to drag it
            tool.hover["mode"], tool.hover["mouse"] = 'SMART', mouse
            try:
                context.window.cursor_set('HAND')
            except Exception:
                pass
            return {'PASS_THROUGH'}
        envelope_ui.hover(context, ob, region, rv3d, mouse)   # over an envelope point: the peg's gizmo steps aside
        mode, what = resolve_click(context, ob, region, rv3d, mouse)
        if event.alt and core.selected_peg(context, ob):
            mode = 'PIVOT'
        elif mode in {'SELECT', 'SELECT_PEG'}:
            mode = 'PICK'
        else:
            mode = None
        changed = mode != tool.hover["mode"]
        tool.hover["mode"], tool.hover["mouse"] = mode, mouse
        tool.hover["pick_peg"] = what.name if (mode == 'PICK' and not isinstance(what, list) and core.is_peg(what)) else None
        if changed:
            try:
                context.window.cursor_set(HOVER_CURSOR.get(mode, 'DEFAULT'))
            except Exception:
                pass
        context.area.tag_redraw()
        return {'PASS_THROUGH'}


def pegs_under(context, ob, region, rv3d, mouse):
    """every peg under the mouse, outermost first: for each part there (top part first) its pegs from the root
    down to its own"""
    out = []
    for L in core.pick_layers(context, ob, region, rv3d, mouse):
        p = core.layer_peg(L)
        chain = []
        while core.is_peg(p) and len(chain) < 64:
            chain.insert(0, p)
            p = p.parent
        for q in chain:
            if q not in out:
                out.append(q)
    return out


def pick_deeper(context, ob, region, rv3d, mouse):
    """Alt+click: the peg one level deeper than the selected one under the mouse (the outermost when none
    of them is selected); after the deepest it starts again from the outermost"""
    pegs = pegs_under(context, ob, region, rv3d, mouse)
    if not pegs:
        return None
    sp = core.selected_peg(context, ob)
    i = pegs.index(sp) + 1 if sp in pegs else 0
    P = pegs[i % len(pegs)]
    select_peg(context, ob, P)
    return P


class BH_OT_animate_drag(bpy.types.Operator):
    """Animate click: select a part's peg (click again: the part underneath). Alt+drag: move the pivot."""
    bl_idname = "bh.animate_drag"
    bl_label = "Harmony Animate"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    def invoke(self, context, event):
        region, rv3d = _view3d(context)
        self.ob = core.get_character(context)
        if not self.ob or region is None:
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        from . import smart                             # a Smart Action controller under the mouse: drag it
        pl = smart.hit_plus(context, self.ob, mouse) if not event.alt else None
        if pl is not None:                              # + on a controller's empty side: a new action there
            bpy.ops.bh.sa_add_side(ctrl=pl[0], axis=pl[1], sign=pl[2])
            return {'CANCELLED'}
        if not event.alt and smart.hit(context, self.ob, mouse) is not None:
            bpy.ops.bh.sa_drag('INVOKE_DEFAULT')
            return {'CANCELLED'}                        # (the drag makes its own undo step)
        self.region, self.rv3d = region, rv3d
        self.start_mouse = Vector(mouse)
        self.peg = core.selected_peg(context, self.ob)
        if event.shift and not event.ctrl and not event.alt and self.peg is not None:
            # Shift+click: add / take away a peg (several move / turn / scale together)
            other = hit_other_pivot(context, self.ob, region, rv3d, mouse)
            if other is None or other == self.peg:      # the top part there whose peg isn't the picked one
                other = None                            # (overlapping parts: the one under it)
                for Lh in core.pick_layers(context, self.ob, region, rv3d, mouse):
                    ph = core.layer_peg(Lh)
                    if ph is not None and ph != self.peg:
                        other = ph
                        break
            if other is None:
                return {'FINISHED'}
            ex = core.extra_pegs(context, self.ob)
            if other in ex:
                ex.remove(other)
                try:
                    other.select_set(False)
                except RuntimeError:
                    pass
            else:
                ex.append(other)
            core.set_extra_pegs(context, ex)
            context.area.tag_redraw()
            return {'FINISHED'}
        if event.alt:
            # Alt+CLICK: the peg one level deeper under the mouse (again: deeper still, then around);
            # Alt+DRAG: move the selected peg's pivot (decided once the mouse moves)
            self.mode = 'ALT'
            self.moved = False
            self.pivot = self.peg.matrix_world.translation.copy() if self.peg is not None else None
            self.normal = core.plane_normal(self.ob)
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        mode, what = resolve_click(context, self.ob, region, rv3d, mouse)
        if mode == 'NONE':
            core.forget_pick()
            select_part(context, self.ob, None)
            return {'FINISHED'}
        if mode == 'SELECT_PEG':
            select_peg(context, self.ob, what)
            return {'FINISHED'}
        if mode == 'SELECT':
            L = core.pick_cycle(context, self.ob, region, rv3d, mouse)
            select_part(context, self.ob, L)
            if not core.layer_peg(L):
                self.report({'INFO'}, f"'{L.name}' has no peg yet — use + Peg in the Harmony panel")
            return {'FINISHED'}
        # on the selected part: a click (no drag) steps to the part underneath - one with ANOTHER peg (parts
        # sharing this peg were skipped silently before: a click seemed to do nothing)
        L = None
        for _ in range(16):
            L = core.pick_cycle(context, self.ob, region, rv3d, mouse)
            if L is None or core.layer_peg(L) != self.peg:
                break
        if L is not None and core.layer_peg(L) != self.peg:
            select_part(context, self.ob, L)
        context.area.tag_redraw()
        return {'FINISHED'}

    def _pivot_to(self, context, event):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        now = core.mouse_on_plane(self.region, self.rv3d, mouse, self.pivot, self.normal)
        now = core.snap_point(context, self.ob, self.peg, self.region, self.rv3d, mouse, now,
                              use_drawing=event.ctrl)
        core.move_pivot(context, self.ob, self.peg, now)
        context.area.tag_redraw()

    def modal(self, context, event):
        from . import tool
        if event.type in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            if not self.moved:
                d = (Vector((event.mouse_region_x, event.mouse_region_y)) - self.start_mouse).length
                if d < 4 or event.type != 'MOUSEMOVE':
                    return {'RUNNING_MODAL'}
                if self.peg is None:
                    return {'RUNNING_MODAL'}
                self.moved = True
                tool.hover["drag"] = 'PIVOT'
                context.window.cursor_modal_set('CROSSHAIR')
            self._pivot_to(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if not self.moved:
                pick_deeper(context, self.ob, self.region, self.rv3d,
                            (int(self.start_mouse.x), int(self.start_mouse.y)))
                context.area.tag_redraw()
                return {'FINISHED'}
            tool.hover["drag"] = None
            context.window.cursor_modal_restore()
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'}:
            if not self.moved:
                return {'CANCELLED'}
            core.move_pivot(context, self.ob, self.peg, self.pivot)
            tool.hover["drag"] = None
            context.window.cursor_modal_restore()
            context.area.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def _centre(context, ob, layer):
    pts = core.points_world(ob, layer, context)
    return Vector(((pts.min(0) + pts.max(0)) * 0.5).tolist()) if len(pts) else ob.matrix_world.translation.copy()


# ---------------------------------------------------------------- pick another part: share peg (P) / hang on
class BH_OT_pick_target(bpy.types.Operator):
    bl_idname = "bh.pick_target"
    bl_label = "Pick Part"
    bl_description = "Click another part in the canvas"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(items=(
        ('SHARE', "Share Peg", "This part moves with the part you click (they share one peg)  ·  Shift+P"),
        ('HANG', "Hang On", "This part hangs on the part you click (its child)  ·  P")))

    @classmethod
    def description(cls, context, props):
        return {"SHARE": "Click another part: both parts use one peg and move together  (Shift+P)",
                "HANG": "Click the part this part should hang on, e.g. the upper arm for the forearm  (P)"}[props.action]

    def invoke(self, context, event):
        self.ob = core.get_character(context)
        self.layer = core.active_layer(self.ob) if self.ob else None
        self.sel_peg = core.selected_peg(context, self.ob) if self.ob else None
        if not self.layer:
            self.report({'WARNING'}, "Select a part first")
            return {'CANCELLED'}
        self.area = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
        if self.area is None:
            return {'CANCELLED'}
        txt = {"SHARE": "share its peg with", "HANG": "hang it on"}[self.action]
        self.area.header_text_set(f"'{self.layer.name}': click the part to {txt}   ·   Esc: cancel")
        from . import tool
        tool.hover["pick_label"] = {"SHARE": "Pick part to share peg", "HANG": "Pick part to hang on"}[self.action]
        context.window.cursor_modal_set('EYEDROPPER')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _finish(self, context):
        from . import tool
        tool.hover["pick_label"] = None
        context.window.cursor_modal_restore()
        self.area.header_text_set(None)
        self.area.tag_redraw()

    def modal(self, context, event):
        from . import tool
        if event.type == 'MOUSEMOVE':
            tool.hover["mouse"] = (event.mouse_x - self.area.x, event.mouse_y - self.area.y)
            self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
            mouse = (event.mouse_x - region.x, event.mouse_y - region.y)
            if not (0 <= mouse[0] < region.width and 0 <= mouse[1] < region.height):
                return {'RUNNING_MODAL'}
            rv3d = self.area.spaces.active.region_3d
            target = core.pick_cycle(context, self.ob, region, rv3d, mouse)
            self._finish(context)
            if target is None or target == self.layer:
                self.report({'INFO'}, "No other part there")
                return {'CANCELLED'}
            ok = self.do(context, target)
            return {'FINISHED'} if ok else {'CANCELLED'}
        return {'RUNNING_MODAL'} if event.type not in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} else {'PASS_THROUGH'}

    def do(self, context, target):
        ob = self.ob
        if self.action == 'SHARE':
            tpeg = core.layer_peg(target)
            if tpeg:
                core.attach_layer_to_peg(context, ob, self.layer, tpeg)
            else:
                mine = core.layer_peg(self.layer) or core.create_peg(context, ob, self.layer,
                                                                     _centre(context, ob, self.layer))
                core.attach_layer_to_peg(context, ob, target, mine)
            self.report({'INFO'}, f"'{self.layer.name}' and '{target.name}' now share a peg")
        else:
            tpeg = core.layer_peg(target) or core.create_peg(context, ob, target, _centre(context, ob, target))
            if core.rides_shared_peg(ob, self.layer) and self.sel_peg in (None, core.layer_peg(self.layer)):
                mine = core.own_peg(context, ob, self.layer)    # (hang this part, not the head it rides)
            else:
                mine = (self.sel_peg or core.layer_peg(self.layer)
                        or core.create_peg(context, ob, self.layer, _centre(context, ob, self.layer)))
            if mine == tpeg:
                self.report({'INFO'}, "Those parts already share a peg")
                return False
            if not core.set_peg_parent(context, mine, tpeg):
                self.report({'WARNING'}, "That would make a loop")
                return False
            self.report({'INFO'}, f"'{core.peg_label(ob, mine)}' hangs on '{target.name}'")
            select_peg(context, ob, mine)
            return True
        select_part(context, ob, self.layer)
        return True


# ---------------------------------------------------------------- walk the hierarchy: B / Shift+B / [ ]
class BH_OT_navigate(bpy.types.Operator):
    bl_idname = "bh.navigate"
    bl_label = "Go To Part"
    bl_options = {'REGISTER'}
    direction: bpy.props.EnumProperty(items=(('PARENT', "Parent", "B"), ('CHILD', "Child", "Shift+B"),
                                             ('PREV', "Previous", "["), ('NEXT', "Next", "]")))

    @classmethod
    def description(cls, context, props):
        return {"PARENT": "Go to the part this one hangs on  (B)", "CHILD": "Go to a part hanging on this one  (Shift+B)",
                "PREV": "Previous part on the same level  ([)", "NEXT": "Next part on the same level  (])"}[props.direction]

    def execute(self, context):
        ob = core.get_character(context)
        L = core.active_layer(ob) if ob else None
        if not L:
            return {'CANCELLED'}
        if self.direction in {'PREV', 'NEXT'}:          # on a Switch Peg: [ ] = the previous / next replacement
            from . import switch
            P = core.selected_peg(context, ob)
            if switch.is_switch(P) and switch.slots(ob, P):
                bpy.ops.bh.switch_slot(peg=P.name, step=1 if self.direction == 'NEXT' else -1)
                return {'FINISHED'}
        target = None
        if self.direction == 'PARENT':
            target = core.layer_parent_layer(ob, L)
        elif self.direction == 'CHILD':
            kids = core.layer_children(ob, L)
            target = kids[0] if kids else None
        else:
            par = core.layer_parent_layer(ob, L)
            if par is not None:
                sibs = core.layer_children(ob, par)
            else:
                sibs = [x for x, d in core.layer_tree(ob) if d == 0]
            if L in sibs and len(sibs) > 1:
                i = sibs.index(L) + (1 if self.direction == 'NEXT' else -1)
                target = sibs[i % len(sibs)]
        if target is None:
            self.report({'INFO'}, "Nothing there")
            return {'CANCELLED'}
        select_part(context, ob, target)
        for a in context.screen.areas:
            if a.type in {'VIEW_3D', 'NODE_EDITOR'}:
                a.tag_redraw()
        return {'FINISHED'}


class BH_OT_pick_part(bpy.types.Operator):
    bl_idname = "bh.pick_part"
    bl_label = "Pick Part"
    bl_description = "Shift + double-click a part to make it the selected part (click again to reach parts underneath)"
    bl_options = {'REGISTER'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        region, rv3d = _view3d(context)
        if not ob or region is None:
            return {'PASS_THROUGH'}
        L = core.pick_cycle(context, ob, region, rv3d, (event.mouse_region_x, event.mouse_region_y))
        if L is None:
            return {'CANCELLED'}
        select_part(context, ob, L)
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_toggle_branch(bpy.types.Operator):
    bl_idname = "bh.toggle_branch"
    bl_label = "Fold / Unfold"
    bl_description = "Fold or unfold the parts that hang on this part"
    layer: bpy.props.StringProperty()

    def execute(self, context):
        ob = core.get_character(context)
        if not ob:
            return {'CANCELLED'}
        folded = set(ob.data.get("bh_folded", "").split("\n")) - {""}
        folded ^= {self.layer}
        ob.data["bh_folded"] = "\n".join(sorted(folded))
        return {'FINISHED'}


# ---------------------------------------------------------------- timeline: all pegs of the character
def show_all_pegs_in_timeline(context):
    """The bottom editor shows every peg of the character (used in Animate)."""
    bottom_to_dopesheet(context)


class BH_OT_timeline_all(bpy.types.Operator):
    bl_idname = "bh.timeline_all"
    bl_label = "Show All Pegs"
    bl_description = "Show the keys of every peg of the character in the Timeline / Dope Sheet"

    def execute(self, context):
        show_all_pegs_in_timeline(context)
        return {'FINISHED'}


classes = (BH_OT_pick_folder, BH_OT_mode_draw, BH_OT_mode_animate, BH_OT_mode_shape, BH_OT_new_shape, BH_OT_point_handles, BH_OT_close_shape,
           BH_OT_new_color, BH_OT_duplicate_color, BH_OT_apply_color, BH_OT_add_peg, BH_OT_peg_all, BH_OT_remove_peg,
           BH_OT_set_parent, BH_OT_set_rest, BH_OT_make_rest, BH_OT_reset_pose, BH_OT_reset, BH_MT_reset_deformers, BH_MT_reset_pegs, BH_MT_reset_all, BH_MT_reset, BH_OT_animate_hover, BH_OT_animate_drag,
           BH_OT_select_shape, BH_OT_shape_tool, BH_OT_width_drag, BH_OT_pick_target, BH_OT_navigate,
           BH_OT_pick_part, BH_OT_toggle_branch, BH_OT_timeline_all, BH_OT_pen_new_shape, BH_OT_new_part,
           BH_OT_layer_order, BH_OT_redraw_part, BH_OT_redraw_back, BH_MT_redraw)
