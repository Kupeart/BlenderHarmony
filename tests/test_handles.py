import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("B"); ob=bpy.data.objects.new("B",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob; ob.select_set(True)
L=gp.layers.new("p"); d=L.frames.new(1).drawing; d.add_strokes([4])
for i,p in enumerate(((0,0),(1,0),(1,1),(0,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
d.set_types(type='BEZIER', indices=[0])
bpy.ops.object.mode_set(mode='EDIT')
sel=d.attributes.get(".selection") or d.attributes.new(".selection","BOOLEAN","POINT")
sel.data.foreach_set("value",[True,True,False,False])
print("op", bpy.ops.bh.point_handles(mode='NONE'))
a=np.zeros(4,np.int8); b=np.zeros(4,np.int8); tl=d.attributes.get("handle_type_left"); print("types", tl and [x.value for x in tl.data], d.attributes.get("handle_type_right") and [x.value for x in d.attributes["handle_type_right"].data], [x.value for x in sel.data]); bare=core.no_handle_points(d,4)
check("No Handles: the 2 selected points become corners (no handles shown / grabbed)", bare.tolist()==[True,True,False,False])
print("op", bpy.ops.bh.point_handles(mode='SMOOTH'))
check("Smooth: handles back", not core.no_handle_points(d,4).any())
h=d.attributes.new("bh_helper","BOOLEAN","POINT"); h.data.foreach_set("value",[False,False,True,False])
check("Hide Line helper points never show handles", core.no_handle_points(d,4).tolist()==[False,False,True,False])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
