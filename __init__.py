"""Blender Harmony — Toon Boom style peg and deformer animation for Grease Pencil."""
import bpy
from . import core, ops, tool, ui, nodes, shape_watch, point_edit, tween, shapes_extra, canvas_extra, depth, masks, envelope, envelope_ui, materials, shell, room3d, view2d, splash, htimeline, tools2d, poseonion, harmony_tools, switch_ui, repl_window, localcol, smart, pointkeys, rig_doctor, framebox, reference

_keymaps = []


SHAPE_TOOL_KEYMAPS = ("3D View Tool: Edit Grease Pencil, Pen", "3D View Tool: Tweak", "3D View Tool: Select Box",
                      "3D View Tool: Select Circle", "3D View Tool: Select Lasso")


def _add(km, idname, key, value, **kw):
    props = kw.pop("props", {})
    kmi = km.keymap_items.new(idname, key, value, **kw)
    for k, v in props.items():
        setattr(kmi.properties, k, v)
    _keymaps.append((km, kmi))
    return kmi


def _register_keys():
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    # Tool keymaps are checked first, so the Shape keys go there too (otherwise the Pen hides them).
    names = ("Grease Pencil Edit Mode",) + SHAPE_TOOL_KEYMAPS
    for name in names:
        if name == "Grease Pencil Edit Mode":
            km = kc.keymaps.new(name=name, space_type='EMPTY')
        else:
            km = kc.keymaps.new(name=name, space_type='VIEW_3D', region_type='WINDOW')
        _add(km, "bh.width_drag", 'W', 'PRESS').repeat = False             # hold W = width
        _add(km, "bh.select_shape", 'LEFTMOUSE', 'DOUBLE_CLICK', shift=True)
        if name != "Grease Pencil Edit Mode" and "Pen" not in name:
            # Select mode: grab a point / handle and drag it (empty space -> the box / lasso / circle)
            _add(km, "bh.point_drag", 'LEFTMOUSE', 'PRESS', any=True)
    # Redraw from Animate: Tab / Esc in Draw go back to Animate (poll: only after D -> Redraw)
    km = kc.keymaps.new(name="Grease Pencil Paint Mode", space_type='EMPTY')
    _add(km, "bh.redraw_back", 'TAB', 'PRESS')
    _add(km, "bh.redraw_back", 'ESC', 'PRESS')
    # Pen: Alt+click on a line inserts a point there; Ctrl+Shift+click always starts a new shape
    km = kc.keymaps.new(name="3D View Tool: Edit Grease Pencil, Pen", space_type='VIEW_3D', region_type='WINDOW')
    _add(km, "grease_pencil.pen", 'LEFTMOUSE', 'PRESS', alt=True, props={"insert_point": True})
    # a plain click only ever draws: it continues the shape in progress or starts a new one, and never
    # grabs points / handles of other shapes (edit those with Q). Auto Weld still snaps onto them.
    _add(km, "grease_pencil.pen", 'LEFTMOUSE', 'PRESS',
         props={"extrude_point": True, "extrude_handle": 'VECTOR', "select_point": False,
                "move_point": False, "move_segment": False})
    _add(km, "grease_pencil.pen", 'LEFTMOUSE', 'PRESS', shift=True,
         props={"extrude_point": True, "extrude_handle": 'AUTO', "select_point": False,
                "move_point": False, "move_segment": False})
    # (add-on keymap items are tried last-added first: the deselect must come before the Pen)
    _add(km, "grease_pencil.pen", 'LEFTMOUSE', 'PRESS', ctrl=True, shift=True,
         props={"extrude_point": True, "extrude_handle": 'VECTOR'})
    _add(km, "bh.pen_new_shape", 'LEFTMOUSE', 'PRESS', ctrl=True, shift=True)
    # Draw and Shape: Alt + right click a part = work on it; Ctrl+N new part; PageUp / PageDown = order
    for name in ("Grease Pencil Draw Mode", "Grease Pencil Edit Mode"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        _add(km, "bh.pick_part_flash", 'RIGHTMOUSE', 'PRESS', alt=True)
        _add(km, "bh.new_part", 'N', 'PRESS', ctrl=True)
        for key, shift, way in (('PAGE_UP', False, 'UP'), ('PAGE_DOWN', False, 'DOWN'),
                                ('PAGE_UP', True, 'TOP'), ('PAGE_DOWN', True, 'BOTTOM')):
            _add(km, "bh.shape_order", key, 'PRESS', shift=shift, props={"direction": way})
    # Ctrl+Shift+C: show / hide the points (like Moho)
    for name in ("Grease Pencil Edit Mode", "Grease Pencil Draw Mode", "Object Mode"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        _add(km, "bh.toggle_points", 'C', 'PRESS', ctrl=True, shift=True)
    # Shape: Shift+A = the ready shapes menu (S stays Blender's scale)
    km = kc.keymaps.new(name="Grease Pencil Edit Mode", space_type='EMPTY')
    _add(km, "bh.shapes_menu", 'A', 'PRESS', shift=True)
    # the Pen / select tools are checked before the mode keymap: Alt + right click there too
    for name in SHAPE_TOOL_KEYMAPS:
        km = kc.keymaps.new(name=name, space_type='VIEW_3D', region_type='WINDOW')
        _add(km, "bh.pick_part_flash", 'RIGHTMOUSE', 'PRESS', alt=True)
    # F2 in the node window: rename the node AND its layer / peg / deformer
    km = kc.keymaps.new(name="Node Editor", space_type='NODE_EDITOR')
    _add(km, "bh.rename_node", 'F2', 'PRESS')
    _add(km, "bh.node_menu", 'RIGHTMOUSE', 'PRESS')            # (right-click: the node under the mouse first)
    # Shift + drag from a Frame: box-select its nodes, never the frame (the tools' keymaps come first: there too)
    _add(km, "bh.box_nodes", 'LEFTMOUSE', 'PRESS', shift=True)
    for name in ("Node Tool: Tweak", "Node Tool: Select Box", "Node Tool: Select Lasso", "Node Tool: Select Circle"):
        km2 = kc.keymaps.new(name=name, space_type='NODE_EDITOR', region_type='WINDOW')
        _add(km2, "bh.box_nodes", 'LEFTMOUSE', 'PRESS', shift=True)
    repl_window.add_keys(_add)
    _add(km, "bh.rig_group", 'G', 'PRESS', ctrl=True)          # (alpha: like Toon Boom; poll: only in the rig nodes)
    _add(km, "bh.rig_subcomp", 'G', 'PRESS', ctrl=True, shift=True)
    _add(km, "bh.rig_tab", 'TAB', 'PRESS')
    _add(km, "bh.frame_toggle", 'H', 'PRESS')                  # (round 2: a frame folds into a box / a box opens)
    _add(km, "bh.frame_toggle", 'LEFTMOUSE', 'DOUBLE_CLICK')
    view2d.add_keys(_add)
    htimeline.add_keys(_add)
    harmony_tools.add_keys(_add)                  # Bucket / Eyedropper / Sculpt / Smart Transform
    tools2d.add_keys(_add)                        # Q from any tool (Q again: back)                         # Draw / Rig: flat canvas navigation
    _swap_pen_modal_keys(True)


# While dragging a new curve point Blender uses Alt = move the whole point, Ctrl = move one handle
# (= break the angle). Like Moho we want Alt to break it, so the two are swapped while the add-on is on.
_PEN_MODAL = "Pen Tool Modal Map"


def _swap_pen_modal_keys(on):
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.user
    km = kc.keymaps.get(_PEN_MODAL) if kc else None
    if km is None:
        return
    for kmi in km.keymap_items:
        if kmi.type in {'LEFT_ALT', 'RIGHT_ALT'} and kmi.propvalue == ("MOVE_ENTIRE" if on else "MOVE_HANDLE"):
            kmi.propvalue = "MOVE_HANDLE" if on else "MOVE_ENTIRE"
        elif kmi.type in {'LEFT_CTRL', 'RIGHT_CTRL'} and kmi.propvalue == ("MOVE_HANDLE" if on else "MOVE_ENTIRE"):
            kmi.propvalue = "MOVE_ENTIRE" if on else "MOVE_HANDLE"


def register():
    ui.register_props()
    for c in ops.classes + ui.classes + point_edit.classes + tween.classes + shapes_extra.classes + canvas_extra.classes + depth.classes + masks.classes + envelope_ui.classes:
        bpy.utils.register_class(c)
    materials.register()
    shell.register()
    room3d.register()
    view2d.register()
    splash.register()
    htimeline.register()
    harmony_tools.register()
    tools2d.register()
    poseonion.register()
    tool.register()
    nodes.register()
    shape_watch.register()
    tween.register()
    shapes_extra.register()
    canvas_extra.register()
    depth.register()
    masks.register()
    envelope_ui.register()
    switch_ui.register()
    repl_window.register()
    localcol.register()
    smart.register()
    pointkeys.register()
    rig_doctor.register()
    framebox.register()
    reference.register()
    _register_keys()


def unregister():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()
    try:
        _swap_pen_modal_keys(False)
    except Exception:
        pass
    framebox.unregister()
    reference.unregister()
    rig_doctor.unregister()
    pointkeys.unregister()
    smart.unregister()
    localcol.unregister()
    repl_window.unregister()
    switch_ui.unregister()
    shape_watch.unregister()
    tween.unregister()
    shapes_extra.unregister()
    canvas_extra.unregister()
    depth.unregister()
    masks.unregister()
    envelope_ui.unregister()
    nodes.unregister()
    tool.unregister()
    poseonion.unregister()
    tools2d.unregister()
    harmony_tools.unregister()
    htimeline.unregister()
    splash.unregister()
    view2d.unregister()
    room3d.unregister()
    shell.unregister()
    materials.unregister()
    for c in reversed(ops.classes + ui.classes + point_edit.classes + tween.classes + shapes_extra.classes + canvas_extra.classes + depth.classes + masks.classes + envelope_ui.classes):
        bpy.utils.unregister_class(c)
    ui.unregister_props()
