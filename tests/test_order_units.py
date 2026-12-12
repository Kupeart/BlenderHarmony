"""12-03: ▲▼ move past one VISIBLE part (helpers / colour-mask-lines blocks move as one); the timeline drop
above / below a folder; Warp / Puppet / Temp Rig bend whole parts unless 'Only Selected Points'"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks")
HT = importlib.import_module(mod + ".htimeline"); H = importlib.import_module(mod + ".harmony_tools")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(n):
    L = gp.layers.new(n); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    return L
part("Head"); part("Eye"); part("Hair")
mk.split(ctx, ob, gp.layers["Head"]); mk.add_mask(ob, gp.layers["Eye"], gp.layers["Head"], False)
mk.place_above(gp, gp.layers["Eye"], gp.layers["Head"]); mk.sync_all(ob)   # (alpha: masking never moves it - the user puts it under the lines)
st = lambda: [L.name for L in reversed(gp.layers)]
print("start", st())
bpy.ops.bh.layer_order(layer="Hair", direction='DOWN'); mk.sync_all(ob)
check("Hair ▼ once: under the whole head (colour, eye, lines), the eye still on the head",
      st() == ["Head · Lines", "Eye", "Head", "Hair"])
bpy.ops.bh.layer_order(layer="Hair", direction='UP'); mk.sync_all(ob)
check("Hair ▲: back on top of the head block", st() == ["Hair", "Head · Lines", "Eye", "Head"])
# timeline: a layer dropped BELOW a folder (out of it)
G = gp.layer_groups.new("Folder"); gp.layers.move_to_layer_group(gp.layers["Hair"], G)
HT.place_below(gp, gp.layers["Hair"], G)
check("timeline drop below a folder: the layer leaves it and sits under it",
      gp.layers["Hair"].parent_group is None and HT._siblings(gp, None).index(gp.layers["Hair"]) == HT._siblings(gp, None).index(G) - 1)
HT.place_above(gp, gp.layers["Hair"], G)
check("..and above it", HT._siblings(gp, None).index(gp.layers["Hair"]) == HT._siblings(gp, None).index(G) + 1)
# Puppet on a part with 1 point selected
L = gp.layers["Hair"]; gp.layers.active = L; sc.frame_set(1)
bpy.ops.object.mode_set(mode='EDIT')
d = L.current_frame().drawing
a = d.attributes.get(".selection") or d.attributes.new(".selection", 'BOOLEAN', 'POINT')
a.data.foreach_set("value", [True, False, False, False])
for other in gp.layers:
    if other != L:
        dd = other.current_frame().drawing; aa = dd.attributes.get(".selection") or dd.attributes.new(".selection", 'BOOLEAN', 'POINT')
        aa.data.foreach_set("value", [False] * len(aa.data))
sc.bh_st_mode = 'PUPPET'; sc.bh_st_sel_only = False
pts = H._st_points(ctx, ob)
check("Puppet, 1 point picked: the WHOLE part bends", [(x.name, len(i)) for x, i in pts] == [("Hair", 4)])
sc.bh_st_sel_only = True
pts = H._st_points(ctx, ob)
check("..Only Selected Points on: just that point", [(x.name, len(i)) for x, i in pts] == [("Hair", 1)])
sc.bh_st_mode = 'TRANSFORM'; sc.bh_st_sel_only = False
check("Transform still works on the selection", [(x.name, len(i)) for x, i in H._st_points(ctx, ob)] == [("Hair", 1)])
bpy.ops.object.mode_set(mode='OBJECT')
print("ALL OK" if ok else "SOME FAILED")
