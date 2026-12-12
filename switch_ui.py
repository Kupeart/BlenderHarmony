"""Switch Peg + Replacement Library: operators and the N-panel section."""
import bpy
from . import core, switch as sw


def _ob(context):
    return core.get_character(context)


def _peg(context, name=""):
    ob = _ob(context)
    if ob is None:
        return None, None
    P = bpy.data.objects.get(name) if name else None
    if P is None:
        P = library_switch(context, ob)
    return ob, (P if sw.is_switch(P) else None)


def _folder_chain(x):
    g = x.parent_group if x is not None else None
    while g is not None:
        yield g
        g = g.parent_group


def library_switch(context, ob):
    """the Switch Peg the library shows: the selected peg if it is one, else the one the active part is in"""
    sel = core.selected_peg(context, ob)
    if sw.is_switch(sel):
        return sel
    L = core.active_layer(ob)
    p = core.layer_peg(L) if L is not None else None
    while core.is_peg(p):                                # a part of a slot: its pegs hang on the Switch Peg
        if sw.is_switch(p):
            return p
        p = p.parent
    for g in _folder_chain(L):
        P = sw.switch_of_folder(ob, g.name)
        if P is not None:
            return P
    return None


def _rebuild_nodes(ob):
    from . import nodes
    t = nodes.tree_for(ob, create=False)
    if t is not None:
        nodes.build_tree(t)


def _redraw(context):
    for a in context.screen.areas if context.screen else ():
        if a.type in {'VIEW_3D', 'DOPESHEET_EDITOR', 'NODE_EDITOR', 'TEXT_EDITOR'}:
            a.tag_redraw()


class BH_OT_make_switch(bpy.types.Operator):
    bl_idname = "bh.make_switch"
    bl_label = "Make Switch Peg"
    bl_description = ("This peg becomes a Switch Peg: what hangs on it becomes its first replacement, and you "
                      "add more (front, 3/4, back...), one showing at a time. No new peg or nodes are made")
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    folder: bpy.props.StringProperty(options={'SKIP_SAVE'})      # (old way: a folder -> a new peg)

    def execute(self, context):
        ob = _ob(context)
        if ob is None:
            return {'CANCELLED'}
        if self.folder and not self.peg:
            r = sw.make_switch(context, ob, self.folder)
        else:
            P = bpy.data.objects.get(self.peg) if self.peg else switch_candidate(context, ob)
            if P is None or not core.is_peg(P):
                self.report({'WARNING'}, "Pick a peg first (right-click its node: Set as Switch Peg)")
                return {'CANCELLED'}
            r = sw.make_switch_from_peg(context, ob, P)
        if isinstance(r, str):
            self.report({'WARNING'}, r)
            return {'CANCELLED'}
        P, W = r
        from . import nodes
        t = nodes.tree_for(ob, create=False)
        if t is not None:
            nodes.build_tree(t)                         # (the nodes show the new switch right away)
        from .ops import select_peg
        select_peg(context, ob, P)
        self.report({'INFO'}, f"'{core.peg_short_name(ob, P)}' is a Switch Peg: add replacements in the "
                              f"Replacements window")
        _redraw(context)
        return {'FINISHED'}


def switch_candidate(context, ob):
    """the peg 'Set as Switch Peg' acts on without a node: the selected peg, else the active part's own peg"""
    P = core.selected_peg(context, ob)
    if P is None:
        L = core.active_layer(ob)
        P = core.layer_peg(L) if L is not None else None
    return P if P is not None and not sw.is_switch(P) else None


