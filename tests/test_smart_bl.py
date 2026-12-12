"""12-03: Smart Actions = real Blender Actions; EVERYTHING keyed in the action's frames plays, ADDED to your own
animation (Moho-like): peg turn, layer opacity, material colour, character custom value"""
import bpy, addon_utils, importlib, json
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
m.grease_pencil.color = (1, 0.5, 0.5, 1)
L = gp.layers.new("Head"); d = L.frames.new(1).drawing; d.add_strokes([3])
hp = core.create_peg(ctx, ob, L, Vector((0.5, 0, 0.5)))
hp.location = (2.0, 0, 1.0)                                  # a peg standing somewhere, not keyed
sc.frame_set(1)
r = bpy.ops.bh.sa_new('EXEC_DEFAULT', name="Fade turn", ctrl='NEW_SLIDER', frames=10)
D = sm.data(ob); a = D["actions"][0]; cid = D["controllers"][0]["id"]; pn = sm.prop_name(cid, "X")
if not sm.editing(ctx): sm.begin_edit(ctx, ob, a["id"])
a = sm.action(sm.data(ob), a["id"]); B = a["base"]
act = bpy.data.actions.get(a.get("bl", ""))
check("Set Action: a real Blender Action 'SA · Fade turn' is on the rig", act is not None and act.name == "SA · Fade turn"
      and hp.animation_data.action == act and gp.animation_data.action == act)
sc.frame_set(B + 10)
hp.rotation_euler = (0, 0.8, 0); hp.keyframe_insert("rotation_euler", index=1, frame=B + 10)
L.opacity = 0.4; L.keyframe_insert("opacity", frame=B + 10)
m.grease_pencil.color = (0.2, 0.5, 0.5, 1); m.grease_pencil.keyframe_insert("color", index=0, frame=B + 10)
sm.end_edit(ctx, True)
a = sm.action(sm.data(ob), a["id"]); act = bpy.data.actions.get(a["bl"])
paths = sorted({fc.data_path for _i, _r, fc in sm._channels(ob, a)})
print("channels", paths)
check("Confirm: the action keeps the turn, the opacity and the colour", any("rotation_euler" == p for p in paths)
      and any(p.endswith(".opacity") for p in paths) and any(p.endswith("color") for p in paths))
check("..your own animation is back (nothing assigned / no stray action), values as before",
      (hp.animation_data is None or hp.animation_data.action is None) and abs(L.opacity - 1.0) < 1e-6
      and abs(m.grease_pencil.color[0] - 1.0) < 1e-6 and abs(hp.rotation_euler.y) < 1e-6 and abs(hp.location.x - 2.0) < 1e-6)
check("..the action is kept with the file (fake user)", act.use_fake_user)
def at(v, f=None):
    ob[pn] = v
    if f is not None: sc.frame_set(f)
    sm.apply(ob); ctx.view_layer.update()
at(1.0)
check("knob at the end: the turn plays (on top), the peg stays where it stands", abs(hp.delta_rotation_euler.y - 0.8) < 1e-4
      and abs(hp.matrix_world.translation.x - 2.0) < 1e-4)
check("..opacity 1.0 -> 0.4 (not keyed by you: written on)", abs(L.opacity - 0.4) < 1e-4)
check("..colour red 1.0 -> 0.2", abs(m.grease_pencil.color[0] - 0.2) < 1e-4)
at(0.0)
check("knob in the middle: half way (opacity 0.7)", abs(L.opacity - 0.7) < 1e-3)
at(-1.0)
check("knob at the start: everything as it was", abs(L.opacity - 1.0) < 1e-6 and abs(m.grease_pencil.color[0] - 1.0) < 1e-6
      and abs(hp.delta_rotation_euler.y) < 1e-6)
# your own animation on the same things: the action ADDS to it
L.opacity = 1.0; L.keyframe_insert("opacity", frame=1); L.opacity = 0.9; L.keyframe_insert("opacity", frame=20)
hp.rotation_euler = (0, 0, 0); hp.keyframe_insert("rotation_euler", index=1, frame=1)
hp.rotation_euler = (0, 0.3, 0); hp.keyframe_insert("rotation_euler", index=1, frame=20)
ob[pn] = -1.0; ob.keyframe_insert(f'["{pn}"]', frame=1); ob[pn] = 1.0; ob.keyframe_insert(f'["{pn}"]', frame=20)
sc.frame_set(20); ctx.view_layer.update()
rot_world = hp.matrix_world.to_euler().y
print("f20 opacity", L.opacity, "rot", hp.rotation_euler.y, "+", hp.delta_rotation_euler.y)
check("with your own keys: frame 20 = your opacity 0.9 + the action's -0.6 = 0.3 (same frame, no lag)", abs(L.opacity - 0.3) < 1e-3)
check("..your turn 0.3 + the action's 0.8", abs(hp.rotation_euler.y - 0.3) < 1e-4 and abs(hp.delta_rotation_euler.y - 0.8) < 1e-4)
sc.frame_set(1); ctx.view_layer.update()
check("..frame 1 (knob at start): just your animation", abs(L.opacity - 1.0) < 1e-3 and abs(hp.delta_rotation_euler.y) < 1e-6)
# re-edit + Cancel keeps the action as it was
n0 = len(sm._channels(ob, a))
sm.begin_edit(ctx, ob, a["id"]); sc.frame_set(B + 5)
hp.location = (3, 0, 1); hp.keyframe_insert("location", index=0, frame=B + 5)
sm.end_edit(ctx, False)
a = sm.action(sm.data(ob), a["id"])
check("re-edit then Cancel: the action as it was, your keys back", len(sm._channels(ob, a)) == n0
      and bpy.data.actions.get(a["bl"]) is not None and hp.animation_data.action is not None
      and hp.animation_data.action.name != a["bl"] and abs(hp.location.x - 2.0) < 1e-6)
check("..no leftover backup actions", not any(x.name.startswith("SA · Fade turn.") for x in bpy.data.actions))
# an old (before 12-03) action converts
D = sm.data(ob)
D["actions"].append({"id": "aold", "name": "Old nod", "ctrl": cid, "axis": "X", "start": 0.0, "end": 1.0, "frames": 4,
    "base": 900000, "folder": "", "deltas": {}, "slots": {},
    "raw": [{"peg": sm.peg_uid(hp), "path": "location", "index": 2, "keys": [[0, 1.0, "LINEAR"], [4, 1.5, "LINEAR"]]}]})
sm.save(ob, D); sm.apply(ob)
o = sm.action(sm.data(ob), "aold")
check("an old Smart Action becomes a Blender Action with its keys", o.get("bl") and not o.get("raw")
      and any(fc.data_path == "location" for _i, _r, fc in sm._channels(ob, o)))
sm.delete_action(ob, "aold")
check("Delete removes its Blender Action", bpy.data.actions.get("SA · Old nod") is None)
print("ALL OK" if ok else "SOME FAILED")
