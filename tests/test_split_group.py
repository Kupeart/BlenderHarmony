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
txt=part("HeadTXT",0); shape=part("HeadShape",0.2); other=part("Body",0.5)
mk.split(ctx, ob, gp.layers["HeadShape"])
t=nodes.tree_for(ob); nodes.build_tree(t)
comp=next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode")
rows=[s.name for s in comp.inputs]
print("rows", rows)
check("a split part takes ONE Composite row", rows.count("HeadShape")==1 and "HeadShape · Lines" not in rows and len(rows)==3)
sp=next(n for n in t.nodes if n.bl_idname=="BH_SplitNode")
row=next(s for s in comp.inputs if s.name=="HeadShape")
check("..fed by the Line / Colour node's Group output", row.links and row.links[0].from_node==sp and row.links[0].from_socket.name=="Group")
# reorder in the Composite: move the group row to the front, both layers follow (lines over colour)
for l in list(comp.inputs[0].links): t.links.remove(l)
gi=[i for i,s in enumerate(comp.inputs) if s.name=="HeadShape"][0]
for l in list(comp.inputs[gi].links): t.links.remove(l)
t.links.new(sp.outputs["Group"], comp.inputs[0])
t.links.new(next(n for n in t.nodes if n.bl_idname=="BH_DrawingNode" and n.layer_name==rows[0]).outputs[0], comp.inputs[gi])
nodes.apply_tree(t)
top_first=[L.name for L in reversed(list(gp.layers))]
print("order", top_first)
check("Group row moved to the front: lines then colour on top", top_first[:2]==["HeadShape · Lines","HeadShape"])
check("..nothing became matte-only", not mk.matte_only(ob))
# a Mask on the lines: separate rows again (they can't share one)
mk.add_mask(ob, gp.layers["HeadShape · Lines"], gp.layers["HeadTXT"], False); nodes.build_tree(t)
rows2=[s.name for s in comp.inputs]
print("rows with mask", rows2)
check("masking only the lines: they get their own rows", "HeadShape · Lines" in rows2 and "HeadShape" in rows2)
mk.remove_mask(ob, gp.layers["HeadShape · Lines"], "HeadTXT"); nodes.build_tree(t)
check("mask removed: one row again", [s.name for s in comp.inputs].count("HeadShape · Lines")==0)
# 7: drop another part BELOW the split part (onto the last row) -> it really goes below both
nodes.build_tree(t)
def rowlinks(): return [(s.name, [(l.from_node.name, l.from_socket.name) for l in s.links]) for s in comp.inputs]
print("rows now", [s.name for s in comp.inputs], [L.name for L in reversed(list(gp.layers))])
body_dn=next(n for n in t.nodes if n.bl_idname=="BH_DrawingNode" and n.layer_name=="Body")
last=comp.inputs[len(comp.inputs)-1]
t.links.new(body_dn.outputs[0], last)                     # Body linked to its old row AND the last one
nodes.apply_tree(t)
top=[L.name for L in reversed(list(gp.layers))]
print("after drop", top)
check("7: a part dropped below the split part goes below it (lines + colour stay together above)", top.index("Body")>top.index("HeadShape") and top.index("HeadShape · Lines")==top.index("HeadShape")-1)
# 5: put Lines and Colour on separate rows: they must STAY separate
nodes.build_tree(t)
sp=next(n for n in t.nodes if n.bl_idname=="BH_SplitNode")
gi=[i for i,s in enumerate(comp.inputs) if s.links and s.links[0].from_socket.name=="Group"][0]
for l in list(comp.inputs[gi].links): t.links.remove(l)
for l in list(comp.inputs[gi+1].links): t.links.remove(l)
t.links.new(sp.outputs["Lines"], comp.inputs[gi]); t.links.new(sp.outputs["Colour"], comp.inputs[gi+1])
nodes.apply_tree(t)
rows3=[s.name for s in comp.inputs]
top=[L.name for L in reversed(list(gp.layers))]
print("separated rows", rows3, top)
check("5: Lines / Colour linked to separate rows stay separate", "HeadShape · Lines" in rows3 and "HeadShape" in rows3 and top[0]=="HeadShape · Lines")
nodes.build_tree(t)
check("..also after another rebuild", "HeadShape · Lines" in [s.name for s in comp.inputs])
for s_ in comp.inputs:
    for l in list(s_.links):
        if l.from_node==sp: t.links.remove(l)
t.links.new(sp.outputs["Group"], comp.inputs[0]); nodes.apply_tree(t)
print("rejoined", [s.name for s in comp.inputs], [L.name for L in reversed(list(gp.layers))])
check("..linking Group again joins them", "HeadShape · Lines" not in [s.name for s in comp.inputs])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
