"""only the showing replacement has nodes (2026-12-02 night): hidden ones are rows, never deleted, places kept"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
sw = importlib.import_module(mod + ".switch")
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
part("Body", 0); part("Head", 0.2); part("Eye", 0.3); part("Pupil", 0.35)
mk.split(ctx, ob, gp.layers["Head"]); mk.add_mask(ob, gp.layers["Pupil"], gp.layers["Eye"], False)
hp = core.create_peg(ctx, ob, gp.layers["Head"], Vector((0.5, 0, 0)))
for n in ("Eye", "Pupil"): core.attach_layer_to_peg(ctx, ob, gp.layers[n], hp)
G = gp.layer_groups.new("Front")
for n in ("Head", "Head · Lines", "Eye", "Pupil"): gp.layers.move_to_layer_group(gp.layers[n], G)
mk.sync_all(ob)
P, W = sw.make_switch(ctx, ob, "Front")
sw.add_copy(ctx, ob, P, "Side")                 # now showing: Side
mk.sync_all(ob)
snap = lambda: repr(([(L.name, L.parent.name if L.parent else "", L.parent_group.name if L.parent_group else "", tuple(mk.masks_of(L))) for L in gp.layers],
                     sorted(mk.split_map(ob).items()), sorted(g.name for g in gp.layer_groups), sorted(p.name for p in core.all_pegs(ob))))
S0 = snap()
t = nodes.tree_for(ob); nodes.build_tree(t)
dn = lambda: sorted(n.layer_name for n in t.nodes if n.bl_idname == "BH_DrawingNode")
print("nodes", dn())
check("only the showing replacement (Side) has drawing nodes", "Head" not in dn() and any(x.startswith("Head") and x != "Head" for x in dn()))
wsub = next(n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder") == W)
rows = [(s_.name, bool(s_.links)) for s_ in wsub.inputs]
print("switch rows", rows)
check("..the hidden one (Front) is a row in the switch's node, marked hidden, not linked", ("Front (hidden)", False) in rows)
nodes.apply_tree(t)
check("applying the tree with a replacement hidden changes NOTHING (no part, peg, mask or Line/Colour lost)", snap() == S0)
# move a node of Side, switch to Front, then back: Side's node comes back where it was
side_head = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name.startswith("Head") and n.layer_name != "Head")
side_head.location_absolute = (1234, -567); name_sh = side_head.layer_name
sw.set_slot(ctx, ob, P, 0, key=False); nodes.build_tree(t)
check("switch to Front: Front's nodes appear, Side's go", "Head" in dn() and name_sh not in dn())
nodes.apply_tree(t)
check("..and applying changes nothing", snap() == S0)
sw.set_slot(ctx, ob, P, 1, key=False); nodes.build_tree(t)
back = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == name_sh)
check("back to Side: its node is where you left it", tuple(round(v) for v in back.location_absolute) == (1234, -567))
t["bh_show_all"] = True; nodes.build_tree(t)
check("Show All Replacements: every replacement's nodes", "Head" in dn() and name_sh in dn())
nodes.apply_tree(t)
check("..still nothing changed", snap() == S0)
print("ALL OK" if ok else "SOME FAILED")
