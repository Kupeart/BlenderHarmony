"""The single 'Harmony' sidebar panel."""
import bpy
from . import core
from .shell import tips


_DEPTH = {}


def _folded(ob):
    return set(ob.data.get("bh_folded", "").split("\n")) - {""}


class BH_UL_parts(bpy.types.UIList):
    """Parts as a tree: what hangs on what, foldable. Parts sharing a peg are marked 'shared'."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        ob = core.get_character(context)
        depth = _DEPTH.get(item.name, 0)
        # (12-12 rs8: the icon group took half the row and names shrank to "Must…", "T": the name gets most of it)
        sp = layout.split(factor=0.64, align=True)
        row = sp.row(align=True)
        if depth:
            ind = row.row(align=True)
            ind.scale_x = 0.55                          # (a narrower step per level)
            for _ in range(depth):
                ind.label(text="", icon='BLANK1')
        kids = core.layer_children(ob, item) if ob else []
        if kids:
            fold = item.name in _folded(ob)
            row.operator("bh.toggle_branch", text="", icon='RIGHTARROW' if fold else 'DOWNARROW_HLT',
                         emboss=False).layer = item.name
        else:
            row.label(text="", icon='BLANK1')
        peg = core.layer_peg(item)
        row.label(text=item.name, icon='PIVOT_CURSOR' if peg else 'OUTLINER_DATA_GP_LAYER')
        sub = sp.row(align=True)
        sub.alignment = 'RIGHT'
        from . import masks
        if item.name in masks.matte_only(ob):
            sub.label(text="", icon='GHOST_ENABLED')
        ms = masks.masks_of(item)
        if any(not inv for _, inv in ms):
            sub.label(text="", icon='SELECT_INTERSECT')
        if any(inv for _, inv in ms):
            sub.label(text="", icon='SELECT_SUBTRACT')
        if item.name in masks.split_map(ob):
            sub.label(text="", icon='MOD_LINEART')
        if peg and len([u for u in core.peg_users(ob, peg) if u.name not in core.aux_layer_names(ob)]) > 1:
            sub.label(text="", icon='LINKED')          # shared with another part (its own Lines twin doesn't count)
        elif not peg:
            sub.label(text="no peg")
        sub.prop(item, "hide", text="", emboss=False, icon='HIDE_ON' if item.hide else 'HIDE_OFF')
        sub.prop(item, "lock", text="", emboss=False, icon='LOCKED' if item.lock else 'UNLOCKED')

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        ob = core.get_character(context)
        n = len(items)
        if ob is None or n == 0:
            return [self.bitflag_filter_item] * n, []
        tree = core.layer_tree(ob)
        folded = _folded(ob)
        _DEPTH.clear()
        _DEPTH.update({L.name: d for L, d in tree})
        hidden = set()
        for L, d in tree:                     # hide everything under a folded part
            if L.name in folded:
                stack = list(core.layer_children(ob, L))
                while stack:
                    c = stack.pop()
                    hidden.add(c.name)
                    stack += core.layer_children(ob, c)
        from . import masks
        hidden |= core.aux_layer_names(ob)          # a lines twin follows its part, a deformer is a node: not listed
        pos = {L.name: i for i, (L, d) in enumerate(tree)}
        names = [it.name for it in items]
        flt = [0 if nm in hidden else self.bitflag_filter_item for nm in names]
        neworder = [pos.get(nm, i) for i, nm in enumerate(names)]
        return flt, neworder


def draw_character_card(layout, context, ob):
    """the character at the top: its icon, name picker and what it is made of"""
    sc = context.scene
    card = layout.box().row(align=False)
    pic = card.column()
    pic.scale_y = 1.6
    pic.label(text="", icon='OUTLINER_OB_GREASEPENCIL' if ob is not None else 'QUESTION')
    info = card.column(align=True)
    r = info.row(align=True)
    r.prop(sc, "bh_character", text="")
    if ob is not None:
        r.operator("bh.rename_character", text="", icon='GREASEPENCIL')
    if ob is not None:
        parts = len([L for L in ob.data.layers if L.name not in core.aux_layer_names(ob)])
        pegs = len(core.all_pegs(ob))
        from .room3d import kind
        k = kind(ob)
        info.label(text=f"{'2D rig' if k == 'RIG' else '2D drawing'} · {parts} parts · {pegs} pegs")


class BH_OT_rename_character(bpy.types.Operator):
    bl_idname = "bh.rename_character"
    bl_label = "Rename Character"
    bl_description = "Rename the character (its pegs, deformers and 3D placement follow)"
    bl_options = {'REGISTER', 'UNDO'}
    new_name: bpy.props.StringProperty(name="Name")

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        self.new_name = ob.name
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        ob = core.get_character(context)
        new = self.new_name.strip()
        if ob is None or not new or new == ob.name:
            return {'CANCELLED'}
        old = ob.name
        ob.name = new
        new = ob.name                                    # (Blender may add .001)
        if ob.data.users == 1:
            ob.data.name = new
        from .room3d import PLACE_KEY
        for o in bpy.data.objects:
            if o.get("bh_character") == old:
                o["bh_character"] = new
                if o.name.startswith(old + " · "):
                    o.name = new + o.name[len(old):]
            if o.get(PLACE_KEY) == old:
                o[PLACE_KEY] = new
                if o.name == f"{old} (shot)":
                    o.name = f"{new} (shot)"
        self.report({'INFO'}, f"Character renamed: {new}")
        return {'FINISHED'}


class _HarmonyPanel:
    """the Harmony panel's drawing (two panels use it: the Harmony tab and, in the rooms, the Item tab)"""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_label = "Blender Harmony"

    def draw_header_preset(self, context):
        from .shell import prefs
        p = prefs()
        if p is not None:
            self.layout.prop(p, "show_tips", text="", icon='INFO', emboss=p.show_tips)
        self.layout.operator("bh.shortcuts", text="", icon='QUESTION', emboss=False)

    def draw_colors(self, layout, ob, context):
        box = layout.box()
        col = box.column(align=True)
        head = col.row(align=True)
        head.label(text="Colors", icon='COLOR')
        head.operator("bh.new_color", text="", icon='ADD')
        head.operator("bh.duplicate_color", text="", icon='DUPLICATE')
        if ob.data.materials:
            col.template_list("MATERIAL_UL_matslots", "", ob, "material_slots", ob, "active_material_index", rows=3)
        mat = ob.active_material
        if mat and mat.grease_pencil:
            g = mat.grease_pencil
            r = col.row(align=True)
            r.prop(g, "show_stroke", text="Line")
            r.prop(g, "color", text="")
            r = col.row(align=True)
            r.prop(g, "show_fill", text="Fill")
            r.prop(g, "fill_color", text="")
            if context.mode == 'EDIT_GREASE_PENCIL':
                col.operator("bh.apply_color", icon='BRUSH_DATA')

    def draw_masks(self, layout, ob, L, context):
        from . import masks
        if L is None:
            return
        L = masks.source_of(ob, L)
        from .materials import section
        col = section(layout, "masks", f"Masks · {L.name}", 'MOD_MASK', default_open=False,
                      extra=lambda r: r.prop(context.scene, "bh_show_masks", text="", emboss=False,
                                             icon='HIDE_OFF' if context.scene.bh_show_masks else 'HIDE_ON'))
        if col is None:
            return
        col = col.column(align=True)
        for name, inv in masks.masks_of(L):
            r = col.row(align=True)
            r.label(text=("cut by  " if inv else "inside  ") + name, icon='SELECT_SUBTRACT' if inv else 'SELECT_INTERSECT')
            r.operator("bh.remove_mask", text="", icon='X').matte = name
        r = col.row(align=True)
        r.operator("bh.pick_matte", text="Mask by…  (M)", icon='SELECT_INTERSECT').invert = False
        r.operator("bh.pick_matte", text="Cut by…  (Shift+M)", icon='SELECT_SUBTRACT').invert = True
        col.operator("bh.mask_below", text="Mask Onto Below", icon='SELECT_INTERSECT')
        r = col.row(align=True)
        is_split = L.name in masks.split_map(ob)
        r.operator("bh.split_lines", text="Join Lines / Colour" if is_split else "Split Lines / Colour",
                   icon='MOD_LINEART', depress=is_split)
        if masks.used_as_matte(ob, L) or L.name in masks.matte_only(ob):
            r.operator("bh.matte_only", text="Matte Only", icon='GHOST_ENABLED',
                       depress=L.name in masks.matte_only(ob))

    def draw_rig_ops(self, col, ob, L, peg, sel, context, sc):
        """pivot · deformer · hang on / share · navigation · peg all"""
        r = col.row(align=True)
        r.scale_y = 1.3
        if peg:
            r.operator("bh.pivot_edit", text="Move Pivot", icon='PIVOT_CURSOR', depress=sc.bh_pivot_edit)
        else:
            r.operator("bh.add_peg", text="+ Peg", icon='PIVOT_CURSOR')
        r.operator("bh.remove_peg", text="", icon='X')
        if peg:
            r = col.row(align=True)
            r.prop(sc, "bh_pivot", text="")                 # (in the part's own space: same on every frame)
        from . import envelope, envelope_ui
        e = envelope.envelope_of(ob, L)
        r = col.row(align=True)
        r.operator_context = 'INVOKE_DEFAULT'
        if envelope_ui.testing(context) is not None and envelope_ui.editing(context) is None:
            r.scale_y = 1.3
            r.operator("bh.deformer_end_test", text="End Test (back to edit)", icon='GREASEPENCIL').edit = True
            r.operator("bh.deformer_end_test", text="Done", icon='CHECKMARK').edit = False
        elif envelope_ui.editing(context) is not None:
            r.scale_y = 1.3
            r.operator("bh.deformer_accept", text="Test", icon='PLAY').test = True
            r.operator("bh.deformer_accept", text="Accept", icon='CHECKMARK').test = False
            r.operator("bh.deformer_cancel", text="Cancel", icon='X')
            if tips():
                col.label(text="Pen: outline (close it), then click inside = inner point", icon='INFO')
        elif e is None:
            r.operator("bh.add_deformer", text="Add Deformer", icon='MOD_LATTICE')
        elif envelope.is_empty(e):
            r.operator("bh.deformer_edit", text="Create Deformer", icon='ADD').env = e.name
            r.operator("bh.remove_envelope", text="", icon='X')
        elif envelope.drive_kind(e):                     # made from Puppet / Temp Rig: posed, not edited
            r.operator("bh.deformer_bake", text="Bake to Drawings", icon='CHECKMARK').env = e.name
            r.operator("bh.remove_envelope", text="", icon='X')
            col.prop(e, "bh_env_soft", text="Soft", slider=True)
            col.prop(e, "bh_env_ride", text="Ride On")
            col.prop(e, "bh_env_width", text="Width Follows")
            if envelope.drive_kind(e) == 'BONES':
                r2 = col.row(align=True)
                r2.prop(e, "bh_env_bind", expand=True)
                col.prop(context.scene, "bh_st_heat", text="Heat Map", toggle=True, icon='COLOR')
            if tips():
                col.label(text="Pose its " + ("pins" if envelope.drive_kind(e) == 'PUPPET' else "joints")
                          + " with the Animate tool", icon='INFO')
        else:
            r.operator("bh.deformer_edit", text="Edit Deformer", icon='MOD_LATTICE').env = e.name
            r.operator("bh.deformer_fit", text="", icon='FULLSCREEN_EXIT').env = e.name
            r.operator("bh.remove_envelope", text="", icon='X')
            from .ops import remembered_select_tool
            lasso = remembered_select_tool(context) == "builtin.select_lasso"
            r.operator("bh.env_select_tool", text="", icon='SELECT_SET', depress=not lasso).tool = 'BOX'
            r.operator("bh.env_select_tool", text="", icon='MOD_CURVE', depress=lasso).tool = 'LASSO'
            col.prop(e, "bh_env_soft", text="Soft", slider=True)
            col.prop(e, "bh_env_reach", text="Reach (0 = Infinite)", slider=True)
            col.prop(e, "bh_env_ride", text="Ride On")
            col.prop(e, "bh_env_width", text="Width Follows")
            if tips():
                col.label(text="Animate: click a green point or Tab · double-click = its island · drag empty = box", icon='INFO')
        col.separator()
        r = col.row(align=True)
        r.operator("bh.pick_target", text="Hang on…  (P)", icon='LINKED').action = 'HANG'
        r.operator("bh.pick_target", text="Share peg  (Shift+P)", icon='LINK_BLEND').action = 'SHARE'
        if peg:
            par = core.layer_parent_layer(ob, L)
            parent_name = par.name if par else "nothing (top)"
            if core.rides_shared_peg(ob, L):                  # (Crown on the Head's peg: it hangs on the head)
                own = core.peg_owner(ob, peg)
                parent_name = f"{own.name if own else peg.name} (shares its peg)"
            col.operator_menu_enum("bh.set_parent", "target", text=f"Hangs on: {parent_name}", icon='TRIA_DOWN')
        r = col.row(align=True)
        r.operator("bh.navigate", text="", icon='TRIA_UP').direction = 'PARENT'
        r.operator("bh.navigate", text="", icon='TRIA_DOWN').direction = 'CHILD'
        r.operator("bh.navigate", text="", icon='TRIA_LEFT').direction = 'PREV'
        r.operator("bh.navigate", text="", icon='TRIA_RIGHT').direction = 'NEXT'
        if tips():
            r.label(text="B · Shift+B · [ ]")
        col.menu("BH_MT_redraw", text="Redraw This Part  (D)", icon='GREASEPENCIL')
        col.separator()
        col.operator("bh.peg_all", icon='STICKY_UVS_DISABLE')


    def draw_rig(self, layout, ob, context, stage=None):
        """Parts tree · Rig · Masks · Pose (stage: None = everything, 'BUILD' / 'ANIMATE' = the Rig room)"""
        sc = context.scene
        from .materials import section

        def head(r):
            if stage is not None:
                pass                                    # (Rig Nodes: in the Harmony top bar now)
            else:
                r.operator("bh.open_rig_nodes", text="Nodes", icon='NODETREE')
                r.operator("bh.make_workspace", text="", icon='WORKSPACE')
        body = section(layout, "hierarchy", "Hierarchy", 'OUTLINER', extra=head)
        if body is not None:
            body.template_list("BH_UL_parts", "", ob.data, "layers", sc, "bh_layer_index", rows=9)

        L = core.active_layer(ob)
        peg = core.layer_peg(L)
        sel = core.selected_peg(context, ob)
        title = f"Rig · group peg {sel.name}" if (sel is not None and sel != peg) else (f"Rig · {L.name}" if L else "Rig")
        col = section(layout, "rig_ops", title, 'CON_PIVOT')
        if col is not None:
            self.draw_rig_ops(col.column(align=True), ob, L, peg, sel, context, sc)

        self.draw_masks(layout, ob, L, context)

        col = section(layout, "pose", "Rest pose · no keys" if stage == 'BUILD' else
                      ("Pose · recording" if stage == 'ANIMATE' else "Pose"), 'POSE_HLT')
        if col is None:
            return
        col = col.column(align=True)
        if (sel or peg) is not None:                     # the pose counted from rest (0 = rest), like Harmony
            g = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            g.prop(sc, "bh_pose", index=0, text="X")
            g.prop(sc, "bh_pose", index=1, text="Y")
            g.prop(sc, "bh_pose", index=2, text="Turn °")
            g.prop(sc, "bh_pose", index=3, text="Scale")
            col.separator()
        if stage != 'ANIMATE':
            col.operator("bh.set_rest", icon='CHECKMARK')
        sp = sel or peg
        if sp is not None and core.peg_is_animated(sp):
            col.operator("bh.make_rest", text="Make Rest Pose (clear its keys)", icon='KEY_DEHLT').all = False
        if stage != 'BUILD':
            col.operator("bh.key_all", icon='DECORATE_KEYFRAME')
        r = col.row(align=True)
        r.operator("bh.reset_pose", text="Reset Part").all = False
        r.operator("bh.reset_pose", text="Reset All").all = True
        if stage != 'BUILD':
            col.separator()
            from .switch_ui import draw_poses
            draw_poses(col, ob)
        if stage is None:
            col.prop(sc, "bh_autokey", text="Auto Key", icon='REC')


    def draw(self, context):
        layout = self.layout
        sc = context.scene
        from .shell import in_room
        if in_room(context, '3D'):                      # the 3D room: the shot, not the drawing
            from . import room3d
            room3d.draw_panel(layout, context)
            return
        ob = core.get_character(context)
        draw_character_card(layout, context, ob)
        if ob is None:
            layout.label(text="Select or pick a Grease Pencil object", icon='INFO')
            return
        from . import rig_doctor
        _w = rig_doctor.warnings(ob)
        if _w:                                          # (Rig Doctor: something needs you)
            box = layout.box()
            for t_ in _w[:3]:
                box.label(text=t_, icon='ERROR')
            box.operator("bh.check_rig", icon='CHECKMARK')

        from .shell import in_room
        if in_room(context, 'RIG'):                     # the Rig room: no drawing tools, the rig up front
            self.draw_rig(layout, ob, context, stage='ANIMATE' if sc.bh_autokey else 'BUILD')
            return

        draw_room = in_room(context, 'DRAW')
        if not draw_room:                       # the Draw room picks these from its toolbar (Pen · Brush · …)
            row = layout.row(align=True)
            row.scale_y = 1.7
            row.operator("bh.mode_draw", icon='GREASEPENCIL', depress=context.mode == 'PAINT_GREASE_PENCIL')
            row.operator("bh.mode_shape", icon='IPO_BEZIER', depress=context.mode == 'EDIT_GREASE_PENCIL')
            from .tool import tool_active
            row.operator("bh.mode_animate", icon='ARMATURE_DATA', depress=context.mode == 'OBJECT' and tool_active(context))
        from .tools2d import _active_tool
        paint_tool = _active_tool(context, 'PAINT_GREASE_PENCIL') if context.mode == 'PAINT_GREASE_PENCIL' else None

        from .materials import section
        if context.mode == 'EDIT_GREASE_PENCIL':
            col = section(layout, "tool_shape", "Shape tools", 'IPO_BEZIER') or layout.column()
            col = col.column(align=True)
            from .tool import current_tool_id
            is_pen = current_tool_id(context) == "builtin.pen"
            r = col.row(align=True)
            r.scale_y = 1.2
            r.operator("bh.shape_tool", text="Bezier", icon='IPO_BEZIER', depress=is_pen).tool = 'PEN'
            from .ops import remembered_select_tool
            st = remembered_select_tool(context)
            sel_icon = {"builtin.select_box": 'SELECT_SET', "builtin.select_lasso": 'MOD_CURVE',
                        "builtin.select_circle": 'MESH_CIRCLE', "builtin.select": 'RESTRICT_SELECT_OFF'}[st]
            r.operator("bh.shape_tool", text="Edit  (Q)", icon=sel_icon, depress=not is_pen).tool = 'SELECT'
            r2 = col.row(align=True)
            r2.label(text="empty-space drag:" if tips() else "Drag:")
            for key, ic, tid in (("BOX", 'SELECT_SET', "builtin.select_box"), ("LASSO", 'MOD_CURVE', "builtin.select_lasso"),
                                 ("CIRCLE", 'MESH_CIRCLE', "builtin.select_circle")):
                r2.operator("bh.shape_tool", text="", icon=ic, depress=st == tid).tool = key
            if not tips():
                pass
            elif is_pen:
                col.label(text="click = point · drag = curve", icon='INFO')
                col.label(text="Alt+click a line = add point", icon='PLUS')
                col.label(text="Ctrl+Shift+click = new shape", icon='ADD')
                col.label(text="edit points: press Q", icon='RESTRICT_SELECT_OFF')
                col.label(text="drag + Alt = sharp corner", icon='HANDLE_FREE')
            else:
                col.label(text="drag a point / handle = move it", icon='INFO')
                col.label(text="handle: Alt = sharp · Shift = smooth", icon='HANDLE_FREE')
                col.label(text="Shift+click a point = add to selection", icon='ADD')
                col.label(text="Ctrl+click a line = new point", icon='PLUS')
            if tips():
                col.label(text="hold W + move = line width", icon='MOUSE_MOVE')
                col.label(text="Shift+A = ready shapes · PgUp / PgDn = order", icon='MESH_DATA')
                col.label(text="Alt + right click a part = work on it", icon='RESTRICT_SELECT_OFF')
            r = col.row(align=True)
            r.scale_y = 1.2
            r.operator("bh.new_shape", icon='ADD')
            r.operator("bh.close_shape", icon='MESH_CIRCLE')
            r.operator("bh.symmetrize", text="", icon='MOD_MIRROR')
            r = col.row(align=True)
            r.operator("bh.point_handles", text="No Handles", icon='HANDLE_VECTOR').mode = 'NONE'
            r.operator("bh.point_handles", text="Smooth", icon='HANDLE_AUTO').mode = 'SMOOTH'
            col.operator("bh.to_curves", text="Convert to Curves", icon='CURVE_BEZCURVE')
            L_ = core.active_layer(ob) if ob is not None else None
            fr_ = L_.current_frame() if L_ is not None else None
            npt = len(fr_.drawing.attributes["position"].data) if fr_ is not None and fr_.drawing is not None \
                and fr_.drawing.attributes.get("position") is not None else 0
            col.operator("bh.simplify_drawing", text=f"Simplify Drawing  ({npt:,} points)", icon='MOD_DECIM')
            r = col.row(align=True)                       # (12-12) one line only: the selected one(s)
            r.operator("bh.clean_line", text="Smooth Line", icon='SMOOTHCURVE').mode = 'SMOOTH'
            r.operator("bh.clean_line", text="Simplify Line", icon='IPO_LINEAR').mode = 'SIMPLIFY'
            col.separator()
            col.prop(sc, "bh_shape_width", text="Width", slider=True)
            col.prop(sc, "bh_shape_smooth", text="Smoothness", slider=True)
            r = col.row(align=True)
            r.prop(sc, "bh_autoweld", text="Auto Weld", icon='AUTOMERGE_ON' if sc.bh_autoweld else 'AUTOMERGE_OFF')
            r.prop(sc, "bh_autolock", text="Auto Lock", icon='LOCKED' if sc.bh_autolock else 'UNLOCKED')
        elif context.mode == 'PAINT_GREASE_PENCIL' and (paint_tool not in ("builtin.brush", "bh.plain_brush") or not draw_room or tips()):
            # (the Brush's Type / Size / Strength / Tip are in the material: no empty Brush section)
            title = {"builtin_brush.Erase": "Eraser", "builtin.trim": "Cutter",
                     "builtin.brush": "Pencil"}.get(paint_tool, "Brush")
            col = section(layout, "tool_draw", title, 'GREASEPENCIL') or layout.column()
            col = col.column(align=True)
            if paint_tool == "builtin.trim":
                if tips():
                    col.label(text="Drag across lines: the pieces between crossings go", icon='INFO')
                br = None
            elif paint_tool in ("builtin.brush", "bh.plain_brush"):
                br = None                               # (Type, Size, Strength, Tip live in the material)
            else:
                br = context.tool_settings.gpencil_paint.brush
            if br is not None:
                ts = context.tool_settings
                ups = getattr(ts.gpencil_paint, "unified_paint_settings", None) or getattr(ts, "unified_paint_settings", None)
                sz = ups if (ups is not None and getattr(ups, "use_unified_size", False)) else br
                col.prop(sz, "size", text="Size", slider=True)
                col.prop(br, "strength", text="Strength", slider=True)
                col.separator()
            if not draw_room:
                r = col.row(align=True)
                r.operator("bh.new_part", text="New Part", icon='ADD')
                r.prop(sc, "bh_autolock", text="Auto Lock", icon='LOCKED' if sc.bh_autolock else 'UNLOCKED')
            if tips():
                col.label(text="Ctrl+N: new part", icon='ADD')
                col.label(text="Alt + right click a part: draw on it", icon='INFO')
                col.label(text="PgUp / PgDn: part forward / back", icon='SORT_DESC')

        from . import materials
        materials.draw_panel(layout, ob, context,        # Materials list · Edit Material
                             brushes=paint_tool in (None, "builtin.brush", "bh.plain_brush") and context.mode != 'OBJECT')
        from .shell import in_room
        if in_room(context, 'DRAW'):                    # layers are in the timeline, the rig is in the Rig room
            from .nodes import rig_nodes_area
            L = core.active_layer(ob)
            peg = core.layer_peg(L)
            body = section(layout, "draw_rig", f"Rig · {L.name}" if L else "Rig", 'CON_PIVOT', default_open=False)
            if body is None:
                return
            r = body.row(align=True)
            if peg:
                r.operator("bh.pivot_edit", text="Move Pivot", icon='PIVOT_CURSOR', depress=sc.bh_pivot_edit)
            else:
                r.operator("bh.add_peg", text="+ Peg", icon='PIVOT_CURSOR')
            r.operator("bh.pick_target", text="Hang on…", icon='LINKED').action = 'HANG'
            return                                      # (Rig Nodes: in the Harmony top bar now)

        self.draw_rig(layout, ob, context)



