"""rq1 (12-12): Pegging (REC off), a peg WITH keys moved by hand: the rest and every key shift along"""
import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector, Matrix
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active = ob; sc.bh_character = ob
L = gp.layers.new("arm"); d = L.frames.new(1).drawing; d.add_strokes([4])
for i, p in enumerate([(0, 0, 0), (1, 0, 0), (1, 0, 0.3), (0, 0, 0.3)]): d.attributes["position"].data[i].vector = p
sc.frame_set(1)
peg = core.create_peg(ctx, ob, L, Vector((0, 0, 0.15)))
core.store_rest(peg)
rest0 = Matrix([peg[core.REST_KEY][i:i + 4] for i in range(0, 16, 4)])
# keys: frame 1 at rest, frame 11 moved + turned
peg.keyframe_insert("location", frame=1); peg.keyframe_insert("rotation_euler", frame=1)
peg.location.x += 1.0; peg.rotation_euler[1] = 0.6
peg.keyframe_insert("location", frame=11); peg.keyframe_insert("rotation_euler", frame=11)
sc.frame_set(6)
fc = {(f.data_path, f.array_index): f for f in core.anim_fcurves(peg)}
k_before = {k: [p.co.y for p in f.keyframe_points] for k, f in fc.items()}
mid_x = peg.location.x; mid_r = peg.rotation_euler[1]
# the hand move in Pegging: +0.4 in x, +0.2 turn, z +0.3 (z has a key too)
peg.location.x += 0.4; peg.location.z += 0.3; peg.rotation_euler[1] += 0.2
moved = core.shift_rest_and_keys(peg, 6)
check("something was shifted", moved)
kx = [p.co.y for p in fc[("location", 0)].keyframe_points]
kr = [p.co.y for p in fc[("rotation_euler", 1)].keyframe_points]
kz = [p.co.y for p in fc[("location", 2)].keyframe_points]
check("every x key moved +0.4", np.allclose(np.array(kx) - k_before[("location", 0)], 0.4, atol=1e-5))
check("every turn key moved +0.2", np.allclose(np.array(kr) - k_before[("rotation_euler", 1)], 0.2, atol=1e-5))
check("every z key moved +0.3", np.allclose(np.array(kz) - k_before[("location", 2)], 0.3, atol=1e-5))
check("on this frame the keys give exactly the pose you set (no jump back)", core.pose_is_animation(peg, 6))
rest1 = Matrix([peg[core.REST_KEY][i:i + 4] for i in range(0, 16, 4)])
t0, q0, _s0 = rest0.decompose(); t1, q1, _s1 = rest1.decompose()
check("the rest moved by the same amount", np.allclose(np.array(t1 - t0), (0.4, 0, 0.3), atol=1e-5))
check("..and turned by the same amount", abs((q0.rotation_difference(q1)).angle - 0.2) < 1e-4)
sc.frame_set(1); ctx.view_layer.update()
check("frame 1 (the key at rest) is now the new rest", np.allclose(np.array(core.basis(peg)), np.array(rest1), atol=1e-5))
check("nothing to shift when the peg wasn't moved", not core.shift_rest_and_keys(peg, 1))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
