import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope"); cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; sc.bh_character=ob
L=gp.layers.new("nose"); d=L.frames.new(1).drawing
xs=np.linspace(-1,1,21); pts=[(x,0,0.0) for x in xs]+[(0,0,0.5),(0,0,-0.5),(1.6,0,0)]   # a line, 2 points above/below, one outside
d.add_strokes([len(pts)])
for i,p in enumerate(pts): d.attributes["position"].data[i].vector=p
peg=core.create_peg(ctx, ob, L, Vector((0,0,0)))
ctx.view_layer.update()
e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
D=env.layer_of(ob,e)
check("empty deformer: own hidden layer, no mesh, no modifier", D is not None and D.hide and env.is_empty(e) and ob.modifiers.get(env._mod_name(e)) is None)
check("its layer sits right above the part", [x.name for x in gp.layers].index(D.name)==[x.name for x in gp.layers].index("nose")+1)
# draw a mesh in the deformer layer: square outline + 1 inner point (Shape: outline closed + one single point)
f=D.frames.new(1); dd=f.drawing; dd.add_strokes([4,1])
for i,p in enumerate([(-1.2,0,-1),(1.2,0,-1),(1.2,0,1),(-1.2,0,1),(0,0,0)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
P,nc,msg=env.read_mesh(dd)
check("read the drawn mesh: 4 outline + 1 inner point", P is not None and nc==[4] and len(P)==5)
T=env.triangulate(P,nc)
print("tris", None if T is None else T.tolist())
check("triangulated (inner point used: 4 triangles)", T is not None and len(T)==4 and (T==4).any())
env.set_targets(ob,e,["nose"])
env.set_mesh(ob,e,P,nc,T)
check("mesh set: modifier exists, one keyframe in its row", ob.modifiers.get(env._mod_name(e)) is not None and len(D.frames)==1)
def evaluated(name="nose"):
    dg=ctx.evaluated_depsgraph_get(); ev=ob.evaluated_get(dg)
    x=ev.data.layers[name].current_frame().drawing
    A=np.zeros(len(x.attributes["position"].data)*3,np.float32); x.attributes["position"].data.foreach_get("vector",A); return A.reshape(-1,3)
orig=np.array(pts)
check("at rest nothing moves", np.allclose(evaluated(), orig, atol=1e-5))
# ---- 12-05: a drawing swapped in later (different shape, different point count) bends too
d2=L.frames.new(20).drawing
p2=[(x,0,0.1) for x in np.linspace(-0.8,0.8,9)]
d2.add_strokes([len(p2)])
for i,p in enumerate(p2): d2.attributes["position"].data[i].vector=p
env.sync_all(ob)
sc.frame_set(20); ctx.view_layer.update()
check("swapped drawing at rest: nothing moves", np.allclose(evaluated(), np.array(p2), atol=1e-4))
env.live(e)[4].co=Vector((0,0,0.4)); e.data.update_tag(); ctx.view_layer.update()
ev=evaluated(); print("swap mid", ev[4])
check("swapped drawing follows the deformer (middle goes up)", ev[4,2]>0.35)
sc.frame_set(1); ctx.view_layer.update(); ev=evaluated()
check("..and the first drawing still bends the same way", abs(ev[10,2]-0.4)<1e-3)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
