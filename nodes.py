"""Harmony Rig node window: see and connect parts (drawings) and pegs, like Toon Boom's Node View.

The scene is always the source of truth.  The node tree is a view + editor of it:
  * scene -> tree : nodes/links are rebuilt from the layers and pegs (positions are kept)
  * tree  -> scene: when the user connects or cuts a link, the parenting / draw order is applied,
                    then the tree is rebuilt from the scene again.
"""
import bpy
from bpy.types import NodeTree, Node, NodeSocket
from . import core

TREE_ID = "BH_RigTree"
COL_PEG = (1.0, 0.52, 0.16, 1.0)
COL_DRAW = (0.31, 0.75, 0.48, 1.0)

_guard = {"busy": False}
_sel_state = {}          # tree name -> {"node":..., "layer":...}


# ---------------------------------------------------------------- tree, sockets, nodes

def tagged(name, kind):
    """node labels say what a node is (Toon Boom style): eyes/g = folder, eyes/p = peg, eyes/sp = Switch Peg,
    hair/d = deformer (just the label - the real names stay as they are)"""
    return name if name.endswith("/" + kind) else f"{name}/{kind}"

class BH_RigTree(NodeTree):
    bl_idname = TREE_ID
    bl_label = "Harmony Rig"
    bl_description = "Parts and pegs of a Blender Harmony character"
    bl_icon = 'OUTLINER_OB_EMPTY'

    character: bpy.props.PointerProperty(type=bpy.types.Object, name="Character",
                                         poll=lambda self, o: o.type == 'GREASEPENCIL')

    def update(self):
        if _guard["busy"] or _guard.get("registering"):           # classes half-registered: don't touch RNA
            return
        if getattr(self, "character", None) is None:
            return
        if self.get("bh_link_sig") == link_signature(self):
            return
        name = self.name
        bpy.app.timers.register(lambda: _apply_later(name), first_interval=0.01)


class BH_PegSocket(NodeSocket):
    bl_idname = "BH_PegSocket"
    bl_label = "Peg"

    def draw(self, context, layout, node, text):
        layout.label(text=text)

    def draw_color(self, context, node):
        return COL_PEG

    @classmethod
    def draw_color_simple(cls):
        return COL_PEG


class BH_DrawingSocket(NodeSocket):
    bl_idname = "BH_DrawingSocket"
    bl_label = "Drawing"

    def draw(self, context, layout, node, text):
        if node.bl_idname in {"BH_CompositeNode", "BH_SubCompositeNode"} and not self.is_output:
            # one row per part (or folder): name + front / back buttons
            row = layout.row(align=True)
            row.scale_y = 2.0
            if is_folder_tok(self.identifier):
                t = node.id_data
                ob = t.character if t is not None else None
                P = None
                if ob is not None:
                    from . import switch
                    P = switch.switch_of_folder(ob, tok_name(self.identifier))
                    if P is not None and P.get("bh_switch_folder") == tok_name(self.identifier):
                        P = None                         # (the switch folder itself: a normal row)
                if P is not None:                        # a replacement: switch to it right here
                    names = switch.slots(ob, P)
                    i = names.index(tok_name(self.identifier)) if tok_name(self.identifier) in names else -1
                    on = i == switch.current(P)
                    op = row.operator("bh.switch_slot", text="", icon='RADIOBUT_ON' if on else 'RADIOBUT_OFF',
                                      depress=on)
                    op.peg, op.index = P.name, i
                    row.label(text=tok_name(self.identifier) if on else f"{tok_name(self.identifier)}  (hidden)")
                    return
                row.label(text=self.name, icon='FILE_FOLDER')
                up = row.operator("bh.folder_order", text="", icon='TRIA_UP')
                up.folder, up.direction = tok_name(self.identifier), 'UP'
                dn = row.operator("bh.folder_order", text="", icon='TRIA_DOWN')
                dn.folder, dn.direction = tok_name(self.identifier), 'DOWN'
                return
            row.label(text=self.name)
            up = row.operator("bh.layer_order", text="", icon='TRIA_UP')
            up.layer, up.direction = self.name, 'UP'
            dn = row.operator("bh.layer_order", text="", icon='TRIA_DOWN')
            dn.layer, dn.direction = self.name, 'DOWN'
            return
        layout.label(text=text)

    def draw_color(self, context, node):
        return COL_DRAW

    @classmethod
    def draw_color_simple(cls):
        return COL_DRAW


class _RigNode:
    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == TREE_ID


class BH_PegNode(_RigNode, Node):
    bl_idname = "BH_PegNode"
    bl_label = "Peg"
    bl_icon = 'PIVOT_CURSOR'
    bl_width_default = 170

    peg: bpy.props.PointerProperty(type=bpy.types.Object)

    def init(self, context):
        self.inputs.new("BH_PegSocket", "Parent")
        self.outputs.new("BH_PegSocket", "Children")
        self.use_custom_color = True
        self.color = (0.36, 0.25, 0.17)

    def draw_label(self):
        if self.peg and self.peg.get("bh_switch"):
            ob = bpy.data.objects.get(self.peg.get("bh_character", ""))
            return "⇄ " + tagged(core.peg_short_name(ob, self.peg) if ob else self.peg.name, "sp")
        if self.peg and self.peg.get("bh_named"):
            return tagged(self.peg.name, "p")
        ob = bpy.data.objects.get(self.peg.get("bh_character", "")) if self.peg else None
        if ob and core.peg_users(ob, self.peg):
            return tagged(core.peg_short_label(ob, self.peg), "p")
        return tagged(core.peg_short_name(ob, self.peg) if ob else self.peg.name, "p") if self.peg else "Peg"

    def draw_buttons(self, context, layout):
        p = self.peg
        if p is None:
            layout.label(text="(missing)", icon='ERROR')
            return
        ob = bpy.data.objects.get(p.get("bh_character", ""))
        if ob:
            local = ob.matrix_world.inverted() @ p.matrix_world.translation
            layout.label(text=f"Pivot  X {local.x:.2f}   Y {local.z:.2f}")
        if core.peg_is_animated(p):
            fc = p.animation_data.action
            n = len({int(k.co.x) for c in _fcurves(fc) for k in c.keyframe_points}) if fc else 0
            layout.label(text=f"animated · {n} keys", icon='KEYFRAME_HLT')
        else:
            layout.label(text="not animated", icon='KEYFRAME')
        if ob and len(core.peg_users(ob, p)) > 1:
            layout.label(text="shared: " + core.peg_label(ob, p), icon='LINKED')


def _fcurves(action):
    """F-curves of an action (works with layered/slotted actions too)."""
    try:
        if action.fcurves:
            return list(action.fcurves)
    except AttributeError:
        pass
    out = []
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                out += list(bag.fcurves)
    return out


class BH_DrawingNode(_RigNode, Node):
    bl_idname = "BH_DrawingNode"
    bl_label = "Drawing"
    bl_icon = 'OUTLINER_DATA_GP_LAYER'
    bl_width_default = 150

    layer_name: bpy.props.StringProperty()

    def init(self, context):
        self.inputs.new("BH_PegSocket", "Peg")
        self.outputs.new("BH_DrawingSocket", "Out")
        self.use_custom_color = True
        self.color = (0.17, 0.3, 0.22)

    def draw_label(self):
        ob = self.id_data.character if self.id_data is not None else None
        if ob is not None and self.layer_name:
            from . import masks
            if self.layer_name in masks.matte_only(ob):
                return f"{self.layer_name} (matte only)"
        return self.layer_name or "Drawing"


class BH_CompositeNode(_RigNode, Node):
    bl_idname = "BH_CompositeNode"
    bl_label = "Composite"
    bl_icon = 'RENDERLAYERS'
    bl_width_default = 170

    bl_width_default = 280

    def init(self, context):
        self.use_custom_color = True
        self.color = (0.25, 0.2, 0.36)

    def draw_buttons(self, context, layout):
        layout.label(text="Front", icon='SORT_DESC')

    def sync_rows(self, names):
        _sync_rows(self, names)


def _sync_rows(node, rows):
    """One input row per part (or folder), front first: [(identifier, label)] or names. Rebuilt only when
    the rows change."""
    rows = [(r, r) if isinstance(r, str) else tuple(r) for r in rows]
    cur = [(i.identifier, i.name) for i in node.inputs]
    if cur == rows and all(not i.is_multi_input for i in node.inputs):
        return
    node.inputs.clear()
    for ident, lab in rows:
        node.inputs.new("BH_DrawingSocket", lab, identifier=ident)


class BH_SubCompositeNode(_RigNode, Node):
    """A folder of parts with its own Composite (front first). Its output is ONE row of the Composite it
    feeds, so the whole folder moves in front / behind as one. Link a part into it = into the folder."""
    bl_idname = "BH_SubCompositeNode"
    bl_label = "Sub-Composite"
    bl_icon = 'FILE_FOLDER'
    bl_width_default = 240

    def init(self, context):
        self.use_custom_color = True
        self.color = (0.2, 0.24, 0.38)
        self.outputs.new("BH_DrawingSocket", "Out")

    def draw_label(self):
        f = self.get("bh_folder", "")
        ob = self.id_data.character if self.id_data is not None else None
        if f and f in closed_nests(self.id_data):
            return f"▸ {tagged(f, 'g')}  (nest)"
        if f and ob is not None:
            from . import switch
            P = switch.switch_of_folder(ob, f)
            if P is not None and P.get("bh_switch_folder") == f:
                return f"⇄ {tagged(f, 'g')}"
        return tagged(f, "g") if f else "Sub-Composite"

    def draw_buttons(self, context, layout):
        f = self.get("bh_folder", "")
        if not f:
            layout.label(text="(select parts, then Ctrl+G)", icon='INFO')
            return
        r = layout.row(align=True)
        ob = self.id_data.character if self.id_data is not None else None
        from . import switch
        P = switch.switch_of_folder(ob, f) if ob is not None else None
        if P is not None:                                # a switch / a replacement: Duplicate = a new replacement
            r.operator_context = 'INVOKE_DEFAULT'
            r.operator("bh.switch_add", text="New Replacement…", icon='DUPLICATE').peg = P.name
            r.operator("bh.switch_new", text="", icon='ADD').peg = P.name
            return
        r.operator("bh.folder_duplicate", text="Duplicate…", icon='DUPLICATE').folder = f
        r.operator("bh.folder_ungroup", text="", icon='X').folder = f
        if f in closed_nests(self.id_data):          # (round 2: Nests make way for folding frames - old ones open)
            op = layout.operator("bh.nest", text=f"Open Nest ({nest_count(ob, f)} parts)", icon='DISCLOSURE_TRI_RIGHT')
            op.folder, op.close = f, False

    def sync_rows(self, names):
        _sync_rows(self, names)


class BH_MaskNode(_RigNode, Node):
    """The drawing shows only inside the matte(s)."""
    bl_idname = "BH_MaskNode"
    bl_label = "Mask"
    bl_icon = 'SELECT_INTERSECT'
    bl_width_default = 170

    def init(self, context):
        self.inputs.new("BH_DrawingSocket", "Drawing")
        self.inputs.new("BH_DrawingSocket", "Matte", use_multi_input=True)
        self.outputs.new("BH_DrawingSocket", "Out")
        self.use_custom_color = True
        self.color = (0.38, 0.17, 0.22)

    def draw_buttons(self, context, layout):
        _invert_box(self, layout, False)
        from .shell import tips
        if tips():
            layout.label(text="shows only inside the matte", icon='INFO')
            layout.label(text="several mattes = inside any of them")
            layout.label(text="a Mask's Out as matte = inside its result")


def _invert_box(node, layout, on):
    """(12-05, approved) two square icon buttons at the top of the node: Mask (show inside the matte) / Cutter (cut
    the matte away) - the lit one is what the node does now; clicking the other switches it"""
    row = layout.row(align=True)
    row.alignment = 'LEFT'
    row.scale_x = 1.5
    row.scale_y = 1.5
    for kind, icon, cut in (('MASK', 'SELECT_INTERSECT', False), ('CUTTER', 'SELECT_SUBTRACT', True)):
        op = row.operator("bh.mask_invert", text="", icon=icon, depress=(cut == on))
        op.node = node.name
        op.kind = kind


class BH_CutterNode(_RigNode, Node):
    """A Mask with Invert on: the drawing is cut away where the matte(s) are. (Kept as its own node type inside;
    the user only sees a Mask with an Invert box.)"""
    bl_idname = "BH_CutterNode"
    bl_label = "Cutter"
    bl_icon = 'SELECT_SUBTRACT'
    bl_width_default = 170

    def init(self, context):
        self.inputs.new("BH_DrawingSocket", "Drawing")
        self.inputs.new("BH_DrawingSocket", "Matte", use_multi_input=True)
        self.outputs.new("BH_DrawingSocket", "Out")
        self.use_custom_color = True
        self.color = (0.38, 0.17, 0.22)

    def draw_buttons(self, context, layout):
        _invert_box(self, layout, True)
        from .shell import tips
        if tips():
            layout.label(text="cuts where the matte is", icon='INFO')


class BH_OT_mask_invert(bpy.types.Operator):
    bl_idname = "bh.mask_invert"
    bl_label = "Mask / Cutter"
    bl_description = "Mask: the drawing shows only INSIDE the matte · Cutter: the drawing is cut away where the matte is"
    bl_options = {'REGISTER', 'UNDO'}
    node: bpy.props.StringProperty()
    kind: bpy.props.EnumProperty(items=[('TOGGLE', "Toggle", ""), ('MASK', "Mask", ""), ('CUTTER', "Cutter", "")],
                                 default='TOGGLE')

    @classmethod
    def description(cls, context, props):
        if props.kind == 'MASK':
            return "Mask: the drawing shows only INSIDE the matte"
        if props.kind == 'CUTTER':
            return "Cutter: the drawing is cut away where the matte is (shows OUTSIDE it)"
        return cls.bl_description

    def execute(self, context):
        t = _rig_tree(context)
        n = t.nodes.get(self.node) if t is not None else None
        if n is None:                                    # (no node editor here: the rig trees, by the node's name)
            for g in bpy.data.node_groups:
                if g.bl_idname == TREE_ID and g.nodes.get(self.node) is not None:
                    t, n = g, g.nodes.get(self.node)
                    break
        if n is None or n.bl_idname not in {"BH_MaskNode", "BH_CutterNode"}:
            return {'CANCELLED'}
        is_cut = n.bl_idname == "BH_CutterNode"
        if (self.kind == 'MASK' and not is_cut) or (self.kind == 'CUTTER' and is_cut):
            return {'CANCELLED'}                         # (already that kind)
        swap_mask_kind(t, n)
        return {'FINISHED'}


def swap_mask_kind(t, n):
    """Mask <-> Mask (Invert): a node of the other kind in the same place, same links and settings."""
    kind = "BH_MaskNode" if n.bl_idname == "BH_CutterNode" else "BH_CutterNode"
    links = [(lk.from_socket, i, None) for i, so in enumerate(n.inputs) for lk in so.links] + \
            [(None, i, lk.to_socket) for i, so in enumerate(n.outputs) for lk in so.links]
    props = {k: n[k] for k in n.keys() if k.startswith("bh_")}
    loc, par, hide, lab = n.location_absolute.copy(), n.parent, n.hide, n.label
    m = t.nodes.new(kind)
    for k, v in props.items():
        m[k] = v
    m.parent = par
    m.location_absolute = loc
    m.hide, m.label = hide, lab
    t.nodes.remove(n)
    for fs, i, ts in links:
        if fs is not None:
            t.links.new(fs, m.inputs[i])
        else:
            t.links.new(m.outputs[i], ts)
    for x in t.nodes:
        x.select = x == m
    t.nodes.active = m
    apply_tree(t)
    return m


class BH_SplitNode(_RigNode, Node):
    """A part's lines and colour as two outputs (each can be masked / ordered on its own)."""
    bl_idname = "BH_SplitNode"
    bl_label = "Line / Colour"
    bl_icon = 'MOD_LINEART'
    bl_width_default = 170

    source: bpy.props.StringProperty()

    def init(self, context):
        self.inputs.new("BH_DrawingSocket", "Drawing")
        self.outputs.new("BH_DrawingSocket", "Lines")
        self.outputs.new("BH_DrawingSocket", "Colour")
        self.outputs.new("BH_DrawingSocket", "Group")        # both, lines over colour: one Composite row
        self.use_custom_color = True
        self.color = (0.3, 0.28, 0.14)

    def draw_label(self):
        return f"Line / Colour · {self.source}" if self.source else "Line / Colour"


class BH_EnvelopeNode(_RigNode, Node):
    """Envelope deformer: between the peg and the drawing (like Toon Boom)."""
    bl_idname = "BH_EnvelopeNode"
    bl_label = "Envelope"
    bl_icon = 'MOD_LATTICE'
    bl_width_default = 190
    bl_width_min = 170                                  # (narrower: the sliders lost their names)

    def init(self, context):
        self.inputs.new("BH_PegSocket", "Peg")
        self.outputs.new("BH_PegSocket", "Deformed")
        self.use_custom_color = True
        self.color = (0.13, 0.33, 0.36)

    def _deformer(self):
        from . import envelope
        e = bpy.data.objects.get(self.get("bh_env", ""))
        return e if e is not None and envelope.is_envelope(e) else None

    def draw_label(self):
        from . import envelope
        e = self._deformer()
        ob = bpy.data.objects.get(e.get("bh_character", "")) if e is not None else None
        L = envelope.layer_of(ob, e) if ob is not None else None
        return tagged(L.name, "d") if L is not None else "Envelope"

    def draw_buttons(self, context, layout):
        from . import envelope, envelope_ui
        e = self._deformer()
        if e is None:
            layout.label(text="(setting up…)", icon='TIME')
            return
        col = layout.column(align=True)
        col.scale_y = 1.3
        if envelope_ui.editing(context) == e:
            col.label(text="editing: Test / Accept / Cancel", icon='GREASEPENCIL')
            return
        if envelope.is_empty(e):
            col.operator("bh.deformer_edit", text="Create Deformer", icon='ADD').env = e.name
            from .shell import tips
            if tips():
                layout.label(text="then draw its outline in Shape (Pen: drag = curved)", icon='INFO')
            return
        kind = envelope.drive_kind(e)
        if kind:                                         # made from Puppet / Temp Rig: posed by its handles
            n_h = len(envelope.handles(e))
            col.label(text=f"{'Puppet' if kind == 'PUPPET' else 'Bones'} · {n_h} "
                           f"{'pins' if kind == 'PUPPET' else 'joints'}", icon='MOD_LATTICE')
            from .shell import tips
            if tips():
                layout.label(text="Pose them with the Animate tool", icon='INFO')
            if kind == 'BONES':
                rb = layout.row(align=True)
                rb.prop(e, "bh_env_bind", expand=True)
                layout.prop(context.scene, "bh_st_heat", text="Heat Map", toggle=True, icon='COLOR')
            r = layout.row(align=True)
            r.operator("bh.deformer_bake", text="Bake to Drawings", icon='CHECKMARK').env = e.name
            r.operator("bh.deformer_remove", text="", icon='X').env = e.name
            ob = bpy.data.objects.get(e.get("bh_character", ""))
            k = envelope.key_count(e, ob) if ob else 0
            if k:
                layout.label(text=f"{k} keys", icon='KEYFRAME_HLT')
            return
        col.operator("bh.deformer_edit", text="Edit Deformer", icon='GREASEPENCIL').env = e.name
        col.prop(e, "bh_env_soft", text="Soft", slider=True)
        col.prop(e, "bh_env_reach", text="Reach (0 = Infinite)", slider=True)
        col.prop(e, "bh_env_ride", text="Ride On")
        col.prop(e, "bh_env_width", text="Width Follows")
        ob = bpy.data.objects.get(e.get("bh_character", ""))
        k = envelope.key_count(e, ob) if ob else 0
        n, nc = envelope.n_points(e), envelope.outline_count(e)
        layout.label(text=f"{nc} outline + {n - nc} inner points" + (f" · {k} keys" if k else ""),
                     icon='KEYFRAME_HLT' if k else 'MESH_DATA')


