"""ri4 (12-12): Smooth Line / Simplify Line work on the selected line only"""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active = ob; sc.bh_character = ob
L = gp.layers.new("hair"); d = L.frames.new(1).drawing; gp.layers.active = L
x = np.linspace(0, 4, 60); rng = np.random.default_rng(1)
A = np.c_[x, np.zeros(60), 0.08 * rng.standard_normal(60)]            # a wobbly line along x
B = np.c_[x, np.zeros(60), 2 + 0.08 * rng.standard_normal(60)]        # another one, above
D_ = cd.Drawing(); D_.offs = np.array([0, 60, 120], np.int32); D_.set_p("position", np.vstack([A, B]), 'FLOAT_VECTOR')
D_.set_p("radius", np.full(120, 0.02), 'FLOAT'); cd.write(d, D_)
sel = d.attributes.new(".selection", 'BOOLEAN', 'POINT'); v = np.zeros(120, bool); v[10] = True; sel.data.foreach_set("value", v)
def P():
    a = d.attributes["position"]; X = np.zeros(len(a.data) * 3, np.float32); a.data.foreach_get("vector", X); return X.reshape(-1, 3)
def wob(Z): return float(np.abs(np.diff(Z, 2)).mean())
before = P(); w0 = wob(before[:60, 2])
r = bpy.ops.bh.clean_line(mode='SMOOTH', amount=0.5)
after = P()
check("Smooth Line runs on the selected line", r == {'FINISHED'})
check("..that line is much smoother", wob(after[:60, 2]) < w0 * 0.3)
check("..its ends stay where they were", np.allclose(after[0], before[0]) and np.allclose(after[59], before[59]))
check("..the other line is untouched", np.allclose(after[60:], before[60:]))
r = bpy.ops.bh.clean_line(mode='SIMPLIFY', amount=1.0)
n = len(d.attributes["position"].data)
offs = list(d.curve_offsets[i].value for i in range(len(d.curve_offsets)))
check("Simplify Line: fewer points on the selected line", r == {'FINISHED'} and offs[1] < 60)
check("..the other line keeps all 60", offs[2] - offs[1] == 60)
sel = d.attributes.get(".selection"); v = np.zeros(len(sel.data), bool); sel.data.foreach_set("value", v)
r = bpy.ops.bh.clean_line(mode='SMOOTH')
check("nothing selected: it says so and changes nothing", r == {'CANCELLED'})
print("ALL PASS" if ok else "SOME FAIL")
