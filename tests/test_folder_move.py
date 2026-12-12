"""alpha stage 4: the USER's rig (copy of session3). Picking a whole folder picks its ONE top peg (made when the
folder has several); moving it moves every drawing inside WITH its pegs and deformers, nothing outside.
Flip (Mirror) of a folder mirrors its pegs too."""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ops = importlib.import_module(mod + ".ops"); env = importlib.import_module(mod + ".envelope")
core = importlib.import_module(mod + ".core"); rd = importlib.import_module(mod + ".rig_doctor")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; gp = ob.data; ctx.scene.bh_character = ob; gp.layers["BPupil"].hide = False
def pts(name):
    ob.data.update_tag(); ctx.view_layer.update()
    L = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers[name]
    d = L.current_frame().drawing
    X = np.zeros(len(d.attributes["position"].data) * 3, np.float32); d.attributes["position"].data.foreach_get("vector", X)
    M = np.array(core.layer_world_matrix(ob, ob.data.layers[name]))
    X = X.reshape(-1, 3); return (M[:3, :3] @ X.T).T + M[:3, 3]
inside = ["Mouth", "Beye", "BPupil", "BBrow", "Feye", "FPupil", "FBrow"]
before = {n: pts(n) for n in inside + ["HeadShape", "Nose"]}
# one folder with one private top peg: Feye-G -> its own peg Feye (no new peg)
P1 = ops.folder_top_peg(ctx, ob, "Feye-G")
check("Feye-G: its own top peg 'Feye' (no new peg made)", P1 is not None and P1.name == "Feye")
n_pegs = len(core.all_pegs(ob))
P = ops.folder_top_peg(ctx, ob, "Eyes")
print("Eyes top peg:", P and P.name, "parent", P and P.parent and P.parent.name)
check("Eyes (3 top pegs): one folder peg made, on the head", P is not None and P.get("bh_folder_peg") == "Eyes" and P.parent and P.parent.name == "Head")
check("..asking again gives the same peg", ops.folder_top_peg(ctx, ob, "Eyes") == P and len(core.all_pegs(ob)) == n_pegs + 1)
mid = {n: pts(n) for n in before}
check("making the folder peg moves nothing", max(float(np.abs(mid[n] - before[n]).max()) for n in before) < 1e-5)
P.location.x += 0.3; ctx.view_layer.update()
after = {n: pts(n) for n in before}
d_in = [float(np.abs(after[n][:, 0] - before[n][:, 0] - 0.3).max()) for n in inside]
print("inside, off from +0.3:", np.round(d_in, 5))
check("moving it moves EVERY drawing inside by the same amount (deformed parts too)", max(d_in) < 1e-3)
check("..nothing outside moves", max(float(np.abs(after[n] - before[n]).max()) for n in ("HeadShape", "Nose")) < 1e-6)
E = {e.name: e for e in env.envelopes(ob)}
check("..the deformers' objects went along (they hang on the moved pegs)",
      all(e.parent is not None and (e.parent == P or P in [q for q in [e.parent.parent, e.parent.parent and e.parent.parent.parent] if q]) for n, e in E.items() if n != "Deformer · Envelope 4"))
check("Rig Doctor: healthy", not [f for f in rd.check(ob, fix=False) if f[0] != 'NOTE'])
# Flip of a folder: its pegs are mirrored too
P.location.x -= 0.3; ctx.view_layer.update()
pv0 = bpy.data.objects["Fpupil"].matrix_world.translation.x
xs = np.concatenate([pts(n)[:, 0] for n in ("Feye", "FPupil", "FBrow")]); cx = (xs.min() + xs.max()) / 2
ops.flip_folder(ctx, ob, "Feye-G"); ctx.view_layer.update()
pv1 = bpy.data.objects["Fpupil"].matrix_world.translation.x
print("pupil peg x", round(pv0, 4), "->", round(pv1, 4), " mirror line", round(cx, 4))
check("Flip: the pupil's peg is mirrored with its drawing", abs((pv0 + pv1) / 2 - cx) < 2e-3)
print("ALL OK" if ok else "SOME FAILED")
