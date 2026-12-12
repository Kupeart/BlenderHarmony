import bpy, addon_utils, math, numpy as np, os
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
sc=bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("C"); ob=bpy.data.objects.new("C",gp); sc.collection.objects.link(ob)
bpy.context.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
# a stroke-only material first, like Blender's default "Black"
m=bpy.data.materials.new("Black"); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.show_fill=False; gp.materials.append(m)
L=gp.layers.new("head"); d=L.frames.new(1).drawing; d.add_strokes([4])
for i,p in enumerate(((-1,0,-1),(1,0,-1),(1,0,1),(-1,0,1))): d.attributes["position"].data[i].vector=p
d.tag_positions_changed() if hasattr(d,"tag_positions_changed") else None
ra=d.attributes.get("radius") or d.attributes.new("radius","FLOAT","POINT"); ra.data.foreach_set("value",[0.03]*4)
for q in d.strokes[0].points: q.opacity=1
if os.environ.get("NOFILLMAT"): pass
bpy.ops.bh.new_material()            # skin colour, active
ob.active_material.grease_pencil.fill_color=(1,0.5,0.3,1)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.grease_pencil.select_all(action='SELECT')
import os
bpy.ops.grease_pencil.set_curve_type(type="BEZIER")
r=bpy.ops.bh.close_shape(); bpy.ops.object.mode_set(mode='OBJECT')
cam_d=bpy.data.cameras.new("cam"); cam_d.type='ORTHO'; cam_d.ortho_scale=4
cam=bpy.data.objects.new("cam",cam_d); sc.collection.objects.link(cam); sc.camera=cam
cam.location=(0,-10,0); cam.rotation_euler=(math.pi/2,0,0)
sc.render.resolution_x=sc.render.resolution_y=80; sc.render.resolution_percentage=100
sc.render.engine='BLENDER_EEVEE'; sc.render.film_transparent=True
sc.render.filepath="/tmp/bh_tests/fill.png"; bpy.ops.render.render(write_still=True)
img=bpy.data.images.load(sc.render.filepath); px=np.array(img.pixels[:]).reshape(80,80,4)
c=px[40,40]; print("CENTER", np.round(c,2))
print("RESULT:", "ALL PASS" if c[3]>0.9 and c[0]>c[2]+0.05 else "FAIL")
d=gp.layers["head"].current_frame().drawing
for n in ("cyclic","material_index","curve_type","radius"):
    a=d.attributes.get(n); print("ATTR",n, a and [x.value for x in a.data][:4])
print("ALPHA nonzero", int((px[:,:,3]>0.1).sum()), "MATS",[ (m.name,m.grease_pencil.show_fill, tuple(m.grease_pencil.fill_color)) for m in gp.materials])
print("CLOSE", r)
fid=d.attributes.get("fill_id"); print("FILL_ID", fid and [x.value for x in fid.data])
