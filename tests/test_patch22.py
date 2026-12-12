import bpy, addon_utils, importlib, numpy as np
from mathutils import Matrix, Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); ops=importlib.import_module(mod+".ops"); pe=importlib.import_module(mod+".point_edit")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("B"); ob=bpy.data.objects.new("B",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
L=gp.layers.new("sq"); d=L.frames.new(1).drawing; d.add_strokes([4])
for i,p in enumerate(((0,0,0),(1,0,0),(1,0,1),(0,0,1))): d.attributes["position"].data[i].vector=p
sc.frame_set(1); ctx.view_layer.update()
check("+ Peg click: snapping on a part with no peg works (was the error)", len(core.box_snap_points(ctx, ob, L))==9)
class R: width=600; height=600
class V: perspective_matrix=Matrix(((1/3,0,0,0),(0,0,1/3,0),(0,-1,0,0),(0,0,0,1)))
s=core.snap_point(ctx, ob, L, R, V, (300+100,300+100), Vector((1.02,0,1.01)))
check("..and it snaps to the box corner", (s-Vector((1.0,0,1.0))).length < 0.06)
m=bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m); ob.active_material_index=0
bpy.ops.bh.duplicate_color()
check("Duplicate Color: a new copy becomes the current colour", len(gp.materials)==2 and ob.active_material_index==1 and gp.materials[1]!=m and gp.materials[1].grease_pencil.fill_color[:]==m.grease_pencil.fill_color[:])
h=pe.hit_test(ctx, ob, R, V, (300+100+3, 300+0+2))
check("Edit mode: grabbing the point under the mouse", h is not None and h[2]=='POINT' and h[3]==1)
check("Edit mode: empty space -> nothing (box/lasso runs)", pe.hit_test(ctx, ob, R, V, (300+50, 300+50)) is None)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
