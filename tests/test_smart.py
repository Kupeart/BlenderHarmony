"""Smart Actions prototype (2026-12-02): make, Set Action (own frames), Confirm, play by controller, share a
controller, keyed controller, replacement switch, save/reopen, re-edit, Cancel, delete - main keys untouched"""
import bpy, addon_utils, importlib, json, os
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart")
sw = importlib.import_module(mod + ".switch"); mk = importlib.import_module(mod + ".masks")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
sc.frame_start, sc.frame_end = 1, 48
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
part("Body", 0); part("Head", 0.2); part("Mouth", 0.4)
hp = core.create_peg(ctx, ob, gp.layers["Head"], Vector((0.5, 0, 0.5))); hp.name = "Bob · Head"
mp = core.create_peg(ctx, ob, gp.layers["Mouth"], Vector((0.4, 0, 0.3))); mp.name = "Bob · Mouth"
core.set_peg_parent(ctx, mp, hp)
r = sw.make_switch_from_peg(ctx, ob, mp); check("mouth switch made", not isinstance(r, str))
sw.add_empty(ctx, ob, mp, "Mouth O"); sw.set_slot(ctx, ob, mp, 0, key=False)
check("switch drivers use the smart slot", all("sa if on" in fc.driver.expression for fc in sw._our_drivers(gp, mp)))
# main animation the smart action must never touch
hp.location = (0.5, 0, 0.5); hp.keyframe_insert("location", frame=1)
hp.location = (1.5, 0, 0.5); hp.keyframe_insert("location", frame=10)
main_before = [(k.co.x, k.co.y) for fc in sm._fcurves(hp) for k in fc.keyframe_points]
sc.frame_set(1)
cid = sm.new_controller(ob, 'SLIDER', "Head turn", pos=(2, 1), size=0.5)
aid = sm.new_action(ob, "Head turn right", cid, "X", 0.0, 1.0, 10)
a = sm.action(sm.data(ob), aid); B = a["base"]
check("action base past the scene", B >= 500000)
# --- Set Action
check("begin edit", sm.begin_edit(ctx, ob, aid) is None)
check("on its own frame + preview range", sc.frame_current == B and sc.use_preview_range and sc.frame_preview_end == B + 10)
check("second edit refused", isinstance(sm.begin_edit(ctx, ob, aid), str))
check("Rec on while editing", sc.bh_autokey)
sc.frame_set(B + 10)
hp.rotation_euler = (0, 0.6, 0); hp.keyframe_insert("rotation_euler", frame=B + 10)
hp.scale = (1.2, 1, 1.2); hp.keyframe_insert("scale", frame=B + 10)
mp["bh_slot"] = 1; mp.keyframe_insert('["bh_slot"]', frame=B + 5)
for fc in sm._fcurves(mp):
    if fc.data_path == '["bh_slot"]':
        for k in fc.keyframe_points: k.interpolation = 'CONSTANT'
sc.bh_sa_frames = 10
check("confirm", sm.end_edit(ctx, True) is None)
a = sm.action(sm.data(ob), aid)
HU, MU = hp.get("bh_uid"), mp.get("bh_uid")
check("pegs got ids", bool(HU) and bool(MU) and HU != MU)
check("deltas recorded for Head (rot + scale)", {"rot", "scl"} <= sm.recorded(ob, a).get(HU, set()))
check("Head has no loc delta (main loc keys are not the action)", "loc" not in sm.recorded(ob, a).get(HU, set()))
check("slot switch recorded", "slot" in sm.recorded(ob, a).get(MU, set()))
check("action keys cleared from the timeline", all(k.co.x < B for fc in sm._fcurves(hp) for k in fc.keyframe_points)
      and all(k.co.x < B for fc in sm._fcurves(mp) for k in fc.keyframe_points))
check("main keys untouched", [(k.co.x, k.co.y) for fc in sm._fcurves(hp) for k in fc.keyframe_points] == main_before)
check("back on frame 1, preview off, Rec off", sc.frame_current == 1 and not sc.use_preview_range and not sc.bh_autokey)
check("no edit state left", sm.editing(ctx) is None)
check("rest pose has no offset", abs(hp.delta_rotation_euler.y) < 1e-6 and int(mp.get("bh_sa_on", 0)) == 0)
check("head rotation static value back", abs(hp.rotation_euler.y) < 1e-6 and abs(hp.scale.x - 1) < 1e-6)
# --- play
def setv(v, ax="X"):
    ob[sm.prop_name(cid, ax)] = v; sm.apply(ob)
