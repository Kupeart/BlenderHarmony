import bpy, addon_utils, importlib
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
# several parts, with the split part NOT adjacent to the far "last" row
a=part("PartA",0); shape=part("HeadShape",0.2); b=part("PartB",0.5); c=part("PartC",0.8); far=part("FarPart",1.1)
mk.split(ctx, ob, gp.layers["HeadShape"])
t=nodes.tree_for(ob); nodes.build_tree(t)
comp=next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode")
sp=next(n for n in t.nodes if n.bl_idname=="BH_SplitNode")

# simulate: user puts Lines on the part's own (merged) row, and drags Colour onto the LAST row in the
# Composite (the "FarPart" row) -- the natural, easy-to-reach drop target described in r8.
rows=[s.name for s in comp.inputs]
print("rows before", rows)
gi=[i for i,s in enumerate(comp.inputs) if s.name=="HeadShape"][0]
last_i=len(comp.inputs)-1
for l in list(comp.inputs[gi].links): t.links.remove(l)
for l in list(comp.inputs[last_i].links): t.links.remove(l)
t.links.new(sp.outputs["Lines"], comp.inputs[gi])
t.links.new(sp.outputs["Colour"], comp.inputs[last_i])
nodes.apply_tree(t)
top=[L.name for L in reversed(list(gp.layers))]
print("after drop-to-far-row", top)
check("r8: colour lands directly under its own part's lines, not wherever it was dropped",
      top.index("HeadShape") == top.index("HeadShape · Lines") + 1)
nodes.build_tree(t)
check("..stable after another rebuild",
      [L.name for L in reversed(list(gp.layers))].index("HeadShape") ==
      [L.name for L in reversed(list(gp.layers))].index("HeadShape · Lines") + 1)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
