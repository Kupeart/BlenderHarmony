import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks")
env=importlib.import_module(mod+".envelope"); ops=importlib.import_module(mod+".ops")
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
names=["P%d"%i for i in range(8)]
for i,n in enumerate(names): part(n, i*0.3)
core.create_peg(ctx, ob, gp.layers["P2"], Vector((0.5,0,0)))
t=nodes.tree_for(ob); nodes.build_tree(t)
def node(kind, **kw):
    return [n for n in t.nodes if n.bl_idname==kind and all((getattr(n,k,None) if not k.startswith("bh") else n.get(k))==v for k,v in kw.items())]
def dn(name): return node("BH_DrawingNode", layer_name=name)[0]
def dist(a,b): return (Vector(a.location_absolute)-Vector(b.location_absolute)).length
def lowest(): return min(n.location_absolute.y for n in t.nodes if n.bl_idname!='NodeFrame')
def overlaps(n):
    return [m.name for m in t.nodes if m!=n and m.bl_idname!='NodeFrame' and abs(m.location_absolute.x-n.location_absolute.x)<100 and abs(m.location_absolute.y-n.location_absolute.y)<20]
# 1. deformer on a part WITH a peg (P2)
L=gp.layers["P2"]
e=env.new_deformer(ctx, ob, "Puppet P2", peg=core.layer_peg(L), below=L); env.set_targets(ob, e, ["P2"])
nodes.build_tree(t)
en=next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode")
print("env", tuple(en.location_absolute), "drawing", tuple(dn("P2").location_absolute), "lowest", lowest())
check("deformer node next to the drawing it bends (P2, has a peg)", dist(en, dn("P2"))<300)
check("..not on another node", not overlaps(en))
# 2. deformer on a part WITHOUT a peg (P5) -> its peg is new too
L=gp.layers["P5"]
e2=env.new_deformer(ctx, ob, "Puppet P5", peg=core.layer_peg(L), below=L); env.set_targets(ob, e2, ["P5"])
nodes.build_tree(t)
en2=next(n for n in t.nodes if n.bl_idname=="BH_EnvelopeNode" and n.get("bh_env")==e2.name)
print("env2", tuple(en2.location_absolute), "drawing", tuple(dn("P5").location_absolute))
check("deformer node next to its drawing (P5, no peg)", dist(en2, dn("P5"))<300)
# 3. a mask: P6 masked by P7
mk.add_mask(ob, gp.layers["P6"], gp.layers["P7"], False); nodes.build_tree(t)
m=next(n for n in t.nodes if n.bl_idname=="BH_MaskNode")
check("mask node next to the part it masks", dist(m, dn("P6"))<300)
# 4. Line / Colour on P4
mk.split(ctx, ob, gp.layers["P4"]); nodes.build_tree(t)
sp=next(n for n in t.nodes if n.bl_idname=="BH_SplitNode")
check("Line/Colour node next to its drawing", dist(sp, dn("P4"))<300)
# 5. a new part above P3 (Add Part)
gp.layers.active=gp.layers["P3"]
L=ops.new_part(ctx, ob); nodes.build_tree(t)
print("new part", L.name, tuple(dn(L.name).location_absolute), "P3", tuple(dn("P3").location_absolute))
check("new part's Drawing node right next to the part under it", dist(dn(L.name), dn("P3"))<80)
check("..no other node on top of it", not overlaps(dn(L.name)))
# 6. Mask -> Invert -> back
m=next(n for n in t.nodes if n.bl_idname=="BH_MaskNode" and n.get("bh_target")=="P6")
loc=tuple(m.location_absolute)
c=nodes.swap_mask_kind(t, m)
check("Invert: P6 is now cut by P7", mk.masks_of(gp.layers["P6"])==[("P7",True)])
c=next(n for n in t.nodes if n.bl_idname=="BH_CutterNode" and n.get("bh_target")=="P6")
check("..the node stays where it was, labelled 'Cutter'", tuple(c.location_absolute)==loc and c.bl_label=="Cutter")
try:
    r=bpy.ops.bh.mask_invert(node=c.name, kind='CUTTER')
    check("the lit Cutter button on a Cutter: nothing changes", 'CANCELLED' in r and t.nodes.get(c.name) is not None)
    r=bpy.ops.bh.mask_invert(node=c.name, kind='MASK')
    check("the Mask button on it: a Mask again", 'FINISHED' in r and mk.masks_of(gp.layers["P6"])==[("P7",False)])
    nodes.swap_mask_kind(t, next(n for n in t.nodes if n.bl_idname=="BH_MaskNode" and n.get("bh_target")=="P6"))
    c=next(n for n in t.nodes if n.bl_idname=="BH_CutterNode" and n.get("bh_target")=="P6")
except RuntimeError as ex:
    print("(operator needs the rig tree here:", ex, ")")
nodes.swap_mask_kind(t, c)
check("Invert off: masked again", mk.masks_of(gp.layers["P6"])==[("P7",False)])
print("ALL OK" if ok else "SOME FAILED")
