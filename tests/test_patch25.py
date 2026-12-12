import bpy, addon_utils, importlib, numpy as np, math
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); cd=importlib.import_module(mod+".curvedata"); sx=importlib.import_module(mod+".shapes_extra")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("C"); ob=bpy.data.objects.new("C",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
m=bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
L=gp.layers.new("a")
def shape(pts, cyclic=True, bezier=True):
    """a fresh drawing with one curve; handles a third of the way to the neighbours (like the Pen)."""
    for f in list(L.frames): L.frames.remove(f.frame_number)
    d=L.frames.new(1).drawing; d.add_strokes([len(pts)])
    for i,p in enumerate(pts): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    if bezier:
        d.set_types(type='BEZIER')
        r=cd.read(d); P=r.p("position"); n=len(P)
        hl=np.array([P[i]+(P[(i-1)%n]-P[i])/3 for i in range(n)]); hr=np.array([P[i]+(P[(i+1)%n]-P[i])/3 for i in range(n)])
        r.set_p("handle_left",hl,'FLOAT_VECTOR'); r.set_p("handle_right",hr,'FLOAT_VECTOR')
        r.set_p("handle_type_left",np.zeros(n,np.int8),'INT8'); r.set_p("handle_type_right",np.zeros(n,np.int8),'INT8')
        r.set_c("cyclic",np.array([cyclic]),'BOOLEAN'); cd.write(d,r)
    else:
        d.strokes[0].cyclic=cyclic
    a=d.attributes.get(".selection") or d.attributes.new(".selection",'BOOLEAN','POINT'); a.data.foreach_set("value",np.ones(len(pts),bool))
    return d
def result(d):
    r=cd.read(d); return r, r.p("position")[:, [0,2]]
def symmetric(P, ax=0.0, tol=1e-4):
    """every point has a mirror partner"""
    M=P.copy(); M[:,0]=2*ax-M[:,0]
    return all(np.min(np.linalg.norm(P-q,axis=1))<tol for q in M)
bpy.ops.object.mode_set(mode='EDIT')
# 1. a closed hexagon crossing the mirror line (x=0.4) -> ONE symmetric shape
hexa=[(math.cos(a)+0.9, math.sin(a)) for a in np.linspace(0,2*math.pi,6,endpoint=False)]
d=shape(hexa); n,notes=sx.symmetrize(ctx, ob, Vector((0.4,0,0)))
r,P=result(d)
print("hex", r.offs.tolist(), np.round(P,2).tolist(), notes)
check("closed shape crossing the line -> one closed symmetric shape", r.n_curves==1 and bool(r.c("cyclic")[0]) and symmetric(P,0.4))
check("..it keeps the bigger side (all of it right of the line is kept)", P[:,0].max()>1.85 and P[:,0].min()< -1.0)
# 2. a closed half face: two vertices on the line -> one closed shape
half=[(0,1),(0.8,0.9),(1,0),(0.6,-0.9),(0,-1)]
d=shape(half); n,notes=sx.symmetrize(ctx, ob, Vector((0,0,0)))
r,P=result(d)
check("closed half shape with 2 points on the line -> one shape of 8 points", r.n_curves==1 and len(P)==8 and symmetric(P))
hl,hr=r.p("handle_left")[:, [0,2]], r.p("handle_right")[:, [0,2]]
i_top=int(np.argmin(np.linalg.norm(P-np.array([0,1]),axis=1)))
check("..the seam handles mirror each other (no kink)", abs(hl[i_top][0]+hr[i_top][0])<1e-4 and abs(hl[i_top][1]-hr[i_top][1])<1e-4)
# 3. touching at one vertex only -> one shape (figure 8)
tri=[(0,0),(1,0.5),(1,-0.5)]
d=shape(tri); n,notes=sx.symmetrize(ctx, ob, Vector((0,0,0)))
r,P=result(d)
check("closed shape touching the line at one point -> one shape", r.n_curves==1 and symmetric(P))
# 4. not reaching the line -> a separate copy + a note
d=shape([(2,0),(3,0),(3,1),(2,1)]); n,notes=sx.symmetrize(ctx, ob, Vector((0,0,0)))
r,P=result(d)
check("shape that doesn't reach the line -> mirrored copy, with an explanation", r.n_curves==2 and notes and symmetric(P))
fid=r.c("fill_id")
# 5. open line crossing once -> one open symmetric line
d=shape([(-0.5,0),(1,0.5),(1.5,1.5)], cyclic=False); n,notes=sx.symmetrize(ctx, ob, Vector((0,0,0)))
r,P=result(d)
check("open line crossing the line once -> one open symmetric line", r.n_curves==1 and not r.c("cyclic")[0] and symmetric(P))
# 6. Hide Line keeps the handles
d=shape([(0,0),(1,0),(1,1),(0,1)])
before=cd.read(d)
s=np.zeros(4,bool); s[1]=s[2]=True; d.attributes[".selection"].data.foreach_set("value",s)
sx.hide_line(ob)
r=cd.read(d); op=r.p("opacity")
idx=[i for i in range(r.n_points) if op[i]<1e-3]; s=np.zeros(r.n_points,bool); s[idx]=True; d.attributes[".selection"].data.foreach_set("value",s)
sx.hide_line(ob); after=cd.read(d)
check("Hide Line + show again: points AND handles exactly as before",
      np.allclose(before.p("position"),after.p("position"),atol=1e-5) and np.allclose(before.p("handle_left"),after.p("handle_left"),atol=1e-4) and np.allclose(before.p("handle_right"),after.p("handle_right"),atol=1e-4))
check("..and the curves are still Bezier for Blender (handle attributes in use)", after.c("curve_type")[0]==2 and d.attributes.get("handle_left") is not None)
# 7. library: automatic handles baked, circle round
shapes=sx.load_library(force=True); c=shapes["Circle"]
tl=c.p("handle_type_left")
print("circle types", tl.tolist() if tl is not None else None)
check("library shapes have no stale automatic handles", tl is None or not np.isin(tl,(1,2)).any())
P=c.p("position")[:, [0,2]]; H=c.p("handle_right")[:, [0,2]]; cen=P.mean(0); rad=np.linalg.norm(P-cen,axis=1).mean()
ratio=np.linalg.norm(H-P,axis=1).mean()/rad
print("circle handle/radius", round(ratio,3))
# 8. a placed shape is selected with its handles
L2=gp.layers.new("b"); src=shapes["Star"]; p=src.p("position"); u0,u1,v0,v1=p[:,0].min(),p[:,0].max(),p[:,2].min(),p[:,2].max()
f=lambda q: np.c_[(q[:,0]-u0)/(u1-u0), np.zeros(len(q)), (q[:,2]-v0)/(v1-v0)]
gp.layers.active=L2; sx.place_shape(ctx, ob, L2, src, f)
d2=L2.current_frame().drawing
check("placed shape: its points and handles are selected (they move together)",
      all(d2.attributes.get(n) is not None and all(x.value for x in d2.attributes[n].data) for n in (".selection",".selection_handle_left",".selection_handle_right")))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
