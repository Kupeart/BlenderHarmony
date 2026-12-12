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
r=bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Belly", ctrl='NEW_SLIDER', frames=10)
Dd=sm.data(ob); a=Dd["actions"][0]; cid=Dd["controllers"][0]["id"]; B=a["base"]
if not sm.editing(ctx): sm.begin_edit(ctx, ob, a["id"])
sc.frame_set(B+10)
BL,BR=env.bends(e); BR[0]=[0,0,-0.6]; BL[1]=[0,0,-0.6]
env.set_bends(e,BL,BR); env.key_current(ctx, ob, e, force=True)
sm.end_edit(ctx, True)
a=sm.action(sm.data(ob), a["id"])
check("Confirm: the edge bend is stored in the action", e.name in (a.get("envb") or {}))
check("..no point movement stored (only a bend)", not (a.get("env") or {}).get(e.name))
check("..the action counts as having content", sm.has_content(ob, a))
check("..its keys are gone, the deformer is straight again", [f.frame_number for f in D.frames]==[1] and np.abs(np.concatenate(env.bends(e))).max()<1e-9)
pn=sm.prop_name(cid,"X")
ob[pn]=-1.0; sm.apply(ob); ctx.view_layer.update(); ev0=evaluated()
check("knob at the start: rest", np.allclose(ev0, rest, atol=1e-4))
ob[pn]=1.0; sm.apply(ob); ctx.view_layer.update(); ev=evaluated()
print("below point now", ev[22], "rest", rest[22], "above", ev[21])
check("knob at the end: the bottom bulges down (the bend plays)", ev[22,2] < rest[22,2]-0.15)
check("..the top stays", abs(ev[21,2]-rest[21,2]) < abs(ev[22,2]-rest[22,2])/2)
full=ev[22,2]-rest[22,2]
ob[pn]=0.0; sm.apply(ob); ctx.view_layer.update(); ev=evaluated()
half=ev[22,2]-rest[22,2]
print("full", full, "half", half)
check("knob in the middle: about half the bulge", abs(half-full/2) < abs(full)*0.15)
# the same as bending it by hand (the Smart Action adds exactly the bend)
ob[pn]=-1.0; sm.apply(ob); ctx.view_layer.update()
env.set_bends(e,BL,BR); e.data.update_tag(); ctx.view_layer.update(); evh=evaluated()
check("..the played bend matches bending it by hand", abs((evh[22,2]-rest[22,2])-full) < 1e-3)
env.set_bends(e,BL*0,BR*0); e.data.update_tag(); ctx.view_layer.update()
# re-edit brings the bend back on the action frame
sm.begin_edit(ctx, ob, a["id"])
fr=env.frame_at(D, B+10)
bl,br=env._bend_attrs(fr.drawing, env.n_points(e)) if fr else (None,None)
check("re-edit: the bent key is back on the action frame", fr is not None and abs(br[0][2]+0.6)<1e-4)
sm.end_edit(ctx, False)
check("..Cancel: the bend stays in the action", e.name in (sm.action(sm.data(ob),a["id"]).get("envb") or {}))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