class BH_PatchNode(_RigNode, Node):
    """Auto-Patch (Toon Boom): the back part's colour over the front part's lines - the seam at the joint goes."""
    bl_idname = "BH_PatchNode"
    bl_label = "Auto-Patch"
    bl_icon = 'MOD_MASK'
    bl_width_default = 200

    def init(self, context):
        self.use_custom_color = True
        self.color = (0.36, 0.22, 0.3)

    def draw_label(self):
        b = self.get("bh_patch", "")
        return f"Patch · {b}" if b else "Auto-Patch"

    def draw_buttons(self, context, layout):
        from . import masks
        t = self.id_data
        ob = t.character if t is not None else None
        v = masks.patch_map(ob).get(self.get("bh_patch", "")) if ob is not None else None
        if v is None:
            layout.label(text="(its parts are gone)", icon='ERROR')
            return
        col = layout.column(align=True)
        col.label(text=f"{self['bh_patch']}'s colour", icon='BRUSH_DATA')
        col.label(text=f"over {v['over']}'s lines", icon='MOD_LINEART')
        r = layout.row(align=True)
        op = r.operator("bh.patch_add", text="Front Part…", icon='TRIA_DOWN')
        op.back = self["bh_patch"]
        r.operator("bh.patch_remove", text="", icon='X').back = self["bh_patch"]


def _patch_parts(self, context):
    t = _rig_tree(context)
    ob = t.character if t is not None else core.get_character(context)
    if ob is None:
        return [("", "(no character)", "")]
    aux = core.aux_layer_names(ob)
    return core.keep_items("bh_patch_parts", [(L.name, L.name, "") for L in reversed(list(ob.data.layers))
                            if L.name not in aux and L.name != self.back] or [("", "(no other part)", "")])


class BH_OT_patch_add(bpy.types.Operator):
    bl_idname = "bh.patch_add"
    bl_label = "Auto-Patch Over…"
    bl_description = ("Auto-Patch: this part's colour goes over the lines of the part in front of it (pick it), "
                      "so the joint shows no seam - the two read as one piece")
    bl_options = {'REGISTER', 'UNDO'}
    bl_property = "front"
    back: bpy.props.StringProperty()
    front: bpy.props.EnumProperty(name="Front part", items=_patch_parts)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        from . import masks
        t = _rig_tree(context)
        ob = t.character if t is not None else core.get_character(context)
        B = ob.data.layers.get(self.back) if ob is not None else None
        F = ob.data.layers.get(self.front) if ob is not None else None
        if B is None or F is None or B == F:
            self.report({'INFO'}, "Pick the part in front")
            return {'CANCELLED'}
        masks.make_patch(context, ob, B, F)
        t = tree_for(ob, create=False)
        if t is not None:
            build_tree(t)
        return {'FINISHED'}


class BH_OT_patch_remove(bpy.types.Operator):
    bl_idname = "bh.patch_remove"
    bl_label = "Remove Auto-Patch"
    bl_description = "Remove this Auto-Patch (the seam shows again)"
    bl_options = {'REGISTER', 'UNDO'}
    back: bpy.props.StringProperty()

    def execute(self, context):
        from . import masks
        t = _rig_tree(context)
        ob = t.character if t is not None else core.get_character(context)
        if ob is None or not masks.remove_patch(ob, self.back):
            return {'CANCELLED'}
        t = tree_for(ob, create=False)
        if t is not None:
            build_tree(t)
        return {'FINISHED'}


def layer_of_socket(ob, sock):
    """The Blender layer a drawing socket carries (through Line / Colour, Mask and Cutter nodes)."""
    from . import masks
    for _ in range(32):
        if sock is None:
            return None
        n = sock.node
        if n.bl_idname == "BH_DrawingNode":
            return n.layer_name
        if n.bl_idname == "BH_SplitNode":
            src = _lk(n.inputs[0])[0].from_socket if _lk(n.inputs[0]) else None
            name = layer_of_socket(ob, src) if src is not None else (n.source or None)
            if name and sock.name == "Lines":
                return masks.split_map(ob).get(name, name + masks.TWIN_SUFFIX)
            return name
        if n.bl_idname in {"BH_MaskNode", "BH_CutterNode"}:
            sock = _lk(n.inputs[0])[0].from_socket if _lk(n.inputs[0]) else None
            continue
        return None
    return None


# ---------------------------------------------------------------- folders (Sub-Composites)
FOLDER_TOK = "\x01folder\x01"          # a folder in a list of rows / an order (layer names can't hold it)


def is_folder_tok(x):
    return isinstance(x, str) and x.startswith(FOLDER_TOK)


def folder_tok(name):
    return FOLDER_TOK + name


def tok_name(x):
    return x[len(FOLDER_TOK):] if is_folder_tok(x) else x


def _pg_name(x):
    pg = x.parent_group
    return pg.name if pg is not None else None


def container_kids(gp, gname):
    """direct children of folder `gname` (None = the top level), bottom first: layer names / folder tokens"""
    out = []
    for L in gp.layers:
        x = L
        while x is not None and _pg_name(x) != gname:
            x = x.parent_group
        if x is None:
            continue
        t = folder_tok(x.name) if isinstance(x, bpy.types.GreasePencilLayerGroup) else L.name
        if t not in out:
            out.append(t)
    return out


def folders_with_parts(ob, hidden):
    """folders holding at least one part (not counting hidden helper layers)"""
    res = set()
    for L in ob.data.layers:
        if L.name in hidden:
            continue
        g = L.parent_group
        while g is not None:
            res.add(g.name)
            g = g.parent_group
    return res


def _in_folder(x, gname):
    g = x.parent_group
    while g is not None:
        if g.name == gname:
            return True
        g = g.parent_group
    return False


def ungroup_folder(ob, gname):
    """the folder goes, its parts stay where they are (in its parent folder)"""
    gp = ob.data
    g = gp.layer_groups.get(gname)
    if g is not None:
        gp.layer_groups.remove(g, keep_children=True)


def _folder_of_socket(ob, sock):
    """the folder a socket carries (a Sub-Composite's output, through group Mask / Cutter nodes) or None"""
    for _ in range(16):
        if sock is None:
            return None
        n = sock.node
        if n.bl_idname == "BH_SubCompositeNode":
            f = n.get("bh_folder", "")
            return f if f and ob.data.layer_groups.get(f) is not None else None
        if n.bl_idname in {"BH_MaskNode", "BH_CutterNode"} and _lk(n.inputs[0]):
            sock = _lk(n.inputs[0])[0].from_socket
            continue
        return None
    return None


def token_of_socket(ob, sock):
    """a layer name, or a folder token for a Sub-Composite's output (also through its group masks)"""
    f = _folder_of_socket(ob, sock)
    if f is not None:
        return folder_tok(f)
    return layer_of_socket(ob, sock)


# ---------------------------------------------------------------- signatures

# ---------------------------------------------------------------- reroutes (Shift + right-drag across a wire)
# A reroute is only a bend in the wire: everything that reads links looks THROUGH it (_lk), and a rebuild of the
# tree from the scene puts the wire back through the same reroutes (_save_reroutes / _restore_reroutes).

class _VLink:
    __slots__ = ("from_node", "from_socket", "to_node", "to_socket", "multi_input_sort_id")

    def __init__(self, fs, ts, sid=0):
        self.from_socket, self.to_socket = fs, ts
        self.from_node, self.to_node = fs.node, ts.node
        self.multi_input_sort_id = sid


def _is_rr(n):
    return n is not None and n.bl_idname == "NodeReroute"


def _lk(sock):
    """the links of a socket as if no reroutes and no folded frames (boxes) were there (inputs: back to the real
    source; outputs: on to every real target)"""
    out = []
    try:
        links = list(sock.links)
        tree = sock.node.id_data
    except (ReferenceError, AttributeError):
        return out
    from . import framebox
    pm = framebox.port_maps(tree)
    if not sock.is_output:
        if not links and pm is not None:                # a node tucked in a box: its wire comes into the box
            bp = pm[0].get((sock.node.name, sock.identifier))
            B = tree.nodes.get(bp[0]) if bp else None
            so = next((x for x in B.inputs if x.identifier == bp[1]), None) if B is not None else None
            links = list(so.links) if so is not None else []
        for lk in links:
            fs, seen = lk.from_socket, set()
            while fs is not None and fs.node.name not in seen:
                n = fs.node
                if _is_rr(n):
                    seen.add(n.name)
                    up = n.inputs[0].links if n.inputs else ()
                    fs = up[0].from_socket if up else None
                elif n.bl_idname == framebox.BOX and pm is not None:
                    seen.add(n.name)
                    v = pm[2].get(n.name, ({}, {}))[1].get(fs.identifier)
                    fs = framebox._sock(tree, v[0], v[1], True) if v else None
                else:
                    break
            if fs is not None:
                out.append(_VLink(fs, sock, getattr(lk, "multi_input_sort_id", 0)))
        return out
    if pm is not None:                                   # a node tucked in a box: its wires leave from the box
        bp = pm[1].get((sock.node.name, sock.identifier))
        B = tree.nodes.get(bp[0]) if bp else None
        so = next((x for x in B.outputs if x.identifier == bp[1]), None) if B is not None else None
        if so is not None:
            links += list(so.links)
    stack, seen = [(lk.to_socket, getattr(lk, "multi_input_sort_id", 0)) for lk in links], set()
    while stack:
        ts, sid = stack.pop(0)
        n = ts.node
        if _is_rr(n):
            if n.name in seen:
                continue
            seen.add(n.name)
            stack += [(l2.to_socket, getattr(l2, "multi_input_sort_id", 0)) for l2 in n.outputs[0].links]
        elif n.bl_idname == framebox.BOX:
            v = pm[2].get(n.name, ({}, {}))[0].get(ts.identifier) if pm is not None else None
            real = framebox._sock(tree, v[0], v[1], False) if v else None
            if real is not None:
                out.append(_VLink(sock, real, sid))
        else:
            out.append(_VLink(sock, ts, sid))
    return out


def _sock_key(s):
    return (s.node.name, s.identifier, s.is_output)


def _save_reroutes(tree):
    """[(real source key, real target key, [reroute names from source to target])]"""
    saved = []
    for n in tree.nodes:
        if _is_rr(n):
            continue
        for so in n.inputs:
            for lk in so.links:
                chain, fs = [], lk.from_socket
                while _is_rr(fs.node) and fs.node.name not in chain:
                    chain.insert(0, fs.node.name)
                    up = fs.node.inputs[0].links if fs.node.inputs else ()
                    if not up:
                        chain = []
                        break
                    fs = up[0].from_socket
                if chain:
                    saved.append((_sock_key(fs), _sock_key(so), chain))
    return saved


def _find_sock(tree, key):
    n = tree.nodes.get(key[0])
    if n is None:
        return None
    for s in (n.outputs if key[2] else n.inputs):
        if s.identifier == key[1]:
            return s
    return None


def _restore_reroutes(tree, saved):
    """the rebuilt wires go back through their reroutes; reroutes no wire needs any more are removed"""
    used = set()
    for fk, tk, chain in saved:
        fs, ts = _find_sock(tree, fk), _find_sock(tree, tk)
        rr = [tree.nodes.get(nm) for nm in chain]
        if fs is None or ts is None or not all(_is_rr(r) for r in rr):
            continue
        direct = [lk for lk in ts.links if lk.from_socket == fs]
        if not direct:
            continue
        for lk in direct:
            tree.links.remove(lk)
        prev = fs
        for r in rr:
            if not any(l2.from_socket == prev for l2 in r.inputs[0].links):
                for l2 in list(r.inputs[0].links):
                    tree.links.remove(l2)
                tree.links.new(prev, r.inputs[0])
            prev = r.outputs[0]
            used.add(r.name)
        tree.links.new(prev, ts)
    for n in [n for n in tree.nodes if _is_rr(n) and n.name not in used]:
        if not n.inputs[0].links and not n.outputs[0].links:
            tree.nodes.remove(n)


def link_signature(tree):
    """Links + which peg / drawing nodes exist (deleting an unconnected node changes no link, it must still count)."""
    out = []
    for lk in tree.links:
        sid = lk.multi_input_sort_id if lk.to_socket.is_multi_input else 0
        out.append((lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier, sid))
    nodes_ = sorted(n.name for n in tree.nodes if n.bl_idname in {"BH_PegNode", "BH_DrawingNode", "BH_EnvelopeNode",
                                                                 "BH_MaskNode", "BH_CutterNode", "BH_SplitNode",
                                                                 "BH_SubCompositeNode"})
    return repr((sorted(out), nodes_))


def scene_signature(ob):
    from . import masks
    layers = [(L.name, L.parent.name if L.parent else "", tuple(masks.masks_of(L)), _pg_name(L) or "")
              for L in ob.data.layers]
    layers.append(tuple((g.name, _pg_name(g) or "") for g in ob.data.layer_groups))
    pegs = [(p.name, p.parent.name if p.parent else "") for p in core.all_pegs(ob)]
    from . import envelope
    envs = sorted((e.name, tuple(envelope.env_layers(e))) for e in envelope.envelopes(ob))
    from . import switch
    sw_ = sorted((P.name, switch.current(P)) for P in switch.switch_pegs(ob))
    return repr((layers, pegs, sorted(masks.split_map(ob).items()), sorted(masks.matte_only(ob)), envs, sw_))


def folder_signature(ob):
    """the folders and what sits in them - an out-of-date tree must never be applied over these (it would undo
    them); other changes (a new part, a split...) are fine to apply over"""
    gp = ob.data
    return repr((sorted((g.name, g.parent_group.name if g.parent_group else "") for g in gp.layer_groups),
                 sorted((L.name, L.parent_group.name) for L in gp.layers if L.parent_group is not None)))


# ---------------------------------------------------------------- tree <-> scene
def tree_for(ob, create=True):
    for t in bpy.data.node_groups:
        if t.bl_idname == TREE_ID and t.character == ob:
            return t
    if not create:
        return None
    t = bpy.data.node_groups.new(f"Rig · {ob.name}", TREE_ID)
    t.character = ob
    t.use_fake_user = True
    build_tree(t, layout_new=True)
    auto_layout(t)
    return t


def _composite(tree):
    n = next((n for n in tree.nodes if n.bl_idname == "BH_CompositeNode"), None)
    if n is None:
        n = tree.nodes.new("BH_CompositeNode")
    return n


def node_key(n):
    """what a rig node stands for, as a string (to remember a hidden replacement's node places)"""
    b = n.bl_idname
    if b == "BH_DrawingNode":
        v = n.layer_name
    elif b == "BH_SplitNode":
        v = n.source
    elif b in {"BH_MaskNode", "BH_CutterNode"}:
        v = n.get("bh_target_folder") or n.get("bh_target", "")
    elif b == "BH_SubCompositeNode":
        v = n.get("bh_folder", "")
    elif b == "BH_PegNode":
        v = n.peg.name if n.peg is not None else ""
    elif b == "BH_EnvelopeNode":
        v = n.get("bh_env", "")
    else:
        return None
    return f"{b}|{v}" if v else None


# ---------------------------------------------------------------- Nest (Toon Boom's Group node): a folder's room
# Close a Sub-Composite = its room folds away: every node inside (parts, their pegs, masks, inner folders) leaves
# the view, the Sub-Composite node stands for all of it. Open = they come back where they were. View only:
# nothing in the rig changes (the same machinery as the replacements not showing).
def closed_nests(tree):
    return [x for x in (tree.get("bh_nests", "") if tree is not None else "").split("\n") if x]


def set_nest(tree, folder, closed):
    cur = closed_nests(tree)
    want = [x for x in cur if x != folder] + ([folder] if closed else [])
    tree["bh_nests"] = "\n".join(want)
    build_tree(tree)


def nest_count(ob, f):
    gp = ob.data
    from . import core as _c
    aux = _c.aux_layer_names(ob)
    return len([L for L in gp.layers if _in_folder(L, f) and L.name not in aux])


class BH_OT_nest(bpy.types.Operator):
    bl_idname = "bh.nest"
    bl_label = "Close / Open Nest"
    bl_description = ("Nest: fold this group's room away (only this node shows, standing for everything inside) "
                      "or open it again. The view only: the rig doesn't change")
    bl_options = {'REGISTER', 'UNDO'}
    folder: bpy.props.StringProperty()
    close: bpy.props.BoolProperty()

    def execute(self, context):
        t = _rig_tree(context)
        ob = t.character if t is not None else core.get_character(context)
        if t is None and ob is not None:
            t = tree_for(ob, create=False)
        if t is None or ob is None or ob.data.layer_groups.get(self.folder) is None:
            return {'CANCELLED'}
        set_nest(t, self.folder, self.close)
        if not self.close:                              # (round 2: opening picks nothing - user)
            for n in t.nodes:
                n.select = False
        return {'FINISHED'}


