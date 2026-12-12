"""render check: a finished None shape (vertex colour alpha 1) shows ITS colour whatever the None material's colour"""
import bpy, addon_utils, importlib, numpy as np, os
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
LC = importlib.import_module(mod + ".localcol")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("G"); ob = bpy.data.objects.new("G", gp); sc.collection.objects.link(ob)
N = LC.ensure_base(); gp.materials.append(N)
L = gp.layers.new("A"); L.use_lights = False; d = L.frames.new(1).drawing; d.add_strokes([2])
for i, x in enumerate((-1.0, 1.0)): d.attributes["position"].data[i].vector = (x, 0, 0)
(d.attributes.get("radius") or d.attributes.new("radius", "FLOAT", "POINT"))
for i in range(2): d.attributes["radius"].data[i].value = 0.3
vc = d.attributes.new("vertex_color", 'FLOAT_COLOR', 'POINT')
for i in range(2): vc.data[i].color = (1.0, 0.0, 0.0, 1.0)
N.grease_pencil.color = (0.0, 0.0, 1.0, 1.0)
cam = bpy.data.objects.new("C", bpy.data.cameras.new("C")); sc.collection.objects.link(cam); sc.camera = cam
cam.location = (0, -5, 0); cam.rotation_euler = (1.5708, 0, 0)
sc.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items] else 'BLENDER_EEVEE_NEXT'
sc.view_settings.view_transform = "Standard"
sc.render.resolution_x = sc.render.resolution_y = 64; sc.render.film_transparent = True
out = "/tmp/bh_tests/tmp/none_render.png"; sc.render.filepath = out
bpy.ops.render.render(write_still=True)
img = bpy.data.images.load(out); px = np.array(img.pixels[:]).reshape(64, 64, 4)
c = px[32, 32]
print("centre pixel", c.round(2))
check("rendered line is the shape's own red, not the material's blue", c[3] > 0.5 and c[0] > 0.5 and c[2] < 0.3)
print("ALL OK" if ok else "SOME FAILED")
