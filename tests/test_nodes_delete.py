import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
def part(name, x):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x,0),(x+1,0),(x+1,1),(x,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    d.strokes[0].cyclic=True; return L
head=part("Head",0); mouth=part("mouth",0.3); nose=part("Nose",2)
peg=core.create_peg(ctx, ob, head, Vector((0.5,0,0)))
t=nodes.tree_for(ob); nodes.build_tree(t)
w0=core.layer_world_matrix(ob, head).copy()
pn=next(n for n in t.nodes if n.bl_idname=="BH_PegNode"); t.nodes.remove(pn); nodes.apply_tree(t)
check("deleting a Peg node deletes the peg", not core.all_pegs(ob) and not [n for n in t.nodes if n.bl_idname=="BH_PegNode"])
check("..and its part stays where it was", np.allclose(np.array(core.layer_world_matrix(ob, gp.layers["Head"])), np.array(w0), atol=1e-5))
mk.add_mask(ob, gp.layers["Head"], gp.layers["mouth"], True); nodes.build_tree(t)
c=next(n for n in t.nodes if n.bl_idname=="BH_CutterNode")
for l in list(c.inputs[0].links): t.links.remove(l)
nodes.apply_tree(t)
check("cutting the Cutter's Drawing link really disconnects it (no cut any more)", mk.masks_of(gp.layers["Head"])==[])
check("..the loose Cutter node stays (no effect)", len([n for n in t.nodes if n.bl_idname=="BH_CutterNode"])==1)
dn=next(n for n in t.nodes if n.bl_idname=="BH_DrawingNode" and n.layer_name=="Nose"); t.nodes.remove(dn); nodes.apply_tree(t)
check("deleting a Drawing node deletes that part", gp.layers.get("Nose") is None and "Nose" not in [s.name for s in next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode").inputs])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
# a group peg with no links: deleting its node must remove the peg (the link signature changes too)
gpeg=bpy.data.objects.new("Peg-group", None); gpeg["bh_peg"]=True; gpeg["bh_character"]=ob.name; core.peg_collection(ctx).objects.link(gpeg)
nodes.build_tree(t)
gn=next(n for n in t.nodes if n.bl_idname=="BH_PegNode" and n.peg==gpeg)
sig0=t.get("bh_link_sig"); t.nodes.remove(gn)
check("deleting an unconnected node changes the tree signature", nodes.link_signature(t)!=sig0)
nodes.apply_tree(t)
check("..so a deleted group peg stays deleted", bpy.data.objects.get("Peg-group") is None and not [n for n in t.nodes if n.bl_idname=="BH_PegNode"])
print("RESULT2:", "ALL PASS" if ok else "SOME FAILED")
