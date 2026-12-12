"""12-04: Nest (close / open a Sub-Composite's room)"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); N = importlib.import_module(mod + ".nodes"); HT = importlib.import_module(mod + ".htimeline")
SH = importlib.import_module(mod + ".shell")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def lay(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([3])
    for i, p in enumerate(((x, 0, 0), (x + 0.5, 0, 0), (x, 0, 0.5))): d.attributes["position"].data[i].vector = p
    return L
for i, n in enumerate(("body", "eyeL", "eyeR", "hat")): lay(n, i)
sc.frame_set(1)
core.create_peg(ctx, ob, gp.layers["eyeL"], Vector((1, 0, 0)))
HT._st["lsel"] = {("draw", "eyeL"), ("draw", "eyeR")}; gp.layers.active = gp.layers["eyeL"]; HT._st["lsel_act"] = "eyeL"
g, k = SH.make_folder(ob); g.name = "Eyes"
t = N.tree_for(ob); N.build_tree(t)
def kinds(): return sorted((n.bl_idname, n.get("bh_folder", "") or getattr(n, "layer_name", "")) for n in t.nodes if n.bl_idname != "NodeFrame")
before = kinds()
pos = {n.layer_name: tuple(n.location_absolute) for n in t.nodes if n.bl_idname == "BH_DrawingNode"}
state = lambda: [(L.name, L.parent_group.name if L.parent_group else "", L.parent.name if L.parent else "") for L in gp.layers]
s0 = state(); npeg = len(core.all_pegs(ob))
r = bpy.ops.bh.nest(folder="Eyes", close=True)
dn = [n.layer_name for n in t.nodes if n.bl_idname == "BH_DrawingNode"]
print("after close", dn)
check("Close Nest: the eyes' nodes leave the view", r == {'FINISHED'} and "eyeL" not in dn and "eyeR" not in dn and "body" in dn)
check("..the Eyes node stays (as the nest)", any(n.get("bh_folder") == "Eyes" for n in t.nodes)
      and "nest" in [n for n in t.nodes if n.get("bh_folder") == "Eyes"][0].draw_label())
check("..the eye peg's node too", not any(n.bl_idname == "BH_PegNode" and n.peg and n.peg.name.startswith("eyeL") for n in t.nodes))
N.apply_tree(t) if hasattr(N, "apply_tree") else None
check("..the rig is untouched (parts, folders, pegs)", state() == s0 and len(core.all_pegs(ob)) == npeg)
bpy.ops.bh.nest(folder="Eyes", close=False)
check("Open Nest: everything back", kinds() == before)
print({n.layer_name: (tuple(n.location_absolute), pos[n.layer_name]) for n in t.nodes if n.bl_idname == "BH_DrawingNode"})
check("..where it was", all((tuple(n.location_absolute) == pos[n.layer_name]) for n in t.nodes if n.bl_idname == "BH_DrawingNode"))
N.apply_tree(t); check("..rig still the same", state() == s0)
print("ALL OK" if ok else "SOME FAILED")
