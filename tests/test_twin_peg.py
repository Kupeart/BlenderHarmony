"""a part's lines always hang on the part's peg (2026-12-01 bug: Share peg left the lines behind)"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
E = part("Feye", 0); B = part("Fbrow", 0.5)
pe = core.create_peg(ctx, ob, E, Vector((0.3, 0, 0.3))); pe_name = pe.name
mk.split(ctx, ob, E); T = gp.layers["Feye · Lines"]
check("(setup) split: the lines on the eye's peg", T.parent == pe)
pb = core.create_peg(ctx, ob, B, Vector((1, 0, 1)))
pb.location.x += 0.4; ctx.view_layer.update()             # the shared peg is not at rest
core.attach_layer_to_peg(ctx, ob, E, pb)                   # Share peg: the eye onto the brow's peg
check("Share peg: the lines come along to the new peg", T.parent == pb and E.parent == pb)
check("..the old peg (only the lines used it) is gone", bpy.data.objects.get(pe_name) is None)
pb.location.z += 2; ctx.view_layer.update()
pE, pT = core.points_world(ob, E, ctx), core.points_world(ob, T, ctx)
check("..moving the peg moves the lines WITH the colour", np.allclose(pE, pT, atol=1e-4))
# a file that already has the bug: lines left on another peg
po = core.create_peg(ctx, ob, part("x", 3), Vector((0, 0, 0)))
T.parent = po; ctx.view_layer.update()
n = mk.keep_twins_on_peg(ob); ctx.view_layer.update()
check("an old file with the lines on another peg is repaired", n == 1 and T.parent == pb and np.allclose(core.points_world(ob, E, ctx), core.points_world(ob, T, ctx), atol=1e-4))
check("..and left alone after that", mk.keep_twins_on_peg(ob) == 0)
print("ALL OK" if ok else "SOME FAILED")
