"""n3 (12-12): Tween in-betweens Smart Action controllers, so their POINT KEYS (and peg moves) follow"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart"); pk = importlib.import_module(mod + ".pointkeys"); tw = importlib.import_module(mod + ".tween")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
L = gp.layers.new("Lid"); d = L.frames.new(1).drawing; d.add_strokes([3])
for i, p in enumerate(((0, 0, 0), (0.5, 0, 0.3), (1, 0, 0))): d.attributes["position"].data[i].vector = p
gp.layers.active = L; sc.bh_part_selected = True
sc.frame_set(1)
bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Blink", ctrl='NEW_SLIDER', frames=10)
D = sm.data(ob); a = D["actions"][0]; cid = D["controllers"][0]["id"]; pn = sm.prop_name(cid, "X")
if not sm.editing(ctx): sm.begin_edit(ctx, ob, a["id"])
a = sm.action(sm.data(ob), a["id"]); B = int(a["base"])
def mid_z(dr): return dr.attributes["position"].data[1].vector.z
# key at 5: lid half down, key at 10: fully down
for f, z in ((5, 0.1), (10, -0.2)):
    sc.frame_set(B + f); gp.layers.active = L
    r = bpy.ops.bh.sa_key_points()
    if ctx.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    fr = pk.frame_at(L, B + f)
    fr.drawing.attributes["position"].data[1].vector.z = z
check("Key Points: real copies on the action frames", r == {'FINISHED'} and pk.frame_at(L, B + 5) and pk.frame_at(L, B + 10))
check("..the user's drawing is untouched", abs(mid_z(d) - 0.3) < 1e-6)
sc.frame_set(B); r0 = bpy.ops.bh.sa_key_points()
check("..not on the start frame", r0 == {'CANCELLED'})
sm.end_edit(ctx, True)
a = sm.action(sm.data(ob), a["id"])
check("Confirm: point keys stored for the lid (2 keys)", a.get("pts", {}).get("Lid", {}).get("k") == [5, 10])
check("..the action frames are gone again", sorted(f.frame_number for f in L.frames) == [1])
def ev_z():
    ctx.view_layer.update()
    e = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Lid"].frames[0].drawing
    return e.attributes["position"].data[1].vector.z
s0, s1 = a.get("start", 0.0), a.get("end", 1.0)
# main timeline: the slider keyed at its start on 1, at its end on 21
pn = sm.prop_name(cid, "X")
sc.frame_set(1); ob[pn] = s0; ob.keyframe_insert(f'["{pn}"]', frame=1)
sc.frame_set(21); ob[pn] = s1; ob.keyframe_insert(f'["{pn}"]', frame=21)
for fc in sm._fcurves(ob):
    for k in fc.keyframe_points: k.interpolation = 'CONSTANT'      # (so only the Tween makes an inbetween)
sc.frame_set(11); sm.apply(ob)
z_before = ev_z()
check("frame 11 before tweening: the lid is still open (held key)", abs(z_before - 0.3) < 1e-4)
j = tw.ControllerTween(ctx, ob)
check("Tween finds the animated controller", j.ok and len(j.items) == 1)
j.preview(0.5); zm = ev_z()
check("..50%: the point keys play half way (the key at 5 = 0.1)", abs(zm - 0.1) < 1e-4)
j.preview(0.25); zq = ev_z()
check("..25%: an inbetween of the points (0.3 -> 0.1)", 0.1 < zq < 0.3)
j.cancel(); sm.apply(ob)
check("Esc: back as it was", abs(ev_z() - 0.3) < 1e-4)
j = tw.ControllerTween(ctx, ob); j.preview(0.5); j.apply(ctx)
fc = sm._fcurve(ob, f'["{pn}"]', 0)
check("Enter: the controller is keyed on frame 11 at the half-way value", any(abs(k.co.x - 11) < 1e-4 for k in fc.keyframe_points)
      and abs(fc.evaluate(11) - (s0 + (s1 - s0) * 0.5)) < 1e-5)
sc.frame_set(12); sc.frame_set(11)
check("..and plays from the key", abs(ev_z() - 0.1) < 1e-4)
check("the drawing data itself never changes", abs(mid_z(d) - 0.3) < 1e-6)
print("ALL PASS" if ok else "SOME FAIL")
