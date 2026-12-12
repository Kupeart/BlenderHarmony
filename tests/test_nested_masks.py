import bpy, addon_utils, importlib, math, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
def mat(name, col):
    m=bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m); g=m.grease_pencil; g.show_fill=True; g.show_stroke=True; g.fill_color=col; g.color=(0,0,0,1); gp.materials.append(m); return len(gp.materials)-1
SKIN,WHITE,BLACK=mat("skin",(1,0.8,0.6,1)),mat("white",(1,1,1,1)),mat("black",(0.0,0.0,0.0,1))
def rect(name,x0,z0,x1,z1,mi):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x0,z0),(x1,z0),(x1,z1),(x0,z1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    st=d.strokes[0]; st.cyclic=True; st.material_index=mi
    for q in st.points: q.radius=0.1; q.opacity=1
    a=d.attributes.new("fill_id","INT","CURVE"); a.data[0].value=1
    return L
head=rect("Head",-1.5,-1.5,1.5,1.5,SKIN)
g=gp.layer_groups.new("Eyes")
eye=rect("Feye",0.8,-0.6,2.0,0.6,WHITE); pupil=rect("FrontPu",0.5,-0.2,1.2,0.2,BLACK)
gp.layers.move_to_layer_group(eye,g); gp.layers.move_to_layer_group(pupil,g)
t=nodes.tree_for(ob)
mk.split(ctx, ob, head)                                   # Head: Line / Colour
mk.add_mask(ob, pupil, eye, False)                        # pupil inside its eye
mk.set_folder_masks(ob, {"Eyes":[("Head",False)]})        # the Eyes folder inside the head
mk.sync_all(ob); nodes.build_tree(t); mk.sync_all(ob)
print("pupil masks", mk.masks_of(gp.layers["FrontPu"]), "eye masks", mk.masks_of(gp.layers["Feye"]))
cam_d=bpy.data.cameras.new("cam"); cam_d.type='ORTHO'; cam_d.ortho_scale=5
cam=bpy.data.objects.new("cam",cam_d); sc.collection.objects.link(cam); sc.camera=cam
cam.location=(0,-10,0); cam.rotation_euler=(math.pi/2,0,0)
sc.view_settings.view_transform="Standard"; R=100; sc.render.resolution_x=sc.render.resolution_y=R; sc.render.engine='BLENDER_EEVEE'; sc.render.film_transparent=True
for L in gp.layers: L.use_lights=False
sc.render.filepath="/tmp/bh_tests/nested.png"; bpy.ops.render.render(write_still=True)
img=bpy.data.images.load(sc.render.filepath); P=np.array(img.pixels[:]).reshape(R,R,4)
def at(x,z): return P[int(R/2+z*R/5), int(R/2+x*R/5)]
a,b,c,e,h=at(1.0,0),at(0.65,0),at(1.8,0),at(1.3,0.42),at(-1.5,0)
print("pupil in eye",np.round(a,2),"pupil outside eye",np.round(b,2),"eye outside head",np.round(c,2),"eye white",np.round(e,2),"head line",np.round(h,2))
check("pupil shows inside its eye (black)", a[3]>0.9 and a[0]<0.2)
check("pupil hidden outside its eye (skin shows)", b[3]>0.9 and b[0]>0.8)
check("eye hidden outside the head", c[3]<0.2)
check("eye white shows inside the head", e[3]>0.9 and min(e[:3])>0.9)
check("head lines drawn (Line/Colour)", h[3]>0.5 and h[0]<0.3)
edge=at(1.5,0.12)
print("order", [L.name for L in gp.layers], "edge", np.round(edge,2))
check("head line drawn over the eye at the head's edge", edge[3]>0.9 and edge[0]<0.2)
print("ALL OK" if ok else "SOME FAILED")