def hidden_parts(tree, ob):
    """the replacements NOT showing (every Switch Peg): their parts, folders and pegs get no nodes - only the
    showing one is in the view (Show All Replacements: everything) -> (layer names, folder names, peg names)"""
    from . import switch
    if tree is not None and tree.get("bh_show_all"):
        return set(), set(), set()
    gp = ob.data
    hl, hf = set(), set()
    for f in closed_nests(tree):                         # a closed Nest: only its own node shows
        if gp.layer_groups.get(f) is None:
            continue
        hf |= {g.name for g in gp.layer_groups if _in_folder(g, f)}
        hl |= {L.name for L in gp.layers if _in_folder(L, f)}
    for P in switch.switch_pegs(ob):
        names = switch.slots(ob, P)
        cur = switch.current(P)
        for i, f in enumerate(names):
            if i == cur:
                continue
            if switch.is_part_slot(ob, f):              # a one-part replacement (+ its lines twin)
                hl |= set(switch._hide_targets(ob, f))
                continue
            G = gp.layer_groups.get(f)
            if G is None:
                continue
            hf.add(f)
            hf |= {g.name for g in gp.layer_groups if _in_folder(g, f)}
            hl |= {L.name for L in gp.layers if _in_folder(L, f)}
    hp = set()
    if hl:
        from .ops import folder_private_pegs
        hp = {p.name for p in folder_private_pegs(ob, hl)}
    return hl, hf, hp


def _slots(rows, src_of_tw, plain, snodes):
    """(row label, [layer names on it, front first]); a part and its lines next to each other = one row"""
    slots = []
    i = 0
    while i < len(rows):
        nm = rows[i]
        if is_folder_tok(nm):
            slots.append((nm, [nm]))
            i += 1
            continue
        s_ = src_of_tw.get(nm)
        if s_ is not None and i + 1 < len(rows) and rows[i + 1] == s_ and plain(nm) and plain(s_) \
                and s_ in snodes:
            slots.append((s_, [nm, s_]))          # Line / Colour as one row
            i += 2
            continue
        slots.append((nm, [nm]))
        i += 1
    return slots


def build_tree(tree, layout_new=True):
    """Make nodes + links match the scene. Keeps node positions."""
    ob = tree.character
    if ob is None:
        return
    _guard["busy"] = True
    try:
        from . import masks, envelope as _envm
        import json as _json
        hid_L, hid_F, hid_P = hidden_parts(tree, ob)
        hid_E = {e.name for e in _envm.envelopes(ob)
                 if _envm.env_layers(e) and set(_envm.env_layers(e)) <= hid_L}
        try:
            hpos = _json.loads(tree.get("bh_hidden_pos", "{}"))
        except ValueError:
            hpos = {}
        for n in list(tree.nodes):                       # a replacement just hidden: remember its nodes' places
            k = node_key(n)
            if k is None:
                continue
            b, v = k.split("|", 1)
            gone = (b in {"BH_DrawingNode", "BH_SplitNode"} and v in hid_L) or \
                (b in {"BH_MaskNode", "BH_CutterNode"} and (v in hid_L or v in hid_F)) or \
                (b == "BH_SubCompositeNode" and v in hid_F) or (b == "BH_PegNode" and v in hid_P) or \
                (b == "BH_EnvelopeNode" and v in hid_E)
            if gone:
                hpos[k] = [n.location_absolute.x, n.location_absolute.y, n.parent.name if n.parent else "", n.hide]
                tree.nodes.remove(n)
        smap = {k: v for k, v in masks.split_map(ob).items() if k not in hid_L}
        twins = set(masks.split_map(ob).values())
        only = masks.matte_only(ob)
        defs = core.deformer_layer_names(ob) | set(masks.holes_map(ob)) | masks.patch_layers(ob) | _ref_names(ob)   # no nodes/rows
        all_layers = [L for L in ob.data.layers if L.name not in defs and L.name not in hid_L]
        layers = [L for L in all_layers if L.name not in twins]
        pegs = [p for p in core.all_pegs(ob) if p.name not in hid_P]
        dnodes = {n.layer_name: n for n in tree.nodes if n.bl_idname == "BH_DrawingNode"}
        pnodes = {n.peg.name: n for n in tree.nodes if n.bl_idname == "BH_PegNode" and n.peg}
        # stale nodes
        names = {L.name for L in layers}
        stale = [n for k, n in dnodes.items() if k not in names]
        fresh = [L for L in layers if L.name not in dnodes]
        if stale and len(stale) == len(fresh):           # renames: keep the nodes (place + links)
            known = [x for x in tree.get("bh_known_layers", "").split("\n") if x]
            kpos = {x: i for i, x in enumerate(known)}
            stale.sort(key=lambda n: kpos.get(n.layer_name, 0))
            cur = [L.name for L in layers]
            fresh.sort(key=lambda L: cur.index(L.name))
            for n, L in zip(stale, fresh):                # (by their place in the list)
                n.layer_name = L.name
            dnodes = {n.layer_name: n for n in tree.nodes if n.bl_idname == "BH_DrawingNode"}
            stale = []
        for n in stale:
            tree.nodes.remove(n)
        for n in [n for n in tree.nodes if n.bl_idname == "BH_PegNode" and (n.peg is None or n.peg not in pegs)]:
            tree.nodes.remove(n)
        pnodes = {n.peg.name: n for n in tree.nodes if n.bl_idname == "BH_PegNode" and n.peg}
        new_nodes = []
        for p in pegs:
            if p.name not in pnodes:
                n = tree.nodes.new("BH_PegNode")
                n.peg = p
                n.hide = True                       # collapsed by default (only the Composite is open)
                pnodes[p.name] = n
                new_nodes.append(n)
        for L in layers:
            if L.name not in dnodes:
                n = tree.nodes.new("BH_DrawingNode")
                n.layer_name = L.name
                n.hide = True
                dnodes[L.name] = n
                new_nodes.append(n)
        # Line / Colour, Mask and Cutter nodes follow the scene
        snodes = {}
        for n in [n for n in tree.nodes if n.bl_idname == "BH_SplitNode"]:
            if n.source in smap and n.source not in snodes:
                snodes[n.source] = n
            elif n.source:                              # its part was joined again
                tree.nodes.remove(n)                    # (a new, unconnected node is left alone)
        for src in smap:
            if src not in snodes:
                n = tree.nodes.new("BH_SplitNode")
                n.source = src
                n.hide = True
                snodes[src] = n
                new_nodes.append(n)
        want_mask = {L.name for L in all_layers if any(not inv for _, inv in masks.own_masks(ob, L))}
        want_cut = {L.name for L in all_layers if any(inv for _, inv in masks.own_masks(ob, L))}
        fmasks = {f_: [e_ for e_ in v_ if ob.data.layers.get(e_[0]) is not None] for f_, v_ in masks.folder_masks(ob).items()}
        mnodes, cnodes = {}, {}
        for kind, want, store in (("BH_MaskNode", want_mask, mnodes), ("BH_CutterNode", want_cut, cnodes)):
            names_now = {L.name for L in all_layers}
            for n in [n for n in tree.nodes if n.bl_idname == kind]:
                if n.get("bh_target_folder"):
                    continue                            # a group mask (below)
                tgt = n.get("bh_target", "")
                if not tgt:
                    continue                            # new, not connected yet: leave it alone
                keep = tgt in want or (n.get("bh_pending") and tgt in names_now)
                if keep and tgt not in store:
                    store[tgt] = n
                else:
                    tree.nodes.remove(n)
            for name in want:
                if name not in store:
                    n = tree.nodes.new(kind)
                    n["bh_target"] = name
                    n.hide = True
                    store[name] = n
                    new_nodes.append(n)
        comp = _composite(tree)
        gp = ob.data
        # Sub-Composites: one per folder that holds parts
        want_f = (folders_with_parts(ob, defs | only | hid_L) - hid_F) | {f for f in closed_nests(tree) if ob.data.layer_groups.get(f) is not None and f not in hid_F}
        fnodes, stale_f = {}, []
        for n in [n for n in tree.nodes if n.bl_idname == "BH_SubCompositeNode"]:
            f = n.get("bh_folder", "")
            if f in want_f and f not in fnodes:
                fnodes[f] = n
            elif f and f not in want_f:
                stale_f.append(n)               # (a second node of a folder = Shift+D: the copy is made next)
        fresh_f = [f for f in sorted(want_f) if f not in fnodes]
        if len(stale_f) == 1 and len(fresh_f) == 1:      # a renamed folder: keep its node
            stale_f[0]["bh_folder"] = fresh_f[0]
            fnodes[fresh_f[0]] = stale_f[0]
            stale_f, fresh_f = [], []
        for n in stale_f:
            tree.nodes.remove(n)
        for f in fresh_f:
            n = tree.nodes.new("BH_SubCompositeNode")
            n["bh_folder"] = f
            fnodes[f] = n
            new_nodes.append(n)
        layer_names = {L.name for L in all_layers}

        def rows_of(gname):
            return [t for t in reversed(container_kids(gp, gname))
                    if (is_folder_tok(t) and (tok_name(t) in fnodes or tok_name(t) in hid_F and
                                               _pg_name(gp.layer_groups[tok_name(t)]) == gname))
                    or (t in layer_names and t not in only)]
        for n in snodes.values():                      # older files: the Group output came later
            if "Group" not in n.outputs:
                n.outputs.new("BH_DrawingSocket", "Group")
        src_of_tw = {t: s_ for s_, t in smap.items()}
        apart = set(x for x in ob.data.get("bh_split_apart", "").split("\n") if x)
        plain = lambda nm: nm not in mnodes and nm not in cnodes and src_of_tw.get(nm, nm) not in apart
        def slots_of(rows):
            return _slots(rows, src_of_tw, plain, snodes)
        containers = [(comp, None)] + [(fnodes[f], f) for f in sorted(fnodes)]
        cslots = {}
        for cnode, g in containers:
            cslots[cnode.name] = slots_of(rows_of(g))
            cnode.sync_rows([(lab, tok_name(lab) + (" (hidden)" if tok_name(lab) in hid_F else ""))
                             for lab, _ in cslots[cnode.name]])
        if comp.width < 280:
            comp.width = 280

        # links: rebuild from the scene (through the reroutes the user put on them)
        _rr_saved = _save_reroutes(tree)
        tree.links.clear()
        for p in pegs:
            if core.is_peg(p.parent) and p.parent.name in pnodes:
                tree.links.new(pnodes[p.parent.name].outputs[0], pnodes[p.name].inputs[0])
        from . import envelope
        enodes = {}
        for n in [n for n in tree.nodes if n.bl_idname == "BH_EnvelopeNode"]:
            nm = n.get("bh_env", "")
            e = bpy.data.objects.get(nm) if nm else None
            if e is not None and envelope.is_envelope(e) and e.get("bh_character") == ob.name and nm not in enodes:
                enodes[nm] = n
            elif nm:
                tree.nodes.remove(n)                    # its envelope is gone (a new, unconnected node stays)
        for e in envelope.envelopes(ob):
            if e.name not in enodes and e.name not in hid_E:
                n = tree.nodes.new("BH_EnvelopeNode")
                n["bh_env"] = e.name
                n.hide = True
                enodes[e.name] = n
                new_nodes.append(n)
        pmap_ = masks.patch_map(ob)
        have = set()
        for n in [n for n in tree.nodes if n.bl_idname == "BH_PatchNode"]:
            b = n.get("bh_patch", "")
            if b in pmap_ and b not in have and b not in hid_L:
                have.add(b)
            else:
                tree.nodes.remove(n)
        for b in pmap_:
            if b not in have and b not in hid_L:
                n = tree.nodes.new("BH_PatchNode")
                n["bh_patch"] = b
                new_nodes.append(n)
        env_of = {}
        for e in envelope.envelopes(ob):
            if e.name not in enodes:
                continue
            for nm in envelope.env_layers(e):
                env_of[nm] = enodes[e.name]
        for e in envelope.envelopes(ob):                # the deformer hangs on its peg (its own layer's)
            if e.name not in enodes:
                continue
            D = envelope.layer_of(ob, e)
            peg = core.layer_peg(D) if D is not None else None
            if peg and peg.name in pnodes:
                tree.links.new(pnodes[peg.name].outputs[0], enodes[e.name].inputs[0])
        for L in layers:
            peg = core.layer_peg(L)
            en = env_of.get(L.name)
            if en is not None:
                tree.links.new(en.outputs[0], dnodes[L.name].inputs[0])
            elif peg and peg.name in pnodes:
                tree.links.new(pnodes[peg.name].outputs[0], dnodes[L.name].inputs[0])
        src_of_twin = {t: s_ for s_, t in smap.items()}

        def base(name):
            """The socket that carries Blender layer `name` before its masks."""
            if name in src_of_twin and src_of_twin[name] in snodes:
                return snodes[src_of_twin[name]].outputs["Lines"]
            if name in snodes:
                return snodes[name].outputs["Colour"]
            return dnodes[name].outputs[0] if name in dnodes else None
        for src, n in snodes.items():
            if src in dnodes:
                tree.links.new(dnodes[src].outputs[0], n.inputs[0])

        def head(name):
            sock = base(name)
            for store in (mnodes, cnodes):
                n = store.get(name)
                if n is not None and sock is not None:
                    tree.links.new(sock, n.inputs[0])
                    n["bh_src"] = sock.node.name
                    sock = n.outputs[0]
            return sock
        holes_ = masks.holes_map(ob)
        chains_ = masks.chains(ob)
        for L in all_layers:                            # mattes into Mask / Cutter
            chained = chains_.get(L.name, [])
            implied = {n for P in chained if ob.data.layers.get(P) for n, inv in masks.masks_of(ob.data.layers[P])
                       if inv}                          # cutters a chained matte brought along (not drawn)
            for mname, inv in masks.own_masks(ob, L):
                if mname in holes_ or (inv and mname in implied):
                    continue                            # added by a chain: the link below shows it
                n = (cnodes if inv else mnodes).get(L.name)
                sock = head(mname) if (not inv and mname in chained) else base(mname)
                if n is not None and sock is not None:
                    tree.links.new(sock, n.inputs[1])
        gnodes = {}                                     # group masks: Sub-Composite -> Mask / Cutter
        for n in [n for n in tree.nodes if n.bl_idname in {"BH_MaskNode", "BH_CutterNode"} and n.get("bh_target_folder")]:
            f, inv = n["bh_target_folder"], n.bl_idname == "BH_CutterNode"
            if f in fnodes and any(i == inv for _m, i in fmasks.get(f, [])) and (f, inv) not in gnodes:
                gnodes[(f, inv)] = n
            elif f in hid_F:
                pass
            elif f not in fnodes or (not n.get("bh_pending") and not any(i == inv for _m, i in fmasks.get(f, []))):
                tree.nodes.remove(n)
            else:
                gnodes.setdefault((f, inv), n)
        for f, ents in fmasks.items():
            if f in hid_F:
                continue
            for inv in sorted({i for _m, i in ents}):
                if (f, inv) not in gnodes and f in fnodes:
                    n = tree.nodes.new("BH_CutterNode" if inv else "BH_MaskNode")
                    n["bh_target_folder"] = f
                    n.hide = True
                    gnodes[(f, inv)] = n
                    new_nodes.append(n)

        def fhead(f):
            if f not in fnodes:
                return None                             # a hidden replacement: its row stays empty
            sock = fnodes[f].outputs[0]
            for inv in (False, True):
                n = gnodes.get((f, inv))
                if n is not None:
                    tree.links.new(sock, n.inputs[0])
                    n["bh_src"] = sock.node.name
                    for m, i in fmasks.get(f, []):
                        if i == inv and base(m) is not None:
                            tree.links.new(base(m), n.inputs[1])
                    sock = n.outputs[0]
            return sock
        for cnode, g in containers:                     # front part on the first row
            for i, (lab, names_) in enumerate(cslots[cnode.name]):
                if is_folder_tok(lab):
                    sock = fhead(tok_name(lab))
                else:
                    sock = snodes[lab].outputs["Group"] if len(names_) == 2 else head(lab)
                if sock is not None:
                    tree.links.new(sock, cnode.inputs[i])
        _restore_reroutes(tree, _rr_saved)
        from . import framebox as _fb
        _fb.detour(tree)                                 # (folded frames: their wires through the box)
        back = [n for n in new_nodes if node_key(n) in hpos]       # (shown again: no room made for them)
        if new_nodes and layout_new and len(back) < len(new_nodes):
            _place_new(tree, [n for n in new_nodes if n not in back])
        for n in new_nodes:                              # a replacement shown again: its nodes where they were
            k = node_key(n)
            if k in hpos:
                x, y, fr, hd = hpos.pop(k)
                F = tree.nodes.get(fr) if fr else None
                if F is not None:
                    n.parent = F
                n.location_absolute = (x, y)
                n.hide = hd
        tree["bh_hidden_pos"] = _json.dumps(hpos)
        tree["bh_known_pegs"] = "\n".join(p.name for p in pegs)
        tree["bh_known_layers"] = "\n".join(L.name for L in layers)
        tree["bh_known_folders"] = "\n".join(sorted(fnodes))
        tree["bh_hidden_sig"] = repr((sorted(hid_L), sorted(hid_F), sorted(hid_P)))
        tree["bh_link_sig"] = link_signature(tree)
        tree["bh_scene_sig"] = scene_signature(ob)
        tree["bh_folder_sig"] = folder_signature(ob)
    finally:
        _guard["busy"] = False


def _make_room(n, gap=260):
    """everything n feeds (and on, to the Composite) moves right, so n sits between in line"""
    down, stack = set(), [lk.to_node for so in n.outputs for lk in _lk(so)]
    while stack:
        m = stack.pop()
        if m in down or m == n:
            continue
        down.add(m)
        stack += [lk.to_node for so in m.outputs for lk in _lk(so)]
    if not down:
        return
    need = n.location_absolute.x + gap - min(m.location_absolute.x for m in down)
    if need > 0:
        for m in down:
            m.location_absolute = (m.location_absolute.x + need, m.location_absolute.y)


