"""The 3D room: place the 2D character and the 2D planes (backgrounds, props) in depth in front of the camera,
next to real 3D models, and move the camera through them (multiplane).

- "In the shot": everything the camera sees, front to back, with its depth (distance from the camera).
- Depth moves a thing along its line of sight, so it stays where it is in the frame (only smaller when it goes
  back, unless "Keep size" is on).
- A rigged character moves as one: the add-on hangs the character and its pegs / deformers on one "placement"
  (an Empty named "<character> (shot)"); their own poses are untouched.
- The camera view is drawn as a small inset in the room's 3D view."""
import math
import bpy
import blf
import gpu
from mathutils import Euler, Matrix, Vector
from . import core

PLACE_KEY = "bh_place"              # on a placement Empty: the name of its character
FACE = "BH Face Camera"             # the constraint that turns a plane to the camera


# ---------------------------------------------------------------- camera / depth
def camera(scene):
    c = scene.camera
    return c if c is not None and c.type == 'CAMERA' else None


def _cam_axes(cam):
    M = cam.matrix_world
    pos = M.translation.copy()
    R = M.to_3x3().normalized()
    return pos, (R @ Vector((0, 0, -1))).normalized(), (R @ Vector((1, 0, 0))).normalized(), (R @ Vector((0, 1, 0))).normalized()


def depth_of_point(scene, p):
    cam = camera(scene)
    if cam is None:
        return None
    pos, fwd, _r, _u = _cam_axes(cam)
    return (Vector(p) - pos).dot(fwd)


# ---------------------------------------------------------------- the character's placement
def place_of(ob):
    if ob is None:
        return None
    return next((o for o in bpy.data.objects if o.get(PLACE_KEY) == ob.name), None)


def is_place(o):
    return o is not None and bool(o.get(PLACE_KEY))


def rig_roots(ob):
    """what must move with the character: the object itself and its top pegs / deformers / armatures"""
    roots = [ob]
    for o in bpy.data.objects:
        if o.get("bh_character") == ob.name and o.parent is None and o not in roots:
            roots.append(o)
    for L in ob.data.layers:
        p = L.parent
        while p is not None and p.parent is not None and not is_place(p.parent):
            p = p.parent
        if p is not None and p.parent is None and p not in roots:
            roots.append(p)
    return roots


def real_bounds(o):
    """(lo, hi) world box of what you see of `o` - a character's hidden mask helpers left out (a Mask Area is a
    2000 m rectangle: it made the character '2000 m' and framed the 3D view kilometres away, 12-12)"""
    import numpy as np
    pts = []
    if o.type == 'GREASEPENCIL':
        from . import masks
        skip = set(masks.holes_map(o))
        for L in o.data.layers:
            if L.name in skip or L.hide:
                continue
            P = core.points_world(o, L, bpy.context)
            if len(P):
                pts.append(np.asarray(P, float))
        if not pts:
            return None
        A = np.concatenate(pts)
        return Vector(A.min(0).tolist()), Vector(A.max(0).tolist())
    try:
        W = [o.matrix_world @ Vector(c) for c in o.bound_box]
    except Exception:                                   # noqa: BLE001
        return None
    return (Vector((min(v.x for v in W), min(v.y for v in W), min(v.z for v in W))),
            Vector((max(v.x for v in W), max(v.y for v in W), max(v.z for v in W))))


def _world_centre(ob):
    b = real_bounds(ob)
    if b is None:
        return ob.matrix_world.translation.copy()
    return (b[0] + b[1]) / 2


def frame_shot(context, area=None):
    """the 3D view looks at the shot: the camera and what it sees (real sizes) - not the mask helpers"""
    sc = context.scene
    lo = hi = None
    for o, k, _d in shot_items(sc):
        if k == 'CAMERA':
            b = (o.matrix_world.translation.copy(), o.matrix_world.translation.copy())
        else:
            b = real_bounds(o)
        if b is None:
            continue
        lo = b[0].copy() if lo is None else Vector(map(min, lo, b[0]))
        hi = b[1].copy() if hi is None else Vector(map(max, hi, b[1]))
    if lo is None:
        return False
    area = area or context.area
    sp = area.spaces.active if area is not None and area.type == 'VIEW_3D' else None
    if sp is None:
        return False
    r3 = sp.region_3d
    if r3.view_perspective == 'CAMERA':
        r3.view_perspective = 'PERSP'
    r3.view_location = (lo + hi) / 2
    r3.view_distance = max((hi - lo).length * 1.1, 1.0)
    area.tag_redraw()
    return True


