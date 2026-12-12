import bpy, addon_utils, math, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core")
sc = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Char"); ob = bpy.data.objects.new("Char", gp); sc.collection.objects.link(ob)
mat = bpy.data.materials.new("ink"); bpy.data.materials.create_gpencil_data(mat); mat.grease_pencil.color = (0,0,0,1); gp.materials.append(mat)
def part(name, pts):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([len(pts)])
    for i, p in enumerate(pts):
        d.attributes["position"].data[i].vector = p
    a = d.attributes.get("radius") or d.attributes.new("radius", "FLOAT", "POINT")
    a.data.foreach_set("value", [0.08]*len(pts))
    return L
upper = part("upper", [(0,0,0),(0.5,0,0),(1,0,0)]); fore = part("fore", [(1,0,0),(1.5,0,0),(2,0,0)])
sc.frame_set(1); bpy.context.view_layer.update(); ctx = bpy.context
pu = core.create_peg(ctx, ob, upper, Vector((0,0,0))); pf = core.create_peg(ctx, ob, fore, Vector((1,0,0)))
core.set_peg_parent(ctx, pf, pu)
pu.rotation_euler[1] = -math.pi/2; ctx.view_layer.update()
gp["bh_dep"] = 0.0
fc = gp.driver_add('["bh_dep"]'); drv = fc.driver; drv.type = 'SUM'
for i, p in enumerate((pu, pf)):
    v = drv.variables.new(); v.name = f"p{i}"; v.type = 'TRANSFORMS'
    v.targets[0].id = p; v.targets[0].transform_type = 'LOC_X'; v.targets[0].transform_space = 'WORLD_SPACE'
ctx.view_layer.update()
pred = core.points_world(ob, fore, ctx)
cam_d = bpy.data.cameras.new("cam"); cam_d.type = 'ORTHO'; cam_d.ortho_scale = 6
cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam
cam.location = (0, -10, 0); cam.rotation_euler = (math.pi/2, 0, 0)
sc.render.resolution_x = sc.render.resolution_y = 120; sc.render.resolution_percentage = 100
sc.render.engine = 'BLENDER_EEVEE'; sc.render.film_transparent = True
sc.render.filepath = bpy.path.abspath("//") or "/tmp/bh_tests/"
sc.render.filepath = "/tmp/bh_tests/render.png"
bpy.ops.render.render(write_still=True)
img = bpy.data.images.load(sc.render.filepath); px = np.array(img.pixels[:]).reshape(120,120,4)
alpha = px[:,:,3]   # row 0 = bottom
def ink_at(x, z):  # world x,z -> pixel
    c = int(round(60 + x / 6 * 120)); r = int(round(60 + z / 6 * 120)); return alpha[r-2:r+3, c-2:c+3].max()
print("PRED forearm world:", np.round(pred,3).tolist())
print("INK where predicted (0,0,1.5):", round(ink_at(0,1.5),2), " INK at old place (1.5,0,0):", round(ink_at(1.5,0),2))
print("RESULT:", "PASS" if ink_at(0,1.5) > 0.5 and ink_at(1.5,0) < 0.1 else "FAIL")
print("ALPHA max", alpha.max(), "nonzero px", int((alpha>0.1).sum()))
ys, xs = np.nonzero(alpha > 0.1)
if len(xs): print("INK bbox px x", xs.min(), xs.max(), "rows", ys.min(), ys.max())
