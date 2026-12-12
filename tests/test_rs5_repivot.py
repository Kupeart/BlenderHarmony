"""rs5 (12-12): moving the pivot of an ANIMATED peg - keys kept, turns happen around the new point (Harmony way)"""
import bpy, addon_utils, importlib
from mathutils import Vector, Matrix
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core")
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
A, B = part("arm", 0), part("hand", 1)
sc.frame_set(1)
pa = core.create_peg(ctx, ob, A, Vector((0, 0, 0)))
pb = core.create_peg(ctx, ob, B, Vector((1, 0, 0)))
pb.parent = pa; pb.matrix_parent_inverse = pa.matrix_world.inverted(); ctx.view_layer.update()
def pts(L):
    M = core.layer_world_matrix(ob, L); d = L.frames[0].drawing
    return [M @ Vector(d.attributes["position"].data[i].vector) for i in range(4)]
# animate: rest on 1, the arm turned on 10, hand turned on 20
core.key_peg(pa); core.key_peg(pb)
sc.frame_set(10); pa.rotation_euler.y = 0.6; core.key_peg(pa)
sc.frame_set(20); pb.rotation_euler.y = -0.4; core.key_peg(pb); pa.rotation_euler.y = 0.6; core.key_peg(pa)
def keys(p): return sorted((fc.data_path, fc.array_index, round(k.co.x, 3), round(k.co.y, 5)) for fc in core.anim_fcurves(p) for k in fc.keyframe_points if fc.data_path != "location")
rot_keys_before = keys(pa); nkeys = sum(len(fc.keyframe_points) for fc in core.anim_fcurves(pa))
sc.frame_set(1); rest_arm, rest_hand = pts(A), pts(B)
sc.frame_set(20); hand20_rel = [(q - pts(A)[0]) for q in pts(B)]
# move the arm's pivot on frame 10 to the arm's top-right corner as it is seen there
sc.frame_set(10); corner10 = pts(A)[2].copy()
core.move_pivot(ctx, ob, pa, corner10)
check("..its turn keys are untouched", keys(pa) == rot_keys_before)
check("..no keys added or lost", sum(len(fc.keyframe_points) for fc in core.anim_fcurves(pa)) == nkeys)
sc.frame_set(1)
check("..rest pose (frame 1): the arm hasn't moved", all((a - b).length < 1e-4 for a, b in zip(pts(A), rest_arm)))
check("..rest pose: the hand (on a peg under it) hasn't moved", all((a - b).length < 1e-4 for a, b in zip(pts(B), rest_hand)))
c1 = pts(A)[2]
check("animated peg: at rest the pivot sits on the clicked corner of the drawing", (pa.matrix_world.translation - c1).length < 1e-4)
sc.frame_set(10)
check("..frame 10: the arm now turns around the new pivot (that corner stays where it is at rest)", (pts(A)[2] - c1).length < 1e-4)
P = pts(A)
check("..the arm keeps its shape", abs((P[0] - P[2]).length - 2 ** 0.5) < 1e-4 and abs((P[0] - P[1]).length - 1) < 1e-4)
check("..and is turned by the same amount as before", abs(pa.rotation_euler.y - 0.6) < 1e-5)
sc.frame_set(20)
check("..frame 20: the hand still rides the arm the same way", all(((q - pts(A)[0]) - r).length < 1e-4 for q, r in zip(pts(B), hand20_rel)))
rest = pa.get(core.REST_KEY)
core.reset_to_rest(pa); ctx.view_layer.update()
check("..Reset to rest puts the arm exactly where it was at rest", all((a - b).length < 1e-4 for a, b in zip(pts(A), rest_arm)))
# a second move (gizmo drags in small steps) also works
sc.frame_set(10); mid = (pts(A)[0] + pts(A)[2]) / 2
core.move_pivot(ctx, ob, pa, mid); sc.frame_set(1)
check("a second move: rest pose still unchanged", all((a - b).length < 1e-4 for a, b in zip(pts(A), rest_arm)))
# not animated: as before
C = part("leg", 3); pc = core.create_peg(ctx, ob, C, Vector((3, 0, 0))); before = pts(C)
core.move_pivot(ctx, ob, pc, Vector((4, 0, 1)))
check("not animated: the pivot moves, the drawing stays", (pc.matrix_world.translation - Vector((4, 0, 1))).length < 1e-5 and all((a - b).length < 1e-5 for a, b in zip(pts(C), before)))
print("ALL PASS" if ok else "SOME FAIL")
