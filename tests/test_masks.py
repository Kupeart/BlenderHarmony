import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); ops=importlib.import_module(mod+".ops"); nodes=importlib.import_module(mod+".nodes")
mk=importlib.import_module(mod+".masks"); cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
def mat(name, col, line=True):
    m=bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m); g=m.grease_pencil; g.show_fill=True; g.show_stroke=line; g.fill_color=col; g.color=(0,0,0,1); gp.materials.append(m); return len(gp.materials)-1
SKIN, SLEEVE, SHADE = mat("skin",(1,0.8,0.6,1)), mat("sleeve",(0.2,0.3,0.9,1)), mat("shade",(0.6,0.1,0.1,1), False)
def rect(name, x0,z0,x1,z1, mi, line=True):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x0,z0),(x1,z0),(x1,z1),(x0,z1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    st=d.strokes[0]; st.cyclic=True; st.material_index=mi
    for q in st.points: q.radius=0.06; q.opacity=1
    a=d.attributes.new("fill_id","INT","CURVE"); a.data[0].value=1
    if not line:
        h=d.attributes.new("hide_stroke","BOOLEAN","CURVE"); h.data[0].value=True
    return L
arm=rect("arm",-1.5,-0.4,1.5,0.4,SKIN); sleeve=rect("sleeve",0.3,-0.7,1.8,0.7,SLEEVE); shadow=rect("shadow",-0.6,-1.0,0.0,1.0,SHADE,False)
t=nodes.tree_for(ob)
def nn(kind): return [n for n in t.nodes if n.bl_idname==kind]
# 1. canvas-style: arm cut by the sleeve
mk.add_mask(ob, arm, sleeve, True); nodes.build_tree(t)
cut=nn("BH_CutterNode")
check("Cutter: a Cutter node appears for 'arm'", len(cut)==1 and cut[0]["bh_target"]=="arm")
c=cut[0]
check("..arm drawing -> Cutter -> Composite, sleeve -> Matte",
      c.inputs[0].links and nodes.layer_of_socket(ob,c.inputs[0].links[0].from_socket)=="arm" and
      [nodes.layer_of_socket(ob,l.from_socket) for l in c.inputs[1].links]==["sleeve"] and
      any(l.to_node.bl_idname=="BH_CompositeNode" for l in c.outputs[0].links))
# 2. nodes: add a Mask by hand: shadow inside the arm
m=t.nodes.new("BH_MaskNode")
dn={n.layer_name:n for n in nn("BH_DrawingNode")}
t.links.new(dn["shadow"].outputs[0], m.inputs[0]); nodes.apply_tree(t)
check("a Mask node with only its drawing connected stays (waiting for a matte)", len(nn("BH_MaskNode"))==1)
m=nn("BH_MaskNode")[0]; dn={n.layer_name:n for n in nn("BH_DrawingNode")}
t.links.new(dn["arm"].outputs[0], m.inputs[1]); nodes.apply_tree(t)
check("..matte connected: 'shadow' is masked by 'arm'", mk.masks_of(gp.layers["shadow"])==[("arm",False)])
check("..'arm' still shows (it also feeds the Composite)", "arm" not in mk.matte_only(ob) and gp.layers["arm"].opacity>0.99)
# 3. split arm -> colour + lines twin
bpy.ops.bh.split_lines() if False else None
gp.layers.active=arm; mk.split(ctx, ob, arm); nodes.build_tree(t)
T=gp.layers.get("arm · Lines")
check("Split: a locked lines twin above the arm", T is not None and T.lock and [L.name for L in gp.layers].index(T.name)==[L.name for L in gp.layers].index("arm")+1)
check("..two Opacity modifiers (arm: no lines, twin: no fill)", ob.modifiers.get("BH Colour · arm").color_mode=='STROKE' and ob.modifiers.get("BH Lines · arm · Lines").color_mode=='FILL')
sp=nn("BH_SplitNode")
check("..a Line / Colour node; the Composite has the lines row", len(sp)==1 and "arm · Lines" in [s.name for s in nn("BH_CompositeNode")[0].inputs])
check("..no Drawing node for the twin", "arm · Lines" not in [n.layer_name for n in nn("BH_DrawingNode")])
check("..the cutter still cuts the arm's colour", mk.masks_of(gp.layers["arm"])==[("sleeve",True)])
# edit the arm -> twin follows
d=arm.current_frame().drawing; r=cd.read(d); P=r.p("position"); P[:,2]+=0.1; r.set_p("position",P); cd.write(d,r)
mk.sync_all(ob)
check("Twin follows edits of its part", np.allclose(cd.read(T.current_frame().drawing).p("position"), P))
# 4. matte only: the sleeve feeds only the cutter (unlink its Composite row)
comp=nn("BH_CompositeNode")[0]
for s in comp.inputs:
    for l in list(s.links):
        if nodes.layer_of_socket(ob,l.from_socket)=="sleeve": t.links.remove(l)
nodes.apply_tree(t)
check("Matte only: a part that only feeds a matte becomes invisible", "sleeve" in mk.matte_only(ob) and gp.layers["sleeve"].opacity<0.01)
check("..and it is no Composite row", "sleeve" not in [s.name for s in nn("BH_CompositeNode")[0].inputs])
# 5. render: arm colour cut by the invisible sleeve; arm lines (twin) still drawn over it
cam_d=bpy.data.cameras.new("cam"); cam_d.type='ORTHO'; cam_d.ortho_scale=4
cam=bpy.data.objects.new("cam",cam_d); sc.collection.objects.link(cam); sc.camera=cam
cam.location=(0,-10,0); cam.rotation_euler=(math.pi/2,0,0)
sc.render.resolution_x=sc.render.resolution_y=80; sc.render.engine='BLENDER_EEVEE'; sc.render.film_transparent=True
for L in gp.layers: L.use_lights=False
sc.render.filepath="/tmp/bh_tests/masks.png"; bpy.ops.render.render(write_still=True)
img=bpy.data.images.load(sc.render.filepath); P=np.array(img.pixels[:]).reshape(80,80,4)
def at(x,z): return P[int(40+z*20), int(40+x*20)]
inside_sleeve=at(1.0,0.1); arm_free=at(-1.0,0.1); shadow_on_arm=at(-0.3,0.1); shadow_off=at(-0.3,0.85)
print("sleeve area", np.round(inside_sleeve,2), "arm", np.round(arm_free,2), "shadow on arm", np.round(shadow_on_arm,2), "shadow off arm", np.round(shadow_off,2))
check("render: the arm colour is cut where the (invisible) sleeve is", inside_sleeve[3]<0.2)
check("render: the arm shows elsewhere", arm_free[3]>0.9)
check("render: the shadow shows only on the arm", shadow_on_arm[3]>0.9 and shadow_on_arm[0]<0.75 and shadow_off[3]<0.2)
# 6. delete the Line / Colour node -> joined again; delete the Cutter -> no cut
t.nodes.remove(nn("BH_SplitNode")[0]); nodes.apply_tree(t)
check("Deleting the Line / Colour node joins the part again", gp.layers.get("arm · Lines") is None and not ob.modifiers.get("BH Colour · arm")); check("..and the Cutter after it keeps cutting the arm", mk.masks_of(gp.layers["arm"])==[("sleeve",True)])
t.nodes.remove(nn("BH_CutterNode")[0]); nodes.apply_tree(t)
check("Deleting the Cutter node removes the cut", mk.masks_of(gp.layers["arm"])==[])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
