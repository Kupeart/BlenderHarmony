"""Smart Actions plan (12-03): sides per controller, a 1-action slider runs start -> end, + on the other side
turns it into two sides (keys remapped), range words, the shorter New"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
L = gp.layers.new("Head"); d = L.frames.new(1).drawing; d.add_strokes([3])
hp = core.create_peg(ctx, ob, L, Vector((0.5, 0, 0.5)))
sc.frame_set(1)
r = bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Head turn", ctrl='NEW_SLIDER', frames=10)
D = sm.data(ob); c = D["controllers"][0]; a = D["actions"][0]; cid = c["id"]
check("New slider: one action, the whole slider (start -> end), knob at its start",
      r == {'FINISHED'} and sm.is_full(a) and ob[sm.prop_name(cid, "X")] == -1.0)
check("..its words: 'start -> end'", sm.range_text(a, c) == "start → end")
check("..one + : beyond its start (left)", sm.free_sides(D, c) == [("X", -1)])
sm.begin_edit(ctx, ob, a["id"]); B = a["base"]
hp.rotation_euler = (0, 0.8, 0); hp.keyframe_insert("rotation_euler", frame=B + 10); sm.end_edit(ctx, True)
pn = f'["{sm.prop_name(cid, "X")}"]'
ob[sm.prop_name(cid, "X")] = -1.0; ob.keyframe_insert(pn, frame=1)
ob[sm.prop_name(cid, "X")] = 1.0; ob.keyframe_insert(pn, frame=20)
sc.frame_set(20); sm.apply(ob); full_end = hp.delta_rotation_euler.y
sc.frame_set(1); sm.apply(ob); full_start = hp.delta_rotation_euler.y
check("full slider plays start -> end", abs(full_end - 0.8) < 1e-3 and abs(full_start) < 1e-3)
ax = sm.add_side(ob, cid, "X", -1); sm.begin_edit(ctx, ob, ax); sm.end_edit(ctx, False)
D = sm.data(ob)
sc.frame_set(1); sm.apply(ob); cs = hp.delta_rotation_euler.y; sc.frame_set(20); sm.apply(ob); ce = hp.delta_rotation_euler.y
check("+ then Cancel: the new action is gone, the slider is one full action again, same animation",
      sm.action(D, ax) is None and sm.is_full(sm.action(D, a["id"])) and len(D["actions"]) == 1
      and abs(cs) < 1e-3 and abs(ce - 0.8) < 1e-3)
aid2 = sm.add_side(ob, cid, "X", -1)
D = sm.data(ob); a1 = sm.action(D, a["id"]); a2 = sm.action(D, aid2)
check("+ : the first action now plays middle -> right, the new one middle -> left",
      sm.side_of(a1) == ("X", 1) and sm.side_of(a2) == ("X", -1) and sm.free_sides(D, c) == [])
check("..row words: '-> Right' / '<- Left'", sm.range_text(a1, c) == "→ Right" and sm.range_text(a2, c) == "← Left")
sc.frame_set(20); sm.apply(ob); e2 = hp.delta_rotation_euler.y
sc.frame_set(1); sm.apply(ob); s2 = hp.delta_rotation_euler.y
check("..the controller's keys were remapped: same animation as before (start 0, end 0.8)",
      abs(e2 - 0.8) < 1e-3 and abs(s2) < 1e-3)
sm.begin_edit(ctx, ob, aid2); B2 = a2["base"]
hp.rotation_euler = (0, -0.5, 0); hp.keyframe_insert("rotation_euler", frame=B2 + 12); sm.end_edit(ctx, True)
sc.frame_set(1); ob.animation_data_clear(); ob[sm.prop_name(cid, "X")] = -1.0; sm.apply(ob)
check("knob to the left: the new action plays", abs(hp.delta_rotation_euler.y + 0.5) < 1e-3)
ob[sm.prop_name(cid, "X")] = 1.0; sm.apply(ob)
check("knob to the right: the first one", abs(hp.delta_rotation_euler.y - 0.8) < 1e-3)
r = bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Look", ctrl='NEW_PAD', frames=8)
D = sm.data(ob); cp = D["controllers"][-1]
check("New 2D Pad: first action on the right, + on the 3 other sides",
      sm.side_of(D["actions"][-1]) == ("X", 1) and len(sm.free_sides(D, cp)) == 3)
r = bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Arm", ctrl='NEW_DIAL', deg=60, frames=8)
D = sm.data(ob); cd_ = D["controllers"][-1]
aid3 = sm.add_side(ob, cd_["id"], "X", -1)
check("Dial: + on the other side turns the other way, as far (-60)", sm.action(sm.data(ob), aid3)["end"] == -60.0)
old = {"start": -1.0, "end": 0.0, "axis": "X"}
check("an old free range keeps working and reads in words", sm.range_text(old, c) == "Left → Middle")
print("ALL OK" if ok else "SOME FAILED")
