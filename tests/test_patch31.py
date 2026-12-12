import bpy, addon_utils, importlib, numpy as np, math
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); mk=importlib.import_module(mod+".masks"); dp=importlib.import_module(mod+".depth"); ops=importlib.import_module(mod+".ops")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
def part(name, x, y=0.0):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x,0),(x+1,0),(x+1,1),(x,1))): d.attributes["position"].data[i].vector=(p[0],y,p[1])
    d.strokes[0].cyclic=True; return L
for nm in ("Head","Neck","Fills","mouth","Nose"): part(nm, 0)
gp.layers.active=gp.layers["Head"]
names=lambda: [L.name for L in gp.layers]
mk.split(ctx, ob, gp.layers["Head"])
print(names())
check("Split: the lines row sits right above its colour", names().index("Head · Lines")==names().index("Head")+1)
gp.layers.move_top(gp.layers["Head"]); mk.sync_all(ob)
check("..and stays next to it when the part is moved in the list", names().index("Head · Lines")==names().index("Head")+1)
# 3D order = order by depth
gp.layers["Neck"].translation=(0,0.3,0)        # Neck pushed back
gp.layers["Nose"].translation=(0,-0.3,0)       # Nose pulled forward
bpy.ops.bh.toggle_depth()
n=names(); print(n)
check("3D Order: drawn by the list (clean lines, exact masks)", gp.stroke_depth_order=='2D')
check("3D Order: the back part goes to the bottom, the front part to the top", n[0]=="Neck" and n[-1]=="Nose")
check("..the lines twin still right above its colour", n.index("Head · Lines")==n.index("Head")+1)
gp.layers["Neck"].translation=(0,-0.6,0); dp.sort_layers(ob)
check("..moving a part forward in depth brings it on top", names()[-1]=="Neck")
gp.layers.active=gp.layers["Fills"]; before=dp.depths(ob)["Fills"]
bpy.ops.bh.shape_order(direction='UP')
check("PgUp in 3D Order moves the part forward in depth", dp.depths(ob)["Fills"]<before and names().index("Fills")>names().index("mouth"))
# auto lock with two selected layers
bpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')
for L in gp.layers: L.select=False
gp.layers.active=gp.layers["mouth"]; gp.layers["Fills"].select=True; gp.layers["mouth"].select=True
ops.apply_autolock(ctx, ob)
locks={L.name:L.lock for L in gp.layers}; print(locks)
check("Auto Lock: both selected parts are unlocked, the rest locked", not locks["mouth"] and not locks["Fills"] and locks["Neck"] and locks["Head · Lines"])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
# a new Cutter in the nodes: its matte becomes a matte only (invisible, off the Composite)
nodes=importlib.import_module(mod+".nodes")
bpy.ops.object.mode_set(mode='OBJECT')
t=nodes.tree_for(ob); nodes.build_tree(t)
c=t.nodes.new("BH_CutterNode"); dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
t.links.new(dn["Neck"].outputs[0], c.inputs[0]); nodes.apply_tree(t)
c=next(n for n in t.nodes if n.bl_idname=="BH_CutterNode"); dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
t.links.new(dn["mouth"].outputs[0], c.inputs[1]); nodes.apply_tree(t)
check("Cutter in the nodes: its matte turns invisible by itself (a hole, not the mouth drawn on top)", "mouth" in mk.matte_only(ob) and gp.layers["mouth"].opacity<0.01 and mk.masks_of(gp.layers["Neck"])==[("mouth",True)])
# Mask keeps its matte visible
m=t.nodes.new("BH_MaskNode"); dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
t.links.new(dn["Nose"].outputs[0], m.inputs[0]); nodes.apply_tree(t)
m=next(n for n in t.nodes if n.bl_idname=="BH_MaskNode"); dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
t.links.new(dn["Fills"].outputs[0], m.inputs[1]); nodes.apply_tree(t)
check("Mask in the nodes: its matte stays visible", "Fills" not in mk.matte_only(ob) and mk.masks_of(gp.layers["Nose"])==[("Fills",False)])
# onion skin off by default
check("Onion skin is off by default (button state)", not sc.bh_onion)
print("RESULT2:", "ALL PASS" if ok else "SOME FAILED")
