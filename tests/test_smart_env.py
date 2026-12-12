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
def evaluated(name="nose"):
    dg=ctx.evaluated_depsgraph_get(); ev=ob.evaluated_get(dg)
    x=ev.data.layers[name].current_frame().drawing
    A=np.zeros(len(x.attributes["position"].data)*3,np.float32); x.attributes["position"].data.foreach_get("vector",A); return A.reshape(-1,3)
sm=importlib.import_module(mod+".smart")
sc.frame_set(1); ctx.view_layer.update(); rest=evaluated().copy()
r=bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Nose up", ctrl='NEW_SLIDER', frames=10)
Dd=sm.data(ob); a=Dd["actions"][0]; cid=Dd["controllers"][0]["id"]; B=a["base"]
# (sa_new may already be editing; make sure)
if not sm.editing(ctx): sm.begin_edit(ctx, ob, a["id"])
check("Set Action: the deformer gets a start key on the action's first frame", env.frame_at(D, B) is not None)
sc.frame_set(B+10)
env.live(e)[4].co=Vector((0,0,0.4)); env.key_current(ctx, ob, e, force=True)
sm.end_edit(ctx, True)
a=sm.action(sm.data(ob), a["id"])
check("Confirm: the deformer's movement is stored in the action", "Envelope" in (a.get("env") or {}) or any(a.get("env",{})))
check("..its keys are gone from the deformer layer again", [f.frame_number for f in D.frames]==[1])
pn=sm.prop_name(cid,"X")
ob[pn]=1.0; sm.apply(ob); ctx.view_layer.update(); ev=evaluated()
print("mid now", ev[10], "rest", rest[10])
check("knob at the end: the nose's middle goes up 0.4 (the deformer pose plays)", abs(ev[10,2]-rest[10,2]-0.4)<1e-3)
ob[pn]=0.0; sm.apply(ob); ctx.view_layer.update(); ev=evaluated()
check("knob in the middle: half way (0.2)", abs(ev[10,2]-rest[10,2]-0.2)<2e-2)
ob[pn]=-1.0; sm.apply(ob); ctx.view_layer.update(); ev=evaluated()
check("knob at the start: rest", np.allclose(ev, rest, atol=1e-4))
# re-edit brings the keys back
sm.begin_edit(ctx, ob, a["id"])
check("re-edit: the deformer's action keys are back", sorted(f.frame_number for f in D.frames)==[1,B,B+10])
sm.end_edit(ctx, False)
check("..Cancel: out again, action kept", [f.frame_number for f in D.frames]==[1] and sm.action(sm.data(ob),a["id"]).get("env"))
# keyed controller on the timeline plays it
ob[pn]=-1.0; ob.keyframe_insert(f'["{pn}"]', frame=1); ob[pn]=1.0; ob.keyframe_insert(f'["{pn}"]', frame=20)
sc.frame_set(20); ctx.view_layer.update(); ev=evaluated()
check("controller keyed on the timeline: frame 20 shows the pose", abs(ev[10,2]-rest[10,2]-0.4)<1e-3)
sc.frame_set(1); ctx.view_layer.update(); ev=evaluated()
check("..frame 1 rest", np.allclose(ev, rest, atol=1e-4))
print("ALL OK" if ok else "SOME FAILED")
