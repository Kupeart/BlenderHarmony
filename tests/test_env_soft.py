import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
L=gp.layers.new("Head"); d=L.frames.new(1).drawing; N=81; d.add_strokes([N])
xs=np.linspace(-0.9,0.9,N)
for i,x in enumerate(xs): d.attributes["position"].data[i].vector=(x,0,0.05)
e=env.new_deformer(ctx, ob, "Env", peg=None, below=L); env.set_targets(ob, e, ["Head"])
D=env.layer_of(ob,e); f=next((q for q in D.frames if q.frame_number==1),None) or D.frames.new(1); dd=f.drawing
outline=[(-1,0,-1),(0,0,-1),(1,0,-1),(1,0,1),(0,0,1),(-1,0,1)]
dd.add_strokes([6,1])
for i,p in enumerate(outline+[(0,0,0)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
Pm,nc,_=env.read_mesh(dd); env.set_mesh(ob,e,Pm,nc,env.triangulate(Pm,nc))
def line_after(move):
    bps=env.live(e); R=env.rest_array(e)
    for i,bp in enumerate(bps): bp.co=Vector(R[i])
    for i,dv in move.items(): bps[i].co=Vector(R[i])+Vector(dv)
    e.data.update_tag(); ctx.view_layer.update()
    x=ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Head"].current_frame().drawing
    A=np.zeros(N*3,np.float32); x.attributes["position"].data.foreach_get("vector",A); return A.reshape(N,3)
inner=6
e.bh_env_soft=0.0
P0=line_after({inner:(0,0,0.5)})
kink0=np.abs(np.diff(P0[:,2],2)).max()
e.bh_env_soft=1.0
check("Smooth (12-05): every mesh point counts (dense weights)", env.is_dense(e) and d.attributes.get(env.attr_names(env._slot(ob,e),"p",7)[1][-1]) is not None)
P1=line_after({inner:(0,0,0.5)})
kink1=np.abs(np.diff(P1[:,2],2)).max()
print("max bend step: triangles", round(float(kink0),5), "soft", round(float(kink1),5), "middle lift", round(float(P0[40,2]),3), round(float(P1[40,2]),3))
check("Soft: no sharp kink (smoother than triangles)", kink1 < kink0*0.5)
check("..the point under the moved mesh point still lifts most", P1[40,2] > 0.45 and P1[40,2] >= P1[:,2].max()-1e-3)
T=line_after({i:(0.3,0,0.2) for i in range(7)})
check("..moving the whole mesh moves the drawing the same", np.allclose(T[:,0], xs+0.3, atol=1e-3) and np.allclose(T[:,2], 0.25, atol=1e-3))
R0=line_after({})
check("..at rest the drawing is where it was", np.allclose(R0[:,0], xs, atol=1e-4))
e.bh_env_soft=0.0
P2=line_after({inner:(0,0,0.5)})
check("Soft 0: back to triangles (same as before)", np.allclose(P2,P0,atol=1e-4))
print("ALL OK" if ok else "SOME FAILED")
