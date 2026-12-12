import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks")
env=importlib.import_module(mod+".envelope")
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
head=part("Head",0); lines=part("Lines",0.2); fills=part("Fills",0.2)
peg=core.create_peg(ctx, ob, head, Vector((0.5,0,0)))
t=nodes.tree_for(ob); nodes.build_tree(t)
pn=next(n for n in t.nodes if n.bl_idname=="BH_PegNode")
# a new Envelope node = an empty deformer with its own (hidden) row
en=t.nodes.new("BH_EnvelopeNode"); nodes.apply_tree(t)
en=next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode")
e=bpy.data.objects.get(en.get("bh_env",""))
check("new Envelope node -> an empty deformer", e is not None and env.is_empty(e))
D=env.layer_of(ob,e)
check("..with its own hidden layer", D is not None and D.hide)
check("..which is not a part (no Drawing node, not in the Composite)", not any(n.bl_idname=="BH_DrawingNode" and n.layer_name==D.name for n in t.nodes)
      and D.name not in [s.name for s in next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode").inputs])
check("..label = its layer's name", en.draw_label()==D.name+"/d")
# wire: peg -> Envelope -> Lines + Fills (like the user's picture)
t.links.new(pn.outputs[0], en.inputs[0])
for nm in ("Lines","Fills"):
    dn=next(n for n in t.nodes if n.bl_idname=="BH_DrawingNode" and n.layer_name==nm)
    for l in list(dn.inputs[0].links): t.links.remove(l)
    t.links.new(en.outputs[0], dn.inputs[0])
nodes.apply_tree(t)
e=bpy.data.objects.get(next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode").get("bh_env",""))
D=env.layer_of(ob,e)
check("Deformed -> Lines and Fills: both are its parts", sorted(env.env_layers(e))==["Fills","Lines"])
check("its Peg input = the deformer layer's peg", core.layer_peg(D)==peg)
check("the bent parts hang on the same peg", core.layer_peg(gp.layers["Lines"])==peg and core.layer_peg(gp.layers["Fills"])==peg)
nodes.build_tree(t)
en=next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode")
check("rebuilt tree keeps the links", bool(en.inputs[0].links) and len(en.outputs[0].links)==2)
# mesh, then F2-style rename of a bent part and of the deformer
f=D.frames.new(1); dd=f.drawing; dd.add_strokes([4,1])
for i,p in enumerate([(-1,0,-1),(2,0,-1),(2,0,2),(-1,0,2),(0.5,0,0.5)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
P,nc,_=env.read_mesh(dd); env.set_mesh(ob,e,P,nc,env.triangulate(P,nc))
check("mesh -> one modifier bending both parts", ob.modifiers.get(env._mod_name(e)) is not None)
new=mk.rename_layer(ob, gp.layers["Lines"], "Nose Lines")
check("rename a part: layer renamed", gp.layers.get("Nose Lines") is not None and gp.layers.get("Lines") is None)
check("..the deformer still bends it", "Nose Lines" in env.env_layers(e))
check("..its Drawing node follows", any(n.bl_idname=="BH_DrawingNode" and n.layer_name=="Nose Lines" for n in t.nodes))
env.live(e)[4].co=Vector((0.5,0,0.9)); e.data.update_tag(); ctx.view_layer.update()
dg=ctx.evaluated_depsgraph_get(); ev=ob.evaluated_get(dg)
x=ev.data.layers["Nose Lines"].current_frame().drawing; A=np.zeros(12,np.float32); x.attributes["position"].data.foreach_get("vector",A)
check("..and the renamed part still bends (GN follows the new name)", not np.allclose(A.reshape(-1,3)[:,2], [0,0,1,1], atol=1e-4))
mk.rename_layer(ob, D, "Nose Envelope")
check("rename the deformer: its layer renamed, deformer found by it", env.layer_of(ob,e) is not None and env.layer_of(ob,e).name=="Nose Envelope")
en=next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode")
check("..node label shows the new name", en.draw_label()=="Nose Envelope/d")
# a mask keeps its matte through a rename
mk.add_mask(ob, gp.layers["Head"], gp.layers["Fills"], False)
mk.rename_layer(ob, gp.layers["Fills"], "Nose Fills")
check("rename a matte: the mask follows", ("Nose Fills", False) in mk.masks_of(gp.layers["Head"]))
# deleting the Envelope node removes the deformer, its row and its modifier
t.nodes.remove(en); nodes.apply_tree(t)
print("DBG", [x.name for x in env.envelopes(ob)], gp.layers.get("Nose Envelope"), [(m.name,m.type) for m in ob.modifiers], [n.bl_idname for n in t.nodes]); check("delete Envelope node -> deformer + its layer + modifier gone", not env.envelopes(ob) and gp.layers.get("Nose Envelope") is None and not any(m.type=='NODES' for m in ob.modifiers))
check("..the parts stay on the peg", core.layer_peg(gp.layers["Nose Lines"])==peg)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