class BH_OT_switch_slot(bpy.types.Operator):
    bl_idname = "bh.switch_slot"
    bl_label = "Show Replacement"
    bl_description = "Show this replacement from here on (a stepped key with Rec on)"
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    index: bpy.props.IntProperty(default=-1, options={'SKIP_SAVE'})
    step: bpy.props.IntProperty(default=0, options={'SKIP_SAVE'}, description="-1 / +1: the previous / next one")

    def execute(self, context):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        n = len(sw.slots(ob, P))
        if n == 0:
            return {'CANCELLED'}
        old = sw.current(P)
        i = (old + self.step) % n if self.step else self.index
        if i < 0:
            return {'CANCELLED'}
        if 0 <= old < n and old != i:                    # (its picture as you leave it)
            sw.slot_icon(ob, P, old, context, force=True)
        sw.set_slot(context, ob, P, i)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_switch_add(bpy.types.Operator):
    bl_idname = "bh.switch_add"
    bl_label = "Add Replacement"
    bl_description = "A new replacement: a full copy of the one showing (then redraw it), or an existing folder"
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    folder: bpy.props.StringProperty(options={'SKIP_SAVE'}, description="An existing folder instead of a copy")
    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        if self.folder:
            return self.execute(context)
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        self.name = f"Replacement {len(sw.slots(ob, P)) + 1}"
        return context.window_manager.invoke_props_dialog(self, title="New replacement (a copy of the one showing)",
                                                          confirm_text="Add")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        if self.folder:
            if not sw.add_folder(context, ob, P, self.folder):
                self.report({'WARNING'}, f"'{self.folder}' can't be a replacement here")
                return {'CANCELLED'}
            sw.set_slot(context, ob, P, sw.slots(ob, P).index(self.folder))
        else:
            from . import nodes
            t = nodes.tree_for(ob, create=False)
            snap = nodes.snapshot_layout(t) if t is not None else None   # (the showing one's nodes, now)
            sw._last_copy.clear()
            f = sw.add_copy(context, ob, P, self.name.strip())
            if f is None:
                return {'CANCELLED'}
            if t is not None:
                nodes.build_tree(t, layout_new=False)
                nodes.place_like(t, snap, sw._last_copy)    # the copy's nodes exactly where the original's were
        from . import nodes
        t = nodes.tree_for(ob, create=False)
        if t is not None and self.folder:
            nodes.build_tree(t)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_switch_new(bpy.types.Operator):
    bl_idname = "bh.switch_new"
    bl_label = "New Empty Replacement"
    bl_description = "A new, empty replacement on the same Switch Peg: draw it from scratch"
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        self.name = f"Replacement {len(sw.slots(ob, P)) + 1}"
        return context.window_manager.invoke_props_dialog(self, title="New empty replacement", confirm_text="Add")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        f = sw.add_empty(context, ob, P, self.name.strip() or "Replacement")
        if f is None:
            return {'CANCELLED'}
        from . import nodes
        t = nodes.tree_for(ob, create=False)
        if t is not None:
            nodes.build_tree(t)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_switch_remove(bpy.types.Operator):
    bl_idname = "bh.switch_remove"
    bl_label = "Remove Replacement"
    bl_description = "Take the showing replacement out of the switch (its folder stays). Shift: delete it"
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    delete: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.delete = event.shift
        if self.delete:
            return context.window_manager.invoke_confirm(self, event, title="Delete this replacement and its parts?")
        return self.execute(context)

    def execute(self, context):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        if len(sw.slots(ob, P)) < 2:
            self.report({'INFO'}, "A Switch Peg keeps at least one replacement")
            return {'CANCELLED'}
        i = sw.current(P)
        sw.remove_slot(context, ob, P, i, delete=self.delete)
        _rebuild_nodes(ob)
        sw.set_slot(context, ob, P, min(i, len(sw.slots(ob, P)) - 1), key=False)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_switch_move(bpy.types.Operator):
    bl_idname = "bh.switch_move"
    bl_label = "Move Replacement"
    bl_description = "Move the showing replacement left / right in the library (its keys follow)"
    bl_options = {'REGISTER', 'UNDO'}

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    step: bpy.props.IntProperty(default=1, options={'SKIP_SAVE'})

    def execute(self, context):
        ob, P = _peg(context, self.peg)
        if P is None:
            return {'CANCELLED'}
        sw.move_slot(ob, P, sw.current(P), self.step)
        _rebuild_nodes(ob)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_switch_refresh(bpy.types.Operator):
    bl_idname = "bh.switch_refresh"
    bl_label = "Refresh Thumbnails"
    bl_description = "Draw the library's pictures again (as the replacements look now)"

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})
    layer: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = _ob(context)
        if ob is None:
            return {'CANCELLED'}
        if self.layer:
            L = ob.data.layers.get(self.layer)
            if L is not None:
                for i, _n, _f in sw.library(L):
                    sw.lib_icon(ob, L, i, force=True)
        else:
            ob, P = _peg(context, self.peg)
            if P is not None:
                sw.refresh_thumbs(ob, P, context)
        _redraw(context)
        return {'FINISHED'}


class BH_MT_switch_folders(bpy.types.Menu):
    bl_idname = "BH_MT_switch_folders"
    bl_label = "Add a Folder as a Replacement"

    def draw(self, context):
        lay = self.layout
        ob = _ob(context)
        P = library_switch(context, ob) if ob else None
        if P is None:
            return
        W = sw.switch_folder(ob, P)
        taken = set(sw.slots(ob, P)) | {W.name if W else ""}
        n = 0
        for g in ob.data.layer_groups:
            if g.name in taken or sw.switch_of_folder(ob, g.name) is not None:
                continue
            if W is not None and any(x.name == g.name for x in _folder_chain_g(W)):
                continue
            op = lay.operator("bh.switch_add", text=g.name, icon='FILE_FOLDER')
            op.peg, op.folder = P.name, g.name
            n += 1
        if not n:
            lay.label(text="No other folders")


