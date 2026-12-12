"""12-05 (approved plan, stage 4): Bones regions (Moho's Region binding) - synthetic two chains + the USER's own
Hair Bones rig (a copy of today's autosave) bent at its tip like a tail"""
import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); env = importlib.import_module(mod + ".envelope")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
# ---- synthetic: two chains side by side (two tails), a bend in chain A must not move chain B (Region)
J = [np.array(p, float) for p in ((0, 0), (1, 0), (2, 0), (0, 0.6), (1, 0.6), (2, 0.6))]
par = [-1, 0, 1, -1, 3, 4]
bones = [(par[i], i) for i in range(6) if par[i] >= 0]
xs = np.linspace(0, 2, 41)
PA = np.c_[xs, np.zeros_like(xs)]; PB = np.c_[xs, np.full_like(xs, 0.6)]
P = np.vstack([PA, PB])
ang = [0, 0, math.radians(50), 0, 0, 0]
for mode in ('FLEXI', 'REGION'):
    out = env.bones_deform(P, J, par, ang, [1.0] * 6, np.zeros(2), 0.3, mode, None)
    mvB = float(np.linalg.norm(out[41:] - PB, axis=1).max())
    mvA = float(np.linalg.norm(out[:41] - PA, axis=1).max())
    print(mode, "chain A tip moved", round(mvA, 3), " chain B moved", round(mvB, 4))
    if mode == 'REGION':
        check("Region: bending chain A's last bone leaves chain B where it is", mvB < 1e-3)
        check("..and chain A really bends", mvA > 0.3)
    else:
        flexi_B = mvB
check("Flexi (the old way) does pull chain B along (why Region is the default now)", flexi_B > 0.004)
W = env.bone_weights(np.array([[2.5, -3.0]]), J, bones, 0.3, 'REGION', None)
check("a point far outside every region follows its nearest bone (all of it)", W[0].max() > 0.99 and int(np.argmax(W[0])) == 1)
Wn = env.bone_weights(np.array([[1.5, 0.42]]), J, bones, 0.3, 'REGION', None)[0]
Wb = env.bone_weights(np.array([[1.5, 0.42]]), J, bones, 0.3, 'REGION', [None, None, 0.5, None, None, 0.05])[0]
print("point between the chains: default radii", Wn.round(3), " chain A wide / B thin", Wb.round(3))
check("a bigger region reaches further (the radius you drag)", Wb[1] > Wn[1] + 0.05)
# ---- the user's Hair Bones rig
ctx = bpy.context; sc = ctx.scene
ob = bpy.data.objects["Drawing"]; sc.bh_character = ob
e = next(x for x in env.envelopes(ob) if env.drive_kind(x) == 'BONES' and "Hair.001" in env.env_layers(x))
H, pr = env.handles(e), env.handle_parents(e)
print("user's hair rig:", len(H), "joints, parents", pr, "binding", env.bone_mode(e))
# rebuilt with Make Deformer (the same joints), as the user would now: the mesh follows the drawing's lines
HT = importlib.import_module(mod + ".harmony_tools"); cd = importlib.import_module(mod + ".curvedata")
D_ = env.layer_of(ob, e); M_D = np.array(core.layer_world_matrix(ob, D_))
Jw = cd.to_world(M_D, env.rest_array(e)[H])
env.remove(ob, e)
HL_ = ob.data.layers["Hair.001"]
for L in ob.data.layers:
    L.select = False
HL_.lock = False; HL_.hide = False; ob.data.layers.active = HL_
ctx.view_layer.objects.active = ob
for L in ob.data.layers:                                  # (nothing picked: the active part is the one)
    for fr in L.frames:
        a_ = fr.drawing.attributes.get(".selection") if fr.drawing is not None else None
        if a_ is not None:
            fr.drawing.attributes.remove(a_)
g_ = HL_.parent_group                                    # (a Switch replacement not showing now: show it)
while g_ is not None:
    g_.hide = False; g_ = g_.parent_group
bpy.ops.object.mode_set(mode='EDIT'); sc.bh_st_mode = 'RIG'
g_ = HL_.parent_group                                    # (again: the Switch re-hid it on the mode change)
while g_ is not None:
    g_.hide = False; g_ = g_.parent_group
s_ = HT._Session(ctx, ob); HT._st["ses"] = s_
s_.J = [np.array(j) for j in HT.to_uv(ob, Jw)[0]]; s_.parent = list(pr)
s_.ang = [0.0] * len(H); s_.stretch = [1.0] * len(H); s_.root = np.zeros(2)
bpy.ops.object.mode_set(mode='OBJECT')
e = HT.make_deformer(ctx, s_); HT._st["ses"] = None
assert not isinstance(e, str), e
H, pr = env.handles(e), env.handle_parents(e)
print("rebuilt:", len(H), "joints, mesh points", env.n_points(e))
def drawing_now():
    ob.data.update_tag(); ctx.view_layer.update()
    d = ob.evaluated_get(ctx.evaluated_depsgraph_get()).data.layers["Hair.001"].current_frame().drawing
    X = np.zeros(len(d.attributes["position"].data) * 3, np.float32); d.attributes["position"].data.foreach_get("vector", X)
    return X.reshape(-1, 3)[:, [0, 2]].astype(float)