class BH_OT_frame_shot(bpy.types.Operator):
    bl_idname = "bh.frame_shot"
    bl_label = "Frame the Shot"
    bl_description = "3D room: look at the camera and everything in the shot (Home)"

    @classmethod
    def poll(cls, context):
        try:
            from .shell import current_room                 # (the Harmony 3D workspace, in either interface mode)
            return current_room(context) == '3D' and context.area is not None and context.area.type == 'VIEW_3D'
        except Exception:                               # noqa: BLE001
            return False

    def execute(self, context):
        return {'FINISHED'} if frame_shot(context) else {'PASS_THROUGH'}


def ensure_place(ob):
    """a rigged character gets one placement Empty that carries all of it; a plain plane / model is moved itself"""
    if ob is None:
        return None
    if ob.type != 'GREASEPENCIL':
        return ob
    pl = place_of(ob)
    roots = rig_roots(ob)
    if pl is None and len(roots) == 1:
        return ob                                       # a plain drawing plane: the object itself
    if pl is None:
        pl = bpy.data.objects.new(f"{ob.name} (shot)", None)
        pl[PLACE_KEY] = ob.name
        pl.empty_display_type = 'PLAIN_AXES'
        pl.empty_display_size = 0.0001
        for col in ob.users_collection:
            col.objects.link(pl)
            break
        else:
            bpy.context.scene.collection.objects.link(pl)
        pl.location = _world_centre(ob)
        # a character that already faces the camera: the placement takes the turning over
        con = ob.constraints.get(FACE)
        if con is not None:
            ob.constraints.remove(con)
            _face(pl, True)
    bpy.context.view_layer.update()
    for r in roots:
        if r.parent is None and r is not pl:
            w = r.matrix_world.copy()
            r.parent = pl
            r.matrix_parent_inverse = pl.matrix_world.inverted()
            r.matrix_world = w
    return pl


def target(ob):
    """what the depth / face / keep-size controls move for this object"""
    if ob is None:
        return None
    if ob.type == 'GREASEPENCIL':
        return place_of(ob) or ob
    return ob


def _face(T, on):
    con = T.constraints.get(FACE)
    cam = camera(bpy.context.scene)
    if on and cam is not None:
        if con is None:
            con = T.constraints.new('LOCKED_TRACK')
            con.name = FACE
        con.target = cam
        con.track_axis = 'TRACK_NEGATIVE_Y'                # the drawing's front (drawn looking along +Y)
        con.lock_axis = 'LOCK_Z'                           # stays upright
    elif not on and con is not None:
        T.constraints.remove(con)


def move_to_depth(scene, T, d):
    cam = camera(scene)
    if cam is None or T is None:
        return
    d = max(0.05, d)
    pos, fwd, _r, _u = _cam_axes(cam)
    p = T.matrix_world.translation.copy()
    d0 = (p - pos).dot(fwd)
    if cam.data.type == 'ORTHO' or d0 <= 1e-4:
        new = p + fwd * (d - max(d0, 0.0))
        ratio = 1.0
    else:
        ratio = d / d0
        new = pos + (p - pos) * ratio                      # along the line of sight: same place in the frame
    M = T.matrix_world.copy()
    M.translation = new
    T.matrix_world = M
    if T.get("bh_keep_size") and ratio != 1.0:
        T.scale = T.scale * ratio


# -- per-object properties shown in the panel (they act on the target)
def _get_depth(self):
    T = target(self)
    d = depth_of_point(bpy.context.scene, T.matrix_world.translation) if T else None
    return 0.0 if d is None else d


def _set_depth(self, value):
    T = ensure_place(self) if self.type == 'GREASEPENCIL' else self
    move_to_depth(bpy.context.scene, T, value)
    _autokey(T)


def _get_face(self):
    T = target(self)
    return T is not None and T.constraints.get(FACE) is not None


def _set_face(self, value):
    T = ensure_place(self) if self.type == 'GREASEPENCIL' else self
    _face(T, value)


def _get_keep(self):
    T = target(self)
    return bool(T and T.get("bh_keep_size"))


def _set_keep(self, value):
    T = ensure_place(self) if self.type == 'GREASEPENCIL' else self
    T["bh_keep_size"] = bool(value)


