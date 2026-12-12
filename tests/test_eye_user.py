"""12-05 (approved plan, stage 3): the USER's own eye (a copy of today's autosave) - a Puppet with a pin on each of
its 8 points, the upper lid pins pulled all the way down onto the lower lid. The lid line must never cross itself
(no figure 8) and the lower lid must stay where it is. Compared with the old way (straight distances, pins turn)."""
import bpy, addon_utils, importlib, sys, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
env = importlib.import_module(mod + ".envelope"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context; sc = ctx.scene
ob = bpy.data.objects["Drawing"]; gp = ob.data
sc.bh_character = ob; ctx.view_layer.objects.active = ob
for e in list(env.envelopes(ob)):                       # (a fresh start: the eye's old Puppet goes)
    if "Eye" in env.env_layers(e):
        env.remove(ob, e)
E = gp.layers["Eye"]
for L in gp.layers:
    L.select = False
gp.layers.active = E
def draw_now(evaluated=True):
    ob.data.update_tag(); ctx.view_layer.update()
    src = ob.evaluated_get(ctx.evaluated_depsgraph_get()) if evaluated else ob
    d = src.data.layers["Eye"].current_frame().drawing
    def g(a):
        X = np.zeros(len(d.attributes[a].data) * 3, np.float32); d.attributes[a].data.foreach_get("vector", X); return X.reshape(-1, 3).astype(float)
    return g("position"), g("handle_left"), g("handle_right")
P0, HL0, HR0 = draw_now(False)
def curve(P, HL, HR, per=40):
    n = len(P); t = np.linspace(0, 1, per, endpoint=False)[:, None]; out = []
    for i in range(n):
        j = (i + 1) % n
        out.append((1 - t) ** 3 * P[i] + 3 * t * (1 - t) ** 2 * HR[i] + 3 * t * t * (1 - t) * HL[j] + t ** 3 * P[j])
    return np.vstack(out)[:, [0, 2]]
def crosses(C):
    A = C; B = np.roll(C, -1, 0)
    def orient(a, b, c): return np.sign((b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0]))
    a, b = A[:, None], B[:, None]; c, d = A[None], B[None]
    hit = (orient(a, b, c) * orient(a, b, d) < 0) & (orient(c, d, a) * orient(c, d, b) < 0)
    i, j = np.indices(hit.shape); n = len(C)
    hit &= (np.abs(i - j) > 1) & (np.abs(i - j) < n - 1)
    return bool(hit.any())
_r = ob.data.layers["Eye"].current_frame().drawing.attributes.get("radius")
print("line radius", None if _r is None else round(float(_r.data[0].value), 4))
check("the user's eye: one closed Bezier line of 8 points", len(P0) == 8)
UPPER, LOWER = [3, 4, 5], [7, 0, 1]
def lower_at(x):                                            # the lower lid curve (rest) at this x
    C = curve(P0, HL0, HR0, 200)
    lo = C[C[:, 1] < 0.25]
    k = np.argmin(np.abs(lo[:, 0] - x)); return lo[k, 1]
