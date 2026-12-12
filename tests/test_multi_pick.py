"""12-04: Folder / Peg with several layers picked in the timeline"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); HT = importlib.import_module(mod + ".htimeline")
SH = importlib.import_module(mod + ".shell"); OPS = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def lay(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([3])
    for i, p in enumerate(((x, 0, 0), (x + 0.5, 0, 0), (x, 0, 0.5))): d.attributes["position"].data[i].vector = p
    return L
for i, n in enumerate(("body", "arm", "eyeL", "eyeR", "hat")): lay(n, i)
sc.frame_set(1)
def root(): return [n.name for n in gp.root_nodes]
def pick(*names):
    HT._st["lsel"] = {("draw", n) for n in names}; gp.layers.active = gp.layers[names[0]]; HT._st["lsel_act"] = names[0]
pick("eyeL", "eyeR")
check("picked_nodes: both eyes, top first", [x.name for x in HT.picked_nodes(ob)] == ["eyeR", "eyeL"])
g, k = SH.make_folder(ob)
check("Folder with 2 eyes picked: both go in, order kept", k == 2 and [c.name for c in g.children] == ["eyeL", "eyeR"])
print("ROOT", root()); check("..the folder sits where they were (between arm and hat)", root() == ["body", "arm", g.name, "hat"])
# stale pick: a part picked later -> only that one
HT._st["lsel"] = {("draw", "body"), ("draw", "arm")}; HT._st["lsel_act"] = "body"; gp.layers.active = gp.layers["hat"]
check("a stale pick: only the active layer", [x.name for x in HT.picked_nodes(ob)] == ["hat"])
# folder + layer picked
HT._st["lsel"] = {("folder", g.name), ("draw", "hat")}; gp.layers.active = gp.layers["hat"]; HT._st["lsel_act"] = "hat"
g2, k2 = SH.make_folder(ob)
print("ROOT2", root(), [c.name for c in g2.children], k2); check("a folder + a layer picked: both into a new folder", k2 == 2 and [c.name for c in g2.children] == [g.name, "hat"] and root() == ["body", "arm", g2.name])
# Peg for many: loose parts
P = OPS._peg_for_many(ctx, ob, [gp.layers["eyeL"], gp.layers["eyeR"]], Vector((3.5, 0, 0)))
check("Peg with 2 loose parts picked: one shared peg", core.layer_peg(gp.layers["eyeL"]) == P == core.layer_peg(gp.layers["eyeR"]))
W0 = core.points_world(ob, gp.layers["eyeL"], ctx).copy()
check("..drawings did not move", np.allclose(W0, [[2, 0, 0], [2.5, 0, 0], [2, 0, 0.5]], atol=1e-5))
# parts with own pegs: a new peg above them
pa = core.create_peg(ctx, ob, gp.layers["arm"], Vector((1, 0, 0))); pb = core.create_peg(ctx, ob, gp.layers["body"], Vector((0, 0, 0)))
Q = OPS._peg_for_many(ctx, ob, [gp.layers["arm"], gp.layers["body"]], Vector((0.5, 0, 0)))
check("Peg with parts that have pegs: their pegs hang on the new peg (parts keep their own)",
      core.layer_peg(gp.layers["arm"]) == pa and core.layer_peg(gp.layers["body"]) == pb and pa.parent == Q and pb.parent == Q and Q.name in bpy.data.objects)
Q.location.x += 1.0; ctx.view_layer.update()
check("..moving the new peg moves both parts", abs(core.points_world(ob, gp.layers["arm"], ctx)[0][0] - 2.0) < 1e-4 and abs(core.points_world(ob, gp.layers["body"], ctx)[0][0] - 1.0) < 1e-4)
check("..the new peg is a rig peg", Q in core.all_pegs(ob))
print("ALL OK" if ok else "SOME FAILED")
OPS2 = OPS
grp = gp.layer_groups.new("Legs")
for n in ("l1", "l2"):
    L = lay(n, 7); gp.layers.move_to_layer_group(L, grp)
check("a picked folder's parts are found for Peg", sorted(L.name for L in OPS._layers_in(ob, grp)) == ["l1", "l2"])
print("ALL OK" if ok else "SOME FAILED")
