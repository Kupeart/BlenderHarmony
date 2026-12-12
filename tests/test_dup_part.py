import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); nodes = importlib.import_module(mod + ".nodes")
mk = importlib.import_module(mod + ".masks"); cd = importlib.import_module(mod + ".curvedata")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x, frames=(1,)):
    L = gp.layers.new(name)
    for f in frames:
        d = L.frames.new(f).drawing; d.add_strokes([4])
        for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1 + f * 0.01), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
        d.strokes[0].cyclic = True
    return L
body = part("Body", 0, frames=(1, 5, 9)); head = part("Head", 2)
peg = core.create_peg(ctx, ob, body, Vector((0.5, 0, 0)))
peg.location.x = 0.5; peg.keyframe_insert("location", frame=1)
peg.location.x = 1.5; peg.keyframe_insert("location", frame=10)
mk.split(ctx, ob, gp.layers["Head"])
t = nodes.tree_for(ob); nodes.build_tree(t)
n_layers = len(gp.layers)

# Shift+D on Body's node: Blender copies the node (selected), still pointing at "Body"
orig = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "Body")
for n in t.nodes: n.select = False
dup = t.nodes.new("BH_DrawingNode"); dup.layer_name = "Body"; dup.select = True
nodes._fix_duplicated_nodes()
new = gp.layers.get(dup.layer_name)
check("the copied node now has its own new layer", dup.layer_name != "Body" and new is not None)
check("the original node still shows Body", orig.layer_name == "Body")
check("exactly one layer was added", len(gp.layers) == n_layers + 1)
check("every drawing frame was copied", [f.frame_number for f in new.frames] == [f.frame_number for f in body.frames])
same = all(cd.read(a.drawing).get("position") is not None and
           (cd.read(a.drawing)["position"] == cd.read(b.drawing)["position"]).all()
           for a, b in zip(body.frames, new.frames)) if hasattr(cd.read(body.frames[0].drawing), "get") else None
pa = [tuple(v.vector) for v in body.frames[0].drawing.attributes["position"].data]
pb = [tuple(v.vector) for v in new.frames[0].drawing.attributes["position"].data]
check("the drawing is the same", pa == pb)
p2 = core.layer_peg(new)
check("the copy has its own peg", p2 is not None and p2 != peg)
check("..with the peg's animation", p2 and p2.animation_data and p2.animation_data.action and p2.animation_data.action != peg.animation_data.action)
for f in (1, 10):
    sc.frame_set(f)
    wa = core.layer_world_matrix(ob, body); wb = core.layer_world_matrix(ob, new)
    print("frame", f, "orig t", [round(x, 3) for x in wa.translation], "copy t", [round(x, 3) for x in wb.translation], "peg", [round(x,3) for x in peg.matrix_world.translation], "peg2", [round(x,3) for x in p2.matrix_world.translation], "pinv", [round(x,3) for x in body.matrix_parent_inverse.translation], [round(x,3) for x in new.matrix_parent_inverse.translation], "loc", [round(x,3) for x in body.translation], [round(x,3) for x in new.translation])
    check(f"..and it sits exactly on the original at frame {f}", all(abs(wa[i][j] - wb[i][j]) < 1e-4 for i in range(4) for j in range(4)))
rows = [n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "Body"]
check("Body is shown once (no duplicated row)", len(rows) == 1)
check("the copy sits right above the original", [L.name for L in gp.layers].index(new.name) == [L.name for L in gp.layers].index("Body") + 1)

# Shift+D on a split part (Lines / Colour): both come along and stay paired
n_layers = len(gp.layers)
for n in t.nodes: n.select = False
dup2 = t.nodes.new("BH_DrawingNode"); dup2.layer_name = "Head"; dup2.select = True
nodes._fix_duplicated_nodes()
smap = mk.split_map(ob)
check("split part: colour + lines copied (2 layers)", len(gp.layers) == n_layers + 2)
check("..and the copy is split too", dup2.layer_name in smap and gp.layers.get(smap[dup2.layer_name]) is not None)
check("..the original stays split", "Head" in smap)

# nothing to do when nothing is duplicated
n_layers = len(gp.layers); nodes._fix_duplicated_nodes()
check("no duplicates -> nothing changes", len(gp.layers) == n_layers)
print("ALL OK" if ok else "SOME FAILED")
