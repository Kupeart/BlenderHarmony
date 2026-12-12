"""12-04: Auto-Patch"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); M = importlib.import_module(mod + ".masks"); N = importlib.import_module(mod + ".nodes")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def lay(name, x):
    L = gp.layers.new(name)
    for f in (1, 5):
        d = L.frames.new(f).drawing; d.add_strokes([3])
        for i, p in enumerate(((x, 0, 0), (x + 0.5, 0, 0), (x, 0, 0.5))): d.attributes["position"].data[i].vector = p
    return L
upper = lay("upper", 0); fore = lay("fore", 0.4); lay("head", 2)
sc.frame_set(1)
M.split(ctx, ob, fore)
peg = core.create_peg(ctx, ob, upper, Vector((0, 0, 0)))
t = N.tree_for(ob)
r = bpy.ops.bh.patch_add('EXEC_DEFAULT', back="upper", front="fore")
names = [L.name for L in gp.layers]; print(names)
check("Auto-Patch made: 'upper · Patch'", r == {'FINISHED'} and "upper · Patch" in names)
check("..right above fore's lines", names.index("upper · Patch") == names.index("fore · Lines") + 1)
P = gp.layers["upper · Patch"]
check("..all of upper's drawings (frames 1, 5)", sorted(f.frame_number for f in P.frames) == [1, 5])
check("..on upper's peg", P.parent == upper.parent and P.parent is not None)
check("..colour only (an opacity modifier hides its lines)", any(getattr(m, "tree_node_filter", "") == P.name for m in ob.modifiers))
check("..not a part (no row, no drawing node)", P.name in core.aux_layer_names(ob)
      and not any(n.bl_idname == "BH_DrawingNode" and n.layer_name == P.name for n in t.nodes))
pn = [n for n in t.nodes if n.bl_idname == "BH_PatchNode"]
dn = [n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "upper"][0]
check("..a Patch node, next to upper's drawing", len(pn) == 1 and (pn[0].location_absolute - dn.location_absolute).length < 400)
# edit upper -> patch follows
upper.frames[0].drawing.attributes["position"].data[0].vector = (0.1, 0, 0.1)
M.sync_all(ob)
check("editing upper: the patch follows", abs(P.frames[0].drawing.attributes["position"].data[0].vector.x - 0.1) < 1e-6)
# reorder: the layer list shuffled -> back above fore's lines on sync
gp.layers.move(P, 'DOWN'); gp.layers.move(P, 'DOWN'); M.sync_all(ob)
names = [L.name for L in gp.layers]
check("..stays right above fore's lines after a reorder", names.index("upper · Patch") == names.index("fore · Lines") + 1)
# mask on upper copied
M.add_mask(ob, upper, gp.layers["head"], False); M.sync_all(ob)
check("..carries upper's masks", M.masks_of(P) == M.masks_of(upper))
M.rename_layer(ob, fore, "forearm")
check("rename the front part: the patch keeps going", M.patch_map(ob).get("upper", {}).get("over") == "forearm")
r = bpy.ops.bh.patch_remove("EXEC_DEFAULT", back="upper"); print("RM", r, [L.name for L in gp.layers], [n.bl_idname for n in t.nodes if "Patch" in n.bl_idname], [m.name for m in ob.modifiers])
check("Remove: the layer, modifier and node go", "upper · Patch" not in [L.name for L in gp.layers]
      and not any(n.bl_idname == "BH_PatchNode" for n in t.nodes)
      and not any(getattr(m, "tree_node_filter", "") == "upper · Patch" for m in ob.modifiers))
bpy.ops.bh.patch_add('EXEC_DEFAULT', back="upper", front="forearm")
gp.layers.remove(gp.layers["forearm"]); M.sync_all(ob)
check("front part deleted: its patch goes too", not any(L.name.startswith("upper · Patch") for L in gp.layers))
print("ALL OK" if ok else "SOME FAILED")
