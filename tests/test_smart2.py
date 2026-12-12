"""Smart Actions round 2 (2026-12-03 night): live drag value, peg rename / copied peg ids, no empty actions left,
re-edit records a peg first posed then, rest pose ignores the smart offset, frame_change_PRE (render), speed"""
import bpy, addon_utils, importlib, time
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); sm = importlib.import_module(mod + ".smart")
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
    return L
part("Body", 0); part("Head", 0.2); part("Arm", 0.4)
hp = core.create_peg(ctx, ob, gp.layers["Head"], Vector((0.5, 0, 0.5))); hp.name = "Bob · Head"
ap = core.create_peg(ctx, ob, gp.layers["Arm"], Vector((0.4, 0, 0.3))); ap.name = "Bob · Arm"
sc.frame_set(1)
cid = sm.new_controller(ob, 'SLIDER', "Turn", pos=(2, 1), size=0.5)
aid = sm.new_action(ob, "Turn", cid, "X", 0.0, 1.0, 10)
check("frame handler runs before evaluation (render gets it)", sm._on_frame in bpy.app.handlers.frame_change_pre
      and sm._on_frame not in bpy.app.handlers.frame_change_post)
sm.begin_edit(ctx, ob, aid); B = sm.action(sm.data(ob), aid)["base"]
hp.rotation_euler = (0, 0.6, 0); hp.keyframe_insert("rotation_euler", frame=B + 10)
sm.end_edit(ctx, True)
check("no empty actions left on pegs", all(p.animation_data is None for p in (hp, ap)) and [x.name for x in bpy.data.actions] == ["SA · Turn"])
# cancel leaves nothing either
sm.begin_edit(ctx, ob, aid); sm.end_edit(ctx, False)
check("cancel: no empty actions", all(p.animation_data is None for p in (hp, ap)) and [x.name for x in bpy.data.actions] == ["SA · Turn"])
# --- live drag value beats the keys
P = sm.prop_name(cid, "X")
ob[P] = 0.0; ob.keyframe_insert(f'["{P}"]', frame=1)
ob[P] = 1.0; ob.keyframe_insert(f'["{P}"]', frame=10)
sc.frame_set(5)
sm._st["live"][(ob.as_pointer(), cid, "X")] = 1.0
sm.apply(ob)
check("dragging (keys elsewhere): the pose follows the knob", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
sm._st["live"].clear(); sm.apply(ob)
check("let go (no Rec): back to its keys", abs(sm.value(ob, cid, "X") - sm._fcurve(ob, f'["{P}"]', 0).evaluate(5)) < 1e-6
      and 0.05 < hp.delta_rotation_euler.y < 0.5)
ob.animation_data_clear(); ob[P] = 1.0; sm.apply(ob)
# --- rest pose ignores the smart offset
check("controller turned: delta on", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
core.store_rest(hp)
ob[P] = 0.0; sm.apply(ob)
hp.rotation_euler = (0, 0.3, 0); core.reset_to_rest(hp)
check("rest pose taken with a turned controller has no turn", abs(hp.rotation_euler.y) < 1e-5)
ob[P] = 1.0; sm.apply(ob)
core.reset_to_rest(hp)
check("reset to rest with a turned controller: own rotation 0, delta kept", abs(hp.rotation_euler.y) < 1e-5 and abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
# --- rename the peg
hp.name = "Bob · Noggin"; sc.frame_set(3); sm.apply(ob)
check("renamed peg still plays", abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
# --- copied peg: keeps nothing / original keeps it
cp = hp.copy(); sc.collection.objects.link(cp); cp.name = "Bob · Head copy"
uid0 = hp["bh_uid"]
m = sm.peg_map(ob, sm.data(ob))
check("copied peg gets its own id, the original keeps it", m.get(uid0) == hp and cp.get("bh_uid") != uid0)
bpy.data.objects.remove(cp)
# --- re-edit: a peg posed for the first time now is recorded
sm.begin_edit(ctx, ob, aid)
ap.location.z += 0.5; ap.keyframe_insert("location", frame=B + 10)
sm.end_edit(ctx, True)
a = sm.action(sm.data(ob), aid)
check("re-edit: newly posed peg recorded", "loc" in sm.recorded(ob, a).get(ap.get("bh_uid"), set()))
check("re-edit: the first peg's turn kept", hp["bh_uid"] in sm.recorded(ob, a))
ob[P] = 1.0; sm.apply(ob)
check("both play", abs(ap.delta_location.z - 0.5) < 1e-4 and abs(hp.delta_rotation_euler.y - 0.6) < 1e-4)
# --- pose onion: a controller-only key is a pose; its ghost has the turn
po = importlib.import_module(mod + ".poseonion")
ob[P] = 0.0; ob.keyframe_insert(f'["{P}"]', frame=1); ob[P] = 1.0; ob.keyframe_insert(f'["{P}"]', frame=30)
check("onion: the controller's key frames are poses", 30 in po._key_frames(ob))
memo = {}; m30 = po._world_at(hp, 30, memo); memo = {}; m1 = po._world_at(hp, 1, memo)
check("onion: the ghost on that frame is turned by the Smart Action", abs(m30.to_euler().y - m1.to_euler().y - 0.6) < 1e-3)
ob.animation_data_clear(); ob[P] = 1.0
# --- speed: 12 actions x 30 pegs
for i in range(30):
    L = part(f"P{i}", i * 0.1); core.create_peg(ctx, ob, L, Vector((i * 0.1, 0, 0)))
d = sm.data(ob); a0 = sm.action(d, aid)
pegs = core.all_pegs(ob)
for k in range(12):
    nid = sm.new_action(ob, f"A{k}", cid, "X", 0.0, 1.0, 24)
    d = sm.data(ob); x = sm.action(d, nid)
    x["deltas"] = {sm.peg_uid(p): {"rot": [[0, 0.01 * f, 0] for f in range(25)]} for p in pegs}
    sm.save(ob, d)
t0 = time.perf_counter()
for f in range(1, 49):
    sc.frame_set(f)
dt = (time.perf_counter() - t0) / 48
print(f"per frame {dt*1000:.1f} ms")
check("playing 12 actions x 32 pegs is quick (< 15 ms a frame)", dt < 0.015)
# --- a Switch Peg made before Smart Actions (old drivers): upgraded on load, keeps switching
sw = importlib.import_module(mod + ".switch")
part("Mouth", 0.6)
mp = core.create_peg(ctx, ob, gp.layers["Mouth"], Vector((0.6, 0, 0.3))); mp.name = "Bob · Mouth"
sw.make_switch_from_peg(ctx, ob, mp); sw.add_empty(ctx, ob, mp, "Mouth O"); sw.set_slot(ctx, ob, mp, 0, key=False)
for fc in sw._our_drivers(gp, mp):                       # make it old: 'bh_sw != i', no smart props
    d = fc.driver
    for v in [v for v in d.variables if v.name in ("on", "sa")]:
        d.variables.remove(v)
    d.expression = d.expression.replace("(sa if on else bh_sw)", "bh_sw")
for k in ("bh_sa_on", "bh_sa_slot"):
    if k in mp: del mp[k]
ctx.view_layer.update()
check("old-style switch set up", all("sa if on" not in fc.driver.expression for fc in sw._our_drivers(gp, mp)))
check("upgrade on load: 1 switch", sm.upgrade_switches() == 1)
check("..drivers new and ON", all("sa if on" in fc.driver.expression and fc.driver.is_valid for fc in sw._our_drivers(gp, mp)))
def ehide():
    dg = ctx.evaluated_depsgraph_get(); dg.update(); ge = ob.evaluated_get(dg).data
    return [(ge.layer_groups.get(n) or ge.layers.get(n)).hide for n in sw.slots(ob, mp)]
sw.set_slot(ctx, ob, mp, 1, key=False)
check("..normal switching still works", ehide() == [True, False])
mp["bh_sa_on"] = 1; mp["bh_sa_slot"] = 0; mp.update_tag()
check("..and a Smart Action can pick its replacement", ehide() == [False, True])
mp["bh_sa_on"] = 0; mp.update_tag()
check("upgrade runs once", sm.upgrade_switches() == 0)
print("ALL OK" if ok else "SOME FAILED")
