"""rs9 (12-12): a group inside a group (Face holding Eyes) - no red (looping) wires, nothing lost"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); nodes = importlib.import_module(mod + ".nodes"); fb = importlib.import_module(mod + ".framebox")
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
    return L
parts = {n: part(n, i) for i, n in enumerate(("Head", "Leye", "Reye", "Nose", "Body"))}
pegs = {n: core.create_peg(ctx, ob, L, Vector((i, 0, 0))) for i, (n, L) in enumerate(parts.items())}
for n in ("Leye", "Reye", "Nose"): core.set_peg_parent(ctx, pegs[n], pegs["Head"])
t = nodes.tree_for(ob); nodes.build_tree(t)
def bad(): return [(l.from_node.name, l.from_socket.name, l.to_node.name, l.to_socket.name) for l in t.links if not l.is_valid]
def node_of(layer):
    return next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == layer)
eyes = [node_of("Leye"), node_of("Reye")]
eyes += [n for n in t.nodes if n.bl_idname == "BH_PegNode" and getattr(n, "peg", None) in (pegs["Leye"], pegs["Reye"])]
FE = t.nodes.new("NodeFrame"); FE.label = "Eyes"
for n in eyes: n.parent = FE
face = [node_of("Head"), node_of("Nose")] + [n for n in t.nodes if n.bl_idname == "BH_PegNode" and getattr(n, "peg", None) in (pegs["Head"], pegs["Nose"])]
FF = t.nodes.new("NodeFrame"); FF.label = "Face"
for n in face: n.parent = FF
FE.parent = FF
t.nodes["Composite"].parent = FF
def wires(): return sorted((l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier) for l in t.links)
W0 = wires()
BE = fb.collapse(t, FE); BF = fb.collapse(t, FF)
for i in range(3): fb.detour(t)
check("Face folded with Eyes inside: no red (invalid / looping) wires", not [l for l in t.links if not l.is_valid])
check("..the Eyes box is folded into the Face box (not left floating)", t.nodes[BE.name].hide)
check("..the Face box carries the wires in and out", len(t.nodes[BF.name].inputs) + len(t.nodes[BF.name].outputs) > 0)
nodes.build_tree(t); fb.detour(t)
check("..still fine after the tree is rebuilt from the scene", not [l for l in t.links if not l.is_valid])
fb.expand(t, t.nodes[BF.name])
check("open Face: the Eyes box shows again, still folded", not t.nodes[BE.name].hide and BE.name in fb.records(t))
check("..no red wires", not [l for l in t.links if not l.is_valid])
fb.expand(t, t.nodes[BE.name])
W1 = wires()
check("open Eyes too: every wire is exactly as before", W1 == W0)
check("..and every node is back in its frame", node_of("Leye").parent is not None and node_of("Leye").parent.label == "Eyes"
      and node_of("Head").parent is not None and node_of("Head").parent.label == "Face")
print("ALL PASS" if ok else "SOME FAIL")