def _place_new(tree, new_nodes):
    """Put new nodes next to what they are linked to (or below everything)."""
    ys = [n.location_absolute.y for n in tree.nodes if n not in new_nodes and n.bl_idname != 'NodeFrame']
    low = (min(ys) if ys else 0) - 60
    for n in [m for m in new_nodes if m.bl_idname == "BH_SubCompositeNode"]:
        feeders = [lk.from_node for sock in n.inputs for lk in _lk(sock) if lk.from_node not in new_nodes]
        if feeders:
            fr = {f.parent for f in feeders}
            if len(fr) == 1 and next(iter(fr)) is not None:
                n.parent = next(iter(fr))                   # in the frame its parts are in
            xs = [f.location_absolute.x for f in feeders]
            ys = [f.location_absolute.y for f in feeders]
            n.location_absolute = (max(xs) + 260, sum(ys) / len(ys) + 40)
            _make_room(n)                                # (12-03: not on top of the Composite after it)
        else:
            n.location_absolute = (0, low)
            low -= 160
    pending = [n for n in new_nodes if n.bl_idname != "BH_SubCompositeNode"]
    placed = set(tree.nodes) - set(pending)

    def put(n, anchor, dx, dy):
        if anchor.parent is not None:
            n.parent = anchor.parent                    # in the frame of what it belongs to
        n.location_absolute = (anchor.location_absolute.x + dx, anchor.location_absolute.y + dy)

    def neighbour_drawing(n):
        """the Drawing node of the part right under (else above) this one in the layer stack"""
        ob = tree.character
        if ob is None or not getattr(n, "layer_name", ""):
            return None
        names = [L.name for L in ob.data.layers]
        me = n.layer_name
        if me not in names:
            return None
        dn = {m.layer_name: m for m in placed if m.bl_idname == "BH_DrawingNode"}
        i = names.index(me)
        for j in list(range(i - 1, -1, -1)) + list(range(i + 1, len(names))):
            if names[j] in dn:
                return dn[names[j]], (1 if j < i else -1)
        return None

    def dn_all():
        return {m.layer_name: m for m in placed if m.bl_idname == "BH_DrawingNode"}

    for _ in range(len(pending) + 1):                   # passes: a node placed can anchor the next one
        progress = False
        for n in list(pending):
            ups = [lk.from_node for so in n.inputs for lk in _lk(so) if lk.from_node in placed]
            downs = [lk.to_node for so in n.outputs for lk in _lk(so) if lk.to_node in placed]
            first_up = (_lk(n.inputs[0])[0].from_node if n.inputs and _lk(n.inputs[0])
                        and _lk(n.inputs[0])[0].from_node in placed else None)
            done = True
            if n.bl_idname == "BH_PegNode" and downs:   # a peg: just left of what hangs on it
                put(n, min(downs, key=lambda m: m.location_absolute.x), -230, 0)
            elif n.bl_idname == "BH_PatchNode" and n.get("bh_patch") in dn_all():
                put(n, dn_all()[n["bh_patch"]], 230, -60)     # next to the part whose colour it is
                _make_room(n)
            elif n.bl_idname == "BH_DrawingNode" and neighbour_drawing(n):
                nb, side = neighbour_drawing(n)          # a new part: next to the part under it, one row up
                put(n, nb, 0, 46 * side)
                _shift_rows(tree, n, nb, side)
            elif first_up is not None or ups:            # right of what feeds it, in line
                put(n, first_up or ups[0], 230, 0)
                _make_room(n)
            elif downs:                                  # left of what it feeds (a deformer: left of its drawing)
                put(n, min(downs, key=lambda m: m.location_absolute.x), -230, 0)
            else:
                done = False
            if done:
                pending.remove(n)
                placed.add(n)
                progress = True
        if not progress:
            break
    for n in pending:                                    # nothing to go by: below everything
        n.location_absolute = (0, low)
        low -= 52


def _shift_rows(tree, n, nb, side):
    """make a free row for new Drawing node n next to nb: the nodes on n's side of nb (same column) move on"""
    y0 = n.location_absolute.y
    for m in tree.nodes:
        if m in (n, nb) or m.bl_idname == 'NodeFrame' or m.parent != n.parent:
            continue
        if abs(m.location_absolute.x - n.location_absolute.x) > 120:
            continue
        dy = m.location_absolute.y - y0
        if (side > 0 and dy > -30) or (side < 0 and dy < 30):
            m.location_absolute = (m.location_absolute.x, m.location_absolute.y + 46 * side)


def apply_tree(tree):
    """Apply the links the user made to the scene (parenting + draw order)."""
    ob = tree.character
    if ob is None:
        return
    if tree.get("bh_folder_sig") not in (None, folder_signature(ob)):
        # the nodes show an OLD picture of the rig's FOLDERS (changed since they were built, e.g.
        # Set as Switch Peg a moment ago): applying it would pull parts out of their new folders and drop the
        # switch folder (user 2026-12-02: 'New replacement doesn't create anything'). Show the rig as it is.
        build_tree(tree)
        return
    from . import framebox as _fb
    if _fb.lost(tree):                                  # a box was deleted: its nodes come back, nothing changes
        _guard["busy"] = True
        try:
            _fb.restore_lost(tree)
        finally:
            _guard["busy"] = False
        build_tree(tree)
        return
    ctx = bpy.context
    _guard["busy"] = True
    problems = []
    try:
        layers = {L.name: L for L in ob.data.layers}
        hid_L, hid_F, hid_P = hidden_parts(tree, ob)     # replacements not showing: no nodes, NOT deleted
        from . import envelope as _envm
        hid_E = {e.name for e in _envm.envelopes(ob)
                 if _envm.env_layers(e) and set(_envm.env_layers(e)) <= hid_L}
        # a Peg node deleted -> the peg goes (its parts stay where they are); a Drawing node deleted -> the part goes
        known_pegs = set(x for x in tree.get("bh_known_pegs", "").split("\n") if x)
        known_layers = set(x for x in tree.get("bh_known_layers", "").split("\n") if x)
        shown_pegs = {n.peg.name for n in tree.nodes if n.bl_idname == "BH_PegNode" and n.peg}
        shown_layers = {n.layer_name for n in tree.nodes if n.bl_idname == "BH_DrawingNode"}
        for p in list(core.all_pegs(ob)):
            if p.name in known_pegs and p.name not in shown_pegs and p.name not in hid_P:
                core.remove_peg(ctx, ob, p)
        from . import masks as _m
        for name in [x for x in known_layers if x not in shown_layers and x in layers and x not in hid_L]:
            delete_part(ob, layers[name])
        layers = {L.name: L for L in ob.data.layers}
        # a Sub-Composite node deleted -> its folder goes, the parts stay
        known_f = set(x for x in tree.get("bh_known_folders", "").split("\n") if x)
        shown_f = {n.get("bh_folder", "") for n in tree.nodes if n.bl_idname == "BH_SubCompositeNode"}
        for f in known_f - shown_f - hid_F:
            ungroup_folder(ob, f)
        # pegs: parent links
        for n in tree.nodes:
            if n.bl_idname != "BH_PegNode" or n.peg is None:
                continue
            want = None
            lk = _lk(n.inputs[0])[0] if _lk(n.inputs[0]) else None
            if lk and lk.from_node.bl_idname == "BH_PegNode":
                want = lk.from_node.peg
            if n.peg.parent != want:
                if not core.set_peg_parent(ctx, n.peg, want):
                    problems.append(f"'{n.draw_label()}' can't hang on its own child")
        # drawings: peg links (through an Envelope node too)
        want_env = {}
        for n in tree.nodes:
            if n.bl_idname != "BH_DrawingNode" or n.layer_name not in layers:
                continue
            L = layers[n.layer_name]
            lk = _lk(n.inputs[0])[0] if _lk(n.inputs[0]) else None
            if lk and lk.from_node.bl_idname == "BH_EnvelopeNode":
                en = lk.from_node
                want_env.setdefault(en.name, (en, []))[1].append(L.name)
                lk = _lk(en.inputs[0])[0] if _lk(en.inputs[0]) else None
            want = lk.from_node.peg if (lk and lk.from_node.bl_idname == "BH_PegNode") else None
            if lk is None and not _lk(n.inputs[0]):
                from . import envelope as _env
                e_now = _env.envelope_of(ob, L)
                if e_now is not None and not any(m.bl_idname == "BH_EnvelopeNode" and m.get("bh_env") == e_now.name
                                                 for m in tree.nodes):
                    want = core.layer_peg(L)            # its Envelope node was deleted: stay on the peg
            if core.layer_peg(L) != want:
                if want is None:
                    _detach_keep_peg(ctx, ob, L)
                else:
                    _attach_keep_peg(ctx, ob, L, want)
        # Envelope nodes -> deformers: a new node = a new, empty deformer (Create Deformer draws its mesh);
        # a deleted node removes its deformer; its Peg input = the deformer's peg; Deformed -> the parts it bends
        from . import envelope
        have = {e.name: e for e in envelope.envelopes(ob)}
        targets_of = {en.name: names for en, names in want_env.values()}
        keep = set()
        for en in [n for n in tree.nodes if n.bl_idname == "BH_EnvelopeNode"]:
            nm = en.get("bh_env", "")
            e = have.get(nm)
            lk = _lk(en.inputs[0])[0] if _lk(en.inputs[0]) else None
            peg = lk.from_node.peg if (lk and lk.from_node.bl_idname == "BH_PegNode") else None
            names = targets_of.get(en.name, [])
            if e is None:
                if nm:
                    continue                         # its deformer is gone (undo / deleted elsewhere)
                below = layers.get(names[0]) if names else None
                e = envelope.new_deformer(ctx, ob, "Envelope", peg=peg, below=below)
                en["bh_env"] = e.name
                have[e.name] = e
            keep.add(e.name)
            D = envelope.layer_of(ob, e)
            if D is not None and core.layer_peg(D) != peg:
                if peg is None:
                    _detach_keep_peg(ctx, ob, D)
                else:
                    _attach_keep_peg(ctx, ob, D, peg)
            envelope.set_targets(ob, e, names)
            envelope.ensure_modifier(ob, e)
        for nm, e in have.items():
            if nm not in keep and nm not in hid_E:
                envelope.remove(ob, e)
        layers = {L.name: L for L in ob.data.layers}
        # Line / Colour: a Split node fed by a drawing = that part split; no node = joined
        from . import masks
        want_split = set()
        for n in tree.nodes:
            if n.bl_idname == "BH_SplitNode":
                src = layer_of_socket(ob, _lk(n.inputs[0])[0].from_socket) if _lk(n.inputs[0]) else None
                if src and src in layers and not masks.is_twin(ob, layers[src]):
                    want_split.add(src)
                    n.source = src
        for src in list(masks.split_map(ob)):
            if src not in want_split and src not in hid_L:
                masks.unsplit(ob, layers[src])
        for src in want_split:
            if src not in masks.split_map(ob):
                masks.split(ctx, ob, layers[src])
        layers = {L.name: L for L in ob.data.layers}
        # Mask / Cutter nodes -> each part's masks
        prev_cut = {m for L_ in layers.values() for m, inv in masks.masks_of(L_) if inv}
        want = {name: [] for name in layers}
        new_chain = {}
        want_f = {}
        for n in tree.nodes:
            if n.bl_idname not in {"BH_MaskNode", "BH_CutterNode"}:
                continue
            fsrc = _folder_of_socket(ob, _lk(n.inputs[0])[0].from_socket) if _lk(n.inputs[0]) else None
            if fsrc is None and n.get("bh_target_folder") and not _lk(n.inputs[0]):
                fsrc = None
                n["bh_target_folder"] = ""                # its input cut: no effect
            if fsrc is not None:                          # a Sub-Composite into it: the whole folder
                n["bh_target_folder"] = fsrc
                n["bh_target"] = ""
                n["bh_pending"] = 0 if _lk(n.inputs[1]) else 1
                for lk in _lk(n.inputs[1]):
                    m = layer_of_socket(ob, lk.from_socket)
                    if m in layers and (m, n.bl_idname == "BH_CutterNode") not in want_f.get(fsrc, []):
                        want_f.setdefault(fsrc, []).append((m, n.bl_idname == "BH_CutterNode"))
                continue
            tgt = layer_of_socket(ob, _lk(n.inputs[0])[0].from_socket) if _lk(n.inputs[0]) else None
            if tgt is None:
                src = n.get("bh_src", "")
                if src and tree.nodes.get(src) is not None:
                    n["bh_target"] = ""                 # the user cut its input: a loose node, no effect
                    n["bh_pending"] = 0
                    continue
                tgt = n.get("bh_target") or None      # its input node went away (e.g. Line / Colour deleted)
            if tgt not in layers:
                continue
            n["bh_target"] = tgt
            n["bh_pending"] = 0 if _lk(n.inputs[1]) else 1        # connected to a drawing, no matte yet
            for lk in _lk(n.inputs[1]):
                m = layer_of_socket(ob, lk.from_socket)
                if m in layers and m != tgt and all(e[0] != m for e in want[tgt]):
                    want[tgt].append((m, n.bl_idname == "BH_CutterNode"))
                    # a Mask's OUTPUT into a Mask's matte: the matte keeps its own cut (like Toon Boom)
                    if n.bl_idname == "BH_MaskNode" and lk.from_node.bl_idname in {"BH_MaskNode", "BH_CutterNode"}:
                        new_chain.setdefault(tgt, []).append(m)
        holes_ = masks.holes_map(ob)
        for name, entries in want.items():
            if name in holes_ or name in hid_L:
                continue                                 # (a hidden replacement's masks: untouched)
            entries = entries + [e for e in masks.own_masks(ob, layers[name]) if e[0] in hid_L and e not in entries]
            cur_ = masks.own_masks(ob, layers[name])
            if set(cur_) == set(entries):
                entries = cur_                           # (the same masks: keep their order - no churn)
            masks.set_masks(ob, layers[name], entries)
        old_ch = masks.chains(ob)
        for t_, ps in old_ch.items():
            if t_ in hid_L:
                new_chain[t_] = ps
        masks.set_chains(ob, new_chain)
        for f, ents in masks.folder_masks(ob).items():
            if f in hid_F:
                want_f[f] = ents
        masks.set_folder_masks(ob, want_f)
        import json as _j
        try:                                             # (own masks were just set: add the folders' again;
            _rec = _j.loads(ob.data.get("bh_inherited", "{}"))     # a hidden replacement's were not touched)
        except ValueError:
            _rec = {}
        ob.data["bh_inherited"] = _j.dumps({k: v for k, v in _rec.items() if k in hid_L})
        masks.apply_folder_masks(ob)
        masks.update_chains(ctx, ob)
        # a part that just became a Cutter's matte is a matte only (like Toon Boom): the hole shows what's behind
        new_cut = {m for entries in want.values() for m, inv in entries if inv} - prev_cut
        # draw order from the Composite
        comp = next((n for n in tree.nodes if n.bl_idname == "BH_CompositeNode"), None)
        cnodes_ = ([(comp, None)] if comp is not None else []) + \
            [(n, n.get("bh_folder")) for n in tree.nodes if n.bl_idname == "BH_SubCompositeNode"
             and n.get("bh_folder") and ob.data.layer_groups.get(n.get("bh_folder")) is not None]
        all_rows = [sock for cn, _g in cnodes_ for sock in cn.inputs]
        # a part that only feeds mattes (not the Composite) is a matte only: invisible
        shown = set()
        if comp is not None:
            for sock in all_rows:
                for lk in _lk(sock):
                    nm = layer_of_socket(ob, lk.from_socket)
                    if nm:
                        shown.add(nm)
                        if lk.from_node.bl_idname == "BH_SplitNode" and lk.from_socket.name == "Group":
                            shown.add(masks.split_map(ob).get(nm, ""))      # the Group row shows its lines too
        cut = set()                                     # rows you emptied by cutting their link (not by a drop)
        smap_ = masks.split_map(ob)
        for sock in all_rows:
            if not _lk(sock) and not is_folder_tok(sock.identifier) and sock.identifier in layers:
                cut.add(sock.identifier)
                if sock.identifier in smap_:
                    cut.add(smap_[sock.identifier])
        for name, L in layers.items():                  # (never hidden because a drop pushed it off its row:
            only_now = name in masks.matte_only(ob)       # the vanished-eyelid bug)
            if comp is None or name in hid_L:
                continue
            if not only_now and name in cut and name not in shown and masks.used_as_matte(ob, L):
                masks.set_matte_only(ob, L, True)         # its Composite link cut, it feeds a matte: matte only
            elif not only_now and name in new_cut:
                masks.set_matte_only(ob, L, True)         # just became a Cutter's matte: it cuts, isn't drawn
                #                                           (link it into a Composite row again: shown again)
            elif only_now and name in shown:
                masks.set_matte_only(ob, L, False)        # linked into a Composite row: shown again
        if comp is not None:                         # Lines / Colour on their own rows = keep them apart
            apart = set(x for x in ob.data.get("bh_split_apart", "").split("\n") if x)
            direct, grouped = set(), set()
            for sock in all_rows:
                for lk in _lk(sock):
                    if lk.from_node.bl_idname == "BH_SplitNode" and lk.from_node.source:
                        (grouped if lk.from_socket.name == "Group" else direct).add(lk.from_node.source)
            apart = (apart - (grouped - direct)) | direct
            ob.data["bh_split_apart"] = "\n".join(sorted(apart))
        if comp is not None and any(len(cn.inputs) for cn, _g in cnodes_):
            problems += apply_containers(ob, cnodes_, layers)
        masks.keep_twins_on_peg(ob)                  # the lines hang where their colour hangs
        masks.keep_lines_on_top(ob)                  # a part masked by a colour sits under that colour's lines
        core.refresh_deps(ob)
    finally:
        _guard["busy"] = False
    build_tree(tree, layout_new=True)
    for p in problems:
        print("Blender Harmony:", p)
    _redraw()
    return problems


def delete_part(ob, L):
    """Remove a part and everything that belongs to it (its lines twin, envelope, masks that use it)."""
    from . import masks, envelope
    if L.name in masks.split_map(ob):
        masks.unsplit(ob, L)
    e = envelope.envelope_of(ob, L)
    if e is not None and envelope.deformer_of_layer(ob, L) is None:
        envelope.set_targets(ob, e, [x for x in envelope.env_layers(e) if x != L.name])   # the deformer stays
    for X in ob.data.layers:
        if X != L and any(n == L.name for n, _ in masks.masks_of(X)):
            masks.remove_mask(ob, X, L.name)
    fm = masks.folder_masks(ob)                     # (alpha stress test) a folder masked by it: not any more
    if any(n == L.name for v in fm.values() for n, _i in v):
        masks.set_folder_masks(ob, {f: [e for e in v if e[0] != L.name] for f, v in fm.items()})
    if L.name in masks.matte_only(ob):
        masks.set_matte_only(ob, L, False)
    ob.data.layers.remove(L)


def _row_entries(node, ob, layers):
    """per row of a Composite / Sub-Composite: [layer names / folder tokens on it, front first]"""
    from . import masks as _mk
    smap_ = _mk.split_map(ob)
    entries = []
    for sock in node.inputs:
        lk = _lk(sock)[0] if sock.links else None
        if lk is not None and lk.from_node.bl_idname == "BH_SplitNode" and lk.from_socket.name == "Group":
            src = layer_of_socket(ob, lk.from_socket)
            tw = smap_.get(src or "")
            entries.append([x for x in (tw, src) if x in layers])
            continue
        nm = token_of_socket(ob, lk.from_socket) if lk is not None else None
        entries.append([nm] if (nm in layers or is_folder_tok(nm)) else [])
    return entries


