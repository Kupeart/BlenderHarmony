"""Sub-Composites (folders in the rig nodes) + Duplicate Sub-Composite (2026-12-01)"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); nodes = importlib.import_module(mod + ".nodes"); mk = importlib.import_module(mod + ".masks")
OPS = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x, frames=(1,)):
    L = gp.layers.new(name)
    for f in frames:
        d = L.frames.new(f).drawing; d.add_strokes([4])
        for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
        d.strokes[0].cyclic = True
    return L
order = lambda: [L.name for L in reversed(list(gp.layers))]
pg = lambda L: L.parent_group.name if L.parent_group else None
part("Head Shape", 0); part("Nose", 0.3); part("Fbrow", 0.15); part("Feye", 0.1, frames=(1, 5)); part("Fpupil", 0.2)
mk.split(ctx, ob, gp.layers["Feye"])
mk.add_mask(ob, gp.layers["Fpupil"], gp.layers["Feye"], False)
mk.place_above(gp, gp.layers["Fpupil"], gp.layers["Feye"]); mk.sync_all(ob)   # (alpha: masking never moves it - the user puts it under the lines)
head_peg = core.create_peg(ctx, ob, gp.layers["Head Shape"], Vector((0, 0, 0)))
gp.layers["Nose"].parent = head_peg
eye_peg = core.create_peg(ctx, ob, gp.layers["Feye"], Vector((0.5, 0, 0.5)))
eye_peg.parent = head_peg
for nm in ("Fpupil", "Feye · Lines", "Fbrow"): gp.layers[nm].parent = eye_peg
ctx.view_layer.update()
t = nodes.tree_for(ob); nodes.build_tree(t)
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
rows0 = [s.name for s in comp.inputs]
check("(no folders) the Composite rows are the parts, as before", "Fpupil" in rows0 and "Feye" in rows0 and not any(n.bl_idname == "BH_SubCompositeNode" for n in t.nodes))
W0 = {L.name: core.points_world(ob, L, ctx).copy() for L in gp.layers}
# --- make the folder (as Ctrl+G / the timeline would)
FN = OPS.free_folder_name(gp, "Feye")
check("a folder can't be called like a part: 'Feye' -> 'Feye group'", FN == "Feye group")
G = gp.layer_groups.new(FN)
for nm in [L.name for L in gp.layers if L.name in ("Fbrow", "Feye", "Feye · Lines", "Fpupil")]: gp.layers.move_to_layer_group(gp.layers[nm], G)   # (bottom first: same order)
nodes.build_tree(t)
sub = next((n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode"), None)
rows = [s.name for s in comp.inputs]; srows = [s.name for s in sub.inputs] if sub else []
print("main", rows, "sub", srows)
check("a folder -> a Sub-Composite node with the folder's parts as rows", sub is not None and sub.get("bh_folder") == "Feye group" and "Fpupil" in srows and "Feye" in srows)
check("..the main Composite has ONE row for the folder (fed by the Sub-Composite)", "Fpupil" not in rows and nodes.is_folder_tok(comp.inputs[0].identifier) and comp.inputs[0].links and comp.inputs[0].links[0].from_node == sub)
# --- reorder inside the Sub-Composite: Fpupil row <-> Feye row
fi = [i for i, s in enumerate(sub.inputs) if s.name == "Fbrow"][0]; ei = [i for i, s in enumerate(sub.inputs) if s.name == "Feye"][0]
a_from = sub.inputs[fi].links[0].from_socket; b_from = sub.inputs[ei].links[0].from_socket
for i in (fi, ei):
    for l in list(sub.inputs[i].links): t.links.remove(l)
t.links.new(a_from, sub.inputs[ei]); t.links.new(b_from, sub.inputs[fi])
nodes.apply_tree(t)
o = order(); print("order", o)
check("swapping rows in the Sub-Composite reorders inside the folder (brow in front)", o.index("Fbrow") < o.index("Feye · Lines") and all(pg(gp.layers[x]) == "Feye group" for x in ("Feye", "Feye · Lines", "Fpupil", "Fbrow")))
check("..the pupil (masked by the eye) stays under the eye's lines", o.index("Feye · Lines") < o.index("Fpupil") < o.index("Feye"))
# --- the folder row in the main Composite moves the folder as one
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode"); sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode")
last = len(comp.inputs) - 1
fsock = comp.inputs[0].links[0].from_socket; lsock = comp.inputs[last].links[0].from_socket
for i in (0, last):
    for l in list(comp.inputs[i].links): t.links.remove(l)
t.links.new(fsock, comp.inputs[last]); t.links.new(lsock, comp.inputs[0])
nodes.apply_tree(t)
o = order(); print("order", o)
check("folder row moved to the back: all its parts behind the others", o[-1] in ("Feye", "Fpupil", "Feye · Lines", "Fbrow") and o.index("Nose") < o.index("Fpupil") and o.index("Head Shape") < o.index("Feye"))
# --- link a part from the folder into the main Composite: it leaves the folder
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode"); sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode")
fp = next(s for s in sub.inputs if s.name == "Fbrow").links[0].from_socket
t.links.new(fp, comp.inputs[0])
nodes.apply_tree(t)
o = order(); print("order", o)
check("a folder part linked into the main Composite leaves the folder (front)", pg(gp.layers["Fbrow"]) is None and o[0] == "Fbrow")
# ..and back in
comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode"); sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode")
fp = next(s for s in comp.inputs if s.name == "Fbrow").links[0].from_socket
t.links.new(fp, sub.inputs[0])
nodes.apply_tree(t)
check("..linked into the Sub-Composite: back into the folder", pg(gp.layers["Fbrow"]) == "Feye group")
check("nothing moved on screen", all(np.allclose(core.points_world(ob, L, ctx), W0[L.name], atol=1e-4) for L in gp.layers if L.name in W0))
# --- duplicate Feye -> Beye
nf, lmap, pmap, skipped, gmap = OPS.duplicate_folder(ctx, ob, "Feye group", "Beye group", True)
print("dup", nf, lmap, pmap)
check("Duplicate 'Feye' as 'Beye': parts renamed the same way", nf == "Beye group" and lmap.get("Fbrow") == "Bbrow" and lmap.get("Fpupil") == "Bpupil" and lmap.get("Feye") == "Beye" and lmap.get("Feye · Lines") == "Beye · Lines")
check("..all in the new folder, right above the old one", all(pg(gp.layers[x]) == "Beye group" for x in ("Beye", "Bpupil", "Beye · Lines", "Bbrow")) and gp.layer_groups["Beye group"].prev_node.name == "Feye group")
check("..Line / Colour kept, the pupil masked by the NEW eye", mk.split_map(ob).get("Beye") == "Beye · Lines" and mk.masks_of(gp.layers["Bpupil"]) == [("Beye", False)])
check("..both drawings of the eye copied (frames 1, 5)", sorted(f.frame_number for f in gp.layers["Beye"].frames) == [1, 5])
ep2 = bpy.data.objects.get(pmap.get(eye_peg.name, ""))
check("..the eye's own peg is copied (child of the head peg); the head peg stays shared", ep2 is not None and ep2.parent == head_peg and core.layer_peg(gp.layers["Bpupil"]) == ep2 and head_peg.name not in pmap)
ctx.view_layer.update()
check("..the copy sits exactly on the original", all(np.allclose(core.points_world(ob, gp.layers[n], ctx), core.points_world(ob, gp.layers[o_], ctx), atol=1e-4) for o_, n in lmap.items()))
ep2.location.x += 3; ctx.view_layer.update()
check("..moving the copy's peg moves only the copy", np.allclose(core.points_world(ob, gp.layers["Fpupil"], ctx), W0["Fpupil"], atol=1e-4) and core.points_world(ob, gp.layers["Bpupil"], ctx)[:, 0].min() > 2)
nodes.build_tree(t)
subs = sorted(n.get("bh_folder") for n in t.nodes if n.bl_idname == "BH_SubCompositeNode")
check("..the tree gets a second Sub-Composite", subs == ["Beye group", "Feye group"])
# --- Shift+D on a Sub-Composite node
sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder") == "Feye group")
for n in t.nodes: n.select = False
cp = t.nodes.new("BH_SubCompositeNode"); cp["bh_folder"] = "Feye group"; cp.select = True
nodes._fix_duplicated_nodes()
check("Shift+D on a Sub-Composite: a full copy of the folder ", cp.get("bh_folder") not in ("", "Feye group") and gp.layer_groups.get(cp.get("bh_folder")) is not None and sum(1 for L in gp.layers if pg(L) == cp.get("bh_folder")) == 4)
CF = cp.get("bh_folder"); print("shift+d folder", CF)
# --- delete a Sub-Composite node: ungroup, parts stay
sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder") == CF)
names_in = [L.name for L in gp.layers if pg(L) == CF]
t.nodes.remove(sub); nodes.apply_tree(t)
check("deleting a Sub-Composite node: the folder goes, its parts stay", gp.layer_groups.get(CF) is None and all(gp.layers.get(x) is not None for x in names_in))
# --- rename the folder: same node
sub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder") == "Beye group"); nm = sub.name
gp.layer_groups["Beye group"].name = "Back Eye"; nodes.build_tree(t)
check("renaming a folder keeps its Sub-Composite node", t.nodes.get(nm) is not None and t.nodes[nm].get("bh_folder") == "Back Eye")
print("ALL OK" if ok else "SOME FAILED")
