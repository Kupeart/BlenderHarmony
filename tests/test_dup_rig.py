"""alpha stage 3: Duplicate a complex sub-rig of the USER (copy of session3): the Feye-G folder (eye, pupil with a
mask, lines, brow, 2 Envelopes on the eye's peg). The copy must be whole and on its own: its own pegs, deformers
bending the copied parts, masks by copied mattes; moving the copy never moves the original."""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ops = importlib.import_module(mod + ".ops"); env = importlib.import_module(mod + ".envelope")
masks = importlib.import_module(mod + ".masks"); core = importlib.import_module(mod + ".core")
rd = importlib.import_module(mod + ".rig_doctor")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; gp = ob.data; ctx.scene.bh_character = ob
def pts(name):
    ob.data.update_tag(); ctx.view_layer.update()
    d = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers[name].current_frame().drawing
    X = np.zeros(len(d.attributes["position"].data) * 3, np.float32); d.attributes["position"].data.foreach_get("vector", X)
    M = np.array(core.layer_world_matrix(ob, ob.data.layers[name]))
    X = X.reshape(-1, 3); return (M[:3, :3] @ X.T).T + M[:3, 3]
orig = {n: pts(n) for n in ("Feye", "FPupil", "FBrow")}
new_f, lmap, pmap, skipped, gmap = ops.duplicate_folder(ctx, ob, "Feye-G", "Geye-G", True, "F", "G", False)
print("lmap", lmap); print("pmap", pmap, "skipped", skipped)
check("every part copied", all(n in lmap for n in ("Feye", "FPupil", "Feye · Lines", "FBrow")))
check("the eye's own pegs copied (Feye, Fpupil)", "Feye" in pmap and "Fpupil" in pmap)
check("no deformer skipped", skipped == 0)
E = env.envelopes(ob)
copies = [e for e in E if any(t in lmap.values() for t in env.env_layers(e))]
print("copied deformers", [(e.name, env.env_layers(e), e.parent and e.parent.name) for e in copies])
check("both Envelopes copied, bending the COPIES", len(copies) == 2 and all(all(t in lmap.values() for t in env.env_layers(e)) for e in copies))
check("..hanging on the copied peg", all(e.parent is not None and e.parent.name in pmap.values() for e in copies))
check("the pupil copy is masked by the eye copy", (lmap["Feye"], False) in masks.masks_of(gp.layers[lmap["FPupil"]]))
found = [f for f in rd.check(ob, fix=False) if f[0] != 'NOTE']
check("Rig Doctor: the rig is healthy after the copy", not found); print(found)
# move the copy's top peg: the original stays
P2 = bpy.data.objects[pmap["Feye"]]; P2.location.x += 0.5; ctx.view_layer.update()
moved_o = max(float(np.abs(pts(n) - orig[n]).max()) for n in orig)
moved_c = float(np.abs(pts(lmap["Feye"]) - orig["Feye"]).max())
print("original moved", moved_o, "copy moved", moved_c)
check("moving the copy's peg leaves the original where it is", moved_o < 1e-4)
check("..and moves the copy (with its deformers)", moved_c > 0.4)
# the whole Eyes folder (masked by the head as a folder, nested folders, a Puppet)
new2, lm2, pm2, sk2, gm2 = ops.duplicate_folder(ctx, ob, "Eyes", "Eyes2", True, "", "", False)
fm = masks.folder_masks(ob)
check("folder copy: the folder's mask is copied as a FOLDER mask", fm.get("Eyes2") == [("HeadShape", False)])
check("..its parts don't get it as their own mask (no node clutter)", all(("HeadShape", False) not in masks.own_masks(ob, gp.layers[n]) for n in lm2.values()))
check("..a Puppet deformer copied too", any(env.drive_kind(e) == 'PUPPET' and any(t in lm2.values() for t in env.env_layers(e)) for e in env.envelopes(ob)))
check("..Rig Doctor: healthy", not [f for f in rd.check(ob, fix=False) if f[0] != 'NOTE'])
# one part (Shift+D in the nodes): FPupil (masked by the eye, own peg) and Feye (split, an Envelope on it)
N = ops.duplicate_part(ctx, ob, gp.layers["FPupil"])
check("part copy: masked like the original", masks.own_masks(ob, N) == masks.own_masks(ob, gp.layers["FPupil"]))
N2 = ops.duplicate_part(ctx, ob, gp.layers["Feye"])
check("part copy of a deformed part: its own deformer", any(N2.name in env.env_layers(e) for e in env.envelopes(ob)))
check("..and its Lines twin", N2.name in masks.split_map(ob))
check("..Rig Doctor: healthy", not [f for f in rd.check(ob, fix=False) if f[0] != 'NOTE'])
print("ALL OK" if ok else "SOME FAILED")
