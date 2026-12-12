"""rq3 (12-12): a Pencil stroke that starts fast (a jittery hook at the start) becomes a clean shape, no knot"""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); cd = importlib.import_module(mod + ".curvedata")
T2 = importlib.import_module(mod + ".tools2d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active = ob; sc.bh_character = ob
m = bpy.data.materials.new("ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
L = gp.layers.new("brow"); d = L.frames.new(1).drawing
# the hook: a fast flick back-and-forth at the start, then the real brow from x=0 to x=3 (a gentle arch)
hook = np.array([[0.25, 0, 0.05], [0.05, 0, -0.04], [0.22, 0, 0.06], [0.0, 0, 0.0]])
x = np.linspace(0, 3, 50); body = np.c_[x, np.zeros(50), 0.35 * np.sin(x / 3 * np.pi)]
tailhook = np.array([[3.05, 0, -0.02], [3.1, 0, -0.04]])     # (a normal end: nothing to cut there)
Pn = np.vstack([hook, body[1:], tailhook])
def mk(P):
    D_ = cd.Drawing(); D_.offs = np.array([0, len(P)], np.int32); D_.set_p("position", P, 'FLOAT_VECTOR')
    D_.set_p("radius", np.full(len(P), 0.02), 'FLOAT'); cd.write(d, D_)
def pts():
    a = d.attributes["position"]; X = np.zeros(len(a.data) * 3, np.float32); a.data.foreach_get("vector", X); return X.reshape(-1, 3)
def crossings(P, closed=False):
    n = 0
    S = [(P[i, [0, 2]], P[i + 1, [0, 2]]) for i in range(len(P) - 1)]
    def inter(p, q, r, s):
        def o(a, b, c): return np.sign((b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]))
        return o(p, q, r) != o(p, q, s) and o(r, s, p) != o(r, s, q)
    for i in range(len(S)):
        for j in range(i + 2, len(S)):
            if closed and i == 0 and j == len(S) - 1: continue
            if inter(*S[i], *S[j]): n += 1
    return n
# the trimming itself
a2, b2 = T2._dehook(Pn.astype(np.float32), 0, len(Pn))
print("dehook range", a2, b2, "of", len(Pn))
check("the hook at the start is cut (starts at the brow's real start)", a2 == 3)
check("..the end is kept (it doesn't turn back)", b2 == len(Pn))
mk(Pn); T2.brush_to_shapes(ob, d, [0], 'STROKE', 0.35)
P = pts(); print("first point", np.round(P[0], 3), "n", len(P))
check("the shape starts near x=0, not out on the flick", P[0][0] < 0.08)
check("..and its line has no knot (no self-crossing)", crossings(P) == 0)
mk(Pn); T2.brush_to_shapes(ob, d, [0], 'BOTH', 0.35)
P = pts(); cr = crossings(np.vstack([P, P[:1]]), closed=True); print("BOTH pts", np.round(P[:, [0, 2]], 2).tolist())
print("BOTH crossings", cr)
check("Stroke + Fill (closed) has no knot either", cr == 0)
# a normal stroke (no hook) is untouched by the trimming
a3, b3 = T2._dehook(body.astype(np.float32), 0, len(body))
check("a stroke without a hook keeps every point", (a3, b3) == (0, len(body)))
# a deliberate curl in the middle is never touched
t = np.linspace(0, 1, 80); curl = np.c_[3 * t, np.zeros(80), 0.3 * np.sin(t * 20)]
a4, b4 = T2._dehook(curl.astype(np.float32), 0, len(curl))
check("a wavy stroke keeps its ends", a4 <= 1 and b4 >= len(curl) - 1)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