def _autokey(T):
    ts = bpy.context.scene.tool_settings
    if ts.use_keyframe_insert_auto and T is not None:
        key_target(T)


def key_target(T):
    f = bpy.context.scene.frame_current
    T.keyframe_insert("location", frame=f)
    T.keyframe_insert("scale", frame=f)


# ---------------------------------------------------------------- what is in the shot
def kind(o):
    if o.type == 'CAMERA':
        return 'CAMERA'
    if o.type == 'GREASEPENCIL':
        return 'RIG' if len(rig_roots(o)) > 1 or place_of(o) else 'PLANE'
    return 'MODEL'


def shot_items(scene, hidden=False):
    """(object, kind, depth) front to back; the camera last"""
    out, cam = [], None
    for o in scene.objects:
        if core.is_peg(o) or is_place(o) or o.type in {'LIGHT', 'LIGHT_PROBE', 'SPEAKER', 'EMPTY', 'ARMATURE'}:
            continue
        if o.get("bh_character") or o.get("bh_envelope"):           # rig parts (deformers…)
            continue
        if o.parent is not None and not is_place(o.parent):
            continue
        if o.type == 'CAMERA':
            if o == scene.camera:
                cam = o
            continue
        if o.hide_viewport or (not hidden and not o.visible_get()):
            continue                                # (the panel lists eye-hidden ones too: to show them again)
        T = target(o)
        d = depth_of_point(scene, T.matrix_world.translation)
        out.append((o, kind(o), d))
    out.sort(key=lambda t: (t[1] == 'MODEL', t[2] if t[2] is not None else 1e9))
    if cam is not None:
        out.append((cam, 'CAMERA', None))
    return out


def active_item(context):
    sc = context.scene
    o = bpy.data.objects.get(sc.bh_shot_item) if sc.bh_shot_item else None
    if o is None or o.name not in sc.objects:
        o = core.get_character(context)
    return o


# ---------------------------------------------------------------- operators
class BH_OT_shot_pick(bpy.types.Operator):
    bl_idname = "bh.shot_pick"
    bl_label = "Pick"
    bl_description = "Select this in the shot"
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty()

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {'CANCELLED'}
        context.scene.bh_shot_item = o.name
        if o.type == 'GREASEPENCIL':
            context.scene.bh_character = o
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for s in context.selected_objects:
            s.select_set(False)
        T = target(o)
        for x in {o, T}:
            if x.visible_get():
                x.select_set(True)
        context.view_layer.objects.active = T if T.visible_get() else o
        return {'FINISHED'}


class BH_OT_shot_key(bpy.types.Operator):
    bl_idname = "bh.shot_key"
    bl_label = "Key Position"
    bl_description = "Keyframe where it is (depth, place and size) on this frame"
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty()

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {'CANCELLED'}
        T = ensure_place(o) if o.type == 'GREASEPENCIL' else o
        key_target(T)
        if T.type == 'CAMERA':
            T.keyframe_insert("rotation_euler", frame=context.scene.frame_current)
        return {'FINISHED'}


class BH_OT_open_in_room(bpy.types.Operator):
    bl_idname = "bh.open_in_room"
    bl_label = "Open in Room"
    bl_description = "Make this the character and go to its room"
    name: bpy.props.StringProperty()
    room: bpy.props.StringProperty(default='RIG')

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None or o.type != 'GREASEPENCIL':
            return {'CANCELLED'}
        context.scene.bh_character = o
        context.view_layer.objects.active = o
        return bpy.ops.bh.room(room=self.room)


def _new_ink(name):
    m = bpy.data.materials.get(name)
    if m is None or not m.is_grease_pencil:
        m = bpy.data.materials.new(name)
        bpy.data.materials.create_gpencil_data(m)
        m.grease_pencil.color = (0.05, 0.05, 0.05, 1)
        m.grease_pencil.fill_color = (1, 1, 1, 1)
        m.grease_pencil.show_fill = True
        m.grease_pencil.show_stroke = True
    return m


