import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope"); sm=importlib.import_module(mod+".smart")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; sc.bh_character=ob
def part(name, pts):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([len(pts)])
    for i,p in enumerate(pts): d.attributes["position"].data[i].vector=p
    return L
head=part("head", [(x,0,1.5) for x in np.linspace(-1.5,1.5,7)])
mouth=part("mouth", [(x,0,-0.2) for x in np.linspace(-0.4,0.4,9)])
core.create_peg(ctx, ob, head, Vector((0,0,0)))
ctx.view_layer.update()
def deformer(L, outline, inner, targets):
    e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
    D=env.layer_of(ob,e); dd=D.frames.new(1).drawing; dd.add_strokes([len(outline)]+[1]*len(inner))
    for i,p in enumerate(outline+inner): dd.attributes["position"].data[i].vector=p
    dd.strokes[0].cyclic=True
    P,nc,msg=env.read_mesh(dd); T=env.triangulate(P,nc)
    env.set_targets(ob,e,targets); env.set_mesh(ob,e,P,nc,T)
    return e
A=deformer(head, [(-2,0,-2),(2,0,-2),(2,0,2),(-2,0,2)], [(0,0,0)], ["head","mouth"])
Bm=deformer(mouth, [(-0.6,0,-0.6),(0.6,0,-0.6),(0.6,0,0.6),(-0.6,0,0.6)], [(0,0,-0.2)], ["mouth"])
def ev(name):
    dg=ctx.evaluated_depsgraph_get(); x=ob.evaluated_get(dg).data.layers[name].current_frame().drawing
    a=np.zeros(len(x.attributes["position"].data)*3,np.float32); x.attributes["position"].data.foreach_get("vector",a); return a.reshape(-1,3)
def upd():
    sm.apply(ob); A.data.update_tag(); Bm.data.update_tag(); ob.data.update_tag(); ctx.view_layer.update()
sc.frame_set(1); upd()
m0=ev("mouth").copy(); h0=ev("head").copy()
err=env.set_ride(ob, Bm, A); upd()
check("ride set: the mouth deformer rides on the head deformer", env.ride_parent(ob,Bm)==A and err is None)
check("..the head deformer no longer bends the mouth itself", [L.name for L in env.targets(ob,A)]==["head"])
check("..a loop is refused (head can't ride on the mouth)", env.set_ride(ob, A, Bm) is not None and env.ride_parent(ob,A) is None)
check("at rest nothing moves", np.allclose(ev("mouth"),m0,atol=1e-4) and np.allclose(ev("head"),h0,atol=1e-4))
R=env.rest_array(A)
def pose_A(P):
    for bp,p in zip(env.live(A),P): bp.co=Vector(p)
    upd()
pose_A(R+np.array([0.5,0,0]))
check("head deformer moves right 0.5: the mouth moves along exactly", np.allclose(ev("mouth"), m0+[0.5,0,0], atol=2e-3))
rot=lambda P: np.stack([-P[:,2], P[:,1], P[:,0]],1)          # 90 deg in x/z
pose_A(rot(R))
print("mouth after turn", ev("mouth")[[0,4,8]], "want", rot(m0)[[0,4,8]])
check("head deformer turned 90 degrees: the mouth turns with it", np.allclose(ev("mouth"), rot(m0), atol=5e-3))
check("..the head turns too (its own part)", np.allclose(ev("head"), rot(h0), atol=5e-3))
# pose the mouth (inner point down 0.3) while the head is turned: the opening turns with the head
Rb=env.rest_array(Bm)
pose_A(R)
for bp,p in zip(env.live(Bm), Rb): bp.co=Vector(p)
env.live(Bm)[4].co=Vector((0,0,-0.5)); upd()
open_=ev("mouth").copy()
check("mouth posed (head at rest): its middle goes down", open_[4,2] < m0[4,2]-0.2)
pose_A(rot(R))
got=ev("mouth")
print("posed mouth after head turn", got[4], "want", rot(open_)[4])
check("..head turns 90: the opened mouth turns with it (the opening is turned, not straight down)", np.allclose(got, rot(open_), atol=1e-2))
# keyed: head turned at frame 10, rest at 1 -> playing frame 10 shows the turned mouth
for bp,p in zip(env.live(Bm), Rb): bp.co=Vector(p)
env.key_current(ctx, ob, Bm, force=True)
sc.frame_set(10); pose_A(rot(R)); env.key_current(ctx, ob, A, force=True)
sc.frame_set(1); pose_A(R); env.key_current(ctx, ob, A, force=True)
sc.frame_set(10); ctx.view_layer.update()
check("keys: frame 10 plays the turned head with the mouth on it", np.allclose(ev("mouth"), rot(m0), atol=5e-3))
sc.frame_set(1); ctx.view_layer.update()
check("..frame 1 back at rest", np.allclose(ev("mouth"), m0, atol=1e-3))
# overlay + drag (frame 10: head turned)
sc.frame_set(10); upd()
off=env.ride_shown(Bm); Lb=env.live_array(Bm)
check("overlay: the mouth deformer's points show turned with the head", off is not None and np.allclose(Lb+off, rot(Lb), atol=5e-3))
J=env.ride_jacobian(ob, Bm, Lb[4])
print("J", np.round(J,3).tolist())
check("..a drag is turned back through the head's turn (90 degrees)", J is not None and np.allclose(J, [[0,0,-1],[0,1,0],[1,0,0]], atol=1e-2))
eui=importlib.import_module(mod+".envelope_ui")
eui._st["env"]=Bm.name; eui._st["sel"]={0}
hl=eui._handle_list(Bm); hp=env.handle_points(Bm,0)
sh0=Lb[0]+off[0]
want=[sh0+rot((np.asarray(hp[k])-Lb[0])[None])[0] for k in (0,1)]
got=[np.asarray(p_) for _i,_s,p_ in hl]
print("rider handles", np.round(got,3).tolist(), "want", np.round(want,3).tolist())
check("overlay: the rider's edge handles turn with the head too", len(got)==2 and all(np.allclose(g,w,atol=1e-2) for g,w in zip(got,want)))
eui._st["env"]=None; eui._st["sel"]=set()
# off again
env.set_ride(ob, Bm, None); sc.frame_set(10); upd()
check("ride off: the head deformer bends the mouth itself again", "mouth" in [L.name for L in env.targets(ob,A)])
check("..and the mouth still turns (now by the head deformer directly)", np.allclose(ev("mouth"), rot(m0), atol=5e-3))
Bm.bh_env_ride=A.name
check("Ride On picker: choosing the head sets the ride", env.ride_parent(ob,Bm)==A and Bm.bh_env_ride==A.name)
Bm.bh_env_ride="NONE"
check("..'Nothing' takes it off", env.ride_parent(ob,Bm) is None)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
