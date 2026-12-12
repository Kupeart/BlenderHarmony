"""12-03: a one-part Switch Peg: the part itself is the first replacement, right in '<part> switches' (no extra
folder); Duplicate / New replacements are parts too; an old file with the extra folder removed heals"""
import bpy, addon_utils, importlib, json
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
part("Body", 0); part("Face", 2)
fp = core.create_peg(ctx, ob, gp.layers["Face"], Vector((2.5, 0, 0.5)))
t = nodes.tree_for(ob); nodes.build_tree(t)
r = bpy.ops.bh.make_switch(peg=fp.name)
check("Set as Switch Peg on a one-part peg: done", r == {'FINISHED'})
W = sw.switch_folder(ob, fp)
check("only ONE folder: 'Face switches'", [g.name for g in gp.layer_groups] == ["Face switches"])
check("..the part sits right in it and IS the first replacement",
      gp.layers["Face"].parent_group == W and sw.slots(ob, fp) == ["Face"])
def shown(n): 
    ctx.view_layer.update(); return not gp.layers[n].hide
f = sw.add_copy(ctx, ob, fp, "Face side")
check("Duplicate replacement: a copied part 'Face side' in the same folder, showing, the first one hidden",
      f == "Face side" and gp.layers["Face side"].parent_group == W and sw.slots(ob, fp) == ["Face", "Face side"]
      and sw.current(fp) == 1 and len(gp.layers["Face side"].frames) == 1)
dg = ctx.evaluated_depsgraph_get(); ev = ob.evaluated_get(dg).data
check("..the drivers hide the other one", ev.layers["Face"].hide and not ev.layers["Face side"].hide)
check("..the copy is on the Switch Peg", core.layer_peg(gp.layers["Face side"]) == fp)
check("..no new folder", [g.name for g in gp.layer_groups] == ["Face switches"])
e = sw.add_empty(ctx, ob, fp, "Face back")
check("New empty replacement: a part in the folder (no folder)", e == "Face back" and gp.layers["Face back"].parent_group == W
      and sw.slots(ob, fp)[-1] == "Face back" and [g.name for g in gp.layer_groups] == ["Face switches"])
sw.set_slot(ctx, ob, fp, 0)
dg = ctx.evaluated_depsgraph_get(); ev = ob.evaluated_get(dg).data
check("switch back to 0: only Face shows", not ev.layers["Face"].hide and ev.layers["Face side"].hide and ev.layers["Face back"].hide)
ok_rm = sw.remove_slot(ctx, ob, fp, 2, delete=True)
check("delete a part replacement", ok_rm and gp.layers.get("Face back") is None and sw.slots(ob, fp) == ["Face", "Face side"])
ok_rm = sw.remove_slot(ctx, ob, fp, 1, delete=False)
check("take one out: it leaves the switch folder and shows", ok_rm and gp.layers["Face side"].parent_group != W
      and not gp.layers["Face side"].hide and sw.slots(ob, fp) == ["Face"])
# old file: slots list the removed extra folder
fp["bh_slots"] = json.dumps(["Face group"])
sw.sync(ob, fp)
check("old switch whose 'Face group' folder was removed: heals to the part", sw.slots(ob, fp) == ["Face"])
# node view: a switch folder's node offers New Replacement
t = nodes.tree_for(ob); nodes.build_tree(t)
sn = next((n for n in t.nodes if n.bl_idname == "BH_SubCompositeNode" and n.get("bh_folder") == "Face switches"), None)
check("Rig Nodes: the switches node is there", sn is not None)
class Lay:
    def __init__(s): s.items = []
    def row(s, **k): return s
    def label(s, **k): s.items.append(("label", k.get("text")))
    def operator(s, op, **k):
        class O: pass
        s.items.append((op, k.get("text"))); return O()
    operator_context = ''
lay = Lay(); sn.draw_buttons(ctx, lay)
check("..its button makes a new replacement (not a folder copy)", ("bh.switch_add", "New Replacement…") in lay.items)
for n in t.nodes:
    if n.bl_idname != "NodeFrame": print("NODE", n.bl_idname, n.name, tuple(round(v) for v in n.location_absolute))
print("ALL OK" if ok else "SOME FAILED")