class BH_PT_main(_HarmonyPanel, bpy.types.Panel):
    bl_idname = "BH_PT_main"
    bl_category = "Harmony"


class BH_PT_main_item(_HarmonyPanel, bpy.types.Panel):
    """the same panel in Blender's default "Item" tab (harmony rooms): Blender 5.2 no longer lets an add-on pick the
    side panel's tab, so when the sidebar lands on Item the Harmony panel is still right there"""
    bl_idname = "BH_PT_main_item"
    bl_category = "Item"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        try:
            from .shell import current_room, harmony_mode
            return harmony_mode() and current_room(context) is not None
        except Exception:                               # noqa: BLE001
            return False

def _layer_index_get(self):
    import bpy as _b
    ob = core.get_character(_b.context)
    if not ob or ob.data.layers.active is None:
        return -1
    return list(ob.data.layers).index(ob.data.layers.active)


def _layer_index_set(self, i):
    import bpy as _b
    ob = core.get_character(_b.context)
    if not ob:
        return
    layers = ob.data.layers
    if 0 <= i < len(layers):
        from .ops import select_part
        select_part(_b.context, ob, layers[i])


def _width_update(self, context):
    from .ops import set_pen_size, apply_shape_settings
    set_pen_size(context)
    apply_shape_settings(context, smooth=False)