for bp, r in zip(env.live(e), env.rest(e)):
    bp.co = r.co.copy()
env.follow_handles(e); e.data.update_tag()
rest = drawing_now()
R = env.rest_array(e)[:, [0, 2]]
tip, mid = H[-1], H[-2]
def pose(deg):
    for bp, r in zip(env.live(e), env.rest(e)):
        bp.co = r.co.copy()
    a = math.radians(deg); c, s = math.cos(a), math.sin(a)
    piv = R[mid]
    v = R[tip] - piv
    nw = piv + np.array([c * v[0] - s * v[1], s * v[0] + c * v[1]])
    env.live(e)[tip].co = (float(nw[0]), env.live(e)[tip].co.y, float(nw[1]))
    env.follow_handles(e); e.data.update_tag()
    return drawing_now()
_dd = ob.data.layers["Hair.001"].current_frame().drawing
_offs = [o.value for o in _dd.curve_offsets]
SAME = np.zeros(len(rest) - 1, bool)                       # (segments inside one stroke only)
for a_, b_ in zip(_offs[:-1], _offs[1:]):
    SAME[a_:b_ - 1] = True
def distort(P):
    """how much the line art is bent out of shape: segment lengths (stretch %) and kinks (turn change, degrees)"""
    seg0 = np.linalg.norm(np.diff(rest, axis=0), axis=1); seg1 = np.linalg.norm(np.diff(P, axis=0), axis=1)
    ok_ = (seg0 > 1e-4) & SAME
    stretch = float(np.percentile(np.abs(seg1[ok_] / seg0[ok_] - 1), 90))     # (90%: the rig doesn't reach a stray curl)
    def turns(Q):
        d = np.diff(Q, axis=0); a = np.arctan2(d[:, 1], d[:, 0]); t = np.diff(a); return (t + np.pi) % (2 * np.pi) - np.pi
    kink = float(np.percentile(np.degrees(np.abs(turns(P) - turns(rest))[ok_[1:] & ok_[:-1]]), 90))
    return stretch, kink
import os
if os.environ.get("BH_SOFT"):
    e["bh_soft"] = float(os.environ["BH_SOFT"]); env.bake(ob, e) if hasattr(env, "bake") else None
res = {}
for mode in ('FLEXI', 'REGION'):
    e["bh_bind"] = mode
    P = pose(45)
    st, kk = distort(P)
    root_mv = float(np.linalg.norm(P - rest, axis=1)[np.linalg.norm(rest - R[H[0]], axis=1) < 0.25 * np.ptp(R, axis=0).max()].max(initial=0))
    res[mode] = (st, kk, root_mv)
    # the truth: the bones applied straight to the drawing's own points (no mesh in between)
    Rm = np.array(env.rel_matrix(ob, e, ob.data.layers["Hair.001"]))
    d0 = ob.data.layers["Hair.001"].current_frame().drawing
    X0 = np.zeros(len(d0.attributes["position"].data) * 3, np.float32); d0.attributes["position"].data.foreach_get("vector", X0)
    X0 = X0.reshape(-1, 3).astype(float)
    Xe = (Rm[:3, :3] @ X0.T).T + Rm[:3, 3]
    Lv = np.array([bp.co[:] for bp in env.live(e)])
    ang_, st_, root_ = env.bone_pose(e, Lv[H][:, [0, 2]])
    raw = e.get("bh_blend", 0.3)
    try:
        bl_ = [float(x) for x in raw]
    except TypeError:
        bl_ = float(raw)
    new2 = env.bones_deform(Xe[:, [0, 2]], R[H], pr, ang_, st_, root_, bl_, env.bone_mode(e), env.bone_radius_list(e))
    Xn = Xe.copy(); Xn[:, 0] = new2[:, 0]; Xn[:, 2] = new2[:, 1]
    Xb = (np.linalg.inv(Rm[:3, :3]) @ (Xn - Rm[:3, 3]).T).T
    Pt = Xb[:, [0, 2]]
    st2, kk2 = distort(Pt)
    err = np.linalg.norm(P - Pt, axis=1)
    print(f"   exact (no mesh): stretch {st2*100:.1f}%  turn {kk2:.1f}   mesh vs exact: p90 {np.percentile(err,90):.4f} max {err.max():.4f} (span {np.ptp(rest,axis=0).max():.3f})")
    print(f"{mode}: tail tip turned 45 deg -> 90% of segments: stretch < {st*100:.1f}%  new turn < {kk:.1f} deg  near the root moved {root_mv:.4f}")
check("user's hair (tail): bending keeps the line's length (90% of segments stretch < 25%; a 45 degree joint must stretch its outer side)", res['REGION'][0] < 0.25)
check("..less than half of Flexi (the old way)", res['REGION'][0] < 0.5 * res['FLEXI'][0])
check("..no sharp new kinks (90% turn less than 15 degrees more)", res['REGION'][1] < 15)
check("..the root end stays put", res['REGION'][2] < 0.02)
e["bh_bind"] = 'REGION'
env.set_bone_radius(e, len(H) - 1, 0.01)
P2 = pose(45)
check("a tiny region on the tip bone: it still pulls its own part (the nearest bone)", np.linalg.norm(P2 - rest, axis=1).max() > 0.05)
print("ALL OK" if ok else "SOME FAILED")