M_E = np.array(core.layer_world_matrix(ob, E))
def run(along, nospin, label, mode="lower"):
    sc.bh_st_along = along; sc.bh_st_nospin_new = nospin
    gp.layers.active = E
    bpy.ops.object.mode_set(mode='EDIT')
    sc.bh_st_mode = 'PUPPET'
    E.lock = False; E.hide = False
    s = H._Session(ctx, ob); H._st["ses"] = s
    print("parts", [(t.l_name, len(i)) for t, i, *_r in s.parts], "active", gp.layers.active.name)
    uv, dep = H.to_uv(ob, cd.to_world(M_E, P0))
    for k in range(8):                                     # a pin on each point, as the user did
        s.bake(); s.pins = [[b.copy(), b.copy()] for _a, b in s.pins]; s.pins.append([uv[k].copy(), uv[k].copy()])
        if nospin:
            s.nospin = set(s.nospin) | {len(s.pins) - 1}
    bpy.ops.object.mode_set(mode='OBJECT')
    e = H.make_deformer(ctx, s); H._st["ses"] = None
    if isinstance(e, str):
        print("make_deformer:", e); return None
    D = env.layer_of(ob, e)
    M_D = np.array(core.layer_world_matrix(ob, D))
    Hs = env.handles(e)
    R = env.rest_array(e)
    worst_lower, crossed, steps, pen = 0.0, False, 11, 0.0
    for st in np.linspace(0, 1, steps):
        for k, h in enumerate(Hs):
            tgt = P0[k].copy()
            if mode == "lower" and k in UPPER:
                tgt[2] = P0[k][2] + st * (lower_at(P0[k][0]) + 0.012 - P0[k][2])
            if mode == "middle" and k in UPPER + LOWER:           # (the user's own pose: both lids meet in the middle)
                tgt[2] = P0[k][2] + st * (0.285 - P0[k][2])
            w = M_E @ np.r_[tgt, 1.0]
            loc = np.linalg.inv(M_D) @ w
            env.live(e)[h].co = (float(loc[0]), float(R[h][1]), float(loc[2]))
        env.follow_handles(e); e.data.update_tag()
        P, HL, HR = draw_now()
        C = curve(P, HL, HR)
        if st > 0.999 and mode == "middle":
            mid = C[(C[:, 0] > P0[2][0] + 0.12) & (C[:, 0] < P0[6][0] - 0.12)]
            pen = float(np.abs(mid[:, 1] - 0.285).max())     # (how far the closed line still bulges)
        elif st > 0.999:                                     # fully closed: the lids lie on each other - how far
            up = C[2 * 40:6 * 40]                          # the upper one digs under the lower one
            lo = np.vstack([C[6 * 40:], C[:2 * 40]])
            o = np.argsort(lo[:, 0])
            dd_ = np.interp(up[:, 0], lo[o, 0], lo[o, 1]) - up[:, 1]
            pen = float(np.max(dd_))
            print("  deepest under the lower lid at x", up[int(np.argmax(dd_)), 0].round(3), "corners at", P[2][0].round(3), P[6][0].round(3))
        elif crosses(C):
            if not crossed:
                n_ = len(C); A_ = C; B_ = np.roll(C, -1, 0)
                print("  first crossing at step", round(float(st), 2))
                # where: the segments that cross
                for i_ in range(n_):
                    for j_ in range(i_ + 2, n_ - (1 if i_ == 0 else 0)):
                        a,b,c,d = A_[i_],B_[i_],A_[j_],B_[j_]
                        o = lambda p,q,r: np.sign((q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]))
                        if o(a,b,c)*o(a,b,d)<0 and o(c,d,a)*o(c,d,b)<0:
                            print("   seg", i_//40, i_%40, "x", j_//40, j_%40, a.round(3))
                            break
            crossed = True
        worst_lower = max(worst_lower, float(np.abs(P[LOWER] - P0[LOWER]).max()))
    P, HL, HR = draw_now()
    gap = min(P[k][2] - lower_at(P[k][0]) for k in UPPER)
    print(f"{label}: crossed while closing={crossed}  closed: under the lower lid by {pen:.4f}  lower lid moved max {worst_lower:.4f}  closed gap {gap:.4f}")
    env.remove(ob, e)
    return crossed, worst_lower, gap, pen
old = run(False, False, "old way (straight distances, pins turn)")
new = run(True, True, "new (along the drawing, No Spin)")
old_m = run(False, False, "old way, the user's pose (both lids to the middle)", "middle")
new_m = run(True, True, "new, the user's pose (both lids to the middle)", "middle")
check("user's pose: closing, the line never crosses itself", new_m is not None and not new_m[0])
check("user's pose: closed, the line lies flat (bulges less than the line's width 0.03)", new_m is not None and new_m[3] < 0.03)
check("..much flatter than the old way", new_m is not None and old_m is not None and new_m[3] < 0.5 * old_m[3])
check("new: while closing, the line never crosses itself", new is not None and not new[0])
check("new: fully closed, the upper lid lies ON the lower one (never under it by more than the line's width 0.03)", new is not None and new[3] < 0.03)
check("new: the lower lid stays put (< 0.02)", new is not None and new[1] < 0.02)
check("new: the eye really closes (upper lid within 0.03 of the lower)", new is not None and abs(new[2]) < 0.03)
print("ALL OK" if ok else "SOME FAILED")