class BH_OT_add_plane(bpy.types.Operator):
    bl_idname = "bh.add_plane"
    bl_label = "Add 2D Plane"
    bl_description = ("A new drawing (background, prop…) at a depth in front of the camera, facing it. "
                      "You then draw it in the Draw room")
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty(name="Name", default="BG")
    depth: bpy.props.FloatProperty(name="Depth", default=10.0, min=0.1, soft_max=100,
                                   description="Distance from the camera")
    draw_now: bpy.props.BoolProperty(name="Draw it now", default=True,
                                     description="Go to the Draw room with the new plane")

    def invoke(self, context, event):
        far = [d for _o, k, d in shot_items(context.scene) if k != 'CAMERA' and d is not None]
        self.depth = round(max(far) + 3.0, 1) if far else 10.0
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        sc = context.scene
        cam = camera(sc)
        if cam is None:
            self.report({'WARNING'}, "Add a camera first")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        gp = bpy.data.grease_pencils.new(self.name)
        ob = bpy.data.objects.new(self.name, gp)
        sc.collection.objects.link(ob)
        gp.layers.new("Drawing")
        gp.materials.append(_new_ink("Ink"))
        pos, fwd, _r, _u = _cam_axes(cam)
        ob.location = pos + fwd * self.depth
        if cam.data.type != 'ORTHO':                    # 1 unit drawn here looks as big as 1 unit at depth 10
            ob.scale = (self.depth / 10.0,) * 3
        _face(ob, True)
        for s in context.selected_objects:
            s.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        sc.bh_character = ob
        sc.bh_shot_item = ob.name
        if self.draw_now:
            bpy.ops.bh.room(room='DRAW')
        return {'FINISHED'}


class BH_OT_add_camera(bpy.types.Operator):
    bl_idname = "bh.add_camera"
    bl_label = "Add Camera"
    bl_description = "A camera looking at the character from the front"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        ob = core.get_character(context)
        c = _world_centre(ob) if ob else Vector((0, 0, 1))
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        sc.collection.objects.link(cam)
        cam.location = (c.x, c.y - 10.0, c.z)
        cam.rotation_euler = (math.pi / 2, 0, 0)
        sc.camera = cam
        return {'FINISHED'}


class BH_OT_cam_persp(bpy.types.Operator):
    bl_idname = "bh.cam_persp"
    bl_label = "Make It Deep"
    bl_description = ("The camera is flat (orthographic): depth changes nothing in it. Make it a perspective "
                      "camera that frames the character the same way, so near planes move faster (parallax)")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        cam = camera(sc)
        if cam is None or cam.data.type != 'ORTHO':
            return {'CANCELLED'}
        ob = core.get_character(context)
        d = depth_of_point(sc, _world_centre(ob)) if ob else None
        d = d if d and d > 0.1 else 10.0
        cd = cam.data
        cd.type = 'PERSP'
        cd.sensor_fit = 'AUTO'
        cd.lens = cd.sensor_width * d / cd.ortho_scale
        return {'FINISHED'}


class BH_OT_multiplane(bpy.types.Operator):
    bl_idname = "bh.multiplane"
    bl_label = "Camera: Multiplane Move"
    bl_description = ("Move the camera through the planes over a few frames (keys at the start and the end, "
                      "easing in and out). Near planes slide faster than far ones")
    bl_options = {'REGISTER', 'UNDO'}
    frames: bpy.props.IntProperty(name="Frames", default=48, min=1)
    push: bpy.props.FloatProperty(name="Push in", default=2.0, description="Forward (in), negative = pull out")
    pan_x: bpy.props.FloatProperty(name="Pan right", default=0.0)
    pan_y: bpy.props.FloatProperty(name="Pan up", default=0.0)

    @classmethod
    def poll(cls, context):
        return camera(context.scene) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        sc = context.scene
        cam = camera(sc)
        f0 = sc.frame_current
        start = cam.location.copy()
        _pos, fwd, right, up = _cam_axes(cam)
        delta = fwd * self.push + right * self.pan_x + up * self.pan_y
        if cam.parent is not None:
            delta = cam.parent.matrix_world.to_3x3().inverted() @ delta
        cam.keyframe_insert("location", frame=f0)
        cam.location = start + delta
        cam.keyframe_insert("location", frame=f0 + self.frames)
        cam.location = start
        if sc.frame_end < f0 + self.frames:
            sc.frame_end = f0 + self.frames
        sc.frame_set(f0)
        return {'FINISHED'}


# ---------------------------------------------------------------- the camera inset
_inset = {"off": None, "size": None, "busy": False, "handle": None}


def _inset_rect(region, scene):
    rx, ry = scene.render.resolution_x, scene.render.resolution_y
    w = int(max(160, min(region.width * 0.3, 560)))
    h = int(w * ry / max(rx, 1))
    x = region.width - w - 90                     # left of the navigation gizmo
    y = region.height - h - 16
    return x, y, w, h


