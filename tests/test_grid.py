"""12-04: 360 grid = Pad corner poses (bilinear)"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
L = gp.layers.new("Head"); d = L.frames.new(1).drawing; d.add_strokes([3])
hp = core.create_peg(ctx, ob, L, Vector((0, 0, 0)))
sc.frame_set(1)
bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Look", ctrl='NEW_PAD', frames=8)
D = sm.data(ob); c = D["controllers"][0]; cid = c["id"]
def pose(aid, x, z):
    if not sm.editing(ctx): sm.begin_edit(ctx, ob, aid)
    B = sm.action(sm.data(ob), aid)["base"]
    hp.location.x += x; hp.location.z += z
    hp.keyframe_insert("location", index=0, frame=B + 8); hp.keyframe_insert("location", index=2, frame=B + 8)
    sm.end_edit(ctx, True)
right = D["actions"][0]["id"]
pose(right, 1.0, 0.0)                                   # right: x +1
up = sm.add_side(ob, cid, "Y", 1); pose(up, 0.0, 1.0)  # up: z +1
D = sm.data(ob)
check("corners free once both sides exist: only Up-Right", sm.free_corners(D, sm.controller(D, cid)) == [(1, 1)])
r = bpy.ops.bh.sa_add_corner(ctrl=cid, sx=1, sy=1)
a = sm.action(sm.data(ob), sm.data(ob)["sel"])
check("Add Corner Pose: straight into Set Action", r == {'FINISHED'} and sm.editing(ctx) and a.get("corner") == [1, 1])
check("..its two sides show at full underneath", abs(hp.delta_location.x - 1) < 1e-4 and abs(hp.delta_location.z - 1) < 1e-4)
B = a["base"]; hp.location.x += 0.5; hp.keyframe_insert("location", index=0, frame=B + 8)   # corner: extra +0.5 x
sm.end_edit(ctx, True)
check("..reads 'Up-Right (corner)'", "Up-Right" in sm.range_text(sm.action(sm.data(ob), a["id"]), c))
def at(x, y):
    ob[sm.prop_name(cid, "X")] = x; ob[sm.prop_name(cid, "Y")] = y; sm.apply(ob)
    return round(hp.delta_location.x, 4), round(hp.delta_location.z, 4)
print("grid", {(x, y): at(x, y) for x in (0, 0.5, 1) for y in (0, 0.5, 1)})
check("right only: no corner", at(1, 0) == (1.0, 0.0))
check("up only: no corner", at(0, 1) == (0.0, 1.0))
check("up-right: sides + corner (1.5, 1)", at(1, 1) == (1.5, 1.0))
check("half way both: bilinear (corner x 1/4)", at(0.5, 0.5)[0] > 0.5 and at(0.5, 0.5)[0] < 0.75)
check("left / down: corner silent", at(-1, 1)[0] <= 0 and at(1, -1) == (1.0, 0.0))
print("ALL OK" if ok else "SOME FAILED")
