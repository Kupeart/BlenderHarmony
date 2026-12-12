"""rs10 (12-12): the 3D room sees the character's real size - not the 2000 m Mask Area helper"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); R = importlib.import_module(mod + ".room3d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, pts):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([len(pts)])
    for i, p in enumerate(pts): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    return L
part("Head", ((1, 1), (3, 1), (3, 4), (1, 4)))
part("Head · Mask Area", ((-1000, -1000), (1000, -1000), (1000, 1000), (-1000, 1000)))
gp["bh_holes"] = "Head · Mask Area\tHead"
ctx.view_layer.update()
check("Blender's own size includes the helper (2000 m)", ob.dimensions.x > 1000)
lo, hi = R.real_bounds(ob)
check("real size: only what you see (2 x 3 m)", abs((hi - lo).x - 2) < 1e-4 and abs((hi - lo).z - 3) < 1e-4)
check("..its middle is the head's middle (2, 2.5)", ((lo + hi) / 2 - Vector((2, 0, 2.5))).length < 1e-4)
print("ALL PASS" if ok else "SOME FAIL")