def _smooth_update(self, context):
    from .ops import apply_shape_settings
    apply_shape_settings(context, width=False)


def _pivot_get(self):
    """the pivot in the part's own drawing space: it stays the same on every frame (it moves with the part)"""
    import bpy as _b
    ob = core.get_character(_b.context)
    L = core.active_layer(ob) if ob else None
    peg = core.layer_peg(L) if L else None
    if not peg:
        return (0.0, 0.0)
    local = core.layer_world_matrix(ob, L).inverted() @ peg.matrix_world.translation
    return (local.x, local.z)


def _pivot_set(self, value):
    """move the pivot (the drawing stays put). An animated peg keeps its keys and turns around the new point"""
    import bpy as _b
    from mathutils import Vector, Matrix
    ctx = _b.context
    ob = core.get_character(ctx)
    L = core.active_layer(ob) if ob else None
    peg = core.layer_peg(L) if L else None
    if not peg:
        return
    lw = core.layer_world_matrix(ob, L)
    old_local = lw.inverted() @ peg.matrix_world.translation
    world = lw @ Vector((value[0], old_local.y, value[1]))
    core.move_pivot(ctx, ob, peg, world)            # (animated: keys kept, turns around the new point)


# ---------------------------------------------------------------- the pose, counted from the rest pose (0 = rest)
def _pose_peg(context):
    ob = core.get_character(context)
    if ob is None:
        return None
    return core.selected_peg(context, ob) or core.layer_peg(core.active_layer(ob))