def _folder_chain_g(g):
    while g is not None:
        yield g
        g = g.parent_group


# ---------------------------------------------------------------- a part's drawing library
class BH_OT_lib_add(bpy.types.Operator):
    bl_idname = "bh.lib_add"
    bl_label = "Add to Library"
    bl_description = "Keep the drawing showing now in this part's library. Shift: every drawing of the part"
    bl_options = {'REGISTER', 'UNDO'}

    all: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.all = self.all or event.shift
        return self.execute(context)

    def execute(self, context):
        ob = _ob(context)
        L = core.active_layer(ob) if ob else None
        if L is None:
            return {'CANCELLED'}
        if self.all:
            n = sw.lib_add_all(L)
            self.report({'INFO'}, f"{n} drawing(s) added")
        elif sw.lib_add(L, context.scene.frame_current) is None:
            self.report({'INFO'}, "No drawing here")
            return {'CANCELLED'}
        _redraw(context)
        return {'FINISHED'}


class BH_OT_lib_use(bpy.types.Operator):
    bl_idname = "bh.lib_use"
    bl_label = "Use This Drawing"
    bl_description = "The exposure under the playhead shows this drawing (the same drawing: fix it once)"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = _ob(context)
        L = core.active_layer(ob) if ob else None
        if L is None or not sw.lib_use(context, L, self.index):
            return {'CANCELLED'}
        from . import htimeline
        try:
            htimeline._refresh_rows(context)
        except Exception:                               # noqa: BLE001
            pass
        _redraw(context)
        return {'FINISHED'}


class BH_OT_lib_remove(bpy.types.Operator):
    bl_idname = "bh.lib_remove"
    bl_label = "Remove from Library"
    bl_description = "Take this drawing out of the library (where it is exposed it stays)"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = _ob(context)
        L = core.active_layer(ob) if ob else None
        if L is None:
            return {'CANCELLED'}
        sw.lib_remove(L, self.index)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_lib_rename(bpy.types.Operator):
    bl_idname = "bh.lib_rename"
    bl_label = "Rename Drawing"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob = _ob(context)
        L = core.active_layer(ob) if ob else None
        if L is None:
            return {'CANCELLED'}
        self.name = next((n for i, n, _f in sw.library(L) if i == self.index), "")
        return context.window_manager.invoke_props_dialog(self, title="Rename drawing", confirm_text="Rename")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob = _ob(context)
        L = core.active_layer(ob) if ob else None
        if L is None:
            return {'CANCELLED'}
        sw._set_name(ob.data, L.name, self.index, self.name.strip())
        _redraw(context)
        return {'FINISHED'}


class BH_OT_pose_save(bpy.types.Operator):
    bl_idname = "bh.pose_save"
    bl_label = "Save Pose"
    bl_description = "Keep the pose of the whole character under a name (pegs, deformers, replacements)"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob = _ob(context)
        self.name = f"Pose {len(sw.pose_names(ob)) + 1}" if ob else "Pose"
        return context.window_manager.invoke_props_dialog(self, title="Save pose", confirm_text="Save")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob = _ob(context)
        if ob is None or not self.name.strip():
            return {'CANCELLED'}
        sw.save_pose(ob, self.name.strip())
        _redraw(context)
        return {'FINISHED'}


class BH_OT_pose_apply(bpy.types.Operator):
    bl_idname = "bh.pose_apply"
    bl_label = "Apply Pose"
    bl_description = "Put this saved pose on the character (keyed with Rec on). Shift: only the selected part"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})
    part_only: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.part_only = event.shift
        return self.execute(context)

    def execute(self, context):
        ob = _ob(context)
        if ob is None:
            return {'CANCELLED'}
        parts = None
        if self.part_only:
            L = core.active_layer(ob)
            parts = [L.name] if L is not None else []
        sw.apply_pose(context, ob, self.name, parts=parts)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_pose_delete(bpy.types.Operator):
    bl_idname = "bh.pose_delete"
    bl_label = "Delete Pose"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = _ob(context)
        if ob is not None:
            sw.delete_pose(ob, self.name)
        _redraw(context)
        return {'FINISHED'}


def draw_poses(col, ob):
    names = sw.pose_names(ob)
    r = col.row(align=True)
    r.label(text="Saved poses", icon='ARMATURE_DATA')
    r.operator("bh.pose_save", text="", icon='ADD')
    for n in names:
        r = col.row(align=True)
        r.operator("bh.pose_apply", text=n, icon='POSE_HLT').name = n
        r.operator("bh.pose_delete", text="", icon='X').name = n


