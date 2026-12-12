"""new tools, headless parts: Bucket on shapes, flood fill / tracing, Puppet (MLS), Warp identity, toolbar defs"""
import bpy, addon_utils, importlib, math, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
cd = importlib.import_module(mod + ".curvedata"); T2 = importlib.import_module(mod + ".tools2d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def mat(name, rgb):
    m = bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.color = (*rgb, 1)
    m.grease_pencil.show_fill = True; gp.materials.append(m); return m
Ink, Red = mat("Ink", (0, 0, 0)), mat("Red", (1, 0, 0))
L = gp.layers.new("head"); d = L.frames.new(1).drawing
d.add_strokes([16])
pos = d.attributes["position"]; P = np.zeros((16, 3), np.float32)
t = np.linspace(0, 2 * math.pi, 16, endpoint=False); P[:, 0] = np.cos(t); P[:, 2] = np.sin(t)
pos.data.foreach_set("vector", P.ravel())
T2.brush_to_shapes(ob, d, [0], 'BOTH')                  # a shape with line + fill, Ink
sc.frame_set(1)
def attr(name, kind=np.int32, dom_bool=False):
    a = d.attributes.get(name); n = len(d.strokes); arr = np.zeros(n, bool if dom_bool else kind)
    if a is not None: a.data.foreach_get("value", arr)
    return arr.tolist()
ob.active_material_index = 1                             # Red
r = H.bucket_shape(ctx, ob, L, 0, 'fill', 'FILLS')
d = L.current_frame().drawing
mi = attr("material_index"); fid = attr("fill_id"); hide = attr("hide_stroke", dom_bool=True)
check("Bucket Fills on a line+fill shape: the fill becomes its own shape below, Red; the line stays Ink",
      r and len(d.strokes) == 2 and mi == [1, 0] and fid[0] > 0 and fid[1] == 0 and hide == [True, False])
r = H.bucket_shape(ctx, ob, L, 0, 'fill', 'FILLS')
check("..again on that fill: just repainted (no new shape)", len(d.strokes) == 2)
ob.active_material_index = 1
r = H.bucket_shape(ctx, ob, L, 1, 'line', 'LINES')
check("Bucket Lines on the pure line: recoloured", attr("material_index") == [1, 1] and len(d.strokes) == 2)
# --- flood fill + trace
g = np.zeros((40, 40), bool)
H._stamp(g, np.array([[10, 10], [30, 10], [30, 30], [10, 30], [10, 10]], float), 0.7)
reg = H._flood(g, 20, 20)
check("flood fill stays inside a closed square", reg is not None and reg[20, 20] and not reg[5, 5] and 250 < reg.sum() < 400)
g2 = g.copy(); g2[18:23, 30] = False; g2[18:23, 29] = False; g2[18:23, 31] = False
check("..an open square leaks (refused)", H._flood(g2, 20, 20) is None)
check("..Close gaps (dilated walls) seals the 5-cell gap", H._flood(H._dilate(g2, 3), 20, 20) is not None)
out = H._trace(reg)
check("outline traced around the region", out is not None and len(out) > 40 and out[:, 0].min() >= 10 and out[:, 0].max() <= 30)
# --- Puppet (MLS rigid)
V = np.random.default_rng(1).uniform(-1, 1, (50, 2))
pins = [[np.array([-1.0, 0]), np.array([-1.0, 0])], [np.array([1.0, 0]), np.array([1.0, 0])]]
check("Puppet: pins at rest -> nothing moves", np.allclose(H._mls_rigid(V, pins), V, atol=1e-6))
pins2 = [[np.array([-1.0, 0]), np.array([0.0, 1.0])], [np.array([1.0, 0]), np.array([0.0, -1.0])]]
W2 = H._mls_rigid(V, pins2)
check("..pins turned 90° -> the points turn rigidly with them", np.allclose(np.linalg.norm(W2, axis=1), np.linalg.norm(V, axis=1), atol=1e-6))
pins3 = [[np.array([0.0, 0]), np.array([0.5, 0.2])]]
check("..one pin = a move", np.allclose(H._mls_rigid(V, pins3), V + [0.5, 0.2]))
# --- Smart Transform session (no screen needed)
bpy.ops.object.mode_set(mode='EDIT')
sc.bh_st_mode = 'WARP'
s = H._Session(ctx, ob)
P0 = np.vstack([p[2] for p in s.parts])
check("Warp grid untouched = identity", np.allclose(s.f(P0), P0, atol=1e-5))
sc.bh_st_mode = 'TRANSFORM'; s.mode = 'TRANSFORM'
s.A = np.array([[2, 0, 0.1], [0, 2, 0], [0, 0, 1.0]]); s.update(ctx)
t0 = s.parts[0][0]
check("Transform: scale ×2 written into the drawing", np.allclose(np.abs(t0.pos[:, 0]).max(), 2 * np.abs(P[:, 0]).max(), atol=0.25))
s.restore()
check("..Cancel restores the drawing", np.allclose(t0.pos, t0.pos0))
sc.bh_st_mode = 'RIG'; s.mode = 'RIG'
s.J = [np.array([0.0, 0]), np.array([1.0, 0])]; s.parent = [-1, 0]; s.ang = [0.0, 0.0]
check("Temp Rig with an unposed bone = identity", np.allclose(s.f(P0), P0, atol=1e-6))
s.ang = [0.0, math.pi / 2]
check("..bone turned 90°: points along it turn about the root", np.allclose(s.f(np.array([[1.0, 0]])), [[0, 1]], atol=1e-6))
s.J.append(np.array([0.0, 1.0])); s.parent.append(0); s.ang.append(0.0)       # a second bone from the root
Jn, _a = s.joints_now()
check("..a branch: two bones from one joint, each posed on its own", np.allclose(Jn[1], [0, 1], atol=1e-6) and np.allclose(Jn[2], [0, 1], atol=1e-6))
s.J = [np.array([0.0, 0]), np.array([1.0, 0]), np.array([2.0, 0]), np.array([1.0, 1.0])]; s.parent = [-1, 0, 1, 1]; s.ang = [0.0] * 4; s.root = np.zeros(2)
H._rig_delete(s, [1])
check("Temp Rig: deleting a middle joint - its children hang on the joint above", len(s.J) == 3 and s.parent == [-1, 0, 0])
sc.bh_st_mode = 'WARP'; s.mode = 'WARP'; s.make_grid(4, 2)
check("Warp with 4 x 2 divisions = identity until a handle moves", s.grid.shape[:2] == (5, 3) and np.allclose(s.f(P0), P0, atol=1e-5))
bpy.ops.object.mode_set(mode='OBJECT')
# --- tools
defs = H.tool_defs()
check("8 tool definitions with keymaps", len(defs) == 8 and all(d.keymap for d in defs.values()))
check("toolbar groups: Bucket·Eyedropper, 5 sculpt brushes, Smart Transform", [1 if hasattr(g, "idname") else len(g) for g in H.toolbar_groups()] == [2, 5, 1])
# --- stretchy bone
sc.bh_st_mode = 'RIG'; s.mode = 'RIG'
s.J = [np.array([0.0, 0]), np.array([1.0, 0])]; s.parent = [-1, 0]; s.ang = [0.0, 0.0]; s.stretch = [1.0, 2.0]; s.root = np.zeros(2)
Jn, _a = s.joints_now()
check("Stretchy bone x2: the joint is twice as far, the drawing along the bone stretches", np.allclose(Jn[1], [2, 0]) and np.allclose(s.f(np.array([[0.5, 0.0]])), [[1.0, 0.0]], atol=1e-6))
# --- history: a later step + an earlier step make the full change
s.stretch = [1.0, 1.0]
sc.bh_st_mode = 'TRANSFORM'; s.mode = 'TRANSFORM'; s.A = np.array([[1, 0, 0.5], [0, 1, 0], [0, 0, 1.0]])
s.bake(); s.A = np.eye(3); s.A[0, 2] = 0.25
check("All selected frames: the earlier steps + the current one = the whole change", np.allclose(s.full(np.array([[0.0, 0.0]])), [[0.75, 0.0]]))
# --- materials: order + palette round trip
M = importlib.import_module(mod + ".materials")
names0 = [m.name for m in M.file_materials()]
bpy.ops.bh.material_move(name=names0[-1], step=-1)
names1 = [m.name for m in M.file_materials()]
check("Move Up: the material goes one up in the list", names1.index(names0[-1]) == len(names0) - 2)
M.ensure_order()
before = [m.name for m in M.file_materials()]
first = M.file_materials()[0]; first.name = "zzz last by name"
check("renaming a material keeps its place in the list", [m.name for m in M.file_materials()][0] == "zzz last by name")
first.name = before[0]
path = "/tmp/bh_tests/tmp/pal_test.json"
Red.grease_pencil.color = (0.9, 0.1, 0.2, 1); Red["bh_tip"] = "Charcoal"
bpy.ops.bh.palette_export(filepath=path)
Red.grease_pencil.color = (0, 0, 0, 1); Red["bh_tip"] = ""
bpy.ops.bh.palette_import(filepath=path)
check("Palette export / import brings a material's colour and tip back", tuple(round(x, 2) for x in Red.grease_pencil.color) == (0.9, 0.1, 0.2, 1) and Red.get("bh_tip") == "Charcoal")
print("ALL OK" if ok else "SOME FAILED")