def _rest_of(peg):
    from mathutils import Matrix
    r = peg.get(core.REST_KEY)
    return Matrix([r[0:4], r[4:8], r[8:12], r[12:16]]) if r else core.basis(peg)


def _pose_get(self):
    import bpy as _b, math
    peg = _pose_peg(_b.context)
    if peg is None:
        return (0.0, 0.0, 0.0, 1.0)
    R = _rest_of(peg)
    loc, rot, scl = R.decompose()
    d = R.to_3x3().inverted() @ (core.basis(peg).translation - loc)          # in the peg's own axes
    dr = peg.rotation_euler[1] - R.to_euler('XYZ')[1]
    s0 = (scl.x + scl.z) / 2 or 1.0
    s1 = (peg.scale.x + peg.scale.z) / 2
    return (d.x * scl.x, d.z * scl.z, math.degrees(dr), s1 / s0)


def _pose_set(self, value):
    import bpy as _b, math
    from mathutils import Vector
    ctx = _b.context
    peg = _pose_peg(ctx)
    if peg is None:
        return
    R = _rest_of(peg)
    loc, rot, scl = R.decompose()
    off = R.to_3x3() @ Vector((value[0] / (scl.x or 1), 0.0, value[1] / (scl.z or 1)))
    peg.location = loc + off
    e = peg.rotation_euler.copy()
    e[1] = R.to_euler('XYZ')[1] + math.radians(value[2])
    peg.rotation_euler = e
    k = value[3] if value[3] > 1e-4 else 1e-4
    peg.scale = (scl.x * k, peg.scale.y, scl.z * k)
    if ctx.scene.bh_autokey:
        core.key_peg(peg)
        from .shape_watch import rebase_peg
        rebase_peg(peg)


