"""12-04: point keys with tweens in Smart Actions"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart"); pk = importlib.import_module(mod + ".pointkeys")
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
def at(v):
    ob[sm.prop_name(cid, "X")] = v; sm.apply(ob); return ev_z()
lo, hi = sm.action(sm.data(ob), a["id"]), None
print("range", a.get("start"), a.get("end"))
zs = {v: at(v) for v in (a.get("start", 0.0), a.get("end", 1.0))}
print("z at ends", zs)
check("knob at start: the lid as drawn", abs(list(zs.values())[0] - 0.3) < 1e-4)
check("knob at end: the lid fully down (-0.2)", abs(list(zs.values())[1] + 0.2) < 1e-4)
s0, s1 = a.get("start", 0.0), a.get("end", 1.0)
zm = at(s0 + (s1 - s0) * 0.5)
check("half way = the key at 5 (0.1)", abs(zm - 0.1) < 1e-4)
zq = at(s0 + (s1 - s0) * 0.25)
print("quarter", zq)
check("..a tween between (0.3 -> 0.1, smooth)", 0.1 < zq < 0.3)
check("the drawing data itself never changes", abs(mid_z(d) - 0.3) < 1e-6)
check("modifier is first in the stack", ob.modifiers[0].name == pk.MOD)
# re-edit: keys come back, cancel keeps them
sm.begin_edit(ctx, ob, a["id"])
check("re-edit: the keys come back as drawings", pk.frame_at(L, B + 10) is not None and
      abs(pk.frame_at(L, B + 10).drawing.attributes["position"].data[1].vector.z + 0.2) < 1e-5)
check("..and nothing extra plays while editing", "bh_pk" not in d.attributes)
sm.end_edit(ctx, False)
check("Cancel: keys still stored, frames gone", sm.action(sm.data(ob), a["id"]).get("pts", {}).get("Lid") and
      sorted(f.frame_number for f in L.frames) == [1])
print("ALL OK" if ok else "SOME FAILED")