def apply_containers(ob, cnodes_, layers):
    """the Composite and every Sub-Composite -> which folder each part / folder is in, and the order inside
    each. A part (or folder) linked into a Sub-Composite goes into that folder; into the Composite = top
    level. Dropped on a row = takes that place (the one it pushed out takes the empty row)."""
    from . import masks as _mk
    gp = ob.data
    problems = []
    src_of = {t: s_ for s_, t in _mk.split_map(ob).items()}
    E = [_row_entries(cn, ob, layers) for cn, _g in cnodes_]
    labels = [[sock.identifier for sock in cn.inputs] for cn, _g in cnodes_]
    occ = {}
    for ci, e_ in enumerate(E):
        for ri, e in enumerate(e_):
            for x in e:
                occ.setdefault(x, []).append((ci, ri))
    for x, where in occ.items():                    # linked to its old row + a new one: keep the new
        if len(where) > 1:
            home = src_of.get(x, x)
            keep = next((w for w in where if labels[w[0]][w[1]] not in (x, home)), where[-1])
            for ci, ri in where:
                if (ci, ri) != keep:
                    E[ci][ri] = [y for y in E[ci][ri] if y != x]
    # into / out of folders
    for ci, (cn, g) in enumerate(cnodes_):
        G = gp.layer_groups.get(g) if g else None
        for e in E[ci]:
            for x in e:
                if is_folder_tok(x):
                    F = gp.layer_groups.get(tok_name(x))
                    if F is None or _pg_name(F) == g:
                        continue
                    if G is not None and (G.name == F.name or _in_folder(G, F.name)):
                        problems.append(f"'{F.name}' can't go inside itself")
                        E[ci] = [[y for y in e2 if y != x] for e2 in E[ci]]
                        continue
                    gp.layer_groups.move_to_layer_group(F, G)
                else:
                    L = gp.layers.get(x)
                    if L is not None and _pg_name(L) != g:
                        gp.layers.move_to_layer_group(L, G)
    only = _mk.matte_only(ob) | core.deformer_layer_names(ob) | set(_mk.holes_map(ob))
    smap_ = _mk.split_map(ob)
    for ci, (cn, g) in enumerate(cnodes_):
        current = [t for t in reversed(container_kids(gp, g))]
        rowed = set(labels[ci]) | {smap_[x] for x in labels[ci] if x in smap_}   # what has a row here
        placed = {x for e in E[ci] for x in e}
        missing = [x for x in current if x not in placed and x not in only and x in rowed]
        rows_order = []
        for e in E[ci]:
            if e:
                rows_order += [x for x in e if x in current]
            elif missing:
                rows_order.append(missing.pop(0))
        rows_order += missing
        it = iter(rows_order)                          # the row parts take the row parts' places; anything
        rs = set(rows_order)                           # without a row (a switch with nothing showing,
        order = [next(it) if x in rs else x for x in current]   # a matte only...) keeps its own place
        order += [x for x in it]
        visible_now = list(current)
        if order != visible_now:
            for x in reversed(order):                  # bottom first, each to the top of its folder
                if is_folder_tok(x):
                    F = gp.layer_groups.get(tok_name(x))
                    if F is not None:
                        gp.layer_groups.move_top(F)
                elif gp.layers.get(x) is not None:
                    gp.layers.move_top(gp.layers[x])
    return problems


def composite_order(comp, layers, current_top_first, ob=None):
    """Front-to-back order from the Composite rows. A part dropped on another row takes that place;
    the part it pushed out takes the empty row (so dragging onto a row swaps the two).
    A Line / Colour "Group" row holds two layers (lines over colour)."""
    from . import masks as _mk
    smap_ = _mk.split_map(ob) if ob is not None else {}
    src_of = {t: s_ for s_, t in smap_.items()}
    entries = []                                   # per Composite row: [layer names on it, front first]
    for sock in comp.inputs:
        lk = _lk(sock)[0] if sock.links else None
        if lk is not None and lk.from_node.bl_idname == "BH_SplitNode" and lk.from_socket.name == "Group":
            src = layer_of_socket(ob, lk.from_socket) if ob is not None else lk.from_node.source
            tw = smap_.get(src or "")
            entries.append([x for x in (tw, src) if x in layers])
            continue
        if lk is None:
            nm = None
        elif ob is not None:
            nm = layer_of_socket(ob, lk.from_socket)
        else:
            nm = lk.from_node.layer_name if lk.from_node.bl_idname == "BH_DrawingNode" else None
        entries.append([nm] if nm in layers else [])
    # a part linked to two rows (its old one + where it was dropped): keep the new row. Its old row is the one
    # that still carries its name (rows are named after what they held when the tree was built)
    labels = [sock.name for sock in comp.inputs]
    for nm in set(x for e in entries for x in e):
        where = [i for i, e in enumerate(entries) if nm in e]
        if len(where) > 1:
            home = src_of.get(nm, nm)
            keep = next((i for i in where if labels[i] not in (nm, home)), where[-1])
            for i in where:
                if i != keep:
                    entries[i] = [x for x in entries[i] if x != nm]
    only = (_mk.matte_only(ob) | core.deformer_layer_names(ob) | set(_mk.holes_map(ob))) if ob is not None else set()
    layers = {k: v for k, v in layers.items() if k not in only} if isinstance(layers, dict) else layers
    placed = {x for e in entries for x in e}
    missing = [x for x in current_top_first if x not in placed and x not in only]
    out = []
    for e in entries:
        if e:
            out += e
        elif missing:
            out.append(missing.pop(0))
    return out + missing


def _attach_keep_peg(ctx, ob, layer, peg):
    w = core.layer_world_matrix(ob, layer)
    layer.parent = peg
    ctx.view_layer.update()
    core.keep_layer_world(ob, layer, w)


def _detach_keep_peg(ctx, ob, layer):
    """In the node window a cut link never deletes the peg (it may be animated)."""
    w = core.layer_world_matrix(ob, layer)
    layer.parent = None
    ctx.view_layer.update()
    core.keep_layer_world(ob, layer, w)


def _apply_later(name):
    t = bpy.data.node_groups.get(name)
    if t is not None and t.bl_idname == TREE_ID and t.get("bh_link_sig") != link_signature(t):
        try:
            apply_tree(t)
        except Exception as e:      # never leave the user with a half-applied tree
            print("Blender Harmony: node apply failed:", e)
            build_tree(t)
    return None


def auto_layout(tree):
    """Pegs as a tree from left to right, each peg's drawings beside it, Composite at the end."""
    ob = tree.character
    if ob is None:
        return
    pnode = {n.peg: n for n in tree.nodes if n.bl_idname == "BH_PegNode" and n.peg}
    dnode = {n.layer_name: n for n in tree.nodes if n.bl_idname == "BH_DrawingNode"}
    pegs = core.all_pegs(ob)
    kids = {p: [q for q in pegs if q.parent == p] for p in pegs}
    roots = [p for p in pegs if not core.is_peg(p.parent)]
    order = {L.name: i for i, L in enumerate(reversed(list(ob.data.layers)))}

    def first_user_rank(p):
        us = core.peg_users(ob, p)
        return min((order.get(L.name, 999) for L in us), default=999)

    row = [0]
    depth_max = [0]
    placed = []

    def visit(p, depth):
        depth_max[0] = max(depth_max[0], depth)
        placed.append((p, depth, row[0]))
        users = sorted(core.peg_users(ob, p), key=lambda L: order.get(L.name, 999))
        row[0] += max(1, len(users))
        for q in sorted(kids[p], key=first_user_rank):
            visit(q, depth + 1)

    for r in sorted(roots, key=first_user_rank):
        visit(r, 0)
    for n in tree.nodes:                            # tidy = collapsed, except the Composite
        n.hide = n.bl_idname not in {"BH_CompositeNode", "BH_SubCompositeNode"}
    DX, DY = 210, 52
    x_draw = (depth_max[0] + 1) * DX + 60
    enodes = [n for n in tree.nodes if n.bl_idname == "BH_EnvelopeNode"]
    if enodes:
        x_draw += 220                                   # room for the Envelope nodes before the drawings
    for p, depth, r in placed:
        if p in pnode:
            pnode[p].location_absolute = (depth * DX, -r * DY)
        users = sorted(core.peg_users(ob, p), key=lambda L: order.get(L.name, 999))
        for i, L in enumerate(users):
            if L.name in dnode:
                dnode[L.name].location_absolute = (x_draw, -(r + i) * DY)
    loose = [L for L in reversed(list(ob.data.layers)) if not core.layer_peg(L)]
    for L in loose:
        if L.name in dnode:
            dnode[L.name].location_absolute = (x_draw, -row[0] * DY)
            row[0] += 1
    from . import envelope as _env
    for n in enodes:
        e = bpy.data.objects.get(n.get("bh_env", ""))
        names = _env.env_layers(e) if e is not None else []
        if names and names[0] in dnode:
            n.location_absolute = (x_draw - 220, dnode[names[0]].location_absolute.y)
    # Line / Colour, Mask and Cutter nodes: in their part's row, between the drawing and the Composite
    snode = {n.source: n for n in tree.nodes if n.bl_idname == "BH_SplitNode"}
    chain = {}
    for n in tree.nodes:
        if n.bl_idname in {"BH_MaskNode", "BH_CutterNode"}:
            chain.setdefault(n.get("bh_target", ""), []).append(n)
    from . import masks
    src_of = {t: s_ for s_, t in masks.split_map(ob).items()}
    cols = 0
    for name, sn in snode.items():
        if name in dnode:
            sn.location_absolute = (x_draw + 200, dnode[name].location_absolute.y)
            cols = max(cols, 1)
    for tgt, ns in chain.items():
        base = src_of.get(tgt, tgt)
        y = dnode[base].location_absolute.y if base in dnode else 0
        if tgt in src_of:
            y -= DY * 0.5                               # the lines row sits just under its part
        start = 2 if base in snode else 1
        for k, n in enumerate(sorted(ns, key=lambda m: m.bl_idname != "BH_MaskNode")):
            n.location_absolute = (x_draw + 200 * (start + k), y)
            cols = max(cols, start + k)
    comp = next((n for n in tree.nodes if n.bl_idname == "BH_CompositeNode"), None)
    subs = [n for n in tree.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder")]
    gp = ob.data

    def fdepth(name):
        g, d = gp.layer_groups.get(name), 0
        while g is not None:
            d, g = d + 1, g.parent_group
        return d
    deepest = max((fdepth(n["bh_folder"]) for n in subs), default=0)
    x_sub = x_draw + 220 + 200 * cols
    for n in sorted(subs, key=lambda m: -fdepth(m["bh_folder"])):     # deepest first: their rows are known
        feeders = [lk.from_node for sock in n.inputs for lk in _lk(sock)]
        ys = [f.location_absolute.y for f in feeders] or [0]
        n.location_absolute = (x_sub + 280 * (deepest - fdepth(n["bh_folder"])), sum(ys) / len(ys) + 40)
    if comp:
        comp.location_absolute = (x_sub + 280 * deepest, 40)


def _redraw():
    wm = bpy.context.window_manager
    for w in wm.windows:
        for a in w.screen.areas:
            if a.type in {'NODE_EDITOR', 'VIEW_3D', 'DOPESHEET_EDITOR'}:
                a.tag_redraw()


# ---------------------------------------------------------------- scene changes -> tree; selection both ways
@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph=None):
    if _guard["busy"]:
        return
    if not bpy.app.timers.is_registered(_tree_sync_later):      # not inside Blender's update: right after it
        bpy.app.timers.register(_tree_sync_later, first_interval=0.0)


def _tree_sync_later():
    if _guard["busy"] or _guard.get("registering"):
        return None
    scene = bpy.context.scene
    for t in bpy.data.node_groups:
        if t.bl_idname == TREE_ID and t.character is not None:
            try:
                if t.get("bh_scene_sig") != scene_signature(t.character):
                    build_tree(t)
            except Exception as e:
                print("Blender Harmony: node sync failed:", e)


def _widen_narrow_nodes():
    """(12-12 rs8) Envelope nodes made at Blender's generic 100 px showed "1.00" / "0.00" with no label"""
    for t in bpy.data.node_groups:
        if t.bl_idname != TREE_ID:
            continue
        for n in t.nodes:
            if n.bl_idname == "BH_EnvelopeNode" and n.width < 170:
                n.width = 190


def _selection_timer():
    try:
        _widen_narrow_nodes()
    except Exception:                                   # noqa: BLE001
        pass
    try:
        _fix_duplicated_nodes()
    except Exception as e:
        print("Blender Harmony: duplicate part failed:", e)
    try:
        _sync_selection()
    except Exception:
        pass
    try:
        _frames_yield_to_nodes()
    except Exception as e:
        print("Blender Harmony: frame selection:", e)
    boxes = False
    try:                                                 # folded frames: their nodes stay tucked under the box
        from . import framebox
        for t in bpy.data.node_groups:
            if t.bl_idname == TREE_ID and t.get("bh_boxes"):
                if not _guard["busy"]:
                    boxes = framebox.tick(t) or boxes
    except Exception as e:
        print("Blender Harmony: frame boxes:", e)
    return 0.05 if boxes else 0.25


def _frames_yield_to_nodes():
    """a Frame is never selected together with nodes inside it - the nodes win (Shift + drag over a frame
    picked the frame too, and moving the nodes then dragged the whole frame, user 2026-12-04). Clicking only the
    frame's title still picks the frame."""
    for t in bpy.data.node_groups:
        if t.bl_idname != TREE_ID:
            continue
        frames = [n for n in t.nodes if n.bl_idname == 'NodeFrame' and n.select]
        if not frames:
            continue
        for F in frames:
            if any(n.select and n.bl_idname != 'NodeFrame' and _inside(n, F) for n in t.nodes):
                F.select = False
                if t.nodes.active == F:
                    t.nodes.active = next((n for n in t.nodes if n.select), None)


def _inside(n, F):
    p = n.parent
    while p is not None:
        if p == F:
            return True
        p = p.parent
    return False


def _fix_duplicated_nodes():
    """Shift+D on a part's node copies only the node, still pointing at the same layer (the part showed twice).
    Make each such copy a real copy of the part, with its own layer (and peg / twin)."""
    if _guard["busy"] or _guard.get("registering"):
        return
    for t in bpy.data.node_groups:
        if t.bl_idname != TREE_ID or t.character is None:
            continue
        ob = t.character
        changed = False
        by_f = {}
        for n in t.nodes:
            if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder"):
                by_f.setdefault(n["bh_folder"], []).append(n)
        for f, ns in by_f.items():
            if len(ns) < 2 or ob.data.layer_groups.get(f) is None:
                continue
            ns.sort(key=lambda n: (n.select, len(n.name), n.name))
            from .ops import duplicate_folder
            for extra in ns[1:]:
                i = 1
                while ob.data.layer_groups.get(f"{f}.{i:03d}") or ob.data.layers.get(f"{f}.{i:03d}"):
                    i += 1
                before = {n.name for n in t.nodes}
                grabbed = {n.name for n in t.nodes if n.select}
                new_f, lmap, _pm, _sk, _gm = duplicate_folder(bpy.context, ob, f, f"{f}.{i:03d}", rename=False)
                extra["bh_folder"] = new_f
                _follow_grab(t.name, ns[0].name, extra.name, lmap, _pm, _gm, before | grabbed)
                _last_dup.clear()
                _last_dup.update(tree=t.name, old_f=f, new_f=new_f, lmap=dict(lmap), pmap=dict(_pm), gmap=dict(_gm))
                _ask_adjust()
                for m in t.nodes:                       # the parts' node copies (selected) = the new parts
                    if not m.select or m == extra:
                        continue
                    if m.bl_idname == "BH_DrawingNode" and m.layer_name in lmap:
                        m.layer_name = lmap[m.layer_name]
                    elif m.bl_idname == "BH_SplitNode" and m.source in lmap:
                        m.source = lmap[m.source]
                    elif m.bl_idname in {"BH_MaskNode", "BH_CutterNode"} and m.get("bh_target") in lmap:
                        m["bh_target"] = lmap[m["bh_target"]]
                changed = True
        by_layer = {}
        for n in t.nodes:
            if n.bl_idname == "BH_DrawingNode" and n.layer_name:
                by_layer.setdefault(n.layer_name, []).append(n)
        for name, ns in by_layer.items():
            L = ob.data.layers.get(name)
            if len(ns) < 2 or L is None:
                continue
            # the original keeps the layer: the copy is the selected one (Shift+D selects the new node)
            ns.sort(key=lambda n: (n.select, len(n.name), n.name))
            from .ops import duplicate_part
            for extra in ns[1:]:
                N = duplicate_part(bpy.context, ob, L)
                extra.layer_name = N.name
                changed = True
        if changed:
            build_tree(t)
            _redraw()


def _ask_adjust():
    """after a Shift+D copy, once you dropped it: the box to name / rename / flip it"""
    st = {"n": 0}

    def tick():
        st["n"] += 1
        wm = bpy.context.window_manager
        win = wm.windows[0] if wm.windows else None
        if win is None or not _last_dup:
            return None
        busy = any(not getattr(op, "bl_idname", "BH_OT").startswith("BH_OT")       # (still dragging the copy:
                   for op in getattr(win, "modal_operators", []))                     # NODE_OT_duplicate_move...)
        if busy and st["n"] < 300:
            return 0.2
        area = next((a for a in win.screen.areas if a.type == 'NODE_EDITOR'), None)
        try:
            if area is not None:
                with bpy.context.temp_override(window=win, area=area, region=area.regions[-1]):
                    bpy.ops.bh.folder_dup_adjust('INVOKE_DEFAULT')
            else:
                with bpy.context.temp_override(window=win):
                    bpy.ops.bh.folder_dup_adjust('INVOKE_DEFAULT')
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: adjust the copy:", e)
        return None
    bpy.app.timers.register(tick, first_interval=0.4)


def _follow_grab(tname, orig_sub, copy_sub, lmap, pmap, gmap, skip):
    """Shift+D on a Sub-Composite: the copy's nodes you didn't grab (its peg, ...) keep the original's place
    relative to the copy you are dragging, until you drop it"""
    st = {"n": 0, "last": None, "still": 0}

    def tick():
        t = bpy.data.node_groups.get(tname)
        if t is None:
            return None
        o, c = t.nodes.get(orig_sub), t.nodes.get(copy_sub)
        if o is None or c is None:
            return None
        off = c.location_absolute - o.location_absolute
        for on, cn in _copy_pairs(t, lmap, pmap, gmap, skip):
            cn.location_absolute = on.location_absolute + off
            cn.hide = on.hide
        st["n"] += 1
        pos = tuple(round(v, 1) for v in c.location_absolute)
        st["still"] = st["still"] + 1 if pos == st["last"] else 0
        st["last"] = pos
        return None if (st["n"] > 150 or (st["n"] > 5 and st["still"] >= 10)) else 0.2
    bpy.app.timers.register(tick, first_interval=0.3)


