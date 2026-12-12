import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); ops=importlib.import_module(mod+".ops")
cd=importlib.import_module(mod+".curvedata"); sx=importlib.import_module(mod+".shapes_extra")
cx=importlib.import_module(mod+".canvas_extra"); tw=importlib.import_module(mod+".tween")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("C"); ob=bpy.data.objects.new("C",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
m=bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.show_fill=True; gp.materials.append(m)
L=gp.layers.new("face"); d=L.frames.new(1).drawing
def setpts(d, c0, pts):
    for i,p in enumerate(pts): d.attributes["position"].data[c0+i].vector=p
# a half shape: open, ends on x=0 ; plus a closed square to the right
d.add_strokes([3,4])
setpts(d,0,((0,0,1),(1,0,0.5),(0,0,0)))
setpts(d,3,((2,0,0),(3,0,0),(3,0,1),(2,0,1)))
d.set_types(type='BEZIER') if hasattr(d,"set_types") else None
cyc=d.attributes.get("cyclic") or d.attributes.new("cyclic",'BOOLEAN','CURVE'); cyc.data[1].value=True
# roundtrip
before=cd.read(d); cd.write(d, before); after=cd.read(d)
check("read/write keeps everything", np.allclose(before.p("position"), after.p("position")) and np.array_equal(before.offs, after.offs))
bpy.ops.object.mode_set(mode='EDIT')
sel=d.attributes.get(".selection") or d.attributes.new(".selection",'BOOLEAN','POINT')
sel.data.foreach_set("value", np.ones(7,bool))
n,_notes=sx.symmetrize(ctx, ob, Vector((0,0,0)))
r=cd.read(d)
print("offs", r.offs.tolist(), "cyc", r.c("cyclic").tolist())
check("Symmetrize: the half shape became one closed shape of 4 points", r.n_curves==3 and r.offs[1]==4 and bool(r.c("cyclic")[0]))
P=r.p("position")
check("..its new point is the mirror image (-1, 0.5)", np.allclose(P[3], (-1,0,0.5), atol=1e-5))
check("Symmetrize: the square got a mirrored copy on the left", np.allclose(sorted(P[r.offs[2]:r.offs[3],0]), [-3,-3,-2,-2], atol=1e-5))
fill=r.c("fill_id")
check("..with its own fill", fill is None or fill[2]!=fill[1] or fill[1]==0)
# Hide line: segment 0-1 of the square (curve 1)
s=np.zeros(r.n_points,bool); a=r.offs[1]; s[a]=s[a+1]=True
d.attributes[".selection"].data.foreach_set("value", s)
pos_before=cd.read(d).p("position").copy()
res=sx.hide_line(ob)
r2=cd.read(d); op=r2.p("opacity"); a,b=r2.offs[1],r2.offs[2]
print("hide:", res, "pts", b-a, "opac", np.round(op[a:b],2).tolist())
check("Hide Line: segment hidden (2 helper points next to it)", res=='HIDDEN' and b-a==6 and (op[a:b]<1e-3).sum()==2)
# toggle back: select the same two (non-helper) points again
s=np.zeros(r2.n_points,bool); hp=r2.p("bh_helper")
idx=[i for i in range(a,b) if op[i]<1e-3]; s[idx]=True
d.attributes[".selection"].data.foreach_set("value", s)
res=sx.hide_line(ob); r3=cd.read(d); a,b=r3.offs[1],r3.offs[2]
check("Hide Line again: line back, helpers gone, shape unchanged", res=='SHOWN' and b-a==4 and np.allclose(r3.p("position"), pos_before, atol=1e-5) and (r3.p("opacity")[a:b]>0.99).all())
# whole shape -> hide_stroke
s=np.zeros(r3.n_points,bool); s[a:b]=True; d.attributes[".selection"].data.foreach_set("value", s)
res=sx.hide_line(ob)
check("Hide Line on a whole shape: its stroke hidden", res=='HIDDEN' and bool(cd.read(d).c("hide_stroke")[1]))
# library
shapes=sx.load_library(force=True)
print("shapes:", list(shapes), sx._lib["error"])
check("Shape library read from the file (Circle, square, triangle, Star)", {"Circle","square","triangle","Star"} <= set(shapes))
check("..and nothing of it left in this file", not [o for o in bpy.data.objects if o.library] and not bpy.data.libraries)
L2=gp.layers.new("new part")
src=shapes["Star"]; p=src.p("position"); u0,u1,v0,v1=p[:,0].min(),p[:,0].max(),p[:,2].min(),p[:,2].max()
f=lambda q: np.c_[(q[:,0]-u0)/(u1-u0)*2+5, np.zeros(len(q)), (q[:,2]-v0)/(v1-v0)*2]
gp.layers.active=L2
nc0,k=sx.place_shape(ctx, ob, L2, src, f)
d2=L2.current_frame().drawing; r4=cd.read(d2)
check("Insert shape: star added to the empty part, filling the dragged box", r4.n_curves==1 and np.allclose([r4.p('position')[:,0].min(), r4.p('position')[:,0].max()],[5,7],atol=1e-4))
check("..with the current colour and a fill", r4.c("fill_id") is not None and r4.c("fill_id")[0]!=0)
# shape order in edit mode
gp.layers.active=L; d=L.current_frame().drawing; print("same d?", cd.read(d).n_curves)
s=np.zeros(cd.read(d).n_points,bool); s[:4]=True; d.attributes[".selection"].data.foreach_set("value", s)
first=cd.read(d).p("position")[0].copy(); L2.lock=True
bpy.ops.bh.shape_order(direction="TOP"); L2.lock=False
r5=cd.read(d)
check("PgUp (Shift): selected shape to the front (last in the layer)", np.allclose(r5.p("position")[r5.offs[-2]], first))
bpy.ops.object.mode_set(mode='OBJECT')
# key all
peg=core.create_peg(ctx, ob, L, Vector((0,0,0))); peg2=core.create_peg(ctx, ob, L2, Vector((5,0,0)))
bpy.ops.bh.key_all(every=True)
check("Keyframe All (Shift = every peg): every peg keyed", all(p.animation_data and p.animation_data.action for p in (peg,peg2)))
mine,others=cx._peg_key_frames(ob)
check("Timeline marks: peg key frames found", 1 in mine or 1 in others)
# multi-layer tween
for Lx in (L,L2):
    Lx.frames.copy(1,11)
    dd=next(f for f in Lx.frames if f.frame_number==11).drawing
    a_=dd.attributes["position"]; buf=np.zeros(len(a_.data)*3,np.float32); a_.data.foreach_get("vector",buf); buf=buf.reshape(-1,3); buf[:,2]+=1; a_.data.foreach_set("vector",buf.ravel())
sc.frame_set(6)
bpy.ops.object.mode_set(mode='EDIT')
for Lx in gp.layers: Lx.lock=False
job=tw.MultiTween(ctx, ob)
job.preview(0.5)
ok2=True
for j in job.jobs:
    zz=np.zeros(len(j.d.attributes["position"].data)*3,np.float32); j.d.attributes["position"].data.foreach_get("vector",zz)
    da=next(f for f in j.layer.frames if f.frame_number==1).drawing; z0=np.zeros_like(zz); da.attributes["position"].data.foreach_get("vector",z0)
    ok2 &= np.allclose(zz.reshape(-1,3)[:,2], z0.reshape(-1,3)[:,2]+0.5, atol=1e-4)
check("Tween works on every unlocked part at once (2 parts, halfway)", len(job.jobs)==2 and ok2)
job.cancel()
check("..cancel removes the inbetweens", all(6 not in [f.frame_number for f in Lx.frames] for Lx in (L,L2)))
sc_=bpy.context.scene
if ctx.mode in {'PAINT_GREASE_PENCIL','EDIT_GREASE_PENCIL'}:
    sc_.bh_autolock=True; L2.lock=True
    check("..Auto Lock's locks don't stop a tween (12-11)", len(tw.MultiTween(ctx, ob).jobs)==2)
sc_.bh_autolock=False; L2.lock=True
check("..locked parts are left out (Auto Lock off)", len(tw.MultiTween(ctx, ob).jobs)==1)
print("select mode:", sc.tool_settings.gpencil_selectmode_edit)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
