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
K=0.5523
def cubic(p0,h1,h2,p1,t):
    t=np.asarray(t)[:,None]; return (1-t)**3*p0+3*t*(1-t)**2*h1+3*t*t*(1-t)*h2+t**3*p1
# the rest outline: a circle (4 points with circle handles), counter-clockwise in x/z
C=np.array([(0,0,-1),(1,0,0),(0,0,1),(-1,0,0)],float)
TAN=np.array([(1,0,0),(0,0,1),(-1,0,0),(0,0,-1)],float)
CHL=C-K*TAN; CHR=C+K*TAN
# the part: A = points sitting exactly on the outline's edge 0->1 (a plain point line); B = a long Bezier S inside
L=gp.layers.new("head"); d=L.frames.new(1).drawing
tA=np.linspace(0,1,15); A=cubic(C[0],CHR[0],CHL[1],C[1],tA)
B=np.array([(-0.6,0,-0.3),(0.0,0,0.0),(0.6,0,0.3)]); BHL=np.array([(-0.8,0,-0.3),(-0.25,0,-0.25),(0.4,0,0.3)])
BHR=np.array([(-0.4,0,-0.3),(0.25,0,0.25),(0.8,0,0.3)])
D_=cd.Drawing(); D_.offs=np.array([0,len(A),len(A)+3],np.int32)
P=np.vstack([A,B]); D_.set_p("position",P,'FLOAT_VECTOR'); D_.set_p("radius",np.full(len(P),0.01),'FLOAT')
D_.set_p("handle_left",np.vstack([A,BHL]),'FLOAT_VECTOR'); D_.set_p("handle_right",np.vstack([A,BHR]),'FLOAT_VECTOR')
D_.set_p("handle_type_left",np.r_[np.zeros(len(A)),[0,3,0]].astype(np.int8),'INT8')
D_.set_p("handle_type_right",np.r_[np.zeros(len(A)),[0,3,0]].astype(np.int8),'INT8')
D_.set_c("curve_type",np.array([1,2],np.int8),'INT8'); D_.set_c("cyclic",np.array([False,False]),'BOOLEAN')
cd.write(d,D_)
peg=core.create_peg(ctx, ob, L, Vector((0,0,0))); ctx.view_layer.update()
e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
DL=env.layer_of(ob,e)
# the outline drawn with the Pen WITH handles (a Bezier curve in the deformer layer)
f=DL.frames.new(1); dd=f.drawing
M_=cd.Drawing(); M_.offs=np.array([0,4],np.int32); M_.set_p("position",C,'FLOAT_VECTOR')
M_.set_p("handle_left",CHL,'FLOAT_VECTOR'); M_.set_p("handle_right",CHR,'FLOAT_VECTOR')
M_.set_p("handle_type_left",np.full(4,3,np.int8),'INT8'); M_.set_p("handle_type_right",np.full(4,3,np.int8),'INT8')
M_.set_c("curve_type",np.array([2],np.int8),'INT8'); M_.set_c("cyclic",np.array([True]),'BOOLEAN'); cd.write(dd,M_)
rb=[]
Pm,nc,msg=env.read_mesh(dd,rb)
check("read the Bezier outline: 4 points + their handles as rest bends", Pm is not None and nc==[4] and len(rb)==2 and np.abs(rb[1]).max()>0.05)
T=env.triangulate(Pm,nc)
env.set_targets(ob,e,["head"]); env.set_mesh(ob,e,Pm,nc,T,rb)
hp=env.handle_points(e,0)
check("the deformer's handles sit where they were drawn", np.allclose(hp[0],CHL[0],atol=1e-5) and np.allclose(hp[1],CHR[0],atol=1e-5))
w=dd.attributes.get("handle_right"); HRw=np.zeros(12,np.float32); w.data.foreach_get("vector",HRw)
check("Edit Deformer shows the same Bezier outline again (handles written back)", np.allclose(HRw.reshape(4,3),CHR,atol=1e-5))
def ev_draw():
    dg=ctx.evaluated_depsgraph_get(); x=ob.evaluated_get(dg).data.layers["head"].current_frame().drawing
    def g(nm):
        a=np.zeros(len(x.attributes[nm].data)*3,np.float32); x.attributes[nm].data.foreach_get("vector",a); return a.reshape(-1,3).astype(float)
    return g("position"),g("handle_left"),g("handle_right")
