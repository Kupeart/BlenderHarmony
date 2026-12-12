"""2026-12-01b batch: Reset menu, named poses, Master / folder summaries, matte-only only on a real cut"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
sw = importlib.import_module(mod + ".switch"); TL = importlib.import_module(mod + ".htimeline")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context; sc.frame_end = 40
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
A, B, C = part("arm", 0), part("hand", 1), part("leg", 3)
pa = core.create_peg(ctx, ob, A, Vector((0, 0, 0))); pb = core.create_peg(ctx, ob, B, Vector((1, 0, 0))); pc = core.create_peg(ctx, ob, C, Vector((3, 0, 0)))
G = gp.layer_groups.new("Arm group"); gp.layers.move_to_layer_group(A, G); gp.layers.move_to_layer_group(B, G)
sc.frame_set(1); sc.bh_autokey = True
pa.rotation_euler.y = 0.5; core.key_peg(pa); pc.location.x += 1; core.key_peg(pc)
sc.frame_set(10); pb.location.z += 1; core.key_peg(pb)
# Master / folder summaries
rows = TL.build_rows(ctx)
master = next(r for r in rows if r["kind"] == "master"); fold = next(r for r in rows if r["kind"] == "folder")
check("Master row: every key of the character (1, 10)", [k for k, _ in master["keys"]] == [1, 10])
check("..folder row: only the keys of its parts (arm 1, hand 10)", [k for k, _ in fold["keys"]] == [1, 10] and all(x[0][1] in (pa.name, pb.name, "arm", "hand") for v in fold["summary"].values() for x in v))
check("..the leg's key is in the Master, not the folder", any(x[0][1] == pc.name for x in master["summary"][1]) and not any(x[0][1] == pc.name for x in fold["summary"][1]))
TL._st["sel"] = {(master["id"], 1)} | master["summary"][1]
TL.move_selection(3)
check("moving the Master key 1 -> 4 moves every key on frame 1 (arm and leg)", 4 in dict(TL._peg_keys(pa)) and 4 in dict(TL._peg_keys(pc)) and 1 not in dict(TL._peg_keys(pa)))
# Reset
sc.frame_set(20); pb.location.z += 2
r = bpy.ops.bh.reset(what='PEGS', scope='CHARACTER')
check("Reset > Pegs > Whole Character: rest on this frame, keyed (Rec on)", r == {'FINISHED'} and abs(pb.location.z) < 1e-4 and 20 in dict(TL._peg_keys(pb)))
bpy.ops.bh.reset(what='PEGS', scope='CHARACTER', clear=True)
check("..Clear Keys: no keys left, at rest", all(not core.anim_fcurves(p) for p in (pa, pb, pc)) and abs(pa.rotation_euler.y) < 1e-6)
# poses
pa.rotation_euler.y = 0.7; sw.save_pose(ob, "Wave")
bpy.ops.bh.reset(what='ALL', scope='CHARACTER')
sc.frame_set(30)
sw.apply_pose(ctx, ob, "Wave")
check("Saved pose 'Wave' comes back (and is keyed at 30)", abs(pa.rotation_euler.y - 0.7) < 1e-5 and 30 in dict(TL._peg_keys(pa)))
# matte only: a drop that pushes a matte off its row doesn't hide it; a cut does
M1 = part("eyelid", 5); M2 = part("lash", 5.2); mk.add_mask(ob, M2, M1, False)
t = nodes.tree_for(ob); nodes.build_tree(t); comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
ri = next(i for i, s_ in enumerate(comp.inputs) if s_.name == "eyelid"); li = next(i for i, s_ in enumerate(comp.inputs) if s_.name == "leg")
leg_sock = comp.inputs[li].links[0].from_socket
t.links.new(leg_sock, comp.inputs[ri])                  # drop the leg onto the eyelid's row
nodes.apply_tree(t)
check("dropping another part on the eyelid's row does NOT make the eyelid invisible", "eyelid" not in mk.matte_only(ob))
nodes.build_tree(t); comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
ri = next(i for i, s_ in enumerate(comp.inputs) if s_.name == "eyelid")
for l in list(comp.inputs[ri].links): t.links.remove(l)
nodes.apply_tree(t)
check("..cutting its Composite link (it feeds a mask) makes it matte only, like Toon Boom", "eyelid" in mk.matte_only(ob))
print("ALL OK" if ok else "SOME FAILED")