def _draw_inset():
    if _inset["busy"]:
        return
    ctx = bpy.context
    try:
        from .shell import in_room
        if not in_room(ctx, '3D'):
            return
    except Exception:                               # noqa: BLE001
        return
    region, rv3d, sc = ctx.region, ctx.region_data, ctx.scene
    from .shell import tips
    if tips():
        _draw_hint(region)
    cam = camera(sc)
    if (not sc.bh_cam_inset or cam is None or rv3d is None or rv3d.view_perspective == 'CAMERA'
            or region.width < 500):
        return
    x, y, w, h = _inset_rect(region, sc)
    _inset["busy"] = True
    try:
        if _inset["size"] != (w, h):
            if _inset["off"] is not None:
                _inset["off"].free()
            _inset["off"] = gpu.types.GPUOffScreen(w, h)
            _inset["size"] = (w, h)
        off = _inset["off"]
        dg = ctx.evaluated_depsgraph_get()
        view = cam.matrix_world.inverted()
        proj = cam.calc_matrix_camera(dg, x=w, y=h, scale_x=sc.render.pixel_aspect_x, scale_y=sc.render.pixel_aspect_y)
        off.draw_view3d(sc, ctx.view_layer, ctx.space_data, region, view, proj, do_color_management=True)
        from gpu_extras.presets import draw_texture_2d
        gpu.state.blend_set('ALPHA')
        draw_texture_2d(off.texture_color, (x, y), w, h)
        _frame(x, y, w, h)
        blf.size(0, 13)
        blf.color(0, 1, 1, 1, 0.95)
        blf.enable(0, blf.SHADOW)
        blf.shadow(0, 3, 0, 0, 0, 0.8)
        blf.position(0, x + 10, y + h - 22, 0)
        blf.draw(0, "Camera view")
        blf.disable(0, blf.SHADOW)
    except Exception as e:                          # noqa: BLE001 - never break the 3D view
        print("Blender Harmony: camera inset:", e)
    finally:
        _inset["busy"] = False


def _frame(x, y, w, h):
    from gpu_extras.batch import batch_for_shader
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    b = batch_for_shader(sh, 'LINE_LOOP', {"pos": pts})
    sh.uniform_float("color", (0.5, 0.85, 0.75, 1.0))
    gpu.state.line_width_set(2.0)
    b.draw(sh)
    gpu.state.line_width_set(1.0)


def _draw_hint(region):
    return                                              # user 12-11: no help text on the canvas
    blf.size(0, 12)
    blf.color(0, 0.85, 0.85, 0.85, 0.75)
    blf.position(0, 20, 18, 0)
    blf.draw(0, "Planes keep their 2D order inside · depth between them")


class BH_OT_shot_eye(bpy.types.Operator):
    bl_idname = "bh.shot_eye"
    bl_label = "Show / Hide"
    bl_description = "Show or hide this in the 3D view (the render is not changed)"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {'CANCELLED'}
        try:
            o.hide_set(not o.hide_get())
        except RuntimeError:
            return {'CANCELLED'}
        return {'FINISHED'}


