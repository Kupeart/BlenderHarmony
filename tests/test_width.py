import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; sc.bh_character=ob
L=gp.layers.new("arm"); d=L.frames.new(1).drawing
pts=[(x,0,0.3) for x in np.linspace(-0.8,0.8,9)]
d.add_strokes([len(pts)])
for i,p in enumerate(pts): d.attributes["position"].data[i].vector=p
for pt in d.strokes[0].points: pt.radius=0.05
core.create_peg(ctx, ob, L, Vector((0,0,0))); ctx.view_layer.update()
e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
D=env.layer_of(ob,e); dd=D.frames.new(1).drawing; dd.add_strokes([4,1])
for i,p in enumerate([(-1,0,-1),(1,0,-1),(1,0,1),(-1,0,1),(0,0,0)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
P,nc,msg=env.read_mesh(dd); T=env.triangulate(P,nc)
env.set_targets(ob,e,["arm"]); env.set_mesh(ob,e,P,nc,T)
def radius():
    dg=ctx.evaluated_depsgraph_get(); x=ob.evaluated_get(dg).data.layers["arm"].current_frame().drawing
    a=np.zeros(len(x.attributes["radius"].data),np.float32); x.attributes["radius"].data.foreach_get("value",a); return a
R=env.rest_array(e)
def pose(Pn):
    for bp,p in zip(env.live(e),Pn): bp.co=Vector(p)
    e.data.update_tag(); ob.data.update_tag(); ctx.view_layer.update()
check("Width Follows is OFF by default (12-05 approved)", not e.bh_env_width); e.bh_env_width=True
pose(R); r0=radius()
check("at rest: widths unchanged", np.allclose(r0,0.05,atol=1e-5))
pose(R*2); r=radius(); print("scaled x2 radius", r[[0,4,8]])
check("deformer scaled 2x: lines twice as thick", np.allclose(r,0.1,atol=2e-3))
rot=lambda Q: np.stack([-Q[:,2],Q[:,1],Q[:,0]],1)
pose(rot(R)); r=radius()
check("turned 90 degrees: widths unchanged", np.allclose(r,0.05,atol=1e-3))
pose(R*np.array([0.5,1,1])); r=radius(); print("squeezed radius", r[[0,4,8]])
check("squeezed to half the width: lines thinner (x sqrt 0.5)", np.allclose(r,0.05*math.sqrt(0.5),atol=2e-3))
Q=R.copy(); Q[4]=[0,0,0.5]; pose(Q); r=radius(); print("centre pulled up: radius along the line", np.round(r,4))
check("centre pulled up: the line above it is squeezed -> thinner in the middle than at the ends", r[4]<r[0]-1e-3)
e.bh_env_width=False; pose(R*2); r=radius()
check("Width Follows off: scaling keeps the widths", np.allclose(r,0.05,atol=1e-5))
e.bh_env_width=True; e.bh_env_soft=0.0; pose(R*2); r=radius(); print("soft 0 scaled radius", r[[0,4,8]])
check("Soft 0 (triangles): scaled 2x -> twice as thick too", np.allclose(r,0.1,atol=2e-3))
pose(R); r=radius()
check("..back at rest: unchanged", np.allclose(r,0.05,atol=1e-5))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
