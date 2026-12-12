"""ri2 (12-12): Fit Outline to Part - a deformer mesh made for another spot (e.g. a Duplicate) moves onto its part"""
import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); env = importlib.import_module(mod + ".envelope"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active = ob; sc.bh_character = ob
CX, CZ, RX, RZ = 5.0, 2.0, 2.0, 1.0                     # the part: an ellipse round (5, 2), 2 wide, 1 high
L = gp.layers.new("arm"); d = L.frames.new(1).drawing
t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
E = np.c_[CX + RX * np.cos(t), np.zeros_like(t), CZ + RZ * np.sin(t)]
D_ = cd.Drawing(); D_.offs = np.array([0, len(E)], np.int32); D_.set_p("position", E, 'FLOAT_VECTOR')
D_.set_p("radius", np.full(len(E), 0.01), 'FLOAT'); D_.set_c("cyclic", np.array([True]), 'BOOLEAN'); cd.write(d, D_)
sc.frame_set(1)
peg = core.create_peg(ctx, ob, L, Vector((CX, 0, CZ))); ctx.view_layer.update()
e = env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
# its mesh: a small 8-point ring at the origin (made for the other side) + one inner point
a = np.linspace(0, 2 * np.pi, 8, endpoint=False)
Pm = np.vstack([np.c_[0.5 * np.cos(a), np.zeros(8), 0.5 * np.sin(a)], [[0.1, 0, 0.0]]])
env.set_targets(ob, e, ["arm"]); env.set_mesh(ob, e, Pm, [8], env.triangulate(Pm, [8]))
# a pose key on 10: point 0 pulled up 0.3
sc.frame_set(10); bps = env.live(e); bps[0].co = bps[0].co + Vector((0, 0, 0.3))
env.key_current(ctx, ob, e, force=True)
sc.frame_set(1)
D = env.layer_of(ob, e)
r = bpy.ops.bh.deformer_fit(env=e.name)
check("Fit Outline to Part runs", r == {'FINISHED'})
R = env.rest_array(e)
A = env.rel_matrix(ob, e, L); Ai = np.linalg.inv(A)
W = (Ai[:3, :3] @ R.T).T + Ai[:3, 3]                     # back in the part's own space
ell = ((W[:8, 0] - CX) / RX) ** 2 + ((W[:8, 2] - CZ) / RZ) ** 2
print("outline on the ellipse scale (1 = its edge):", np.round(ell, 2))
check("same points, same order (8 outline + 1 inner)", env.n_points(e) == 9 and env.loops_of(e) == [8])
check("every outline point sits just outside the part's edge", ell.min() > 1.0 and ell.max() < 1.45)
check("..all the way round it (left, right, top, bottom)", W[:8, 0].min() < CX - RX + 0.05 and W[:8, 0].max() > CX + RX - 0.05
      and W[:8, 2].min() < CZ - RZ + 0.05 and W[:8, 2].max() > CZ + RZ - 0.05)
check("the inner point came along, inside the part", ((W[8, 0] - CX) / RX) ** 2 + ((W[8, 2] - CZ) / RZ) ** 2 < 0.5)
P10 = env.frame_positions(env.frame_at(D, 10).drawing, 9)
check("the pose key on 10 is kept: point 0 still 0.3 above its rest place", P10 is not None and np.allclose(P10[0] - R[0], [0, 0, 0.3], atol=1e-4)
      and np.allclose(P10[1:] - R[1:], 0, atol=1e-4))
ctx.view_layer.update()
ev = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["arm"].frames[0].drawing
Pe = np.array([ev.attributes["position"].data[i].vector[:] for i in range(len(E))])
check("at rest the part isn't bent", np.abs(Pe - E).max() < 1e-3)
sc.frame_set(10); ctx.view_layer.update()
ev = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["arm"].frames[0].drawing
Pe = np.array([ev.attributes["position"].data[i].vector[:] for i in range(len(E))])
check("on 10 the key bends the part (near point 0)", np.abs(Pe - E).max() > 0.05)
print("ALL PASS" if ok else "SOME FAIL")