# ---------------------------------------------------------------- the N-panel section
def draw_library(layout, context, ob):
    from .materials import section
    L = core.active_layer(ob)
    P = library_switch(context, ob)
    if P is not None:
        col = section(layout, "replacements", f"Replacement Library · {core.peg_short_name(ob, P)}", 'FILE_FOLDER')
        if col is None:
            return
        names = sw.slots(ob, P)
        cur = sw.current(P)
        g = col.grid_flow(row_major=True, columns=3, even_columns=True, align=False)
        for i, nm in enumerate(names):
            box = g.box() if i == cur else g.column()
            c = box.column(align=True)
            c.template_icon(icon_value=sw.slot_icon(ob, P, i, context), scale=4.0)
            op = c.operator("bh.switch_slot", text=nm, depress=i == cur)
            op.peg, op.index = P.name, i
            G = sw.slot_node(ob, nm)
            if i == cur and G is not None:
                c.prop(G, "name", text="")
        col.operator("bh.replacements_window", text="Open Replacements Window  (Shift+R)", icon='WINDOW').peg = P.name
        r = col.row(align=True)
        r.operator("bh.switch_add", text="Duplicate", icon='DUPLICATE').peg = P.name
        r.operator("bh.switch_new", text="New", icon='ADD').peg = P.name
        r.menu("BH_MT_switch_folders", text="", icon='FILE_FOLDER')
        r.operator("bh.switch_remove", text="", icon='REMOVE').peg = P.name
        r = col.row(align=True)
        op = r.operator("bh.switch_move", text="", icon='TRIA_LEFT')
        op.peg, op.step = P.name, -1
        op = r.operator("bh.switch_move", text="", icon='TRIA_RIGHT')
        op.peg, op.step = P.name, 1
        r.operator("bh.switch_refresh", text="Refresh", icon='FILE_REFRESH').peg = P.name
        from .shell import tips
        if tips():
            col.label(text="Click a picture to switch · [ ] in Animate", icon='INFO')
        return
    if L is None:
        return
    folder = L.parent_group
    col = section(layout, "drawlib", f"Drawing Library · {L.name}", 'IMAGE_DATA', default_open=False)
    if col is None:
        return
    lib = sw.library(L)
    if lib:
        cur = sw.lib_current(context, L)
        g = col.grid_flow(row_major=True, columns=3, even_columns=True, align=False)
        for i, nm, _fn in lib:
            box = g.box() if i == cur else g.column()
            c = box.column(align=True)
            c.template_icon(icon_value=sw.lib_icon(ob, L, i), scale=3.0)
            r = c.row(align=True)
            r.operator("bh.lib_use", text=nm, depress=i == cur).index = i
            r.operator("bh.lib_rename", text="", icon='GREASEPENCIL').index = i
            r.operator("bh.lib_remove", text="", icon='X').index = i
    r = col.row(align=True)
    r.operator("bh.lib_add", text="Add Drawing", icon='ADD')
    r.operator("bh.lib_add", text="Add All", icon='DOCUMENTS').all = True
    r.operator("bh.switch_refresh", text="", icon='FILE_REFRESH').layer = L.name



class _Replacements:
    """Replacements (Switch Pegs) and a part's drawing library: in every room"""
    bl_label = "Replacements"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Harmony"
    bl_order = 5

    @classmethod
    def poll(cls, context):
        return core.get_character(context) is not None

    def draw_header(self, context):
        self.layout.label(text="", icon='FILE_REFRESH')

    def draw(self, context):
        ob = core.get_character(context)
        lay = self.layout
        P = library_switch(context, ob)
        if P is None:
            C = switch_candidate(context, ob)
            if C is not None:
                lay.operator("bh.make_switch", text=f"Set '{core.peg_short_name(ob, C)}' as Switch Peg",
                             icon='FILE_REFRESH').peg = C.name
            else:
                lay.label(text="Select a peg, or right-click its node: Set as Switch Peg", icon='INFO')
        draw_library(lay, context, ob)


class BH_PT_replacements(_Replacements, bpy.types.Panel):
    bl_idname = "BH_PT_replacements"


class BH_PT_replacements_item(_Replacements, bpy.types.Panel):
    """the same in the Item tab (the rooms' sidebar lands there, like the main Harmony panel)"""
    bl_idname = "BH_PT_replacements_item"
    bl_category = "Item"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        try:
            from .shell import current_room, harmony_mode
            return core.get_character(context) is not None and current_room(context) is not None and harmony_mode()
        except Exception:                               # noqa: BLE001
            return False


classes = (BH_OT_switch_new, BH_OT_make_switch, BH_OT_switch_slot, BH_OT_switch_add, BH_OT_switch_remove, BH_OT_switch_move,
           BH_OT_switch_refresh, BH_MT_switch_folders, BH_OT_lib_add, BH_OT_lib_use, BH_OT_lib_remove,
           BH_OT_lib_rename, BH_OT_pose_save, BH_OT_pose_apply, BH_OT_pose_delete)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    sw.unregister()