def _sync_selection():
    ctx = bpy.context
    sc = getattr(ctx, "scene", None)
    if sc is None:
        return
    for t in bpy.data.node_groups:
        if t.bl_idname != TREE_ID or t.character is None:
            continue
        ob = t.character
        st = _sel_state.setdefault(t.name, {"node": None, "layer": None})
        act = t.nodes.active
        node_now = act.name if (act is not None and act.select) else None
        L = ob.data.layers.active
        layer_now = L.name if (L is not None and sc.bh_part_selected) else None
        if node_now != st["node"]:
            st["node"] = node_now
            target = None
            if act is not None and act.bl_idname == "BH_DrawingNode":
                target = ob.data.layers.get(act.layer_name)
            elif act is not None and act.bl_idname == "BH_PegNode" and act.peg:
                from .ops import select_peg
                if core.selected_peg(ctx, ob) != act.peg:
                    select_peg(ctx, ob, act.peg)
                    _redraw()
                L2 = ob.data.layers.active
                st["layer"] = L2.name if (L2 is not None and sc.bh_part_selected) else None
                st["peg"] = sc.get(core.SEL_PEG, "")
                return
            if target is not None and target.name != layer_now:
                from .ops import select_part
                select_part(ctx, ob, target)
                st["layer"] = target.name
                _redraw()
            else:
                st["layer"] = layer_now
            st["peg"] = sc.get(core.SEL_PEG, "")          # (the canvas followed the nodes: keep their selection)
        elif layer_now != st["layer"] or sc.get(core.SEL_PEG, "") != st.get("peg", ""):
            st["layer"] = layer_now
            st["peg"] = sc.get(core.SEL_PEG, "")
            n = next((n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == layer_now), None)
            for m in t.nodes:
                m.select = False
            picked = bpy.data.objects.get(sc.get(core.SEL_PEG, "")) if sc.get("bh_peg_pick") else None
            pp = next((m for m in t.nodes if m.bl_idname == "BH_PegNode" and m.peg == picked), None) if picked else None
            if pp is not None:                           # a peg picked (or just made): only its node
                pp.select = True
                t.nodes.active = pp
            elif n is not None:
                n.select = True
                peg = core.layer_peg(L)
                pn = next((m for m in t.nodes if m.bl_idname == "BH_PegNode" and m.peg == peg), None)
                if pn is not None:
                    pn.select = True
                t.nodes.active = n
            st["node"] = t.nodes.active.name if t.nodes.active and t.nodes.active.select else None
            _redraw()


# ---------------------------------------------------------------- operators
class BH_OT_rig_sync(bpy.types.Operator):
    bl_idname = "bh.rig_sync"
    bl_label = "Refresh"
    bl_description = "Rebuild the nodes from the character"

    def execute(self, context):
        t = context.space_data.node_tree if context.space_data and context.space_data.type == 'NODE_EDITOR' else None
        if t is None or t.bl_idname != TREE_ID:
            return {'CANCELLED'}
        build_tree(t)
        return {'FINISHED'}


class BH_OT_rig_layout(bpy.types.Operator):
    bl_idname = "bh.rig_layout"
    bl_label = "Auto Layout"
    bl_description = ("Arrange the SELECTED nodes neatly (the rest stay where you put them); "
                      "nothing selected: the whole tree")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        t = context.space_data.node_tree if context.space_data and context.space_data.type == 'NODE_EDITOR' else None
        if t is None or t.bl_idname != TREE_ID:
            ob = core.get_character(context)
            t = tree_for(ob, create=False) if ob else None
        if t is None:
            return {'CANCELLED'}
        layout_selected(t)
        return {'FINISHED'}


def layout_selected(t):
    """Auto Layout on the selected nodes only: they get the tidy layout among themselves and stay where they
    were as a block; every other node keeps its place (nothing selected: the whole tree)"""
    sel = [n for n in t.nodes if n.select and n.bl_idname != "NodeFrame"]
    if not sel:
        auto_layout(t)
        return
    before = {n.name: (tuple(n.location_absolute), n.hide) for n in t.nodes if n.bl_idname != "NodeFrame"}
    auto_layout(t)
    keep = {n.name for n in sel}
    for n in t.nodes:
        if n.bl_idname == "NodeFrame" or n.name in keep or n.name not in before:
            continue
        (x, y), h = before[n.name]
        n.hide = h
        n.location_absolute = (x, y)
    ox = min(before[n.name][0][0] for n in sel)
    oy = max(before[n.name][0][1] for n in sel)
    nx = min(n.location_absolute.x for n in sel)
    ny = max(n.location_absolute.y for n in sel)
    for n in sel:
        n.location_absolute = (n.location_absolute.x - nx + ox, n.location_absolute.y - ny + oy)


class BH_OT_rig_add_peg(bpy.types.Operator):
    bl_idname = "bh.rig_add_peg"
    bl_label = "Add Peg"
    bl_description = "Add an empty peg (a group handle). Connect drawings or pegs to its Children output"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        t = context.space_data.node_tree if context.space_data and context.space_data.type == 'NODE_EDITOR' else None
        if t is None or t.bl_idname != TREE_ID or t.character is None:
            return {'CANCELLED'}
        ob = t.character
        col = core.peg_collection(context)
        peg = bpy.data.objects.new("Peg-group", None)
        peg.empty_display_type = 'CIRCLE'
        peg.empty_display_size = 0.0001
        peg[core.PEG_FLAG] = True
        peg["bh_character"] = ob.name
        col.objects.link(peg)
        peg.matrix_world = ob.matrix_world.copy()
        peg.rotation_mode = 'XYZ'
        core.store_rest(peg)
        core.refresh_deps(ob)
        build_tree(t)
        return {'FINISHED'}


def _active_part_layer(ob, t):
    """The GP layer the currently-selected node in the Rig Nodes editor stands for, if any
    (a Drawing node directly, or a Mask / Cutter / Line-Colour node traced back to its drawing)."""
    n = t.nodes.active if t is not None else None
    if n is None or not n.select:
        return None
    if n.bl_idname == "BH_DrawingNode":
        return n.layer_name or None
    try:
        return layer_of_socket(ob, n.outputs[0])
    except (IndexError, AttributeError):
        return None


class BH_OT_rig_add_part(bpy.types.Operator):
    bl_idname = "bh.rig_add_part"
    bl_label = "Add Part"
    bl_description = "Add a new part (a layer to draw on) above the selected part. Add its peg with + Peg"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        t = context.space_data.node_tree if context.space_data and context.space_data.type == 'NODE_EDITOR' else None
        ob = t.character if (t is not None and t.bl_idname == TREE_ID) else core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        anchor_name = _active_part_layer(ob, t)
        if anchor_name and anchor_name in ob.data.layers:
            ob.data.layers.active = ob.data.layers[anchor_name]
        from .ops import new_part
        L = new_part(context, ob)
        if t is not None and t.bl_idname == TREE_ID:
            build_tree(t)
            dn = next((n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == L.name), None)
            # (build_tree placed it next to the part under it)
            if dn is not None:
                for n in t.nodes:
                    n.select = False
                dn.select = True
                t.nodes.active = dn
                bpy.ops.bh.rename_node('INVOKE_DEFAULT')   # (12-12: a name field right away, not a stray F3 search)
        self.report({'INFO'}, f"New part '{L.name}'")
        return {'FINISHED'}


def draw_add_menu(self, context):
    sp = context.space_data
    if sp is None or getattr(sp, "tree_type", "") != TREE_ID:
        return
    layout = self.layout
    layout.operator("bh.rig_add_part", text="Part (drawing)", icon='OUTLINER_DATA_GP_LAYER')
    layout.operator("bh.rig_add_peg", text="Group Peg", icon='PIVOT_CURSOR')
    layout.operator("bh.rig_subcomp", text="Sub-Composite (from selected)", icon='FILE_FOLDER')
    layout.separator()
    for idname, label, icon in (("BH_EnvelopeNode", "Envelope", 'MOD_LATTICE'), ("BH_MaskNode", "Mask", 'SELECT_INTERSECT'),
                                ("BH_SplitNode", "Line / Colour", 'MOD_LINEART')):
        op = layout.operator("node.add_node", text=label, icon=icon)
        op.type = idname
        op.use_transform = True