def _autolock_update(self, context):
    ob = core.get_character(context)
    if ob is None:
        return
    from .ops import apply_autolock, unlock_all
    if self.bh_autolock:
        apply_autolock(context, ob)
    else:
        unlock_all(ob)


def _gp_poll(self, obj):
    return obj.type == 'GREASEPENCIL'


def _rec_update(self, context):
    from . import theme
    theme.recording(self.bh_autokey)


def register_props():
    S = bpy.types.Scene
    S.bh_character = bpy.props.PointerProperty(type=bpy.types.Object, poll=_gp_poll, name="Character",
                                               description="The Grease Pencil object you animate")
    S.bh_layer_index = bpy.props.IntProperty(get=_layer_index_get, set=_layer_index_set)
    S.bh_part_selected = bpy.props.BoolProperty(default=False)
    S.bh_autokey = bpy.props.BoolProperty(default=False, name="Record", update=_rec_update,
                                          description="REC: moving a part keys it on this frame (Animate). "
                                                      "Off: moving a part sets its rest pose (Build), no keys")
    S.bh_pose = bpy.props.FloatVectorProperty(
        name="Pose", size=4, get=_pose_get, set=_pose_set, precision=2, step=1,
        description="The selected peg, counted from its rest pose: X, Y move · turn (degrees) · scale (1 = rest). "
                    "0 / 0 / 0 / 1 = rest. With REC on, a change is keyed")
    S.bh_pivot = bpy.props.FloatVectorProperty(
        name="Pivot", size=2, subtype='XYZ', get=_pivot_get, set=_pivot_set, precision=3, step=1,
        description="Where the selected part turns (X, Y in the part's own drawing space - the same on every "
                    "frame). Editable also when the peg has keys: its motion is kept")
    S.bh_shape_width = bpy.props.FloatProperty(
        name="Width", default=0.03, min=0.0005, soft_max=0.3, step=0.1, precision=3, subtype='DISTANCE',
        update=_width_update, description="Line width of new shapes (and of the selected shapes)")
    S.bh_autolock = bpy.props.BoolProperty(
        name="Auto Lock", default=True, update=_autolock_update,
        description="While drawing or editing shapes, only the selected part can be changed (the others are locked)")
    S.bh_autoweld = bpy.props.BoolProperty(
        name="Auto Weld", default=True,
        description="Let go of a point on another point or line and it snaps there: on its own start the "
                    "shape closes, on the end of another open shape the two join")
    S.bh_shape_smooth = bpy.props.IntProperty(
        name="Smoothness", default=32, min=1, soft_max=64, max=256, update=_smooth_update,
        description="How dense/smooth the curves are (selected shapes, and shapes when you Close them)")


def unregister_props():
    S = bpy.types.Scene
    for p in ("bh_character", "bh_layer_index", "bh_part_selected", "bh_autokey",
              "bh_shape_width", "bh_shape_smooth", "bh_pivot", "bh_pose", "bh_autolock", "bh_autoweld"):
        if hasattr(S, p):
            delattr(S, p)


classes = (BH_UL_parts, BH_OT_rename_character, BH_PT_main, BH_PT_main_item)
