import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
T = importlib.import_module(mod + ".tools2d"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene
check("Brush shape defaults to Stroke", sc.bh_brush_shape == 'STROKE')
gp = bpy.data.grease_pencils.new("t"); ob = bpy.data.objects.new("t", gp); sc.collection.objects.link(ob)
m = bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.show_fill = False; gp.materials.append(m)
d = gp.layers.new("L").frames.new(1).drawing
def paint(n=80):
    d.add_strokes([n]); c = len(d.strokes) - 1; st = d.strokes[c]
    for i, p in enumerate(st.points):
        t = i / (n - 1); p.position = (math.cos(t * 5) * (1 + t), 0, math.sin(t * 5) * (1 + t)); p.radius = 0.02 + 0.01 * math.sin(t * 3); p.opacity = 1.0
    return c
c0 = paint()
T.brush_to_shapes(ob, d, [c0], 'STROKE')
D = cd.read(d); a, b = D.curve_range(c0)
check("Stroke: one shape, Bezier, far fewer points", D.n_curves == 1 and D.c("curve_type")[c0] == 2 and 4 <= b - a < 40)
check("..smooth handles (not on the points)", np.linalg.norm(D.p("handle_left")[a + 2] - D.p("position")[a + 2]) > 1e-4)
fid = lambda D, c: int(D.c("fill_id", 0, 'INT')[c]); hid = lambda D, c: bool(D.c("hide_stroke", False, 'BOOLEAN')[c])
check("..open, no fill, pressure kept", not D.c("cyclic")[c0] and fid(D, c0) == 0 and D.p("radius")[a:b].std() > 1e-4)
c1 = paint()
T.brush_to_shapes(ob, d, [c1], 'FILL')
D = cd.read(d); a, b = D.curve_range(c1)
check("Fill: its own shape (2 shapes now), closed, filled, no line", D.n_curves == 2 and D.c("cyclic")[c1] and fid(D, c1) > 0 and hid(D, c1))
check("..the colour's fill was turned on, the Stroke shape stays unfilled", m.grease_pencil.show_fill and fid(D, c0) == 0)
check("..the first shape is untouched", D.curve_range(c0)[1] - D.curve_range(c0)[0] < 40 and D.c("curve_type")[c0] == 2)
c2 = paint()
T.brush_to_shapes(ob, d, [c2], 'BOTH')
D = cd.read(d); a, b = D.curve_range(c2)
check("Stroke + Fill: closed, filled, with its line", D.c("cyclic")[c2] and fid(D, c2) > 0 and not hid(D, c2) and fid(D, c2) != fid(D, c1))
D0 = cd.read(d); before = D0.c("fill_id", 0, 'INT').tolist()
T.brush_to_shapes(ob, d, [c1, c2], 'STROKE')
check("a shape that is already a curve is not converted again (its fill stays)", cd.read(d).c("fill_id", 0, 'INT').tolist() == before)
print("ALL OK" if ok else "SOME FAILED")
