"""2D canvas in the Draw and Rig rooms: the view is a flat sheet facing the camera, it never tilts in 3D.

- middle mouse = pan · Shift + middle mouse = turn the sheet around the screen centre · wheel = zoom to the mouse
- Home = straighten and fit the camera frame
- the camera object is hidden; a thin frame shows what the camera sees, the outside is dimmed (Frame dim)
- Draw and Rig share one view: going from one to the other keeps pan, zoom and turn
(the 3D room stays a normal 3D view)"""
import math
import bpy
import gpu
from mathutils import Quaternion, Vector
from bpy_extras import view3d_utils
from . import core

SENSOR = 36.0                       # Blender's ortho view: visible size = distance * 36 / lens


def flat_room(context):
    try:
        from .shell import in_room
        return in_room(context, 'DRAW') or in_room(context, 'RIG')
    except Exception:                               # noqa: BLE001
        return False


def prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a else None


# ---------------------------------------------------------------- the camera frame
def _depth(scene, ob):
    from . import room3d
    if ob is None:
        return 10.0
    d = room3d.depth_of_point(scene, room3d._world_centre(ob))
    return d if d is not None and d > 0.05 else 10.0


def frame_corners(scene, ob):
    """the camera frame (world, 4 corners) on the plane of the character"""
    cam = scene.camera
    if cam is None or cam.type != 'CAMERA':
        return None
    d = _depth(scene, ob)
    out = []
    for v in cam.data.view_frame(scene=scene):
        if cam.data.type == 'ORTHO':
            p = Vector((v.x, v.y, -d))
        else:
            z = -v.z if abs(v.z) > 1e-9 else 1.0
            p = Vector((v.x, v.y, v.z)) * (d / z)
        out.append(cam.matrix_world @ p)
    return out


def fit_view(context, area, region=None, scene=None):
    """straight, flat, the camera frame filling the view (no camera: front view of the character)"""
    scene = scene or context.scene
    sp = area.spaces.active
    rv = sp.region_3d
    region = region or next((r for r in area.regions if r.type == 'WINDOW'), None)
    ob = core.get_character(context)
    rv.view_perspective = 'ORTHO'
    corners = frame_corners(scene, ob)
    cam = scene.camera
    if corners is None:
        rv.view_rotation = Quaternion((1, 0, 0), math.pi / 2)          # front
        if ob is not None:
            from . import room3d
            rv.view_location = room3d._world_centre(ob)
        rv.view_distance = 8.0
        return
    rv.view_rotation = cam.matrix_world.to_quaternion()
    centre = sum(corners, Vector()) / 4
    rv.view_location = centre
    w = (corners[0] - corners[3]).length
    h = (corners[0] - corners[1]).length
    rw, rh = (region.width, region.height) if region else (16, 9)
    aspect = rw / max(rh, 1)
    size = max(w, h * aspect) if rw >= rh else max(h, w / aspect)
    rv.view_distance = size * 1.12 * sp.lens / SENSOR


def facing_camera(scene, rv):
    """the view looks straight at the page (turning it around the screen centre is fine, tilting is not)"""
    cam = scene.camera
    want = (cam.matrix_world.to_quaternion() if cam is not None else Quaternion((1, 0, 0), math.pi / 2)) \
        @ Vector((0, 0, -1))
    have = rv.view_rotation @ Vector((0, 0, -1))
    return have.dot(want) > 0.9998                  # within about 1 degree


def copy_view(src_area, dst_area):
    a, b = src_area.spaces.active.region_3d, dst_area.spaces.active.region_3d
    b.view_perspective = a.view_perspective
    b.view_rotation = a.view_rotation.copy()
    b.view_location = a.view_location.copy()
    b.view_distance = a.view_distance


