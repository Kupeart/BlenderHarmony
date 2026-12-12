"""12-05 (approved plan, stage 5): the Curve binding (Inkscape's Bend Path) - the drawing bends along a smooth curve
through the joints. Synthetic checks + (with the user's autosave copy) the user's hair as a tail."""
import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); env = importlib.import_module(mod + ".envelope")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
# a straight chain of 5 joints along x; three lines: on it, above it, below it (a lid / a brow)
J = [np.array([x, 0.0]) for x in np.linspace(0, 2, 5)]
par = [-1, 0, 1, 2, 3]
xs = np.linspace(0.0, 2.0, 81)
P = np.vstack([np.c_[xs, np.full_like(xs, y)] for y in (0.0, 0.1, -0.1)])
out = env.curve_deform(P, J, J, par)
check("at rest nothing moves", np.abs(out - P).max() < 1e-9)
# bend the joints onto a half circle of radius R (same length 2): the curve becomes (nearly) that circle
R = 2 / math.pi
Jn = [np.array([R * math.sin(t), R - R * math.cos(t)]) for t in np.linspace(0, math.pi, 5)]
out = env.curve_deform(P, J, Jn, par)
mid, up, dn = out[:81], out[81:162], out[162:]
c = np.array([0.0, R])
rm, ru, rd = (np.linalg.norm(a - c, axis=1) for a in (mid, up, dn))
print("radius: on the curve", rm.min().round(4), rm.max().round(4), " above", ru.mean().round(4), " below", rd.mean().round(4), " R", round(R, 4))
check("the line on the curve lies on the bent curve (radius within 2%)", np.abs(rm / R - 1).max() < 0.02)
C1 = env._spine(Jn, 200)                              # (the curve itself, as the overlay shows it)
def dist_c(X): return np.linalg.norm(X[:, None] - C1[None], axis=2).min(1)
du, dd = dist_c(up[5:-5]), dist_c(dn[5:-5])
print("across the curve: above", du.min().round(4), du.max().round(4), " below", dd.min().round(4), dd.max().round(4))
check("the line above keeps its distance across the curve (0.1)", np.abs(du - 0.1).max() < 0.005)
check("the line below keeps its distance across the curve (0.1)", np.abs(dd - 0.1).max() < 0.005)
Lm = np.linalg.norm(np.diff(mid, axis=0), axis=1).sum()
check("the line on the curve keeps its length (within 2%)", abs(Lm / 2.0 - 1) < 0.02)
sg = np.linalg.norm(np.diff(mid, axis=0), axis=1)
check("..evenly: no bunching (each piece within 5% of the others)", sg.max() / sg.min() < 1.05)
# past the ends: straight on along the end's direction
Q = np.array([[2.3, 0.0], [-0.2, 0.05]])
oq = env.curve_deform(Q, J, Jn, par)
print("past the ends ->", oq.round(3))
Tend = (C1[-1] - C1[-2]) / np.linalg.norm(C1[-1] - C1[-2])
check("a point past the tip carries on straight along the curve's end", np.linalg.norm(oq[0] - (C1[-1] + 0.3 * Tend)) < 0.01)
# a moved / turned whole rig moves / turns the drawing exactly
a = 0.7; Rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]); t = np.array([0.3, -0.2])
out = env.curve_deform(P, J, [Rot @ j + t for j in J], par)
check("turning + moving the whole rig turns + moves the drawing exactly", np.abs(out - (P @ Rot.T + t)).max() < 1e-6)
# through bones_deform (what Make Deformer / Animate use): binding 'CURVE'
ang = [0.0, 0.0, 0.0, 0.0, math.radians(60)]
o2 = env.bones_deform(P, J, par, ang, [1.0] * 5, np.zeros(2), 0.3, 'CURVE', None)
Jn2 = env.bones_deform(np.array(J), J, par, ang, [1.0] * 5, np.zeros(2), 0.3, 'FLEXI', None)
check("bones_deform with the Curve binding bends along the curve (the tip turned 60)", np.linalg.norm(o2[80] - Jn2[-1]) < 0.02 and np.linalg.norm(o2[0] - J[0]) < 1e-6)
# a branching rig: each path a curve, the trunk the same for both
Jb = [np.array(p) for p in ((0, 0), (1, 0), (2, 0.5), (2, -0.5))]; pb = [-1, 0, 1, 1]
Jbn = [Jb[0], Jb[1], np.array([1.5, 1.2]), Jb[3]]
ob_ = env.curve_deform(np.array([[0.5, 0.0], [1.9, -0.45]]), Jb, Jbn, pb)
print("branch", ob_.round(3))
check("a branching rig: moving one branch leaves the other branch's drawing", np.linalg.norm(ob_[1] - [1.9, -0.45]) < 0.02 and np.linalg.norm(ob_[0] - [0.5, 0]) < 0.05)
# ---- the user's hair (needs the autosave copy)
ctx = bpy.context; sc = ctx.scene
ob = bpy.data.objects.get("Drawing")
if ob is not None and "Hair.001" in ob.data.layers:
    HT = importlib.import_module(mod + ".harmony_tools"); cd = importlib.import_module(mod + ".curvedata")
    sc.bh_character = ob
    e = next(x for x in env.envelopes(ob) if env.drive_kind(x) == 'BONES' and "Hair.001" in env.env_layers(x))
    H, pr = env.handles(e), env.handle_parents(e)
    D_ = env.layer_of(ob, e); M_D = np.array(core.layer_world_matrix(ob, D_))
    Jw = cd.to_world(M_D, env.rest_array(e)[H])
    env.remove(ob, e)
    HL_ = ob.data.layers["Hair.001"]
    for L in ob.data.layers:
        L.select = False
        for fr in L.frames:
            a_ = fr.drawing.attributes.get(".selection") if fr.drawing is not None else None
            if a_ is not None:
                fr.drawing.attributes.remove(a_)
    HL_.lock = False; HL_.hide = False; ob.data.layers.active = HL_
    ctx.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'RIG'; sc.bh_st_bind = 'CURVE'
    g_ = HL_.parent_group
    while g_ is not None:
        g_.hide = False; g_ = g_.parent_group
    s_ = HT._Session(ctx, ob); HT._st["ses"] = s_
    s_.J = [np.array(j) for j in HT.to_uv(ob, Jw)[0]]; s_.parent = list(pr)
    s_.ang = [0.0] * len(H); s_.stretch = [1.0] * len(H); s_.root = np.zeros(2)
    prev = s_._rig(np.array(s_.J))
    check("the rig preview (Temp Rig) with Curve: at rest the joints stay", np.abs(prev - np.array(s_.J)).max() < 1e-6)
    bpy.ops.object.mode_set(mode='OBJECT')
    e = HT.make_deformer(ctx, s_); HT._st["ses"] = None
    check("Make Deformer with the Curve binding", not isinstance(e, str) and env.bone_mode(e) == 'CURVE')
    check("..its Binding shows Curve in the deformer's settings", e.bh_env_bind == 'CURVE')
    H = env.handles(e)
    def drawing_now():
        ob.data.update_tag(); ctx.view_layer.update()
        d = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Hair.001"].current_frame().drawing
        X = np.zeros(len(d.attributes["position"].data) * 3, np.float32); d.attributes["position"].data.foreach_get("vector", X)
        return X.reshape(-1, 3)[:, [0, 2]].astype(float)
    rest = drawing_now()
    d0 = HL_.current_frame().drawing
    X0 = np.zeros(len(d0.attributes["position"].data) * 3, np.float32); d0.attributes["position"].data.foreach_get("vector", X0)
    check("at rest the hair is where it was drawn", np.abs(rest - X0.reshape(-1, 3)[:, [0, 2]]).max() < 2e-3)
    R = env.rest_array(e)[:, [0, 2]]
    a = math.radians(45); cs, sn = math.cos(a), math.sin(a)
    for k in range(2, len(H)):                            # (curl the tail: each joint from the 3rd on a bit more)
        pass
    piv = R[H[-2]]; v = R[H[-1]] - piv
    nw = piv + np.array([cs * v[0] - sn * v[1], sn * v[0] + cs * v[1]])
    env.live(e)[H[-1]].co = (float(nw[0]), env.live(e)[H[-1]].co.y, float(nw[1]))
    env.follow_handles(e); e.data.update_tag()
    Pn = drawing_now()
    offs = [o.value for o in d0.curve_offsets]
    SAME = np.zeros(len(rest) - 1, bool)
    for a_, b_ in zip(offs[:-1], offs[1:]):
        SAME[a_:b_ - 1] = True
    seg0 = np.linalg.norm(np.diff(rest, axis=0), axis=1); seg1 = np.linalg.norm(np.diff(Pn, axis=0), axis=1)
    okm = (seg0 > 1e-4) & SAME
    st = float(np.percentile(np.abs(seg1[okm] / seg0[okm] - 1), 90))
    root_mv = float(np.linalg.norm(Pn - rest, axis=1)[np.linalg.norm(rest - R[H[0]], axis=1) < 0.12 * np.ptp(R, axis=0).max()].max(initial=0))
    for f_ in (0.05, 0.1, 0.15, 0.2, 0.25):
        print("  within", f_, "of the span from the root: moved", float(np.linalg.norm(Pn - rest, axis=1)[np.linalg.norm(rest - R[H[0]], axis=1) < f_ * np.ptp(R, axis=0).max()].max(initial=0)))
    Rm = np.array(env.rel_matrix(ob, e, HL_)); X3 = X0.reshape(-1, 3).astype(float)
    Xe = (Rm[:3, :3] @ X3.T).T + Rm[:3, 3]
    Lv = np.array([bp.co[:] for bp in env.live(e)])
    ex = env.curve_deform(Xe[:, [0, 2]], list(R[H]), list(Lv[H][:, [0, 2]]), env.handle_parents(e))
    mvx = np.linalg.norm(ex - Xe[:, [0, 2]], axis=1)
    near = np.linalg.norm(rest - R[H[0]], axis=1) < 0.25 * np.ptp(R, axis=0).max()
    print("exact curve (no mesh): root moved", mvx[near].max().round(4), " mesh points near the root moved",
          np.linalg.norm((np.array([bp.co[:] for bp in env.live(e)]) - env.rest_array(e))[:, [0, 2]], axis=1)[np.linalg.norm(R - R[H[0]], axis=1) < 0.25 * np.ptp(R, axis=0).max()].max().round(4))
    print(f"user's hair, Curve, tip turned 45: 90% of segments stretch < {st*100:.1f}%  root moved {root_mv:.4f}  tip moved {np.linalg.norm(Pn - rest, axis=1).max():.3f}")
    check("user's hair (Curve): the tail bends (the tip moves)", np.linalg.norm(Pn - rest, axis=1).max() > 0.05)
    check("..smoothly (90% of segments stretch < 25%)", st < 0.25)
    check("..the root end stays put", root_mv < 0.02)
else:
    print("(no user file: synthetic checks only)")
print("ALL OK" if ok else "SOME FAILED")