def open_rig_nodes(context, ob):
    """Show the character's rig nodes in a Node Editor (split the canvas if there is none)."""
    t = tree_for(ob)
    area = next((a for a in context.screen.areas if a.type == 'NODE_EDITOR'), None)
    if area is None:
        big = max((a for a in context.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height,
                  default=None)
        if big is None:
            return None
        before = set(context.screen.areas[:])
        with context.temp_override(area=big, region=next(r for r in big.regions if r.type == 'WINDOW')):
            bpy.ops.screen.area_split(direction='VERTICAL', factor=0.34)
        new = [a for a in context.screen.areas if a not in before]
        if not new:
            return None
        pair = [big, new[0]]
        # nodes go in the narrower of the two; the canvas keeps the big side
        area = min(pair, key=lambda a: a.width)
        area.type = 'NODE_EDITOR'
    area.ui_type = TREE_ID
    sp = area.spaces.active
    sp.node_tree = t
    try:
        sp.show_region_ui = False          # Blender's group-socket sidebar is not useful here
    except AttributeError:
        pass
    win = context.window
    area_ptr = area.as_pointer()

    def frame_all():
        for a in (win.screen.areas if win else []):
            if a.as_pointer() == area_ptr:
                reg = next((r for r in a.regions if r.type == 'WINDOW'), None)
                if reg:
                    with bpy.context.temp_override(window=win, area=a, region=reg):
                        bpy.ops.node.view_all()
        return None
    bpy.app.timers.register(frame_all, first_interval=0.15)
    return area


class BH_OT_open_rig_nodes(bpy.types.Operator):
    bl_idname = "bh.open_rig_nodes"
    bl_label = "Open Rig Nodes"
    bl_description = "Show the parts and pegs as nodes next to the canvas"

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            self.report({'WARNING'}, "Pick a character first")
            return {'CANCELLED'}
        build_tree(tree_for(ob))
        if open_rig_nodes(context, ob) is None:
            self.report({'WARNING'}, "No 3D view to split; open a Node Editor and pick 'Harmony Rig'")
            return {'CANCELLED'}
        return {'FINISHED'}


def rig_nodes_area(screen):
    return next((a for a in screen.areas if a.type == 'NODE_EDITOR' and a.ui_type == TREE_ID), None)


class BH_OT_toggle_rig_nodes(bpy.types.Operator):
    bl_idname = "bh.toggle_rig_nodes"
    bl_label = "Rig Nodes"
    bl_description = ("Open the rig nodes next to the canvas (masks, order, pegs) or close them again")

    def execute(self, context):
        area = rig_nodes_area(context.screen)
        if area is not None:
            with context.temp_override(area=area):
                bpy.ops.screen.area_close()     # (the area is gone now: don't touch it again)
            return {'FINISHED'}
        return bpy.ops.bh.open_rig_nodes()


class BH_OT_make_workspace(bpy.types.Operator):
    bl_idname = "bh.make_workspace"
    bl_label = "Harmony Workspace"
    bl_description = "One screen with canvas, rig nodes, timeline and the Harmony panel"

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            self.report({'WARNING'}, "Pick a character first")
            return {'CANCELLED'}
        ws = bpy.data.workspaces.get("Harmony")
        if ws is not None:
            context.window.workspace = ws
            bpy.app.timers.register(lambda: _finish_workspace(ob.name), first_interval=0.1)
            return {'FINISHED'}
        bpy.ops.workspace.duplicate()
        bpy.app.timers.register(lambda: _finish_workspace(ob.name, rename=True), first_interval=0.1)
        return {'FINISHED'}


def _finish_workspace(ob_name, rename=False):
    ctx = bpy.context
    win = ctx.window_manager.windows[0] if ctx.window is None else ctx.window
    ob = bpy.data.objects.get(ob_name)
    if win is None or ob is None:
        return None
    if rename:
        win.workspace.name = "Harmony"
    screen = win.screen
    with ctx.temp_override(window=win, screen=screen):
        c = bpy.context
        # timeline at the bottom
        if not any(a.type == 'DOPESHEET_EDITOR' for a in screen.areas):
            big = max((a for a in screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
            if big is not None:
                before = set(screen.areas[:])
                with c.temp_override(area=big, region=next(r for r in big.regions if r.type == 'WINDOW')):
                    bpy.ops.screen.area_split(direction='HORIZONTAL', factor=0.26)
                new = [a for a in screen.areas if a not in before]
                if new:
                    low = new[0] if new[0].y < big.y else big
                    low.type = 'DOPESHEET_EDITOR'
                    low.ui_type = 'TIMELINE'
        open_rig_nodes(c, ob)
        for a in screen.areas:
            if a.type == 'VIEW_3D':
                sp = a.spaces.active
                sp.show_region_ui = True
                try:
                    sp.show_region_toolbar = True
                except AttributeError:
                    pass
                show_harmony_tab(a)
        from .ops import show_all_pegs_in_timeline
        show_all_pegs_in_timeline(c)
    return None


def show_harmony_tab(area):
    for r in area.regions:
        if r.type == 'UI':
            try:
                r.active_panel_category = "Harmony"
            except (AttributeError, TypeError):
                pass


# ---------------------------------------------------------------- node editor header
def draw_header(self, context):
    sp = context.space_data
    if sp.tree_type != TREE_ID:
        return
    layout = self.layout
    t = sp.node_tree
    if t is None:
        layout.label(text="Open Rig Nodes from the Harmony panel", icon='INFO')
        return
    layout.prop(t, "character", text="")
    row = layout.row(align=True)
    row.operator("bh.rig_layout", icon='SNAP_GRID')
    row.operator("bh.rig_add_part", text="Add Part", icon='ADD')
    row.operator("bh.rig_add_peg", text="Group Peg", icon='PIVOT_CURSOR')
    row.operator("bh.rig_group", text="Group", icon='NODETREE')
    row.operator("bh.rig_subcomp", text="Sub-Composite", icon='FILE_FOLDER')
    if t.get("bh_in", "") and t.character is not None and t.character.data.layer_groups.get(t["bh_in"]) is not None:
        layout.label(text=f"Rig  ›  {t['bh_in']}    (Tab: back out)", icon='FILE_FOLDER')
    from . import switch
    if t.character is not None and switch.switch_pegs(t.character):
        row.operator("bh.rig_show_all", text="All Replacements", icon='HIDE_OFF' if t.get("bh_show_all") else 'HIDE_ON',
                     depress=bool(t.get("bh_show_all")))
    row.operator("bh.rig_sync", text="", icon='FILE_REFRESH')
    layout.label(text="drag a socket to connect · Ctrl+RMB drag to cut · Shift+A: add")


def draw_header_tools(self, context):
    """At the start of the header (always visible, also in a narrow node window): add the rig nodes."""
    sp = context.space_data
    if sp is None or sp.tree_type != TREE_ID or sp.node_tree is None:
        return
    row = self.layout.row(align=True)
    row.operator("bh.rig_add_part", text="", icon='OUTLINER_DATA_GP_LAYER')
    for idname, icon in (("BH_EnvelopeNode", 'MOD_LATTICE'), ("BH_MaskNode", 'SELECT_INTERSECT'),
                         ("BH_SplitNode", 'MOD_LINEART')):
        op = row.operator("node.add_node", text="", icon=icon)
        op.type = idname
        op.use_transform = True
    row.operator("bh.rig_layout", text="", icon='SNAP_GRID')


def _rig_tree(context):
    sp = context.space_data
    t = getattr(sp, "edit_tree", None) if sp is not None and sp.type == 'NODE_EDITOR' else None
    return t if t is not None and t.bl_idname == TREE_ID and t.character is not None else None


class BH_OT_rig_show_all(bpy.types.Operator):
    bl_idname = "bh.rig_show_all"
    bl_label = "Show All Replacements"
    bl_description = ("Show the nodes of every replacement (to wire between them). Off: only the replacement "
                      "showing has nodes; the others are one row each in their switch")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        t = _rig_tree(context)
        if t is None:
            return {'CANCELLED'}
        t["bh_show_all"] = not t.get("bh_show_all", False)
        build_tree(t)
        _redraw()
        return {'FINISHED'}


class BH_OT_rig_subcomp(bpy.types.Operator):
    bl_idname = "bh.rig_subcomp"
    bl_label = "Sub-Composite from Selected"
    bl_description = ("Ctrl+G: put the selected parts (or every part in the selected frame) into a folder with "
                      "its own Composite. Its output is one row of the main Composite")
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _rig_tree(context) is not None

    def _items(self, context):
        from . import masks
        t = _rig_tree(context)
        ob = t.character
        sel = [n for n in t.nodes if n.select]
        frames = [n for n in sel if n.bl_idname == "NodeFrame"]
        pool = set(sel)
        for fr in frames:                            # a frame selected: every node in it (nested frames too)
            for n in t.nodes:
                p = n.parent
                while p is not None:
                    if p == fr:
                        pool.add(n)
                        break
                    p = p.parent
        smap = masks.split_map(ob)
        names, folders = set(), set()
        for n in pool:
            if n.bl_idname == "BH_DrawingNode":
                names.add(n.layer_name)
            elif n.bl_idname == "BH_SplitNode" and n.source:
                names.add(n.source)
            elif n.bl_idname in {"BH_MaskNode", "BH_CutterNode"} and n.get("bh_target"):
                names.add(n["bh_target"])
            elif n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder"):
                folders.add(n["bh_folder"])
        names |= {smap[x] for x in names if x in smap}               # lines go with their colour
        gp = ob.data
        names = {x for x in names if gp.layers.get(x) is not None and
                 not any(_in_folder(gp.layers[x], f) for f in folders)}
        frame_names = {(fr.label or fr.name) for fr in frames} or \
            {(n.parent.label or n.parent.name) for n in pool if n.parent is not None and n.parent.bl_idname == "NodeFrame"}
        return t, ob, names, folders, (frame_names.pop() if len(frame_names) == 1 else "")

    def invoke(self, context, event):
        t, ob, names, folders, fname = self._items(context)
        if not names and not folders:
            self.report({'WARNING'}, "Select the parts' nodes (or the frame around them) first")
            return {'CANCELLED'}
        from .ops import free_folder_name
        self.name = free_folder_name(ob.data, fname or "Group")
        return context.window_manager.invoke_props_dialog(self, title="New Sub-Composite", confirm_text="Make")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        t, ob, names, folders, fname = self._items(context)
        if not names and not folders:
            self.report({'WARNING'}, "Select the parts' nodes (or the frame around them) first")
            return {'CANCELLED'}
        gp = ob.data
        items = [L for L in gp.layers if L.name in names]
        groups = [gp.layer_groups[f] for f in folders]
        parents = {_pg_name(x) for x in items + groups}
        parent = parents.pop() if len(parents) == 1 else None
        P = gp.layer_groups.get(parent) if parent else None
        from .ops import free_folder_name
        nm = free_folder_name(gp, self.name.strip() or fname or "Group")
        G = gp.layer_groups.new(nm, parent_group=P) if P is not None else gp.layer_groups.new(nm)
        # where: at the front-most of the items (the folder takes its place in the order)
        kids = container_kids(gp, parent)
        mine = {folder_tok(f) for f in folders}
        for L in items:                              # items deeper in a folder: that folder's slot counts
            x = L
            while x is not None and _pg_name(x) != parent:
                x = x.parent_group
            if x is not None:
                mine.add(folder_tok(x.name) if isinstance(x, bpy.types.GreasePencilLayerGroup) else x.name)
        front = next((k for k in reversed(kids) if k in mine), None)
        for _ in range(len(gp.layers) + len(gp.layer_groups) + 4):
            pv = G.prev_node
            if pv is None or front is None:
                break
            tok = folder_tok(pv.name) if isinstance(pv, bpy.types.GreasePencilLayerGroup) else pv.name
            if tok == front:
                break
            gp.layer_groups.move(G, 'DOWN')
        for x in [x for x in gp.layers if x.name in names]:           # bottom first: same order inside
            gp.layers.move_to_layer_group(x, G)
        for f in folders:
            gp.layer_groups.move_to_layer_group(gp.layer_groups[f], G)
        build_tree(t)
        n = next((m for m in t.nodes if m.bl_idname == "BH_SubCompositeNode" and m.get("bh_folder") == G.name), None)
        if n is not None:
            for m in t.nodes:
                m.select = False
            n.select = True
            t.nodes.active = n
        _redraw()
        return {'FINISHED'}


class BH_OT_rig_group(bpy.types.Operator):
    """(round 2) Ctrl+G: the picked nodes go into a new frame, folded into one box (the view only - no folder is
    made; Ctrl+Shift+G makes a Sub-Composite folder). H / Tab / double-click on the box: open it"""
    bl_idname = "bh.rig_group"
    bl_label = "Group"
    bl_description = ("Ctrl+G: the picked nodes go into a new frame folded into one box - only the wires in and out "
                      "show. The view only: the rig doesn't change. Tab / H / double-click: open it. "
                      "Ctrl+Shift+G: a Sub-Composite (a real folder)")
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty(name="Name", default="Group")

    @classmethod
    def poll(cls, context):
        return _rig_tree(context) is not None

    def invoke(self, context, event):
        t = _rig_tree(context)
        if not [n for n in t.nodes if n.select and n.bl_idname not in ("NodeFrame", "BH_FrameBoxNode",
                                                                       "BH_CompositeNode")]:
            self.report({'WARNING'}, "Pick the nodes first")
            return {'CANCELLED'}
        lab = [n.parent.label for n in t.nodes if n.select and n.parent is not None and n.parent.label]
        self.name = lab[0] if lab else "Group"
        return context.window_manager.invoke_props_dialog(self, title="New Group", confirm_text="Group")

    def execute(self, context):
        t = _rig_tree(context)
        for n in t.nodes:
            if n.bl_idname in ("BH_CompositeNode", "BH_FrameBoxNode"):
                n.select = False
        if not [n for n in t.nodes if n.select and n.bl_idname != "NodeFrame"]:
            return {'CANCELLED'}
        before = {n.name for n in t.nodes}
        try:
            bpy.ops.node.join()
        except RuntimeError as ex:
            self.report({'WARNING'}, str(ex))
            return {'CANCELLED'}
        F = next((n for n in t.nodes if n.name not in before and n.bl_idname == "NodeFrame"), None)
        if F is None:
            return {'CANCELLED'}
        F.label = self.name.strip() or "Group"
        F.use_custom_color = True
        F.color = FRAME_COLOURS[8][1]
        F.shrink = True
        return bpy.ops.bh.frame_collapse(frame=F.name)


class BH_OT_rig_tab(bpy.types.Operator):
    bl_idname = "bh.rig_tab"
    bl_label = "Enter / Leave Group"
    bl_description = ("Tab: a picked frame folds into one box; a picked box opens again. (Old files: a closed Nest "
                      "opens / closes)")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _rig_tree(context) is not None

    def execute(self, context):
        t = _rig_tree(context)
        ob = t.character
        act = t.nodes.active
        if act is not None and act.select and act.bl_idname == "BH_FrameBoxNode":
            return bpy.ops.bh.frame_expand(box=act.name)          # (round 2: a folded frame opens)
        if act is not None and act.select and act.bl_idname == 'NodeFrame':
            return bpy.ops.bh.frame_collapse(frame=act.name)      # (a frame folds into a box)
        f = act.get("bh_folder", "") if (act is not None and act.select and act.bl_idname == "BH_SubCompositeNode") else ""
        if f and f in closed_nests(t):                  # (an old file's closed Nest: Tab opens it - no new Nests)
            t["bh_in"] = ""
            bpy.ops.bh.nest(folder=f, close=False)
            return {'FINISHED'}
        return {'PASS_THROUGH'}


class BH_OT_folder_ungroup(bpy.types.Operator):
    bl_idname = "bh.folder_ungroup"
    bl_label = "Ungroup"
    bl_description = "Take the folder (Sub-Composite) away; its parts stay, in the same order"
    bl_options = {'REGISTER', 'UNDO'}

    folder: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        ob = core.get_character(context)
        t = _rig_tree(context)
        if t is not None:
            ob = t.character
        if ob is None or ob.data.layer_groups.get(self.folder) is None:
            return {'CANCELLED'}
        ungroup_folder(ob, self.folder)
        tr = tree_for(ob, create=False)
        if tr is not None:
            build_tree(tr)
        _redraw()
        return {'FINISHED'}


class BH_OT_folder_order(bpy.types.Operator):
    bl_idname = "bh.folder_order"
    bl_label = "Move Folder Up / Down"
    bl_description = "Draw this folder in front of / behind what is next to it"
    bl_options = {'REGISTER', 'UNDO'}

    folder: bpy.props.StringProperty(options={'SKIP_SAVE'})
    direction: bpy.props.EnumProperty(items=(('UP', "Up", "In front"), ('DOWN', "Down", "Behind")))

    def execute(self, context):
        t = _rig_tree(context)
        ob = t.character if t is not None else core.get_character(context)
        g = ob.data.layer_groups.get(self.folder) if ob else None
        if g is None:
            return {'CANCELLED'}
        ob.data.layer_groups.move(g, self.direction)
        return {'FINISHED'}


_MIRROR_TOKENS = {"l", "r", "left", "right"}


def _looks_like_mirror(a, b):
    """Replace/With (or the folder's own old/new name) reading like a left<->right pair - 12-12: typing
    'R' -> 'L' and expecting that alone to mirror the copy was the actual report behind r1."""
    a, b = a.strip().lower(), b.strip().lower()
    return a in _MIRROR_TOKENS and b in _MIRROR_TOKENS and a != b


class BH_OT_folder_duplicate(bpy.types.Operator):
    bl_idname = "bh.folder_duplicate"
    bl_label = "Duplicate Sub-Composite"
    bl_description = ("A full copy of this folder: its parts, their Line / Colour, masks, loops and the pegs only "
                      "they use. Name it 'Beye' for 'Feye' and the parts are renamed the same way (Fpupil -> Bpupil)")
    bl_options = {'REGISTER', 'UNDO'}

    folder: bpy.props.StringProperty(options={'SKIP_SAVE'})
    new_name: bpy.props.StringProperty(name="New name", options={'SKIP_SAVE'})
    rename: bpy.props.BoolProperty(name="Rename the parts", default=True, options={'SKIP_SAVE'})
    find: bpy.props.StringProperty(name="Replace", options={'SKIP_SAVE'},
                                   description="Batch rename: this text in every name (e.g. 'front')... "
                                               "Empty: the parts change the way the folder's name changed")
    replace: bpy.props.StringProperty(name="With", options={'SKIP_SAVE'}, description="...becomes this (e.g. 'back')")
    flip: bpy.props.BoolProperty(name="Copy flipped", default=False, options={'SKIP_SAVE'},
                                 description="Mirror the copy left <-> right (a left eye -> a right eye)")

    def invoke(self, context, event):
        ob = self._ob(context)
        from .ops import free_folder_name
        self.new_name = free_folder_name(ob.data, self.folder) if ob is not None else self.folder + ".001"
        return context.window_manager.invoke_props_dialog(self, title=f"Duplicate '{self.folder}'",
                                                          confirm_text="Duplicate")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "new_name", text="")
        self.layout.prop(self, "rename")
        if self.rename:
            r = self.layout.row(align=True)
            r.prop(self, "find", text="Replace")
            r.prop(self, "replace", text="With")
        self.layout.prop(self, "flip")
        if not self.flip and self.rename:
            from .ops import rename_tokens
            if self.find:
                oc, nc = self.find, self.replace
            else:
                oc, nc = rename_tokens(self.folder, self.new_name.strip())
            if _looks_like_mirror(oc, nc):
                self.layout.label(text="Looks like a left/right copy - tick 'Copy flipped' too to mirror it",
                                  icon='INFO')
        from .ops import rename_rule
        if self.rename and self.find:
            f = (lambda nm, a=self.find, b=self.replace: nm.replace(a, b) if a in nm else None)
        else:
            f = rename_rule(self.folder, self.new_name.strip()) if self.rename else None
        ob = self._ob(context)
        if f is not None and ob is not None:
            ex = next((L.name for L in ob.data.layers if _in_folder(L, self.folder) and f(L.name)), None)
            if ex:
                self.layout.label(text=f"e.g. {ex} -> {f(ex)}", icon='INFO')

    def _ob(self, context):
        t = _rig_tree(context)
        return t.character if t is not None else core.get_character(context)

    def execute(self, context):
        ob = self._ob(context)
        if ob is None or ob.data.layer_groups.get(self.folder) is None:
            return {'CANCELLED'}
        from .ops import duplicate_folder
        t = tree_for(ob, create=False)
        before = {n.name for n in t.nodes} if t is not None else set()
        new_f, lmap, pmap, skipped, gmap = duplicate_folder(context, ob, self.folder, self.new_name, self.rename,
                                                            self.find, self.replace, self.flip)
        if t is not None:
            build_tree(t, layout_new=False)
            _place_copies(t, self.folder, new_f, lmap, pmap, gmap, before)
        _redraw()
        msg = f"'{new_f}': {len(lmap)} part(s) copied"
        if pmap:
            msg += f", {len(pmap)} peg(s)"
        if skipped:
            msg += f" ({skipped} deformer(s) could not be copied)"
        if self.flip:
            msg += ", flipped"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


def _node_key(n):
    b = n.bl_idname
    if b == "BH_DrawingNode":
        return (b, n.layer_name)
    if b == "BH_SplitNode":
        return (b, n.source)
    if b in {"BH_MaskNode", "BH_CutterNode"}:
        return (b, n.get("bh_target", ""))
    if b == "BH_SubCompositeNode":
        return (b, n.get("bh_folder", ""))
    if b == "BH_PegNode" and n.peg is not None:
        return (b, n.peg.name)
    if b == "BH_EnvelopeNode":
        return (b, n.name)
    return None


def snapshot_layout(t):
    """{node key: (x, y, hidden, frame name)} of the nodes as they stand"""
    out = {}
    for n in t.nodes:
        k = _node_key(n)
        if k is not None:
            out[k] = (n.location_absolute.x, n.location_absolute.y, n.hide,
                      n.parent.name if n.parent is not None else "")
    return out


def place_like(t, snap, maps):
    """(Duplicate replacement, user 2026-12-02: 'same layout exactly') every node of the copy goes where its
    original stood - the original replacement is hidden now, so its place is free"""
    if not snap or not maps:
        return 0
    inv = {}
    for orig, copy in maps.get("lmap", {}).items():
        inv[("L", copy)] = orig
    for orig, copy in maps.get("pmap", {}).items():
        inv[("P", copy)] = orig
    for orig, copy in maps.get("gmap", {}).items():
        inv[("G", copy)] = orig
    if maps.get("new") and maps.get("src"):
        inv[("G", maps["new"])] = maps["src"]
    kind = {"BH_DrawingNode": "L", "BH_SplitNode": "L", "BH_MaskNode": "L", "BH_CutterNode": "L",
            "BH_SubCompositeNode": "G", "BH_PegNode": "P"}
    n_done = 0
    for n in t.nodes:
        k = _node_key(n)
        if k is None or k[0] not in kind:
            continue
        orig = inv.get((kind[k[0]], k[1]))
        o = snap.get((k[0], orig)) if orig is not None else None
        if o is None:
            continue
        fr = t.nodes.get(o[3]) if o[3] else None
        if fr is not None and fr.bl_idname == "NodeFrame" and n.parent is None:
            n.parent = fr
        n.location_absolute = (o[0], o[1])
        n.hide = o[2]
        n_done += 1
    return n_done


def _copy_pairs(t, lmap, pmap, gmap, before):
    """(original node, its copy's node) for a duplicated folder"""
    def key(n):
        b = n.bl_idname
        if b == "BH_DrawingNode":
            return (b, n.layer_name)
        if b == "BH_SplitNode":
            return (b, n.source)
        if b in {"BH_MaskNode", "BH_CutterNode"}:
            return (b, n.get("bh_target", ""))
        if b == "BH_SubCompositeNode":
            return (b, n.get("bh_folder", ""))
        if b == "BH_PegNode" and n.peg is not None:
            return (b, n.peg.name)
        return None
    by_key = {key(n): n for n in t.nodes if key(n) is not None}
    pairs = []
    for n in list(t.nodes):
        if n.name in before:
            continue
        k = key(n)
        if k is None:
            continue
        b, v = k
        inv = None
        if b == "BH_SubCompositeNode":
            inv = next((o for o, q in gmap.items() if q == v), None)
        elif b == "BH_PegNode":
            inv = next((o for o, q in pmap.items() if q == v), None)
        else:
            inv = next((o for o, q in lmap.items() if q == v), None)
        o = by_key.get((b, inv)) if inv is not None else None
        if o is not None:
            pairs.append((o, n))
    return pairs


def rename_copy(ob, lmap, pmap, gmap, rule):
    """rename an already made copy with `rule` (old name -> new name or None): parts (masks, lines, deformers
    follow), folders and pegs -> the new {old: new} maps"""
    from . import masks
    gp = ob.data
    nl = {}
    for old, cur in lmap.items():
        L = gp.layers.get(cur)
        want = rule(old) if rule else None
        if L is not None and want and want != cur and gp.layers.get(want) is None and gp.layer_groups.get(want) is None:
            nl[old] = masks.rename_layer(ob, L, want)
        else:
            nl[old] = cur
    ng = {}
    for old, cur in gmap.items():
        g = gp.layer_groups.get(cur)
        want = rule(old) if rule else None
        if g is not None and want and want != cur and gp.layer_groups.get(want) is None and gp.layers.get(want) is None:
            g.name = want
            ng[old] = g.name
        else:
            ng[old] = cur
    npm = {}
    for old, cur in pmap.items():
        P = bpy.data.objects.get(cur)
        want = rule(old) if rule else None
        if P is not None and want and want != cur:
            P.name = want
            npm[old] = P.name
        else:
            npm[old] = cur
    return nl, npm, ng


_last_dup = {}


class BH_OT_folder_dup_adjust(bpy.types.Operator):
    bl_idname = "bh.folder_dup_adjust"
    bl_label = "Adjust the Copy"
    bl_description = "Name the copy you just made, rename its parts (Replace / With) and flip it"
    bl_options = {'REGISTER', 'UNDO'}

    new_name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})
    find: bpy.props.StringProperty(name="Replace", options={'SKIP_SAVE'},
                                   description="This text in every name of the copy (e.g. 'front')...")
    replace: bpy.props.StringProperty(name="With", options={'SKIP_SAVE'}, description="...becomes this ('back')")
    flip: bpy.props.BoolProperty(name="Flip it", default=False, options={'SKIP_SAVE'},
                                 description="Mirror the copy left <-> right (the drawings themselves)")

    def invoke(self, context, event):
        d = _last_dup
        if not d:
            return {'CANCELLED'}
        self.new_name = d["new_f"]
        return context.window_manager.invoke_props_dialog(self, title="The copy", confirm_text="OK", width=320)

    def draw(self, context):
        lay = self.layout
        lay.activate_init = True
        lay.prop(self, "new_name", text="Name")
        r = lay.row(align=True)
        r.prop(self, "find", text="Replace")
        r.prop(self, "replace", text="With")
        if self.find:
            ex = next((o for o in _last_dup.get("lmap", {}) if self.find in o), None)
            if ex:
                lay.label(text=f"e.g. {ex} -> {ex.replace(self.find, self.replace)}", icon='INFO')
        lay.prop(self, "flip")

    def execute(self, context):
        d = _last_dup
        t = bpy.data.node_groups.get(d.get("tree", ""))
        ob = t.character if t is not None else core.get_character(context)
        if ob is None or not d:
            return {'CANCELLED'}
        gp = ob.data
        from .ops import rename_rule, flip_folder
        if self.find:
            rule = (lambda nm, a=self.find, b=self.replace: nm.replace(a, b) if a in nm else None)
        else:
            rule = rename_rule(d["old_f"], self.new_name.strip()) if self.new_name.strip() != d["new_f"] else None
        lmap, pmap, gmap = rename_copy(ob, d["lmap"], d["pmap"], dict(d["gmap"], **{}), rule)
        top = gmap.get(d["old_f"], d["new_f"])
        nn = self.new_name.strip()
        if nn and nn != top and gp.layer_groups.get(top) is not None and gp.layer_groups.get(nn) is None \
                and gp.layers.get(nn) is None:
            gp.layer_groups[top].name = nn
            top = gp.layer_groups[nn].name
        if self.flip:
            flip_folder(context, ob, top)
        if t is not None:
            build_tree(t)
        _last_dup.clear()
        _redraw()
        return {'FINISHED'}