def room_area(ws_name):
    ws = bpy.data.workspaces.get(ws_name)
    if ws is None:
        return None
    for scr in ws.screens:
        a = max((a for a in scr.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
        if a is not None:
            return a
    return None


_last = {"flat": None}              # the flat room (DRAW / RIG) you were in last


def left_room(room):
    """called when you leave a room (bh.room): remember the last flat one"""
    if room in ('DRAW', 'RIG'):
        _last["flat"] = room


def enter_flat(context, area, region, room, new):
    """entering Draw / Rig: coming from the other flat room, its view comes along (pan, zoom, turn);
    a 3D / camera view becomes the flat sheet"""
    sp = area.spaces.active
    try:
        sp.show_object_viewport_camera = False
    except AttributeError:
        pass
    src = _last["flat"]
    other = room_area("Harmony Rig" if room == 'DRAW' else "Harmony Draw")
    if (not new and src is not None and src != room and other is not None and other != area
            and other.spaces.active.region_3d.view_perspective == 'ORTHO'):      # (a new file: always straight)
        copy_view(other, area)
    elif new or sp.region_3d.view_perspective != 'ORTHO':
        fit_view(context, area, region)
    if sp.region_3d.view_perspective != 'ORTHO' or not facing_camera(context.scene, sp.region_3d):
        fit_view(context, area, region)          # (a tilted / 3D view, saved in the file or copied: flat again)
    sp.region_3d.lock_rotation = True
    apply_paper(area, True)
    ov = sp.overlay                                 # a sheet of paper: no 3D floor / axis lines across it
    ov.show_floor = ov.show_axis_x = ov.show_axis_y = ov.show_axis_z = False
    ov.show_cursor = False                          # (the 3D cursor only in the 3D room)
    _last["flat"] = room


def leave_flat(area):
    """the 3D room: a normal 3D view with the camera visible"""
    sp = area.spaces.active
    try:
        sp.show_object_viewport_camera = True
    except AttributeError:
        pass
    sp.region_3d.lock_rotation = False
    apply_paper(area, False)
    try:                                                # (12-12) Solid shading drew the drawings black
        sh = sp.shading
        if sh.type == 'SOLID':
            sh.type = 'MATERIAL'
    except AttributeError:
        pass
    ov = sp.overlay
    ov.show_floor = ov.show_axis_x = ov.show_axis_y = True
    ov.show_cursor = True


# ---------------------------------------------------------------- navigation operators
class _Nav:
    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D' and context.region_data is not None
                and flat_room(context))


class BH_OT_nav_pan(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_pan"
    bl_label = "Pan Canvas"
    bl_description = "Slide the canvas (middle mouse)"

    def invoke(self, context, event):
        bpy.ops.view3d.move('INVOKE_DEFAULT')
        return {'FINISHED'}


class BH_OT_nav_roll(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_roll"
    bl_label = "Turn Canvas"
    bl_description = "Turn the canvas around the screen centre (Shift + middle mouse), like turning paper"

    def _angle(self, event):
        r = self._region
        return math.atan2(event.mouse_region_y - r.height / 2, event.mouse_region_x - r.width / 2)

    def invoke(self, context, event):
        self._region = context.region
        self._rv = context.region_data
        self._start = self._rv.view_rotation.copy()
        self._a0 = self._angle(event)
        self._button = event.type
        context.window_manager.modal_handler_add(self)
        context.window.cursor_modal_set('SCROLL_XY')
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            da = self._angle(event) - self._a0
            if event.ctrl:                                  # Ctrl: 15 degree steps
                step = math.radians(15)
                da = round(da / step) * step
            self._rv.view_rotation = self._start @ Quaternion((0, 0, 1), -da)
            context.area.tag_redraw()
        elif event.type == self._button and event.value == 'RELEASE' or event.type in {'LEFTMOUSE', 'RET'}:
            context.window.cursor_modal_restore()
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self._rv.view_rotation = self._start
            context.window.cursor_modal_restore()
            context.area.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BH_OT_nav_zoom(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_zoom"
    bl_label = "Zoom Canvas"
    bl_description = "Zoom toward the mouse (wheel)"
    direction: bpy.props.IntProperty(default=1)

    def invoke(self, context, event):
        rv, region = context.region_data, context.region
        f = 1 / 1.2 if self.direction > 0 else 1.2
        mouse = (event.mouse_region_x, event.mouse_region_y)
        under = view3d_utils.region_2d_to_location_3d(region, rv, mouse, rv.view_location)
        rv.view_distance = max(1e-3, rv.view_distance * f)
        if rv.view_perspective == 'ORTHO' and under is not None:
            rv.view_location = under + (rv.view_location - under) * f
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_nav_home(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_home"
    bl_label = "Fit Camera Frame"
    bl_description = "Straighten the canvas and fit the camera frame (Home)"

    def execute(self, context):
        fit_view(context, context.area, context.region)
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_nav_100(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_100"
    bl_label = "100%"
    bl_description = "Zoom so the camera frame shows at its real size (render resolution = screen pixels)"

    def execute(self, context):
        sc = context.scene
        corners = frame_corners(sc, core.get_character(context))
        if corners is None:
            return {'CANCELLED'}
        rv, region, sp = context.region_data, context.region, context.space_data
        w_world = (corners[0] - corners[3]).length
        res_x = sc.render.resolution_x * sc.render.resolution_percentage / 100
        vis_w = w_world * region.width / max(res_x, 1)
        vis = vis_w if region.width >= region.height else vis_w * region.height / region.width
        rv.view_distance = vis * sp.lens / SENSOR
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_nav_straight(_Nav, bpy.types.Operator):
    bl_idname = "bh.nav_straight"
    bl_label = "Straighten"
    bl_description = "Straighten the view to the camera: upright, flat, Local View off (keeps where you are and the zoom)"

    def execute(self, context):
        cam = context.scene.camera
        rv = context.region_data
        rv.view_perspective = 'ORTHO'
        rv.view_rotation = cam.matrix_world.to_quaternion() if cam is not None else Quaternion((1, 0, 0), math.pi / 2)
        sp = context.space_data
        if getattr(sp, "local_view", None) is not None:            # (Local View switched on by accident: off)
            try:
                bpy.ops.view3d.localview(frame_selected=False)
            except RuntimeError:
                pass
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_GGT_canvas_chips(bpy.types.GizmoGroup):
    """Draw / Rig: small buttons on the canvas (bottom left): Fit · 100% · Straighten · Onion · Light Table"""
    bl_idname = "BH_GGT_canvas_chips"
    bl_label = "Canvas Buttons"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SCALE'}

    CHIPS = (("bh.nav_home", 'VIEW_CAMERA', {}), ("bh.nav_100", 'ZOOM_ALL', {}),
             ("bh.nav_straight", 'LOOP_BACK', {}), ("bh.toggle_onion", 'ONIONSKIN_ON', {}),
             ("wm.context_toggle", 'LIGHT', {"data_path": "scene.bh_lighttable"}))

    @classmethod
    def poll(cls, context):
        return flat_room(context)

    def setup(self, context):
        self._chips = []
        icons = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())
        for op, icon, props in self.CHIPS:
            gz = self.gizmos.new("GIZMO_GT_button_2d")
            gz.icon = icon if icon in icons else 'DOT'
            gz.draw_options = {'BACKDROP', 'OUTLINE'}
            ptr = gz.target_set_operator(op)
            for k, v in props.items():
                setattr(ptr, k, v)
            gz.color = (0.09, 0.10, 0.13)
            gz.alpha = 0.85
            gz.color_highlight = (0.37, 0.89, 0.75)
            gz.alpha_highlight = 0.9
            gz.scale_basis = 14
            gz.use_draw_modal = True
            self._chips.append(gz)

    def draw_prepare(self, context):
        ui = context.preferences.system.ui_scale
        sc = context.scene
        on = (False, False, False, bool(getattr(sc, "bh_onion", False)), bool(getattr(sc, "bh_lighttable", False)))
        for i, gz in enumerate(self._chips):
            gz.matrix_basis[0][3] = (34 + i * 38) * ui
            gz.matrix_basis[1][3] = 34 * ui
            gz.color = (0.18, 0.55, 0.46) if on[i] else (0.09, 0.10, 0.13)


# ---------------------------------------------------------------- the frame overlay
_h = {"handle": None, "paper": None}


def white_world(scene):
    """the page and the render background: a white world (a world still at Blender's default grey turns white)"""
    p = prefs()
    col = tuple(p.paper_color) if p is not None else (1.0, 1.0, 1.0)
    vs = scene.view_settings                       # AgX / Filmic turn white paper grey: 2D wants Standard
    if vs.view_transform in {'AgX', 'Filmic', 'Khronos PBR Neutral'}:
        vs.view_transform = 'Standard'
    w = scene.world
    if w is None:
        w = bpy.data.worlds.new("Harmony Paper")
        scene.world = w
    if tuple(round(c, 3) for c in w.color) in {(0.051, 0.051, 0.051), (0.05, 0.05, 0.05), (0.0, 0.0, 0.0)} \
            or w.name == "Harmony Paper":
        w.color = col
        if w.node_tree is not None:
            bg = w.node_tree.nodes.get("Background")
            if bg is not None:
                bg.inputs[0].default_value = (*col, 1.0)


def apply_paper(area, on=True):
    """Draw / Rig: Material Preview (the brushes show their real look) on a white page; outside the frame
    is darkened by the overlay"""
    sh = area.spaces.active.shading
    try:
        if on:
            if sh.type != 'MATERIAL':
                sh.type = 'MATERIAL'
            sh.use_scene_world = True
            white_world(bpy.context.scene)
            p = prefs()
            col = tuple(p.paper_color) if p is not None else (1.0, 1.0, 1.0)
            if sh.background_type != 'VIEWPORT':
                sh.background_type = 'VIEWPORT'
            if tuple(round(c, 4) for c in sh.background_color) != tuple(round(c, 4) for c in col):
                sh.background_color = col
        elif sh.background_type != 'THEME':
            sh.background_type = 'THEME'
    except AttributeError:
        pass


def paper_changed():
    """the Paper colour changed in the preferences: repaint the Draw / Rig views"""
    for name in ("Harmony Draw", "Harmony Rig"):
        a = room_area(name)
        if a is not None:
            apply_paper(a, True)
            a.tag_redraw()


def _draw_frame():
    ctx = bpy.context
    if not flat_room(ctx):
        return
    rv, region, sc = ctx.region_data, ctx.region, ctx.scene
    if rv is None or rv.view_perspective == 'CAMERA':
        return
    corners = frame_corners(sc, core.get_character(ctx))
    if corners is None:
        return
    pts = [view3d_utils.location_3d_to_region_2d(region, rv, c) for c in corners]
    if any(p is None for p in pts):
        return
    from gpu_extras.batch import batch_for_shader
    from mathutils.geometry import tessellate_polygon
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    p = prefs()
    dim = p.frame_dim if p is not None else 0.5
    if dim > 0.001:
        big = 100000.0
        outer = [Vector((-big, -big, 0)), Vector((big, -big, 0)), Vector((big, big, 0)), Vector((-big, big, 0))]
        inner = [Vector((q.x, q.y, 0)) for q in pts]
        allp = outer + inner
        tris = tessellate_polygon([outer, inner])
        b = batch_for_shader(sh, 'TRIS', {"pos": [(v.x, v.y) for v in allp]}, indices=tris)
        sh.uniform_float("color", (0.11, 0.12, 0.145, min(1.0, 0.78 + dim * 0.22)))
        b.draw(sh)
    b = batch_for_shader(sh, 'LINE_LOOP', {"pos": [(q.x, q.y) for q in pts]})
    sh.uniform_float("color", (0.55, 0.88, 0.78, 0.9))
    gpu.state.line_width_set(1.5)
    b.draw(sh)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------- keys / register
classes = (BH_OT_nav_pan, BH_OT_nav_roll, BH_OT_nav_zoom, BH_OT_nav_home, BH_OT_nav_100, BH_OT_nav_straight)
# (the canvas chips BH_GGT_canvas_chips are off: the same buttons sit above the timeline)


def add_keys(add):
    """`add(km, idname, key, value, **kw)` from __init__ (they only act in Draw / Rig: elsewhere Blender's own)"""
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name="3D View", space_type='VIEW_3D', region_type='WINDOW')
    add(km, "bh.nav_pan", 'MIDDLEMOUSE', 'PRESS')
    add(km, "bh.nav_pan", 'TRACKPADPAN', 'ANY')
    add(km, "bh.nav_roll", 'MIDDLEMOUSE', 'PRESS', shift=True)
    add(km, "bh.nav_zoom", 'WHEELINMOUSE', 'PRESS', props={"direction": 1})
    add(km, "bh.nav_zoom", 'WHEELOUTMOUSE', 'PRESS', props={"direction": -1})
    add(km, "bh.nav_home", 'HOME', 'PRESS')
    add(km, "bh.frame_shot", 'HOME', 'PRESS')         # (3D room: the shot, not the 2 km mask helpers)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _h["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_frame, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    if _h["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_h["handle"], 'WINDOW')
        _h["handle"] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
