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
# draw a mesh in the deformer layer: square outline + 1 inner point (Shape: outline closed + one single point)
f=D.frames.new(1); dd=f.drawing; dd.add_strokes([4,1])
for i,p in enumerate([(-1.2,0,-1),(1.2,0,-1),(1.2,0,1),(-1.2,0,1),(0,0,0)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
P,nc,msg=env.read_mesh(dd)
T=env.triangulate(P,nc)
env.set_targets(ob,e,["nose"])
env.set_mesh(ob,e,P,nc,T)

check("own action at creation", e.data.animation_data is not None and e.data.animation_data.action is not None)
act0=e.data.animation_data.action.name
# a second key with moved mesh -> rebuild from the watcher path
f2=D.frames.new(10); d2=f2.drawing; d2.add_strokes([4,1])
for i,p in enumerate([(-1.2,0,-1),(1.4,0,-1),(1.2,0,1.3),(-1.2,0,1),(0.1,0,0)]): d2.attributes["position"].data[i].vector=p
d2.strokes[0].cyclic=True
n_act=len(bpy.data.actions)
for k in range(5):
    env._keysig.clear(); env.sync_all(ob)
check("no new actions from sync", len(bpy.data.actions)==n_act)
check("same action kept", e.data.animation_data.action.name==act0)
from bl_ext.user_default.blender_harmony.nodes import _fcurves
fcs=_fcurves(e.data.animation_data.action)
check("keys present", len(fcs)>0 and all(len(fc.keyframe_points)==2 for fc in fcs))
sc.frame_set(10); ctx.view_layer.update()
co=[bp.co.copy() for bp in env.live(e)]
check("live at key 10", abs(co[1].x-1.4)<1e-4 and abs(co[2].z-1.3)<1e-4)
# back to one key: keys gone, no empty fcurves, rest pose
D.frames.remove(10); env._keysig.clear(); env.sync_all(ob)
fcs=_fcurves(e.data.animation_data.action)
check("one key -> no fcurves left", len(fcs)==0)
sc.frame_set(10); ctx.view_layer.update()
check("live back at rest", abs(env.live(e)[1].co.x-1.2)<1e-4)
# a shared action (duplicated curve) is never edited in place
cu2=e.data.copy(); e2=bpy.data.objects.new("dup", cu2)
f2=D.frames.new(12); d2=f2.drawing; d2.add_strokes([4,1])
for i,p in enumerate([(-1.2,0,-1),(1.5,0,-1),(1.2,0,1),(-1.2,0,1),(0,0,0)]): d2.attributes["position"].data[i].vector=p
env._keysig.clear(); env.sync_all(ob)
print("RESULT", "ALL OK" if ok else "SOME FAILED")