# ---------------------------------------------------------------- the panel
def draw_panel(layout, context):
    sc = context.scene
    cam = camera(sc)
    col = layout.column()
    col.label(text="In the shot")
    items = shot_items(sc, hidden=True)
    act = active_item(context)
    box = col.column(align=True)
    for o, k, d in items:
        row = box.row(align=True)
        try:
            hidden = o.hide_get()
        except RuntimeError:
            hidden = False
        row.operator("bh.shot_eye", text="", icon='HIDE_ON' if hidden else 'HIDE_OFF', emboss=False).name = o.name
        sub = row.split(factor=0.72, align=True)
        label = {"RIG": f"{o.name} · 2D rig", "PLANE": f"{o.name} · 2D plane",
                 "MODEL": f"{o.name} (3D model)", "CAMERA": "Camera"}[k]
        icon = {"RIG": 'ARMATURE_DATA', "PLANE": 'IMAGE_PLANE', "MODEL": 'MESH_CUBE', "CAMERA": 'CAMERA_DATA'}[k]
        sub.operator("bh.shot_pick", text=label, icon=icon, depress=(o == act)).name = o.name
        r = sub.row(align=True)
        r.alignment = 'RIGHT'
        r.label(text="3D" if k == 'MODEL' else ("" if d is None else f"depth {d:.1f}"))
    if not items:
        box.label(text="Nothing here yet", icon='INFO')
    if cam is None:
        col.operator("bh.add_camera", icon='CAMERA_DATA')
    elif cam.data.type == 'ORTHO':
        warn = col.box()
        warn.label(text="The camera is flat: no depth", icon='INFO')
        warn.operator("bh.cam_persp", icon='VIEW_PERSPECTIVE')

    if act is not None and cam is not None:
        layout.separator()
        k = kind(act) if act.type != 'CAMERA' else 'CAMERA'
        sect = layout.column()
        if k == 'CAMERA':
            sect.label(text="Camera")
            cd = act.data
            if cd.type == 'ORTHO':
                sect.prop(cd, "ortho_scale", text="Size")
            else:
                sect.prop(cd, "lens", text="Lens")
            sect.prop(sc, "frame_current", text="Frame")
            sect.operator("bh.shot_key", text="Key Camera", icon='KEY_HLT').name = act.name
        else:
            sect.label(text={"RIG": "Character plane", "PLANE": "2D plane", "MODEL": "3D model"}[k])
            grid = sect.split(factor=0.34)
            a, b = grid.column(), grid.column()
            a.label(text="Depth")
            r = b.row(align=True)
            r.prop(act, "bh_depth", text="", slider=True)
            r.operator("bh.shot_key", text="", icon='KEY_HLT').name = act.name
            if k != 'MODEL':
                a.label(text="Face camera")
                b.prop(act, "bh_face_camera", text="always")
            a.label(text="Keep size")
            b.prop(act, "bh_keep_size", text="when moved back")
            if k == 'RIG':
                op = sect.operator("bh.open_in_room", text="Edit this rig (opens Rig room)", icon='ARMATURE_DATA')
                op.name, op.room = act.name, 'RIG'
            elif k == 'PLANE':
                op = sect.operator("bh.open_in_room", text="Draw this plane (opens Draw room)", icon='GREASEPENCIL')
                op.name, op.room = act.name, 'DRAW'

    layout.separator()
    big = layout.column(align=True)
    big.scale_y = 1.3
    big.operator("bh.add_plane", text="Add 2D plane from a drawing", icon='ADD')
    big.operator("bh.multiplane", text="Camera: multiplane move", icon='VIEW_CAMERA')
    r = layout.row(align=True)
    r.prop(sc, "bh_cam_inset", text="Camera view inset", toggle=True, icon='CAMERA_DATA')
    r.operator("view3d.view_camera", text="", icon='HIDE_OFF')


# ---------------------------------------------------------------- register
classes = (BH_OT_frame_shot, BH_OT_shot_eye, BH_OT_shot_pick, BH_OT_shot_key, BH_OT_open_in_room, BH_OT_add_plane, BH_OT_add_camera,
           BH_OT_cam_persp, BH_OT_multiplane)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    T = bpy.types.Object
    T.bh_depth = bpy.props.FloatProperty(name="Depth", description="Distance from the camera (it stays in the "
                                         "same place in the frame)", get=_get_depth, set=_set_depth,
                                         min=0.1, soft_min=0.5, soft_max=40.0, precision=1, unit='NONE')
    T.bh_face_camera = bpy.props.BoolProperty(name="Face camera", description="Always turned to the camera",
                                              get=_get_face, set=_set_face)
    T.bh_keep_size = bpy.props.BoolProperty(name="Keep size", description="Grow when moved back (and shrink "
                                            "when moved forward), so it looks the same size in the camera",
                                            get=_get_keep, set=_set_keep)
    S = bpy.types.Scene
    S.bh_shot_item = bpy.props.StringProperty()
    S.bh_cam_inset = bpy.props.BoolProperty(name="Camera view", default=True,
                                            description="Show what the camera sees in a corner of the 3D view")
    _inset["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_inset, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    if _inset["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_inset["handle"], 'WINDOW')
        _inset["handle"] = None
    if _inset["off"] is not None:
        try:
            _inset["off"].free()
        except Exception:                           # noqa: BLE001
            pass
        _inset["off"], _inset["size"] = None, None
    for n in ("bh_depth", "bh_face_camera", "bh_keep_size"):
        try:
            delattr(bpy.types.Object, n)
        except AttributeError:
            pass
    for n in ("bh_shot_item", "bh_cam_inset"):
        try:
            delattr(bpy.types.Scene, n)
        except AttributeError:
            pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
