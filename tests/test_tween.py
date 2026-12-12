import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); tw=importlib.import_module(mod+".tween")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("B"); ob=bpy.data.objects.new("B",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
L=gp.layers.new("arm"); d=L.frames.new(1).drawing; d.add_strokes([3])
for i,p in enumerate(((0,0,0),(1,0,0),(2,0,0))): d.attributes["position"].data[i].vector=p
sc.frame_set(1); ctx.view_layer.update()
peg=core.create_peg(ctx, ob, L, Vector((0,0,0)))
peg.location=(0,0,0); peg.keyframe_insert("location", frame=1); peg.keyframe_insert("rotation_euler", frame=1); peg.keyframe_insert("scale", frame=1)
peg.location=(2,0,0); peg.keyframe_insert("location", frame=11); peg.keyframe_insert("rotation_euler", frame=11); peg.keyframe_insert("scale", frame=11)
sc.frame_set(6)
j=tw.PegTween(ctx,[peg])
check("peg tween finds the keys around the frame", j.ok)
j.preview(0.25); check("25% = a quarter of the way", abs(peg.location.x-0.5)<1e-4)
j.preview(1.25); check("125% = overshoot", abs(peg.location.x-2.5)<1e-4)
j.preview(0.0); j.apply(ctx)
from bl_ext.user_default.blender_harmony.nodes import _fcurves
keys=sorted({int(k.co.x) for fc in _fcurves(peg.animation_data.action) for k in fc.keyframe_points})
check("apply sets a key on frame 6", 6 in keys)
sc.frame_set(1); sc.frame_set(6); check("..holding the tweened pose (0% = previous)", abs(peg.location.x-0.0)<1e-3)
# drawings
f2=L.frames.copy(1, 11); d2=next(f for f in L.frames if f.frame_number==11).drawing
for i in range(3): d2.attributes["position"].data[i].vector=(i,0,1.0)
sc.frame_set(6)
dj=tw.DrawingTween(ctx, ob, L)
check("drawing tween ready (same shapes before/after)", dj.ok and dj.created)
dj.preview(0.5)
d6=next(f for f in L.frames if f.frame_number==6).drawing
check("50%: points halfway", np.allclose([v.vector[2] for v in d6.attributes["position"].data], 0.5, atol=1e-5))
dj.cancel(); check("cancel removes the new frame", 6 not in [f.frame_number for f in L.frames])
dj=tw.DrawingTween(ctx, ob, L); dj.preview(0.3); dj.apply(ctx)
d6=next(f for f in L.frames if f.frame_number==6).drawing
check("apply keeps the inbetween drawing", np.allclose([v.vector[2] for v in d6.attributes["position"].data], 0.3, atol=1e-5))
d2.add_strokes([2]); sc.frame_set(8)
bad=tw.DrawingTween(ctx, ob, L); check("different shapes -> clear message, nothing changed", not bad.ok and 8 not in [f.frame_number for f in L.frames])
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
