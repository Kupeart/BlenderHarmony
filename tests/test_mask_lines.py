import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks"); dp=importlib.import_module(mod+".depth")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
def part(name):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((0,0),(1,0),(1,1),(0,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    d.strokes[0].cyclic=True; return L
head=part("Head"); paint=part("FacePaint"); shade=part("Head Shade")
mk.split(ctx, ob, head)
top=lambda: [L.name for L in reversed(list(gp.layers))]
print("before", top())
o0=top()
mk.add_mask(ob, gp.layers["FacePaint"], gp.layers["Head"], False)
print("after mask", top())
check("(alpha) masking never moves the part: FacePaint keeps its place", top()==o0)
mk.place_above(gp, gp.layers["FacePaint"], gp.layers["Head"])      # the user puts it between colour and lines
check("a part masked by Head's colour, put UNDER Head's lines", top().index("Head · Lines") < top().index("FacePaint") < top().index("Head"))
t=nodes.tree_for(ob); nodes.build_tree(t)
mk.sync_all(ob)
check("..stays there after the timer sync", top().index("Head · Lines") < top().index("FacePaint") < top().index("Head"))
gp["bh_depth_sort"]=1; dp.sort_layers(ob)
check("..and with 3D Order", top().index("Head · Lines") < top().index("FacePaint") < top().index("Head"))
mk.add_mask(ob, gp.layers["Head Shade"], gp.layers["Head"], False)
print("two masked", top())
check("two parts masked by Head: both between its colour and lines", top()[0] not in ("FacePaint","Head Shade") and top().index("Head · Lines") < min(top().index("FacePaint"), top().index("Head Shade")) and top()[-1]=="Head" or top().index("Head")>max(top().index("FacePaint"),top().index("Head Shade")))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
