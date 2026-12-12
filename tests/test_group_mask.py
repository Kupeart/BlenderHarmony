"""a Sub-Composite into a Mask node = the whole folder masked (2026-12-02)"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
part("Face", 0); part("Leye", 0.2); part("Reye", 0.6); part("Rpupil", 0.7)
mk.split(ctx, ob, gp.layers["Face"]); mk.split(ctx, ob, gp.layers["Leye"])
mk.add_mask(ob, gp.layers["Rpupil"], gp.layers["Reye"], False)
G = gp.layer_groups.new("Eyes group")
for n in ("Leye", "Leye · Lines", "Reye", "Rpupil"): gp.layers.move_to_layer_group(gp.layers[n], G)
mk.sync_all(ob)
t = nodes.tree_for(ob); nodes.build_tree(t)
sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode")
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
row = next(s_ for s_ in comp.inputs if nodes.is_folder_tok(s_.identifier))
mn = t.nodes.new("BH_MaskNode")
for l in list(row.links): t.links.remove(l)
t.links.new(sub.outputs[0], mn.inputs[0]); t.links.new(mn.outputs[0], row)
face_col = next(n for n in t.nodes if n.bl_idname == "BH_SplitNode" and n.source == "Face").outputs["Colour"]
t.links.new(face_col, mn.inputs[1])
nodes.apply_tree(t)
M = {L.name: mk.masks_of(L) for L in gp.layers}
print("masks", M)
check("Sub-Composite -> Mask, Face colour as matte: every layer in the folder is masked by the face",
      all(("Face", False) in M[n] for n in ("Leye", "Leye · Lines", "Reye")) and ("Face · Mask Area", True) in M["Rpupil"])
check("..the pupil (masked by its eye too) is inside the eye AND the face: the face comes as 'cut outside'",
      ("Face", False) not in M["Rpupil"])
check("..the pupil keeps its own mask by the eye", ("Reye", False) in M["Rpupil"])
check("..the parts outside the folder aren't", ("Face", False) not in M["Face · Lines"])
nodes.build_tree(t)
gm = [n for n in t.nodes if n.bl_idname == "BH_MaskNode" and n.get("bh_target_folder") == "Eyes group"]
pm = [n for n in t.nodes if n.bl_idname == "BH_MaskNode" and n.get("bh_target") in ("Leye", "Reye")]
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
row = next(s_ for s_ in comp.inputs if nodes.is_folder_tok(s_.identifier))
check("..ONE group Mask node (no Mask node per eye layer), feeding the folder's row", len(gm) == 1 and not pm and row.links and row.links[0].from_node == gm[0])
check("..the pupil still has its own Mask node", any(n.bl_idname == "BH_MaskNode" and n.get("bh_target") == "Rpupil" for n in t.nodes))
# a new part into the folder gets the group mask; a part taken out loses it
N = part("Lbrow", 0.2); gp.layers.move_to_layer_group(N, G); mk.sync_all(ob)
check("a part added to the folder later is masked by the face too", ("Face", False) in mk.masks_of(N))
gp.layers.move_to_layer_group(gp.layers["Reye"], None); mk.sync_all(ob)
check("..a part taken out of the folder loses the group mask", ("Face", False) not in mk.masks_of(gp.layers["Reye"]))
gp.layers.move_to_layer_group(gp.layers["Reye"], G); mk.sync_all(ob)
# order: the folder row moves as one (through the mask)
nodes.build_tree(t); nodes.apply_tree(t)
check("build + apply keeps it (stable)", all(("Face", False) in mk.masks_of(gp.layers[n]) for n in ("Leye", "Reye", "Lbrow")) and ("Face · Mask Area", True) in mk.masks_of(gp.layers["Rpupil"]))
# cut the group mask's matte: the mask goes
gm = next(n for n in t.nodes if n.bl_idname == "BH_MaskNode" and n.get("bh_target_folder") == "Eyes group")
for l in list(gm.inputs[1].links): t.links.remove(l)
nodes.apply_tree(t); mk.sync_all(ob)
check("cutting the group mask's matte: no face mask on the eyes any more", all(("Face", False) not in mk.masks_of(gp.layers[n]) for n in ("Leye", "Reye", "Rpupil")) and mk.masks_of(gp.layers["Rpupil"]) == [("Reye", False)])
print("ALL OK" if ok else "SOME FAILED")
