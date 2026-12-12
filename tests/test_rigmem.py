"""Temp Rig (12-11): the rig of the last frame comes back on the next frame (posed joints, same part)"""
import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
A = gp.layers.new("arm"); d = A.frames.new(1).drawing; d.add_strokes([40])
P = np.zeros((40, 3), np.float32); P[:20, 0] = np.linspace(0, 2, 20); P[:20, 2] = 0.15; P[20:, 0] = np.linspace(2, 0, 20); P[20:, 2] = -0.15
d.attributes["position"].data.foreach_set("vector", P.ravel())
gp.layers.active = A
sc.frame_set(1); bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'RIG'
s = H._st_session(ctx)
s.J = [np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([2.0, 0.0])]
s.parent = [-1, 0, 1]; s.ang = [0.0, 0.0, math.pi / 2]; s.stretch = [1.0] * 3; s.root = np.zeros(2)
s.update(ctx)
Jn = s.joints_now()[0]; print("posed", [tuple(np.round(j, 3)) for j in Jn])
H._st_end(ctx, apply=True)
check("rig remembered after Enter", H._st.get("last_rig") is not None)
sc.frame_set(5)
s2 = H._st_session(ctx)
print("recalled", [tuple(np.round(j, 3)) for j in s2.J], s2.parent)
check("next frame: the same 3 joints come back", len(s2.J) == 3 and s2.parent == [-1, 0, 1])
check("..where they were posed (the far joint up)", np.allclose(np.array(s2.J), np.array(Jn), atol=1e-4))
check("..at rest (no turn), ready to pose", s2.ang == [0.0] * 3 and not s2.posed())
# frame change through _st_session (no Enter) also carries it
s2.ang[2] = -math.pi / 2; s2.update(ctx); Jn2 = s2.joints_now()[0]
sc.frame_set(8)
s3 = H._st_session(ctx)
check("frame change without Enter: the posed rig follows", len(s3.J) == 3 and np.allclose(np.array(s3.J), np.array(Jn2), atol=1e-4))
# another part: no rig
B = gp.layers.new("leg"); dB = B.frames.new(1).drawing; dB.add_strokes([4])
gp.layers.active = B
s4 = H._st_session(ctx)
check("another part starts without bones", s4 is None or len(s4.J) == 0)
gp.layers.active = A
# all bones deleted on purpose: forgotten
s5 = H._st_session(ctx); s5.J, s5.parent, s5.ang, s5.stretch = [], [], [], []
H._st_end(ctx, apply=True)
sc.frame_set(12); s6 = H._st_session(ctx)
check("bones deleted on purpose: the next frame starts empty", len(s6.J) == 0)
print("ALL OK" if ok else "SOME FAILED")
