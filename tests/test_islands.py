import bpy, addon_utils, importlib, numpy as np, math
from mathutils import Vector, Matrix
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("B"); ob=bpy.data.objects.new("B",gp); sc.collection.objects.link(ob); sc.bh_character=ob
L=gp.layers.new("brows"); d=L.frames.new(1).drawing
left=[(-1.5+0.1*i,0,0.3-0.05*i) for i in range(8)]; right=[(0.3+0.12*i,0,-0.2) for i in range(8)]
d.add_strokes([8,8])
for i,p in enumerate(left+right): d.attributes["position"].data[i].vector=p
peg=core.create_peg(ctx, ob, L, Vector((0,0,0))); ctx.view_layer.update()
e=env.new_deformer(ctx, ob, "E", peg=core.layer_peg(L), below=L); env.set_targets(ob,e,["brows"])
D=env.layer_of(ob,e); f=D.frames.new(1); dd=f.drawing
o1=[(-1.7,0,-0.2),(-0.6,0,-0.2),(-0.6,0,0.5),(-1.7,0,0.5)]; o2=[(0.1,0,-0.5),(1.4,0,-0.5),(1.4,0,0.1),(0.1,0,0.1)]
inner=[(-1.1,0,0.1),(0.75,0,-0.2)]
dd.add_strokes([4,4,1,1])
for i,p in enumerate(o1+o2+inner): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True; dd.strokes[1].cyclic=True
P,loops,msg=env.read_mesh(dd)
check("two closed outlines = two islands", loops==[4,4] and len(P)==10)
T=env.triangulate(P,loops)
Lset={i for i in range(len(P)) if P[i][0]<-0.3}; Rset=set(range(len(P)))-Lset
check("..triangulated separately (no triangle joins them)", T is not None and all(set(t)<=Lset or set(t)<=Rset for t in T.tolist()))
env.set_mesh(ob,e,P,loops,T)
check("..stored: loops kept, drawing has 2 closed outlines + 2 inner points", env.loops_of(e)==[4,4] and len(D.frames[0].drawing.curve_offsets)-1==4)
def ev():
    dg=ctx.evaluated_depsgraph_get(); x=ob.evaluated_get(dg).data.layers["brows"].current_frame().drawing
    A=np.zeros(48,np.float32); x.attributes["position"].data.foreach_get("vector",A); return A.reshape(-1,3)
rest=ev()
isl=sorted(Lset); c=sum((env.rest(e)[i].co for i in isl), Vector())/len(isl); R=Matrix.Rotation(0.5,3,'Y')
for i in isl: env.live(e)[i].co=c+R@(env.rest(e)[i].co-c)
e.data.update_tag(); ctx.view_layer.update(); now=ev()
want=(np.array(R)@(rest[:8]-np.array(c)).T).T+np.array(c)
print("left err", float(np.abs(now[:8]-want).max()), "right moved", float(np.abs(now[8:]-rest[8:]).max()))
check("turning a whole island turns its brow rigidly", np.abs(now[:8]-want).max()<1e-4)
check("..and the other brow doesn't move at all", np.abs(now[8:]-rest[8:]).max()<1e-6)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