p0,hl0,hr0=ev_draw()
check("at rest nothing moves (points and handles)", np.allclose(p0,P,atol=1e-4) and np.allclose(hl0[len(A):],BHL,atol=1e-4) and np.allclose(hr0[len(A):],BHR,atol=1e-4))
# ---- pose: pull the top point up and to the right, the right point out, and curve the top's right handle
bps=env.live(e)
bps[2].co=Vector((0.3,0,1.6)); bps[1].co=Vector((1.35,0,0.25))
BL,BR=env.bends(e); BR[2]=[-0.3,0,0.35]; env.set_bends(e,BL,BR)
e.data.update_tag(); ob.data.update_tag(); ctx.view_layer.update()
p1,hl1,hr1=ev_draw()
loop=env.outline_curve(e,samples=400)[0]
def dist_to(poly,Q):
    d=np.linalg.norm(Q[:,None,[0,2]]-poly[None,:,[0,2]],axis=2); return d.min(1)
dA=dist_to(loop,p1[:len(A)])
print("line on the outline: max distance to the curve now", dA.max())
check("a line sitting ON the rest outline stays on the outline (Bezier all the way)", dA.max()<0.01)
# ---- the line itself: the long S follows the bend along its length
Rm=env.rel_matrix(ob,e,L)
def to_e(X): return (Rm[:3,:3]@X.T).T+Rm[:3,3]
ts=np.linspace(0,1,41)
truth=[];new=[];old=[]
for s_ in range(2):
    a,b=s_,s_+1
    o=cubic(B[a],BHR[a],BHL[b],B[b],ts)
    truth.append(o+env.field_at(ob,e,to_e(o)))
    pb,hb_r,hb_l,pe=p1[len(A)+a],hr1[len(A)+a],hl1[len(A)+b],p1[len(A)+b]
    new.append(cubic(pb,hb_r,hb_l,pe,ts))
    mv=lambda X: X+env.field_at(ob,e,to_e(np.atleast_2d(X)))[0]
    old.append(cubic(mv(B[a]),mv(BHR[a]),mv(BHL[b]),mv(B[b]),ts))
truth,new,old=np.vstack(truth),np.vstack(new),np.vstack(old)
en=np.linalg.norm(new-truth,axis=1).max(); eo=np.linalg.norm(old-truth,axis=1).max()
print("line error: new %.4f  old way (each handle on its own) %.4f"%(en,eo))
check("the bent line follows the field along its length (error < 0.02)", en<0.02)
check("..closer than moving each handle on its own", en<eo)
mid=len(A)+1; a_=hl1[mid]-p1[mid]; b_=hr1[mid]-p1[mid]
cs=np.dot(a_,b_)/np.linalg.norm(a_)/np.linalg.norm(b_)
print("smooth point: cos between its handles", cs)
check("a smooth point stays smooth (its two handles stay on one line)", cs<-0.9999)
# ---- Reach: outside the outline
far=np.array([[2.2,0,0.0]])
mv_inf=env.field_at(ob,e,to_e(far))
e.bh_env_reach=0.2
mv_f=env.field_at(ob,e,to_e(far))
near=np.array([[1.05,0,0.0]]); mv_n=env.field_at(ob,e,to_e(near))
print("outside: infinite", mv_inf, "reach 0.2:", mv_f, "near", mv_n)
check("Reach 0 = Infinite: a point far outside still follows the nearest edge", np.linalg.norm(mv_inf)>0.1)
check("Reach 0.2: far outside -> no movement; just outside -> still moves", np.linalg.norm(mv_f)<1e-6 and np.linalg.norm(mv_n)>0.05)
e.bh_env_reach=0.0
# ---- turning the whole deformer turns the drawing exactly (also with Bezier rest outline)
for bp,r in zip(env.live(e),env.rest(e)): bp.co=r.co.copy()
n=env.n_points(e); env.set_bends(e,np.zeros((n,3)),np.zeros((n,3)))
ang=0.6; Rz=np.array([[math.cos(ang),0,-math.sin(ang)],[0,1,0],[math.sin(ang),0,math.cos(ang)]])
for bp,r in zip(env.live(e),env.rest(e)): bp.co=Vector(Rz@np.array(r.co[:]))
RL,RR=env.rest_bends(e); env.set_bends(e,RL@Rz.T-RL,RR@Rz.T-RR)
e.data.update_tag(); ob.data.update_tag(); ctx.view_layer.update()
p2,hl2,hr2=ev_draw()
check("turning the whole deformer (points + handles) turns the drawing exactly", np.allclose(p2,P@Rz.T,atol=2e-3) and np.allclose(hr2[len(A):],BHR@Rz.T,atol=2e-3))
print("ALL OK" if ok else "SOME FAILED")
