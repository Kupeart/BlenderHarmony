"""round 2: an envelope's outline piece whose handles are pulled past each other folds over (the colour flips):
it is found (shown red), a straight / gently bent piece is not."""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
env = importlib.import_module(mod + ".envelope")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ob = bpy.data.objects["Drawing"]
es = [e for e in env.envelopes(ob) if env.is_dense(e) and not env.drive_kind(e) and env.outline_count(e) >= 3]
print("envelopes", [e.name for e in es])
check("a plain envelope to try", bool(es))
e = es[0]
n = len(env.live(e)); BL0, BR0 = env.bends(e)
z = np.zeros((n, 3))
env.set_bends(e, z, z)
check("straight edges: nothing folds", env.folded_pieces(e) == [])
P = np.array([bp.co[:] for bp in env.live(e)])
a, b = 0, env.loop_next(e, 0, 1); ch = P[b] - P[a]
BR = z.copy(); BL = z.copy()
BR[a] = ch * 0.3 + np.array([0, 0, 0.02])           # a gentle bulge
env.set_bends(e, BL, BR)
check("a gentle bend: nothing folds", (a, b) not in env.folded_pieces(e))
BR[a] = ch * 1.3; BL[b] = -ch * 1.3                  # handles pulled past each other
env.set_bends(e, BL, BR)
f = env.folded_pieces(e); print("folded", f)
check("handles pulled past each other: that piece folds", (a, b) in f)
check("..only that piece", all(x == (a, b) for x in f))
check("piece_curve gives the piece's points", len(env.piece_curve(e, a, b)) == 17)
env.set_bends(e, BL0, BR0)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
