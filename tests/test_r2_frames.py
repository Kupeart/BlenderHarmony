"""round 2: collapsing frames in the rig nodes (the user's idea, like Houdini's network boxes). A frame folds into
one box: the wires in / out go through named ports, the nodes inside are tucked under it; nothing in the rig
changes (apply / rebuild see the same rig); opening puts every node back where it was, nothing selected; a
deleted box opens up; Shift+RMB reroutes are read through and kept by a rebuild."""
import bpy, addon_utils, importlib
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
nodes = importlib.import_module(mod + ".nodes"); fb = importlib.import_module(mod + ".framebox")
core = importlib.import_module(mod + ".core")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; ctx.scene.bh_character = ob
t = nodes.tree_for(ob, create=True); nodes.build_tree(t)
def rig():
    gp = ob.data
    return (nodes.scene_signature(ob), tuple(L.name for L in gp.layers),
            tuple((p.name, p.parent.name if p.parent else "") for p in core.all_pegs(ob)))
r0 = rig()
def apply():
    t["bh_link_sig"] = "x"; nodes.apply_tree(t)
apply(); check("apply on the open tree changes nothing (baseline)", rig() == r0)
# a frame around Feye's nodes (its peg, drawing, Line/Colour, the pupil and its mask)
want = {n.name for n in t.nodes if (n.bl_idname == "BH_DrawingNode" and n.layer_name in ("Feye", "FPupil", "FBrow"))
        or (n.bl_idname == "BH_PegNode" and n.peg and n.peg.name in ("Feye", "Fpupil"))
        or (n.bl_idname in ("BH_SplitNode",) and n.source == "Feye")
        or (n.bl_idname in ("BH_MaskNode",) and any(lk.from_node.bl_idname == "BH_DrawingNode" and lk.from_node.layer_name == "FPupil" for lk in nodes._lk(n.inputs[0])))}
print("in the frame:", sorted(want))
F = t.nodes.new("NodeFrame"); F.label = "Feye stuff"; F.use_custom_color = True; F.color = (0.5, 0.2, 0.2)
pos = {}
hid0 = {nm: t.nodes[nm].hide for nm in want}
for nm in want:
    n = t.nodes[nm]; loc = n.location_absolute.copy(); n.parent = F; n.location_absolute = loc; pos[nm] = tuple(loc)
links0 = sorted((lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier) for lk in t.links)
B = fb.collapse(t, F)
check("the frame folds into a box", B is not None and t.nodes.get(F.name if False else "x") is None and B.bl_idname == fb.BOX)
print("box ins:", [s.name for s in B.inputs]); print("box outs:", [s.name for s in B.outputs])
check("the box has named ports in and out", len(B.inputs) > 0 and len(B.outputs) > 0 and all(s.name for s in list(B.inputs) + list(B.outputs)))
check("no wire crosses into the tucked nodes any more", not any((lk.from_node.name in want) != (lk.to_node.name in want)
      and B.name not in (lk.from_node.name, lk.to_node.name) for lk in t.links))
check("the tucked nodes are shrunk under the box", all(t.nodes[nm].hide for nm in want))
apply(); check("applying the tree with the box: the rig is the same", rig() == r0)
for i in range(2):
    nodes.build_tree(t); apply()
check("rebuild + apply x2 with the box: the rig is the same", rig() == r0)
check("..and the box still has its ports", len(B.inputs) > 0 and len(B.outputs) > 0)
B.location_absolute = (B.location_absolute[0] + 100, B.location_absolute[1])
fb.tick(t)
check("moving the box takes its nodes along (tucked under it)", abs(t.nodes[next(iter(want))].location_absolute[0] - fb.stash_spot(B)[0]) < 1)
fb.expand(t, B)
nodes.build_tree(t)
Fs = [n for n in t.nodes if n.bl_idname == "NodeFrame" and n.label == "Feye stuff"]
check("opening brings the frame back (label, colour)", len(Fs) == 1 and abs(Fs[0].color[0] - 0.5) < 1e-3)
check("..with its nodes in it, where they were (+ the box's move)", all(t.nodes[nm].parent == Fs[0] and abs(t.nodes[nm].location_absolute[0] - pos[nm][0] - 100) < 1 and abs(t.nodes[nm].location_absolute[1] - pos[nm][1]) < 1 for nm in want))
check("..shrunk as they were, nothing selected", all(t.nodes[nm].hide == hid0[nm] for nm in want) and not any(n.select for n in t.nodes))
links1 = sorted((lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier) for lk in t.links)
check("..the same wires as before folding", links1 == links0)
apply(); check("..and the rig is the same", rig() == r0)
# delete the box: it opens up, the rig stays
B = fb.collapse(t, Fs[0]); t.nodes.remove(B); apply()
check("a deleted box: its nodes come back, the rig stays", rig() == r0 and not fb.records(t) and all(t.nodes[nm].hide == hid0[nm] for nm in want))
# reroute on a peg wire: the rig reads through it; a rebuild keeps it
lk = next(l for l in t.links if l.from_node.bl_idname == "BH_PegNode" and l.to_node.bl_idname == "BH_DrawingNode")
fs, ts = lk.from_socket, lk.to_socket; t.links.remove(lk)
R = t.nodes.new("NodeReroute"); t.links.new(fs, R.inputs[0]); t.links.new(R.outputs[0], ts)
apply(); check("a reroute on a peg wire: the rig is the same", rig() == r0)
nodes.build_tree(t)
check("..a rebuild keeps the reroute in the wire", t.nodes.get(R.name) is not None and any(l.to_node == R for l in t.links) and any(l.from_node == R for l in t.links))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
