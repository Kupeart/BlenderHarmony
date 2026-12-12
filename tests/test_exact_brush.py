"""12-05: a Stroke-only None tip never closes; Smooth 0 = exactly the drawn line"""
import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
LC=importlib.import_module(mod+".localcol"); M=importlib.import_module(mod+".materials"); T2=importlib.import_module(mod+".tools2d")
cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
b=LC.ensure_base(); b[M.KIND_KEY]='BOTH'
tip=b.copy(); tip[LC.NONE_KEY]="Bristle Dry"; tip[M.KIND_KEY]='BOTH'      # a tip's own (stale) copy
gp.materials.append(b); gp.materials.append(tip); ob.active_material_index=1
b.bh_kind='STROKE'                                                   # the user picks Stroke under None
check("None: Stroke picked -> a tip draws Stroke too", T2.brush_kind(ob)=='STROKE' and tip.get(M.KIND_KEY)=='STROKE')
L=gp.layers.new("Arm"); d=L.frames.new(1).drawing; N=60; d.add_strokes([N])
t=np.linspace(0,1,N); P=np.c_[t, np.zeros(N), 0.4*np.abs(t-0.5)+0.03*np.sin(40*t)]   # a V with a little wobble
for i,p in enumerate(P): d.attributes["position"].data[i].vector=p
T2.brush_to_shapes(ob,d,[0],T2.brush_kind(ob),0.0)
D=cd.read(d)
check("..the line stays open", not bool(D.c("cyclic",False,'BOOLEAN')[0]))
Q=D.p("position")
check("Smooth 0: every drawn point is kept, exactly", len(Q)==N and np.allclose(Q,P,atol=1e-6))
ctx.view_layer.update()
ev=ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Arm"].frames[0].drawing
m=len(ev.attributes["position"].data); E=np.zeros(m*3,np.float32); ev.attributes["position"].data.foreach_get("vector",E); E=E.reshape(-1,3)
# every evaluated point lies on the drawn polyline (straight segments, no rounding)
def dist_to_poly(q):
    a,bb=P[:-1],P[1:]; ab=bb-a; tt=np.clip(((q-a)*ab).sum(1)/np.maximum((ab*ab).sum(1),1e-12),0,1)
    return np.sqrt((((a+tt[:,None]*ab)-q)**2).sum(1)).min()
err=max(dist_to_poly(q) for q in E)
print("max distance from the drawn line", err)
check("..what shows is exactly the drawn line (no rounding)", err<1e-5)
br=bpy.data.brushes.new("TestPen", mode='PAINT_GREASE_PENCIL')
try:
    sc.tool_settings.gpencil_paint.brush=br
except Exception as e:
    print("brush assign:", e)
g=br.gpencil_settings
for nm,v in (("active_smooth_factor",0.35),("pen_smooth_factor",0.5),("use_settings_postprocess",True),("simplify_pixel_threshold",0.1)):
    if hasattr(g,nm): setattr(g,nm,v)
sc.bh_smooth_on=False
class C: pass
c=C(); c.scene=sc; c.tool_settings=C(); c.tool_settings.gpencil_paint=C(); c.tool_settings.gpencil_paint.brush=br
M.push_smooth(c)
if True:
    left={nm:getattr(g,nm) for nm in ("active_smooth_factor","pen_smooth_factor","use_settings_postprocess","simplify_pixel_threshold") if hasattr(g,nm)}
    print("brush after", left)
    check("Smooth off: the brush's own smoothing / simplify are off too", all(not v for v in left.values()))
else:
    print("(no brush could be made active in background: skipped)")
print("ALL OK" if ok else "SOME FAILED")
