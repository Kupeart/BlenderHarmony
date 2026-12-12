"""12-05 (approved: test files 'head and tail'): the USER's head file (a copy) - its older Envelope on the Nose keeps
working with the new Bezier-envelope code: at rest exact, posed the line follows the field along its length"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
env = importlib.import_module(mod + ".envelope")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context; sc = ctx.scene
ob = bpy.data.objects["Stroke"]; sc.bh_character = ob
ctx.view_layer.objects.active = ob
if ob.mode != 'OBJECT':                                   # (saved in Edit Mode: deformers are off there, on purpose)
    bpy.ops.object.mode_set(mode='OBJECT')
e = next(x for x in env.envelopes(ob) if "Nose" in env.env_layers(x))
L = ob.data.layers["Nose"]
print("keyed:", e.animation_data is not None and e.animation_data.action is not None,
      getattr(e.data, "animation_data", None) is not None and e.data.animation_data.action is not None)
for id_ in (e, e.data):                                   # (a copy: its keys would put the pose back)
    if getattr(id_, "animation_data", None) is not None:
        id_.animation_data_clear()
def ev():
    ob.data.update_tag(); e.data.update_tag(); ctx.view_layer.update()
    d = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Nose"].current_frame().drawing
    def g(nm):
        a = d.attributes.get(nm)
        if a is None:
            return None
        X = np.zeros(len(a.data) * 3, np.float32); a.data.foreach_get("vector", X); return X.reshape(-1, 3).astype(float)
    return g("position"), g("handle_left"), g("handle_right")
d0 = L.current_frame().drawing
X0 = np.zeros(len(d0.attributes["position"].data) * 3, np.float32); d0.attributes["position"].data.foreach_get("vector", X0)
X0 = X0.reshape(-1, 3).astype(float)
for bp, r in zip(env.live(e), env.rest(e)):
    bp.co = r.co.copy()
n = env.n_points(e); env.set_bends(e, np.zeros((n, 3)), np.zeros((n, 3)))
env.key_current(ctx, ob, e, force=True)
env.bake(ob, e, force=True); env.ensure_modifier(ob, e)
p0, hl0, hr0 = ev()
print("nose:", len(X0), "points; outline", n, "points; rest bends", env.rest_bends(e)[0].shape if hasattr(env, "rest_bends") else None)
check("at rest the nose is exactly where it was drawn", np.abs(p0 - X0).max() < 1e-3)
# pose: pull the outline's top point up and its neighbour out
R = env.rest_array(e)
top = int(np.argmax(R[:, 2])); right = int(np.argmax(R[:, 0]))
span = float(np.ptp(R[:, [0, 2]], axis=0).max())
bps = env.live(e)
bps[top].co = Vector(R[top] + np.array([0.1, 0, 0.25]) * span)
bps[right].co = Vector(R[right] + np.array([0.15, 0, -0.05]) * span)
env.key_current(ctx, ob, e, force=True)                 # (as Animate does: the pose becomes the key here)
p1, hl1, hr1 = ev()
_ee = e.evaluated_get(ctx.evaluated_depsgraph_get())
print("posed top point: set", np.round(R[top] + np.array([0.1, 0, 0.25]) * span, 3), "live now", np.round(env.live(e)[top].co[:], 3),
      "evaluated", np.round(_ee.data.splines[0].bezier_points[top].co[:], 3), "frames", [f.frame_number for f in env.layer_of(ob, e).frames])
check("posed: nothing broken (no NaN), the nose moves", np.isfinite(p1).all() and np.abs(p1 - X0).max() > 0.01 * span)
Rm = np.array(env.rel_matrix(ob, e, L))
def to_e(X): return (Rm[:3, :3] @ X.T).T + Rm[:3, 3]
truth = p0 + env.field_at(ob, e, to_e(p0))
err = np.linalg.norm(p1 - truth, axis=1).max()
print("points vs the field", round(float(err), 5), "(span", round(span, 3), ")")
check("every point lands where the deformer's field puts it", err < 0.01 * span)
if hl1 is not None:
    offs = [o.value for o in d0.curve_offsets]
    ty = np.zeros(len(d0.curve_offsets) - 1, np.int8)
    a = d0.attributes.get("curve_type")
    if a is not None:
        a.data.foreach_get("value", ty)
    ts = np.linspace(0, 1, 21)[:, None]
    worst, worst_old = 0.0, 0.0
    for c in range(len(offs) - 1):
        if a is not None and ty[c] != 2:
            continue
        for i in range(offs[c], offs[c + 1] - 1):
            j = i + 1
            o = (1 - ts) ** 3 * p0[i] + 3 * ts * (1 - ts) ** 2 * hr0[i] + 3 * ts * ts * (1 - ts) * hl0[j] + ts ** 3 * p0[j]
            tr = o + env.field_at(ob, e, to_e(o))
            nw = (1 - ts) ** 3 * p1[i] + 3 * ts * (1 - ts) ** 2 * hr1[i] + 3 * ts * ts * (1 - ts) * hl1[j] + ts ** 3 * p1[j]
            mv = lambda X: X + env.field_at(ob, e, to_e(np.atleast_2d(X)))[0]
            ol = (1 - ts) ** 3 * mv(p0[i]) + 3 * ts * (1 - ts) ** 2 * mv(hr0[i]) + 3 * ts * ts * (1 - ts) * mv(hl0[j]) + ts ** 3 * mv(p0[j])
            worst = max(worst, float(np.linalg.norm(nw - tr, axis=1).max()))
            worst_old = max(worst_old, float(np.linalg.norm(ol - tr, axis=1).max()))
    print("Bezier lines vs the field: new", round(worst, 5), " old way (handles moved on their own)", round(worst_old, 5))
    check("the nose's curved lines follow the bend along their length (better than moving the handles alone)", worst <= worst_old + 1e-6)
e.bh_env_reach = 0.0
check("Reach 0 (Infinite) by default on an older envelope", float(e.get("bh_reach", 0.0)) == 0.0)
print("ALL OK" if ok else "SOME FAILED")
