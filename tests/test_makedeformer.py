"""Make Deformer (2026-12-01): Puppet pins / Temp Rig bones -> a permanent (Envelope) deformer"""
import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
env = importlib.import_module(mod + ".envelope"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
def arm_layer(name, frames):
    L = gp.layers.new(name)
    for f in frames:
        d = L.frames.new(f).drawing; d.add_strokes([40])
        P = np.zeros((40, 3), np.float32)
        P[:20, 0] = np.linspace(0, 2, 20); P[:20, 2] = 0.15; P[20:, 0] = np.linspace(2, 0, 20); P[20:, 2] = -0.15
        d.attributes["position"].data.foreach_set("vector", P.ravel())
    return L
def evaluated(L):
    ob.data.update_tag(); ctx.view_layer.update()
    return core.layer_points(ob, L, ctx)
def raw(L, f):
    d = next(x for x in L.frames if x.frame_number == f).drawing
    P = np.zeros((len(d.attributes["position"].data), 3), np.float32); d.attributes["position"].data.foreach_get("vector", P.ravel()); return P
sc.frame_set(1)
# ---------------- Puppet
A = arm_layer("arm", [1, 10])
gp.layers.active = A
bpy.ops.object.mode_set(mode='EDIT')
sc.bh_st_mode = 'PUPPET'
s = H._Session(ctx, ob); H._st["ses"] = s
uv, dep = H.to_uv(ob, H.cd.to_world(np.array(core.layer_world_matrix(ob, A)), raw(A, 1)))
lo, hi = uv.min(0), uv.max(0)
s.pins = [[lo.copy(), lo.copy()], [np.array([hi[0], (lo[1] + hi[1]) / 2]), np.array([hi[0], (lo[1] + hi[1]) / 2 + 1.0])]]
s.update(ctx)
posed = core.points_world(ob, A, ctx).copy()
bpy.ops.object.mode_set(mode='OBJECT')
e = H.make_deformer(ctx, s); H._st["ses"] = None
check("Puppet -> Make Deformer: a deformer with 2 pin handles", not isinstance(e, str) and env.drive_kind(e) == 'PUPPET' and len(env.handles(e)) == 2)
check("..the drawing itself is back at rest", np.allclose(raw(A, 1)[:, 2].max(), 0.15, atol=1e-4))
ev = evaluated(A)
check("..and the deformer is made AT REST (the tried pose is dropped)", np.allclose(ev[:, 2].max(), 0.15, atol=2e-3))
pts = env.live(e); pts[env.handles(e)[1]].co.z += 1.0; env.follow_handles(e); env.key_current(ctx, ob, e, force=True)
ev = evaluated(A)
tipz = ev[np.argmax(ev[:, 0]), 2]
check("..posing its pin (as the Animate tool does) bends it (tip up ~1)", 0.6 < tipz < 1.4)
sc.frame_set(10)
ev10 = evaluated(A)
check("..frame 10's drawing is bent too", 0.6 < ev10[np.argmax(ev10[:, 0]), 2] < 1.4)
sc.frame_set(1)
# pose the pin: the mesh follows
pts = env.live(e); h = env.handles(e)[1]
pts[h].co.z -= 1.0
env.follow_handles(e); env.key_current(ctx, ob, e, force=True)
ev = evaluated(A)
check("moving a pin back down: the mesh follows (tip back near 0)", abs(ev[np.argmax(ev[:, 0]), 2]) < 0.35)
# ---------------- Bones
B = arm_layer("leg", [1])
gp.layers.active = B
bpy.ops.object.mode_set(mode='EDIT')
sc.bh_st_mode = 'RIG'
s = H._Session(ctx, ob); H._st["ses"] = s
uvb = H.to_uv(ob, H.cd.to_world(np.array(core.layer_world_matrix(ob, B)), raw(B, 1)))[0]
lo, hi = uvb.min(0), uvb.max(0); mid = (lo[1] + hi[1]) / 2
s.J = [np.array([lo[0], mid]), np.array([(lo[0] + hi[0]) / 2, mid]), np.array([hi[0], mid])]
s.parent = [-1, 0, 1]; s.ang = [0.0, 0.0, math.pi / 2]; s.stretch = [1.0, 1.0, 1.0]; s.root = np.zeros(2)
s.update(ctx)
bpy.ops.object.mode_set(mode='OBJECT')
e2 = H.make_deformer(ctx, s); H._st["ses"] = None
check("Temp Rig -> Make Deformer: a Bones deformer with 3 joints in a chain", not isinstance(e2, str) and env.drive_kind(e2) == 'BONES' and env.handle_parents(e2) == [-1, 0, 1])
evb = evaluated(B)
check("..made at rest too", evb[:, 2].max() < 0.3)
Jr = [np.array([env.live(e2)[h].co.x, env.live(e2)[h].co.z]) for h in env.handles(e2)]
Jn = env.drag_joint(e2, 2, (float(Jr[1][0]), float(Jr[1][1] + np.linalg.norm(Jr[2] - Jr[1]))))
for kk, h in enumerate(env.handles(e2)):
    bp = env.live(e2)[h]; bp.co = (float(Jn[kk][0]), bp.co.y, float(Jn[kk][1]))
env.follow_handles(e2); env.key_current(ctx, ob, e2, force=True)
evb = evaluated(B)
check("..turning the second bone 90 degrees: the far end points up", evb[:, 2].max() > 0.6)
J = env.drag_joint(e2, 2, (float(env.live(e2)[env.handles(e2)[1]].co.x) + 1.0, float(env.live(e2)[env.handles(e2)[1]].co.z)))
check("drag_joint without stretch keeps the bone's length", abs(np.linalg.norm(J[2] - J[1]) - np.linalg.norm(np.array(s.J[2]) - np.array(s.J[1]))) < 0.05)
check("both deformers have a timeline row (their layers)", env.layer_of(ob, e) is not None and env.layer_of(ob, e2) is not None)
# ---------------- driven: no Edit; Bake to Drawings
UI = importlib.import_module(mod + ".envelope_ui")
check("Edit Deformer refuses a driven deformer", isinstance(UI.start_edit(ctx, ob, e2), str))
sc.frame_set(1)
evb = evaluated(B).copy()
r = bpy.ops.bh.deformer_bake(env=e2.name)
check("Bake to Drawings: the deformer is gone", r == {'FINISHED'} and "bh_drive" not in str([o.get("bh_drive") for o in bpy.data.objects if env.is_envelope(o) and o.get("bh_layers") == "leg"]) and env.envelope_of(ob, B) is None)
rb = raw(B, 1)
check("..and the drawing itself now has the bent shape", np.allclose(np.sort(rb[:, 2]), np.sort(evb[:, 2]), atol=1e-3) and rb[:, 2].max() > 0.6)
r = bpy.ops.bh.deformer_remove(env=e.name)
check("Remove: the puppet deformer goes, the arm back at rest", r == {'FINISHED'} and np.allclose(evaluated(A)[:, 2].max(), 0.15, atol=1e-3))
# ---------------- bake with a linked repeat posed differently
C = arm_layer("tail", [1, 5]); C.frames.remove(5); C.frames.copy(1, 5, instance_drawing=True)
check("(setup) frames 1 and 5 share a drawing", next(f for f in C.frames if f.frame_number == 5).drawing.user_count >= 2)
gp.layers.active = C; sc.frame_set(1)
bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'PUPPET'
s = H._Session(ctx, ob); H._st["ses"] = s
uvc = H.to_uv(ob, H.cd.to_world(np.array(core.layer_world_matrix(ob, C)), raw(C, 1)))[0]
lo, hi = uvc.min(0), uvc.max(0); m_ = np.array([hi[0], (lo[1] + hi[1]) / 2])
s.pins = [[lo.copy(), lo.copy()], [m_.copy(), m_ + np.array([0, 1.0])]]; s.update(ctx)
bpy.ops.object.mode_set(mode='OBJECT')
e3 = H.make_deformer(ctx, s); H._st["ses"] = None
pts = env.live(e3); pts[env.handles(e3)[1]].co.z += 1.0; env.follow_handles(e3); env.key_current(ctx, ob, e3, force=True)
sc.frame_set(5); pts = env.live(e3); pts[env.handles(e3)[1]].co.z -= 1.0; env.follow_handles(e3); env.key_current(ctx, ob, e3, force=True)
sc.frame_set(1)
bpy.ops.bh.deformer_bake(env=e3.name)
r1, r5 = raw(C, 1), raw(C, 5)
check("Bake: a linked repeat bent differently gets its own drawing (1 up, 5 down)", r1[:, 2].max() > 0.6 and r5[:, 2].max() < 0.5)
# ---------------- two parts in one transform
for _L in gp.layers: _L.select = False
sc.frame_set(1)
A = arm_layer("upper", [1]); B = arm_layer("lower", [1])
d = B.frames[0].drawing; P = raw(B, 1); P[:, 0] += 2.0; d.attributes["position"].data.foreach_set("vector", P.ravel())
for L_ in (A, B):
    d = L_.frames[0].drawing; a = d.attributes.get(".selection") or d.attributes.new(".selection", 'BOOLEAN', 'POINT')
    a.data.foreach_set("value", [True] * len(a.data))
gp.layers.active = A; B.select = True; A.select = True
bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'PUPPET'
H_ = H
tl = H.target_layers(ctx, ob); #print("TARGET LAYERS", [l.name for l in tl])
s = H._Session(ctx, ob); H._st["ses"] = s
#print("PARTS", [t.l_name for t, *_ in s.parts])
uv = np.concatenate([p[2] for p in s.parts]); lo, hi = uv.min(0), uv.max(0); m_ = np.array([hi[0], (lo[1] + hi[1]) / 2])
s.pins = [[lo.copy(), lo.copy()], [m_.copy(), m_ + np.array([0, 1.0])]]; s.update(ctx)
bpy.ops.object.mode_set(mode='OBJECT')
e = H.make_deformer(ctx, s)
pts = env.live(e); pts[env.handles(e)[1]].co.z += 1.0; env.follow_handles(e); env.key_current(ctx, ob, e, force=True)
#print("RESULT", e if isinstance(e, str) else (e.name, env.env_layers(e)))
evA, evB = evaluated(A), evaluated(B)
check("two parts: one deformer bends both", not isinstance(e, str) and set(env.env_layers(e)) == {"upper", "lower"} and evB[:, 2].max() > 0.6 and evA[:, 2].max() > 0.2)
# ---------------- a stretched bone
for _L in gp.layers: _L.select = False
sc.frame_set(1)
B = arm_layer("leg2", [1]); gp.layers.active = B
bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'RIG'
s = H._Session(ctx, ob); H._st["ses"] = s
uvb = s.parts[0][2]; lo, hi = uvb.min(0), uvb.max(0); mid = (lo[1] + hi[1]) / 2
s.J = [np.array([lo[0], mid]), np.array([(lo[0] + hi[0]) / 2, mid]), np.array([hi[0], mid])]
s.parent = [-1, 0, 1]; s.ang = [0.0, 0.0, 0.0]; s.stretch = [1.0, 1.0, 1.5]; s.root = np.zeros(2)
s.update(ctx)
posed = core.points_world(ob, B, ctx).copy()
bpy.ops.object.mode_set(mode='OBJECT')
e = H.make_deformer(ctx, s)
#print("STRETCH", e.get("bh_stretch") if not isinstance(e, str) else e)
ev = evaluated(B)
#print("posed x max", posed[:, 0].max(), "eval x max", ev[:, 0].max(), "diff", np.abs(ev - posed).max())
print("STRETCH RESULT", e if isinstance(e, str) else "ok")
check("stretched bone: the deformer is made at rest but stays stretchy", not isinstance(e, str) and abs(ev[:, 0].max() - 2.0) < 0.08 and bool(e.get("bh_stretch")))
print("ALL OK" if ok else "SOME FAILED")
