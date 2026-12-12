"""the None material (2026-12-02): each shape its own line / fill colour, opacities, width and tip; replaces
Make Unique (old unique copies converted)"""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); MAT = importlib.import_module(mod + ".materials"); LC = importlib.import_module(mod + ".localcol")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
Skin = bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(Skin); gp.materials.append(Skin); Skin[MAT.LIB_KEY] = True
L = gp.layers.new("face"); d = L.frames.new(1).drawing; d.add_strokes([4, 4, 4])
for k in range(3):
    for i, p in enumerate(((k, 0), (k + .8, 0), (k + .8, .8), (k, .8))): d.attributes["position"].data[k * 4 + i].vector = (p[0], 0, p[1])
    d.strokes[k].cyclic = True
(d.attributes.get("radius") or d.attributes.new("radius", 'FLOAT', 'POINT')).data.foreach_set("value", [0.02] * 12)
gp.layers.active = L
LC.tick(ctx)
N = LC.base()
check("a 'None' material exists and is first in the list", N is not None and MAT.file_materials()[0] == N)
bpy.ops.object.mode_set(mode='EDIT')
def select(ks):
    for k in range(3): d.strokes[k].select = k in ks
def mi():
    a = np.zeros(3, np.int32); d.attributes["material_index"].data.foreach_get("value", a); return a
def shape(k): return LC.read_local(d, k)
def rad(k):
    r = np.zeros(12, np.float32); d.attributes["radius"].data.foreach_get("value", r); return r[k * 4:(k + 1) * 4]
sc.bh_loc_line = (0.9, 0.1, 0.1, 1); sc.bh_loc_fill = (0.1, 0.9, 0.1, 1)
select([0, 1]); bpy.ops.bh.assign_material(name=N.name); LC.tick(ctx)
check("shapes 0, 1 to None: they get the current None look (red line, green fill)", all(LC.is_none(gp.materials[i]) for i in mi()[:2]) and np.allclose(shape(0)["line"][:3], (0.9, 0.1, 0.1), atol=1e-3) and np.allclose(shape(1)["fill"][:3], (0.1, 0.9, 0.1), atol=1e-3))
MAT._follow_sel.clear(); select([1]); MAT.follow_selection(ctx, ob)
sc.bh_loc_fill = (0.2, 0.3, 1.0, 1)
check("changing the fill with shape 1 selected: only shape 1 changes", np.allclose(shape(1)["fill"][:3], (0.2, 0.3, 1.0), atol=1e-3) and np.allclose(shape(0)["fill"][:3], (0.1, 0.9, 0.1), atol=1e-3))
r0 = rad(1).copy(); sc.bh_loc_lw = 2.0
check("its own width: shape 1's line twice as wide, shape 0 untouched", np.allclose(rad(1), r0 * 2) and np.allclose(rad(0), 0.02))
sc.bh_loc_lw = 1.0
check("..and back", np.allclose(rad(1), r0))
LC.set_tip(ctx, ob, "Pencil")
m1 = gp.materials[mi()[1]]
check("its own tip: shape 1 alone gets 'Pencil' (shape 0 keeps the plain None)", m1.get("bh_none") == "Pencil" and gp.materials[mi()[0]] == N)
check("..and keeps its own colours", np.allclose(shape(1)["fill"][:3], (0.2, 0.3, 1.0), atol=1e-3))
check("the tip looks never show in the list", all(not m.get("bh_none") for m in MAT.file_materials()))
MAT._follow_sel.clear(); select([0]); MAT.follow_selection(ctx, ob)
check("selecting shape 0 shows ITS look in the editor", np.allclose(tuple(sc.bh_loc_fill)[:3], (0.1, 0.9, 0.1), atol=1e-3))
select([0]); bpy.ops.bh.assign_material(name="Skin"); LC.tick(ctx)
v = np.zeros(48, np.float32); d.attributes["vertex_color"].data.foreach_get("color", v)
check("shape 0 back to Skin: its own colours go (Skin shows again)", gp.materials[mi()[0]] == Skin and np.allclose(v.reshape(-1, 4)[0:4, 3], 0.0))
check("..and its fill opacity is full again (12-03)", LC._arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0)[0] > 0.999)
bpy.ops.object.mode_set(mode='OBJECT')
# migration of an old unique copy
select([2]); bpy.ops.object.mode_set(mode='EDIT'); select([2])
Skin.grease_pencil.fill_color = (0.8, 0.6, 0.5, 1)
c, _w = MAT.make_child(ctx, ob, Skin, MAT.ALL_OWN); c.grease_pencil.fill_color = (0.3, 0.2, 0.9, 1); cname = c.name
bpy.ops.object.mode_set(mode='OBJECT')
n = LC.migrate(ctx)
check("old Make Unique copy -> a None shape with its colours, the copy is gone", n >= 1 and bpy.data.materials.get(cname) is None and LC.is_none(gp.materials[mi()[2]]) and np.allclose(shape(2)["fill"][:3], (0.3, 0.2, 0.9), atol=1e-3))
# drawing with None (user 2026-12-02): the brush stays on Material (never colour-picker mode); the None
# materials take None's current colours so the line shows right while drawing; finished shapes keep theirs
bpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')
br = ctx.tool_settings.gpencil_paint.brush
br.gpencil_settings.brush_draw_mode = 'VERTEXCOLOR'; br["bh_vc"] = True      # (what the old way left behind)
ob.active_material_index = list(gp.materials).index(N)
before = shape(0)["line"]
sc.bh_loc_line = (0.1, 0.2, 0.8, 1.0); sc.bh_loc_fill = (0.9, 0.5, 0.1, 1.0)
LC.sync_brush(ctx, ob)
check("drawing with None: the brush draws with the MATERIAL (colour toggle off)", br.gpencil_settings.brush_draw_mode == 'MATERIAL' and "bh_vc" not in br)
check("..every None material shows None's current line + fill colour while drawing",
      all(np.allclose(tuple(m.grease_pencil.color)[:3], (0.1, 0.2, 0.8), atol=1e-3) and np.allclose(tuple(m.grease_pencil.fill_color)[:3], (0.9, 0.5, 0.1), atol=1e-3) for m in bpy.data.materials if LC.is_none(m)))
check("..finished None shapes keep their own colour", np.allclose(shape(0)["line"], before, atol=1e-4))
ob.active_material_index = list(gp.materials).index(Skin); LC.sync_brush(ctx, ob)
check("..a normal material: the brush draws with the material", br.gpencil_settings.brush_draw_mode == 'MATERIAL')
# a tip given by name only (old ensure_tip) gets its look; the plain None loses a tip it should not have
N["bh_tip"] = "Pencil"
r = LC.repair_tips(ctx)
check("plain None has no tip after repair", not N.get("bh_tip"))
bpy.ops.object.mode_set(mode='OBJECT')
# 12-03: a NEW shape in a drawing that already holds fill_opacity got 0 from Blender -> its fill was invisible
d.attributes["fill_opacity"].data[0].value = 1.0
d.add_strokes([4]); n = len(d.strokes); d.attributes["material_index"].data[n - 1].value = list(gp.materials).index(Skin)
LC.tick(ctx)
check("a new Skin shape next to None shapes: its fill shows (opacity 1)", LC._arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0)[n - 1] > 0.999)
check("..None shapes keep their own fill opacity", all(LC.is_none(gp.materials[i]) for i in [LC._arr(d, "material_index", 'CURVE', np.int32)[2]]))
print("ALL OK" if ok else "SOME FAILED")
