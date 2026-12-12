import bpy, addon_utils, importlib, math
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view as w2c
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); V = importlib.import_module(mod + ".view2d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
check("a new scene starts in Build (REC off)", sc.bh_autokey is False)
P = ctx.preferences.addons[mod].preferences
check("Show Tips + Frame dim preferences exist", isinstance(P.show_tips, bool) and 0 < P.frame_dim <= 1)
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
L = gp.layers.new("Arm"); d = L.frames.new(1).drawing; d.add_strokes([2])
d.strokes[0].points[0].position = (0.5, 0, 1); d.strokes[0].points[1].position = (1.5, 0, 1)
peg = core.create_peg(ctx, ob, L, Vector((0.5, 0, 1)))
check("making a peg sets no key", not core.peg_is_animated(peg))
sc.frame_set(1); peg.rotation_euler[1] = 0.2; core.key_peg(peg)
sc.frame_set(10); peg.rotation_euler[1] = 0.8; core.key_peg(peg)
sc.frame_set(5)
check("pose = its keys on a frame -> not a hand move", core.pose_is_animation(peg, 5))
peg.rotation_euler[1] += 0.3
check("moved by hand -> a hand move", not core.pose_is_animation(peg, 5))
here = peg.rotation_euler[1]
ctx.view_layer.objects.active = ob
r = bpy.ops.bh.make_rest(all=True)
check("Make Rest Pose: keys cleared, the peg stays where it is", r == {'FINISHED'} and not core.peg_is_animated(peg) and abs(peg.rotation_euler[1] - here) < 1e-6)
check("..and that is its rest pose now", abs(peg[core.REST_KEY][0] - peg.matrix_basis[0][0]) < 1e-6)
peg.rotation_euler[1] = 0.0
bpy.ops.bh.reset_pose(all=True)
check("..Reset brings it back there", abs(peg.rotation_euler[1] - here) < 1e-5)
# the camera frame on the character's plane
cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera")); sc.collection.objects.link(cam)
cam.location = (0.4, -10, 0.6); cam.rotation_euler = (math.pi / 2, 0, 0.1); sc.camera = cam
ctx.view_layer.update()
cs = V.frame_corners(sc, ob)
uv = [w2c(sc, cam, c) for c in cs]
check("camera frame corners = the camera's corners (perspective)", all(min(abs(u.x), abs(u.x - 1)) < 1e-4 and min(abs(u.y), abs(u.y - 1)) < 1e-4 for u in uv))
check("..on the character's plane (depth ~10)", all(abs(u.z - uv[0].z) < 1e-3 for u in uv) and 9 < uv[0].z < 11)
cam.data.type = 'ORTHO'; cam.data.ortho_scale = 6
cs = V.frame_corners(sc, ob); uv = [w2c(sc, cam, c) for c in cs]
check("..and for a flat camera", all(min(abs(u.x), abs(u.x - 1)) < 1e-4 and min(abs(u.y), abs(u.y - 1)) < 1e-4 for u in uv))
sc.camera = None
check("no camera -> no frame", V.frame_corners(sc, ob) is None)
print("ALL OK" if ok else "SOME FAILED")
