"""round 2 (12-05 night), the USER's rig (copy of s3auto / session3): Duplicate with Mirror of the Feye-G folder.
Keeps the parts' order (pupil between colour and lines), mirrors every peg's pivot (a peg on a copied peg too:
Blender 5.2 resets the parent inverse when .parent is set), mirrors the drawings, names the folder so the
parts keep clean names (no 'Beye.001'); the node tree round trip keeps the order."""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ops = importlib.import_module(mod + ".ops"); core = importlib.import_module(mod + ".core")
nodes = importlib.import_module(mod + ".nodes"); masks = importlib.import_module(mod + ".masks")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; gp = ob.data; ctx.scene.bh_character = ob
env = importlib.import_module(mod + ".envelope")
env.sync_all(ob)                 # (background: the deformers are baked by the timer in the app)
def order(g):
    return [L.name for L in gp.layers if L.parent_group and L.parent_group.name == g and L.name not in core.deformer_layer_names(ob)]
def pts(name):
    ob.data.update_tag(); ctx.view_layer.update()
    L = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers[name]
    d = L.current_frame().drawing
    X = np.zeros(len(d.attributes["position"].data) * 3, np.float32); d.attributes["position"].data.foreach_get("vector", X)
    M = np.array(ob.matrix_world @ core.layer_world_matrix(ob, ob.data.layers[name])) if False else np.array(core.layer_world_matrix(ob, ob.data.layers[name]))
    X = X.reshape(-1, 3); return (M[:3, :3] @ X.T).T + M[:3, 3]
src = order("Feye-G")
before = {n: pts(n) for n in src}
ctx.view_layer.update(); allp = np.concatenate([np.array(core.points_world(ob, gp.layers[n], ctx)) for n in src if len(core.points_world(ob, gp.layers[n], ctx))]); cx = (allp[:, 0].min() + allp[:, 0].max()) / 2
pw = {p.name: p.matrix_world.translation.copy() for p in core.all_pegs(ob)}
ng, lmap, pmap, sk, gm = ops.duplicate_folder(ctx, ob, "Feye-G", "Ceye", find="F", replace="C", flip=True)
masks.sync_all(ob); env.sync_all(ob); ctx.view_layer.update()
print("folder", ng, "order", order(ng), "src", src)
check("the folder steps aside for the part's name (Ceye-G), parts keep clean names", ng == "Ceye-G" and "Ceye" in lmap.values())
check("same order as the original (pupil between colour and lines)", order(ng) == [lmap[n] for n in src])
for o, n in pmap.items():
    a, b = pw[o], bpy.data.objects[n].matrix_world.translation
    print("peg", o, tuple(np.round(a, 3)), "->", n, tuple(np.round(b, 3)))
    check(f"peg {n}: pivot mirrored (x = 2cx - x, same height)", abs(b.x - (2 * cx - a.x)) < 2e-3 and abs(b.z - a.z) < 1e-4)
for o in src:
    A = before[o].copy(); A[:, 0] = 2 * cx - A[:, 0]; B = pts(lmap[o])
    lo = np.abs(A.min(0) - B.min(0)).max(); hi = np.abs(A.max(0) - B.max(0)).max()
    check(f"drawing {lmap[o]}: mirror of {o} (box off {max(lo, hi):.4f})", max(lo, hi) < 2e-3)
t = nodes.tree_for(ob, create=True)
for i in range(3):
    nodes.build_tree(t); t["bh_link_sig"] = "x"; nodes.apply_tree(t)
check("rebuilding + applying the rig nodes 3x keeps the order", order(ng) == [lmap[n] for n in src] and order("Feye-G") == src)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
