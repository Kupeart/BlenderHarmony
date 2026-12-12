"""Duplicate Sub-Composite, full (2026-12-01b): deformers with keys, find/replace rename, copy flipped"""
import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
env = importlib.import_module(mod + ".envelope"); OPS = importlib.import_module(mod + ".ops"); mk = importlib.import_module(mod + ".masks")
nodes = importlib.import_module(mod + ".nodes")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
def arm_layer(name, x0=0.0):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([40])
    P = np.zeros((40, 3), np.float32); P[:20, 0] = np.linspace(x0, x0 + 2, 20); P[:20, 2] = 0.15; P[20:, 0] = np.linspace(x0 + 2, x0, 20); P[20:, 2] = -0.15
    d.attributes["position"].data.foreach_set("vector", P.ravel()); return L
def raw(L, f=1):
    d = next(x for x in L.frames if x.frame_number == f).drawing
    P = np.zeros((len(d.attributes["position"].data), 3), np.float32); d.attributes["position"].data.foreach_get("vector", P.ravel()); return P
def ev(L):
    ob.data.update_tag(); ctx.view_layer.update(); return core.points_world(ob, L, ctx).copy()
sc.frame_set(1)
A = arm_layer("front arm", 1.0); B = arm_layer("front hand", 3.0)
pe = core.create_peg(ctx, ob, A, Vector((1, 0, 0))); core.attach_layer_to_peg(ctx, ob, B, pe)
G = gp.layer_groups.new("front limb"); gp.layers.move_to_layer_group(A, G); gp.layers.move_to_layer_group(B, G)
# a Puppet deformer on the arm, with a second key
gp.layers.active = A; A.select = False; B.select = False
bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'PUPPET'
s = H._Session(ctx, ob); H._st["ses"] = s
uv = s.parts[0][2]; lo, hi = uv.min(0), uv.max(0); mid = np.array([hi[0], (lo[1] + hi[1]) / 2])
s.pins = [[lo.copy(), lo.copy()], [mid.copy(), mid + np.array([0, 1.0])]]; s.update(ctx)
bpy.ops.object.mode_set(mode='OBJECT')
e = H.make_deformer(ctx, s); H._st["ses"] = None
sc.frame_set(10); pts = env.live(e); pts[env.handles(e)[1]].co.z -= 1.0; env.follow_handles(e); env.key_current(ctx, ob, e, force=True)
sc.frame_set(1)
check("(setup) the arm has a Puppet deformer with keys 1 and 10", env.drive_kind(e) == 'PUPPET' and sorted(f.frame_number for f in env.layer_of(ob, e).frames)[:2] == [1, 10])
WA1 = ev(A); sc.frame_set(10); WA10 = ev(A); sc.frame_set(1)
nf, lmap, pmap, skipped, gmap = OPS.duplicate_folder(ctx, ob, "front limb", "back limb", True, "front", "back", False)
print("dup", nf, lmap, pmap, skipped)
check("Replace 'front' with 'back': every name changed", nf == "back limb" and lmap == {"front arm": "back arm", "front hand": "back hand"})
e2 = env.envelope_of(ob, gp.layers["back arm"])
check("..the deformer is copied too (Puppet, same pins)", e2 is not None and e2 != e and env.drive_kind(e2) == 'PUPPET' and list(env.handles(e2)) == list(env.handles(e)) and skipped == 0)
check("..with its keys (1 and 10)", e2 is not None and sorted(f.frame_number for f in env.layer_of(ob, e2).frames)[:2] == [1, 10])
BA1 = ev(gp.layers["back arm"]); sc.frame_set(10); BA10 = ev(gp.layers["back arm"]); sc.frame_set(1)
check("..the copy bends exactly like the original on both keys", np.allclose(BA1, WA1, atol=2e-3) and np.allclose(BA10, WA10, atol=2e-3))
check("..the copy's deformer layer is in the copy's folder", env.layer_of(ob, e2).parent_group is not None and env.layer_of(ob, e2).parent_group.name == "back limb")
# moving the copy's peg moves only the copy
p2 = bpy.data.objects[pmap[pe.name]]; p2.location.z += 2; ctx.view_layer.update()
check("..its peg moves the copy (bent) and not the original", np.allclose(ev(A), WA1, atol=1e-3) and ev(gp.layers["back arm"])[:, 2].mean() > WA1[:, 2].mean() + 1.5)
p2.location.z -= 2; ctx.view_layer.update()
# flipped (with an animated peg rotation)
sc.frame_set(1); pe.rotation_euler.y = 0.0; pe.keyframe_insert("rotation_euler", frame=1)
pe.rotation_euler.y = 0.6; pe.keyframe_insert("rotation_euler", frame=20); sc.frame_set(1)
nf2, lmap2, pmap2, sk2, _g = OPS.duplicate_folder(ctx, ob, "front limb", "front limb R", True, "front", "right", True)
FA = ev(gp.layers["right arm"]); FH = ev(gp.layers["right hand"]); WA = ev(A); WH = ev(B)
cx = (min(WA[:, 0].min(), WH[:, 0].min()) + max(WA[:, 0].max(), WH[:, 0].max())) / 2
mir = lambda P: np.c_[2 * cx - P[:, 0], P[:, 1], P[:, 2]]
print("DBG pegs", [(p.name, tuple(round(v,3) for v in p.location), round(p.rotation_euler.y,3), tuple(round(v,2) for v in p.scale), p.parent.name if p.parent else None) for p in core.all_pegs(ob)])
print("DBG right arm layer", gp.layers["right arm"].parent.name, tuple(gp.layers["right arm"].translation), tuple(gp.layers["right arm"].scale))
print("flip", nf2, lmap2, "cx", cx, FA[:, 0].min(), FA[:, 0].max(), WA[:, 0].min(), WA[:, 0].max())
check("Copy flipped: mirrored left <-> right around the copy's middle", np.allclose(np.sort(FA[:, 0]), np.sort(mir(WA)[:, 0]), atol=2e-3) and np.allclose(np.sort(FH[:, 0]), np.sort(mir(WH)[:, 0]), atol=2e-3))
sc.frame_set(10)
FA10 = ev(gp.layers["right arm"]); WA10b = ev(A)
check("..and its deformer animation is mirrored too (frame 10)", np.allclose(np.sort(FA10[:, 0]), np.sort(mir(WA10b)[:, 0]), atol=3e-3) and np.allclose(np.sort(FA10[:, 2]), np.sort(WA10b[:, 2]), atol=3e-3))
sc.frame_set(20)
FA20 = ev(gp.layers["right arm"]); WA20 = ev(A)
check("..an animated peg turn is mirrored too (frame 20: the copy turns the other way)", np.allclose(np.sort(FA20[:, 0]), np.sort(mir(WA20)[:, 0]), atol=3e-3) and np.allclose(np.sort(FA20[:, 2]), np.sort(WA20[:, 2]), atol=3e-3))
check("..and no peg has a negative scale (the drawings themselves are mirrored)", all(min(p.scale) > 0 for p in core.all_pegs(ob)))
sc.frame_set(1)
t = nodes.tree_for(ob); nodes.build_tree(t)
check("the tree has three Sub-Composites", sorted(n.get("bh_folder") for n in t.nodes if n.bl_idname == "BH_SubCompositeNode") == ["back limb", "front limb", "front limb R"])
print("ALL OK" if ok else "SOME FAILED")
