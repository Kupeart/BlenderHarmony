import bpy, addon_utils, importlib, math
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view as w2c
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); R = importlib.import_module(mod + ".room3d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
L = gp.layers.new("Arm"); d = L.frames.new(1).drawing; d.add_strokes([2])
d.strokes[0].points[0].position = (0.5, 0, 1); d.strokes[0].points[1].position = (1.5, 0, 1)
B = gp.layers.new("Body"); d2 = B.frames.new(1).drawing; d2.add_strokes([2])
d2.strokes[0].points[0].position = (0, 0, 0); d2.strokes[0].points[1].position = (0, 0, 2)
peg = core.create_peg(ctx, ob, L, Vector((0.5, 0, 1)))
peg.rotation_euler[1] = 0.3; ctx.view_layer.update()
basis0 = peg.matrix_basis.copy()
check("no camera -> nothing has a depth", R.depth_of_point(sc, (0, 0, 0)) is None)
bpy.ops.bh.add_camera()
cam = sc.camera
check("Add Camera: looks at the character from 10 in front", cam and abs(R.depth_of_point(sc, R._world_centre(ob)) - 10) < 1e-3)
items = R.shot_items(sc)
check("In the shot: Bob as a 2D rig, then the camera (no pegs listed)", [(o.name, k) for o, k, _d in items] == [("Bob", "RIG"), ("Camera", "CAMERA")])
def tip(): return core.layer_world_matrix(ob, L) @ Vector((1.5, 0, 1))
def body_top(): return core.layer_world_matrix(ob, B) @ Vector((0, 0, 2))
ctx.view_layer.update()
s_tip, s_top = w2c(sc, cam, tip()), w2c(sc, cam, body_top())
d0 = ob.bh_depth
ob.bh_depth = 15.0; ctx.view_layer.update()
pl = R.place_of(ob)
check("depth 15: a placement carries the whole character", pl is not None and ob.parent == pl and peg.parent == pl)
check("..the depth reads 15", abs(ob.bh_depth - 15) < 1e-3)
n_tip, n_top = w2c(sc, cam, tip()), w2c(sc, cam, body_top())
c0 = w2c(sc, cam, pl.matrix_world.translation)
check("..its centre stays in the same place in the frame, the parts shrink toward it (10/15)",
      all(abs((n - c0.xy).length / (s - c0.xy).length - d0 / 15) < 1e-3 for n, s in ((n_tip.xy, s_tip.xy), (n_top.xy, s_top.xy))))
check("..and they really went back (both)", n_tip.z > s_tip.z + 4 and n_top.z > s_top.z + 4)
check("..the pose is untouched (peg basis)", all(abs(a - b) < 1e-5 for r1, r2 in zip(peg.matrix_basis, basis0) for a, b in zip(r1, r2)))
size = lambda: (w2c(sc, cam, tip()).xy - w2c(sc, cam, body_top()).xy).length
before = size()
ob.bh_keep_size = True; ob.bh_depth = 25.0; ctx.view_layer.update()
check("Keep size: moved back to 25, looks the same size", abs(size() - before) < 1e-4 and abs(pl.scale.x - 25 / 15) < 1e-4)
ob.bh_keep_size = False
ob.bh_face_camera = True
check("Face camera: on the placement", ob.bh_face_camera and pl.constraints.get(R.FACE) is not None)
cam.location.x += 3; ctx.view_layer.update()
fwd = (pl.matrix_world.to_3x3() @ Vector((0, -1, 0)))
to_cam = (cam.matrix_world.translation - pl.matrix_world.translation)
fwd.z = to_cam.z = 0
check("..the character turns to the camera when it moves", fwd.normalized().dot(to_cam.normalized()) > 0.999)
cam.location.x -= 3
ob.bh_face_camera = False
check("..off again", pl.constraints.get(R.FACE) is None)
# a peg made after the placement still goes along
peg2 = core.create_peg(ctx, ob, B, Vector((0, 0, 0)))
ob.bh_depth = 12.0
check("a peg added later joins the placement on the next move", peg2.parent == pl)
# add a plane
bpy.ops.bh.add_plane(name="BG", depth=30.0, draw_now=False)
bg = bpy.data.objects.get("BG")
check("Add 2D plane: a drawing at depth 30, facing the camera", bg and abs(bg.bh_depth - 30) < 1e-3 and bg.bh_face_camera and len(bg.data.layers) == 1)
check("..it becomes the character", sc.bh_character == bg)
check("..In the shot: Bob (12), BG (30), Camera", [o.name for o, _k, _d in R.shot_items(sc)] == ["Bob", "BG", "Camera"])
bg.bh_depth = 20.0
check("..its depth moves the plane itself (no placement for a plain plane)", R.place_of(bg) is None and abs(bg.bh_depth - 20) < 1e-3)
bpy.ops.mesh.primitive_cube_add(location=(2, 3, 0))
cube = ctx.active_object
check("a mesh is a 3D model in the list", any(o == cube and k == 'MODEL' for o, k, _d in R.shot_items(sc)))
cube.bh_depth = 5.0
check("..with a depth too", abs(cube.bh_depth - 5) < 1e-3)
# multiplane
sc.frame_set(10)
start = cam.location.copy()
bpy.ops.bh.multiplane(frames=40, push=3.0, pan_x=1.0)
fc = cam.animation_data.action.fcurves if hasattr(cam.animation_data.action, "fcurves") else None
sc.frame_set(50); end = cam.location.copy(); sc.frame_set(10)
check("multiplane move: keys at 10 and 50, pushed 3 in and 1 right", (cam.location - start).length < 1e-5 and abs((end - start).y - 3) < 1e-4 and abs((end - start).x - 1) < 1e-4)
sc.frame_set(30); mid = cam.location.copy()
check("..easing between", 0.2 < (mid - start).y < 2.8)
sc.frame_set(10)
key_before = len(list(pl.animation_data.action.fcurves)) if pl.animation_data and pl.animation_data.action and hasattr(pl.animation_data.action, "fcurves") else 0
r = bpy.ops.bh.shot_key(name="Bob")
check("Key Position keys the placement", r == {'FINISHED'} and pl.animation_data is not None)
# flat camera -> deep, same framing
cam.animation_data_clear(); cam.location = (0, -10, 1)
cam.data.type = 'ORTHO'; cam.data.ortho_scale = 8.0; ctx.view_layer.update()
sc.bh_character = ob
p_world = R._world_centre(ob)
a = w2c(sc, cam, p_world + Vector((2, 0, 0)))
bpy.ops.bh.cam_persp(); ctx.view_layer.update()
b = w2c(sc, cam, p_world + Vector((2, 0, 0)))
check("Make It Deep: perspective, the character framed the same", cam.data.type == 'PERSP' and (a.xy - b.xy).length < 0.01)
# pick
r = bpy.ops.bh.shot_pick(name="Camera")
check("pick the camera in the list", r == {'FINISHED'} and sc.bh_shot_item == "Camera" and cam.select_get())
print("ALL OK" if ok else "SOME FAILED")