class BH_OT_folder_flip(bpy.types.Operator):
    bl_idname = "bh.folder_flip"
    bl_label = "Flip"
    bl_description = "Mirror this folder's rig left <-> right in place: the drawings, pegs (with keys) and deformers"
    bl_options = {'REGISTER', 'UNDO'}

    folder: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        t = _rig_tree(context)
        ob = t.character if t is not None else core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        from .ops import flip_folder
        if not flip_folder(context, ob, self.folder):
            self.report({'WARNING'}, f"Nothing to flip in '{self.folder}'")
            return {'CANCELLED'}
        _redraw()
        return {'FINISHED'}


def _menu_folder(context):
    """the folder the right-clicked rig node stands for (a Sub-Composite, or a peg / part inside one)"""
    t = _rig_tree(context)
    n = t.nodes.active if t is not None else None
    if n is None:
        return t, None, None
    ob = t.character
    if n.bl_idname == "BH_SubCompositeNode":
        return t, n, n.get("bh_folder") or None
    L = None
    if n.bl_idname == "BH_DrawingNode":
        L = ob.data.layers.get(n.layer_name)
    elif n.bl_idname == "BH_PegNode" and n.peg is not None:
        us = core.peg_users(ob, n.peg)
        L = us[0] if us else None
    g = L.parent_group if L is not None else None
    return t, n, (g.name if g is not None else None)


class BH_OT_node_menu(bpy.types.Operator):
    bl_idname = "bh.node_menu"
    bl_label = "Node Menu"
    bl_description = "Right-click in the rig nodes: the node under the mouse becomes the active one, then its menu"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return _rig_tree(context) is not None

    def invoke(self, context, event):
        t = _rig_tree(context)
        hit = _node_at(context, t, event)
        if hit is not None:                                  # (Blender's right-click menu reads the ACTIVE
            for n in t.nodes:                                #  node - the last left-clicked one, user 2026-12-02)
                n.select = (n == hit)
            t.nodes.active = hit
        bpy.ops.wm.call_menu(name="NODE_MT_context_menu")
        return {'FINISHED'}


_box = {"h": None, "ab": None}


class BH_OT_box_nodes(bpy.types.Operator):
    """Shift + drag that starts on a Frame (not on a node) in the rig nodes: box-select NODES only - the Frame is
    never picked or moved (that dragged the whole frame, user 2026-12-04). Shift + click without a drag: Blender's
    usual add / remove of the frame. Anywhere else: Blender's own."""
    bl_idname = "bh.box_nodes"
    bl_label = "Box Select Nodes"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _rig_tree(context) is not None

    def invoke(self, context, event):
        t = _rig_tree(context)
        self.a = (event.mouse_region_x, event.mouse_region_y)
        hit = _node_at_xy(context, t, *self.a)
        if hit is None or hit.bl_idname != 'NodeFrame':
            return {'PASS_THROUGH'}
        self.t, self.frame, self.b = t, hit.name, self.a
        if _box["h"] is None:
            _box["h"] = bpy.types.SpaceNodeEditor.draw_handler_add(_draw_box, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _moved(self):
        return abs(self.b[0] - self.a[0]) + abs(self.b[1] - self.a[1]) > 4

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self.b = (event.mouse_region_x, event.mouse_region_y)
            _box["ab"] = (self.a, self.b) if self._moved() else None
            context.area.tag_redraw()
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.b = (event.mouse_region_x, event.mouse_region_y)
            _box["ab"] = None
            context.area.tag_redraw()
            if self._moved():
                self._select(context)
            else:                                        # a Shift + click: the frame in / out of the selection
                F = self.t.nodes.get(self.frame)
                if F is not None:
                    F.select = not F.select
                    if F.select:
                        self.t.nodes.active = F
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            _box["ab"] = None
            context.area.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _select(self, context):
        v2d = context.region.view2d
        (x0, y0), (x1, y1) = v2d.region_to_view(*self.a), v2d.region_to_view(*self.b)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        ui = context.preferences.system.ui_scale
        for n in self.t.nodes:
            if n.bl_idname == 'NodeFrame':
                n.select = False
                continue
            lx, ly = n.location_absolute
            w, h = n.dimensions[0] / ui, max(n.dimensions[1] / ui, 20.0 if n.hide else 0.0)
            if lx <= x1 and lx + w >= x0 and ly - h <= y1 and ly >= y0:
                n.select = True
                self.t.nodes.active = n


def _draw_box():
    ab = _box.get("ab")
    if not ab:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    (x0, y0), (x1, y1) = ab
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    sh.uniform_float("color", (1, 1, 1, 0.08))
    batch_for_shader(sh, 'TRIS', {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]},
                     indices=[(0, 1, 2), (0, 2, 3)]).draw(sh)
    sh.uniform_float("color", (1, 1, 1, 0.7))
    batch_for_shader(sh, 'LINE_LOOP', {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}).draw(sh)
    gpu.state.blend_set('NONE')


def _node_at(context, t, event):
    """the node under the mouse (frames last: a node inside a frame wins)"""
    return _node_at_xy(context, t, event.mouse_region_x, event.mouse_region_y)


def _node_at_xy(context, t, mx, my):
    v2d = context.region.view2d
    x, y = v2d.region_to_view(mx, my)
    ui = context.preferences.system.ui_scale
    best = None
    for n in t.nodes:
        try:
            lx, ly = n.location_absolute if hasattr(n, "location_absolute") else n.location
        except (TypeError, ValueError):
            continue
        w, h = n.dimensions[0] / ui, n.dimensions[1] / ui
        if n.bl_idname == "NodeFrame" and (w < 1 or h < 1):     # (alpha: a frame's size isn't always known)
            w, h = n.width, n.height
        if n.hide:
            h = max(h, 20.0)
        if lx <= x <= lx + w and ly - h <= y <= ly:
            if best is None or (best.bl_idname == "NodeFrame" and n.bl_idname != "NodeFrame"):
                best = n
    return best


FRAME_COLOURS = (("Red", (0.55, 0.22, 0.22)), ("Orange", (0.6, 0.38, 0.18)), ("Yellow", (0.58, 0.52, 0.2)),
                 ("Green", (0.27, 0.48, 0.25)), ("Teal", (0.2, 0.47, 0.47)), ("Blue", (0.24, 0.34, 0.6)),
                 ("Purple", (0.42, 0.3, 0.58)), ("Pink", (0.6, 0.3, 0.48)), ("Grey", (0.36, 0.36, 0.38)))
FRAME_ICONS = ('COLORSET_01_VEC', 'COLORSET_02_VEC', 'COLORSET_09_VEC', 'COLORSET_03_VEC', 'COLORSET_14_VEC',
               'COLORSET_04_VEC', 'COLORSET_06_VEC', 'COLORSET_05_VEC', 'COLORSET_13_VEC')


class BH_OT_frame_colour(bpy.types.Operator):
    bl_idname = "bh.frame_colour"
    bl_label = "Frame Colour"
    bl_description = "Colour of this frame"
    bl_options = {'REGISTER', 'UNDO'}
    index: bpy.props.IntProperty(default=-1)        # -1 = no colour (Blender's default)

    def execute(self, context):
        t = _rig_tree(context)
        fr = [n for n in t.nodes if n.bl_idname == 'NodeFrame' and n.select] if t is not None else []
        if t is not None and t.nodes.active is not None and t.nodes.active.bl_idname == 'NodeFrame':
            fr = list({*fr, t.nodes.active})
        if not fr:
            return {'CANCELLED'}
        for F in fr:
            if self.index < 0:
                F.use_custom_color = False
            else:
                F.use_custom_color = True
                F.color = FRAME_COLOURS[self.index][1]
        return {'FINISHED'}


class BH_OT_frame_colour_of(bpy.types.Operator):
    bl_idname = "bh.frame_colour_of"
    bl_label = "Frame Colour"
    bl_description = "Pick this frame, then its colour"
    bl_options = {'REGISTER', 'UNDO'}
    frame: bpy.props.StringProperty()

    def execute(self, context):
        t = _rig_tree(context)
        F = t.nodes.get(self.frame) if t is not None else None
        if F is None:
            return {'CANCELLED'}
        for n in t.nodes:
            n.select = n == F
        t.nodes.active = F
        bpy.ops.wm.call_menu(name="BH_MT_frame_colour")
        return {'FINISHED'}


class BH_MT_frame_colour(bpy.types.Menu):
    bl_idname = "BH_MT_frame_colour"
    bl_label = "Colour"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'EXEC_DEFAULT'
        for i, (name, _c) in enumerate(FRAME_COLOURS):
            lay.operator("bh.frame_colour", text=name, icon=FRAME_ICONS[i]).index = i
        lay.separator()
        lay.operator("bh.frame_colour", text="No Colour", icon='X').index = -1


def draw_node_menu(self, context):
    t = _rig_tree(context)
    if t is not None and t.nodes.active is not None and t.nodes.active.bl_idname == "BH_FrameBoxNode":
        self.layout.separator()
        self.layout.operator("bh.frame_expand", text="Open Frame", icon='DISCLOSURE_TRI_RIGHT').box = \
            t.nodes.active.name
        return
    if t is not None and t.nodes.active is not None and t.nodes.active.bl_idname == 'NodeFrame':
        self.layout.separator()
        self.layout.operator("bh.frame_collapse", text="Collapse Frame", icon='DISCLOSURE_TRI_DOWN').frame = \
            t.nodes.active.name
        self.layout.menu("BH_MT_frame_colour", text="Colour", icon='COLOR')
        return
    act_ = t.nodes.active if t is not None else None
    if act_ is not None and act_.parent is not None and act_.parent.bl_idname == 'NodeFrame':
        self.layout.separator()
        self.layout.operator("bh.frame_collapse", text=f"Collapse Frame '{act_.parent.label or act_.parent.name}'",
                             icon='DISCLOSURE_TRI_DOWN').frame = act_.parent.name
    if act_ is not None and act_.parent is not None and act_.parent.bl_idname == 'NodeFrame':
        self.layout.separator()                     # (alpha: right-click on a node in a frame: its frame's colour too)
        self.layout.operator_context = 'EXEC_DEFAULT'
        op_ = self.layout.operator("bh.frame_colour_of", text=f"Frame '{act_.parent.label or act_.parent.name}' Colour…",
                                   icon='COLOR')
        op_.frame = act_.parent.name
    t, n, f = _menu_folder(context)
    if t is None or n is None:
        return
    from . import switch
    ob = t.character
    lay = self.layout
    lay.separator()
    if n.bl_idname == "BH_PegNode" and switch.is_switch(n.peg):
        lay.operator_context = 'INVOKE_DEFAULT'
        lay.operator("bh.replacements_window", text="Replacements Window…", icon='WINDOW').peg = n.peg.name
        lay.operator("bh.switch_add", text="Duplicate Replacement…", icon='DUPLICATE').peg = n.peg.name
        lay.operator("bh.switch_new", text="New Empty Replacement…", icon='ADD').peg = n.peg.name
        return
    if n.bl_idname == "BH_DrawingNode" and ob is not None and ob.data.layers.get(n.layer_name) is not None:
        lay.operator_context = 'INVOKE_DEFAULT'
        lay.operator("bh.patch_add", text="Auto-Patch Over…", icon='MOD_MASK').back = n.layer_name
    if n.bl_idname == "BH_PegNode" and n.peg is not None:
        lay.label(text=f"Peg '{core.peg_short_name(ob, n.peg)}'", icon='EMPTY_AXIS')
        lay.operator_context = 'EXEC_DEFAULT'
        lay.operator("bh.make_switch", text="Set as Switch Peg", icon='FILE_REFRESH').peg = n.peg.name
        lay.separator()
    if not f:
        return
    P = switch.switch_of_folder(ob, f)
    lay.operator_context = 'INVOKE_DEFAULT'
    lay.label(text=f"Group '{f}'", icon='FILE_FOLDER')
    if P is not None:
        lay.operator("bh.switch_add", text="Duplicate Replacement…", icon='DUPLICATE').peg = P.name
        lay.operator("bh.switch_new", text="New Empty Replacement…", icon='ADD').peg = P.name
    else:
        lay.operator("bh.folder_duplicate", text="Duplicate…", icon='DUPLICATE').folder = f
        if f in closed_nests(t):                     # (round 2: only old Nests, to open them)
            lay.operator_context = 'EXEC_DEFAULT'
            op = lay.operator("bh.nest", text="Open Nest", icon='DISCLOSURE_TRI_RIGHT')
            op.folder, op.close = f, False
            lay.operator_context = 'INVOKE_DEFAULT'
    lay.operator("bh.pick_folder", text="Pick (move all)", icon='OBJECT_ORIGIN').folder = f
    lay.operator("bh.folder_flip", text="Flip", icon='MOD_MIRROR').folder = f
    if P is None:
        lay.operator("bh.folder_ungroup", text="Ungroup", icon='X').folder = f
    else:
        lay.operator("bh.replacements_window", text="Replacements Window…", icon='WINDOW').peg = P.name


def _place_copies(t, old_f, new_f, lmap, pmap, gmap, before):
    """the copied folder's nodes: laid out exactly like the originals, as a block below everything (in a frame
    like theirs, nested where theirs is)"""
    pairs = _copy_pairs(t, lmap, pmap, gmap, before)
    if not pairs:
        return
    ys = [o.location_absolute.y for o, _n in pairs]
    copies = {n for _o, n in pairs}
    others = [m.location_absolute.y - (m.dimensions.y if m.bl_idname != "NodeFrame" else 0)
              for m in t.nodes if m not in copies and m.bl_idname != "NodeFrame"]
    dy = max(ys) - min(others + ys) + 140              # below everything that is there now
    frames = {o.parent for o, _n in pairs if o.parent is not None and o.parent.bl_idname == "NodeFrame"}
    nf = None
    if len(frames) == 1:
        F = next(iter(frames))
        nf = t.nodes.new("NodeFrame")
        nf.label = new_f
        nf.use_custom_color, nf.color = F.use_custom_color, F.color
        nf.label_size = F.label_size
        nf.shrink = True
        if F.parent is not None:
            nf.parent = F.parent                     # (inside the same outer frame, e.g. 'Head')
    for o, n in pairs:
        n.hide = o.hide
        if nf is not None and o.parent == next(iter(frames)):
            n.parent = nf
        n.location_absolute = (o.location_absolute.x, o.location_absolute.y - dy)


class BH_OT_rename_node(bpy.types.Operator):
    bl_idname = "bh.rename_node"
    bl_label = "Rename"
    bl_description = "F2: rename the node and what it stands for (the part's layer, the peg, the deformer)"
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty(name="Name")

    @classmethod
    def poll(cls, context):
        sp = context.space_data
        t = getattr(sp, "edit_tree", None) if sp is not None and sp.type == 'NODE_EDITOR' else None
        return t is not None and t.bl_idname == TREE_ID and t.nodes.active is not None

    def _what(self, context):
        t = context.space_data.edit_tree
        n = t.nodes.active
        ob = t.character
        from . import envelope
        if n.bl_idname == "BH_DrawingNode" and ob is not None and ob.data.layers.get(n.layer_name):
            return n, "part", ob.data.layers[n.layer_name].name
        if n.bl_idname == "BH_PegNode" and n.peg is not None:
            return n, "peg", n.peg.name
        if n.bl_idname == "BH_EnvelopeNode" and ob is not None:
            e = bpy.data.objects.get(n.get("bh_env", ""))
            L = envelope.layer_of(ob, e) if e is not None else None
            if L is not None:
                return n, "deformer", L.name
        return n, "node", n.label or n.name

    def invoke(self, context, event):
        n, kind, cur = self._what(context)
        self.name = cur
        return context.window_manager.invoke_props_dialog(self, title=f"Rename {kind}", confirm_text="Rename")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        from . import masks, envelope
        t = context.space_data.edit_tree
        ob = t.character
        n, kind, cur = self._what(context)
        new = self.name.strip()
        if not new or new == cur:
            return {'CANCELLED'}
        if kind == "part":
            masks.rename_layer(ob, ob.data.layers[n.layer_name], new)
        elif kind == "deformer":
            e = bpy.data.objects.get(n.get("bh_env", ""))
            masks.rename_layer(ob, envelope.layer_of(ob, e), new)
        elif kind == "peg":
            n.peg.name = new
            n.peg["bh_named"] = True
        else:
            n.label = new
        for a in context.screen.areas:
            a.tag_redraw()
        return {'FINISHED'}


classes = (BH_OT_frame_colour_of, BH_OT_rig_group, BH_OT_rig_tab, BH_OT_toggle_rig_nodes, BH_OT_node_menu, BH_RigTree, BH_PegSocket, BH_DrawingSocket, BH_PegNode, BH_DrawingNode, BH_CompositeNode,
           BH_MaskNode, BH_CutterNode, BH_OT_mask_invert, BH_OT_box_nodes, BH_OT_frame_colour, BH_MT_frame_colour, BH_SplitNode, BH_EnvelopeNode, BH_PatchNode, BH_OT_patch_add, BH_OT_patch_remove, BH_OT_nest,
           BH_OT_rig_sync, BH_OT_rig_layout, BH_OT_rig_add_peg, BH_OT_rig_add_part, BH_OT_open_rig_nodes,
           BH_OT_make_workspace, BH_OT_rename_node, BH_SubCompositeNode, BH_OT_rig_subcomp, BH_OT_folder_ungroup,
           BH_OT_folder_order, BH_OT_folder_duplicate, BH_OT_folder_dup_adjust, BH_OT_folder_flip,
           BH_OT_rig_show_all)


def register():
    _guard["registering"] = True
    try:
        for c in classes:
            bpy.utils.register_class(c)
    finally:
        _guard["registering"] = False
    bpy.types.NODE_HT_header.append(draw_header)
    bpy.types.NODE_MT_add.append(draw_add_menu)
    bpy.types.NODE_MT_context_menu.append(draw_node_menu)
    bpy.types.NODE_HT_header.prepend(draw_header_tools)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if not bpy.app.timers.is_registered(_selection_timer):
        bpy.app.timers.register(_selection_timer, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_selection_timer):
        bpy.app.timers.unregister(_selection_timer)
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if _box["h"] is not None:
        try:
            bpy.types.SpaceNodeEditor.draw_handler_remove(_box["h"], 'WINDOW')
        except ValueError:
            pass
        _box["h"] = None
    for menu, fn in ((bpy.types.NODE_HT_header, draw_header), (bpy.types.NODE_MT_add, draw_add_menu),
                     (bpy.types.NODE_MT_context_menu, draw_node_menu),
                     (bpy.types.NODE_HT_header, draw_header_tools)):
        try:
            menu.remove(fn)
        except Exception:
            pass
    _guard["registering"] = True                                  # stays on: this module is going away
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


def _ref_names(ob):
    from . import reference
    return reference.ref_layer_names(ob)