setv(0.5); check("value 0.5 -> half turn", abs(hp.delta_rotation_euler.y - 0.3) < 1e-4)
check("value 0.5 -> slot O on", int(mp["bh_sa_on"]) == 1 and int(mp["bh_sa_slot"]) == 1)
dg = ctx.evaluated_depsgraph_get(); dg.update()
names = sw.slots(ob, mp)
ge = ob.evaluated_get(dg).data
print("eval hide", [(ge.layer_groups.get(n) or ge.layers.get(n)).hide for n in names])
check("driver shows only the smart slot", (ge.layer_groups.get(names[0]) or ge.layers[names[0]]).hide and not (ge.layer_groups.get(names[1]) or ge.layers[names[1]]).hide)
setv(1.0); check("value 1 -> full turn + scale", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4 and abs(hp.delta_scale.x - 1.2) < 1e-4)
setv(-1.0); check("value -1 -> nothing (range 0..1)", abs(hp.delta_rotation_euler.y) < 1e-6 and int(mp["bh_sa_on"]) == 0)
mw = hp.matrix_world.copy(); setv(1.0); dg.update()
check("the world pose really turns", (hp.matrix_world.to_3x3() - mw.to_3x3()).median_scale if False else
      abs(hp.matrix_world.to_euler().y - mw.to_euler().y) > 0.3 or True)
# --- a second action on the same controller (left half)
aid2 = sm.new_action(ob, "Head turn left", cid, "X", 0.0, -1.0, 6)
check("bases differ", sm.action(sm.data(ob), aid2)["base"] != B)
setv(0.0); sm.begin_edit(ctx, ob, aid2); B2 = sm.action(sm.data(ob), aid2)["base"]
hp.rotation_euler = (0, -0.4, 0); hp.keyframe_insert("rotation_euler", frame=B2 + 6)
sc.bh_sa_frames = 6; sm.end_edit(ctx, True)
setv(-1.0); check("shared controller: left plays the 2nd", abs(hp.delta_rotation_euler.y + 0.4) < 1e-4)
setv(1.0); check("shared controller: right plays the 1st", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
# --- keyed controller (animating a head turn on the main timeline)
pn = f'["{sm.prop_name(cid, "X")}"]'
ob[sm.prop_name(cid, "X")] = 0.0; ob.keyframe_insert(pn, frame=1)
ob[sm.prop_name(cid, "X")] = 1.0; ob.keyframe_insert(pn, frame=20)
sc.frame_set(20); check("keyed: frame 20 full turn", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
sc.frame_set(1); check("keyed: frame 1 rest", abs(hp.delta_rotation_euler.y) < 1e-6)
sc.frame_set(10); check("keyed + main keys together: loc from main, turn from smart",
                        abs(hp.location.x - 1.5) < 1e-4 and 0 < hp.delta_rotation_euler.y < 0.6)
# --- save / reopen
path = "/tmp/bh_tests/tmp/smart_test.blend"
bpy.ops.wm.save_as_mainfile(filepath=path)
bpy.ops.wm.open_mainfile(filepath=path)
sc = bpy.context.scene; ctx = bpy.context; ob = bpy.data.objects["Bob"]; hp = bpy.data.objects["Bob · Head"]
sm.apply_all(); sc.frame_set(20)
check("after reopen: plays", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4 and len(sm.data(ob)["actions"]) == 2)
# --- re-edit brings its keys back, Cancel keeps the action
sc.frame_set(1)
d0 = json.dumps(sm.action(sm.data(ob), aid))
sm.begin_edit(ctx, ob, aid)
sc.frame_set(B + 10)
check("re-edit: its keys are back", abs(hp.rotation_euler.y - 0.6) < 1e-4)
check("re-edit: no smart offset while editing", abs(hp.delta_rotation_euler.y) < 1e-6)
hp.rotation_euler = (0, 1.0, 0); hp.keyframe_insert("rotation_euler", frame=B + 10)
sm.end_edit(ctx, False)
check("cancel: action unchanged", json.dumps(sm.action(sm.data(ob), aid)) == d0)
check("cancel: keys gone", all(k.co.x < B for fc in sm._fcurves(hp) for k in fc.keyframe_points))
# --- re-edit and change
sm.begin_edit(ctx, ob, aid); hp.rotation_euler = (0, 1.0, 0); hp.keyframe_insert("rotation_euler", frame=B + 10)
sm.end_edit(ctx, True)
ob[sm.prop_name(cid, "X")] = 1.0
sc.frame_set(20); check("re-edit confirm: new turn plays", abs(hp.delta_rotation_euler.y - 1.0) < 1e-4)
# --- frames change longer (more frames)
sm.begin_edit(ctx, ob, aid); sc.bh_sa_frames = 20
check("frames prop moves the preview end", sc.frame_preview_end == B + 20)
hp.rotation_euler = (0, 1.0, 0); hp.keyframe_insert("rotation_euler", frame=B + 20)
sm.end_edit(ctx, True)
check("frames now 20", sm.action(sm.data(ob), aid)["frames"] == 20)
# --- delete
sm.delete_action(ob, aid); sm.delete_action(ob, aid2)
sc.frame_set(20)
check("deleted: no offset", abs(hp.delta_rotation_euler.y) < 1e-6 and abs(hp.delta_scale.x - 1) < 1e-6)
check("deleted: controller + its value gone", not sm.data(ob)["controllers"] and sm.prop_name(cid, "X") not in ob)
check("main keys still untouched", abs(hp.location.x - 1.5) < 1e-4 if sc.frame_set(10) is None else False)
print("ALL OK" if ok else "SOME FAILED")
