import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
t2=importlib.import_module(mod+".tools2d"); cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
L=gp.layers.new("Eye")
for fn in (1,5):
    d=L.frames.new(fn).drawing; N=200; d.add_strokes([N,40])
    t=np.linspace(0,2*np.pi,N,endpoint=False); P=np.c_[np.cos(t),np.zeros(N),0.5*np.sin(t)]
    for i,p in enumerate(P): d.attributes["position"].data[i].vector=p
    for i in range(40): d.attributes["position"].data[N+i].vector=(i/40,0,1.2)
    d.strokes[0].cyclic=True
    for q in d.strokes[0].points: q.radius=0.02
n=t2.to_curves(ob,L)
D=cd.read(L.frames[0].drawing)
print("converted", n, "points now", [D.curve_range(c)[1]-D.curve_range(c)[0] for c in range(D.n_curves)])
check("Convert to Curves: every line of every frame", n==4)
check("..they are Bezier curves now", all(int(x)==2 for x in D.c("curve_type",1,'INT8')))
check("..with far fewer points", D.curve_range(0)[1]-D.curve_range(0)[0] < 60)
check("..closed stays closed, open stays open", bool(D.c("cyclic",False,'BOOLEAN')[0]) and not bool(D.c("cyclic",False,'BOOLEAN')[1]))
# shape kept: evaluated curve within a hair of the original ellipse
sc.collection.objects.unlink(ob) if False else None
bpy.context.view_layer.update()
ev=ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.layers["Eye"].frames[0].drawing
m=len(ev.attributes["position"].data); A=np.zeros(m*3,np.float32); ev.attributes["position"].data.foreach_get("vector",A); A=A.reshape(-1,3)
off=ev.curve_offsets[1].value; E=A[:off]
err=np.abs(E[:,0]**2+(E[:,2]/0.5)**2-1).max()
print("ellipse error", round(float(err),4))
check("..the shape is kept (ellipse within 3%)", err<0.03)
check("..running it again changes nothing", t2.to_curves(ob,L)==0)
print("ALL OK" if ok else "SOME FAILED")
