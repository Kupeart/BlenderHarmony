"""rs4 (12-12): Crown rode the Head's peg - its pivot was the head's (by the nose) and 'Hangs on: nothing'.
Giving such a part a peg makes its OWN peg, hanging on the shared one; the head's pivot is left alone."""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Drawing"); ob = bpy.data.objects.new("Drawing", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x, z, w=1.0):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, z), (x + w, z), (x + w, z + 1), (x, z + 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
Head, Crown = part("Head", 0, 0, 2), part("Crown", 0.5, 1.2)
sc.frame_set(1)
hp = core.create_peg(ctx, ob, Head, Vector((1, 0, 0.5)))
core.attach_layer_to_peg(ctx, ob, Crown, hp)
core.key_peg(hp); sc.frame_set(10); hp.rotation_euler.y = 0.5; core.key_peg(hp)
def pts(L):
    M = core.layer_world_matrix(ob, L); d = L.frames[0].drawing
    return [M @ Vector(d.attributes["position"].data[i].vector) for i in range(4)]
check("Crown rides the Head's peg", core.rides_shared_peg(ob, Crown) and not core.rides_shared_peg(ob, Head))
check("..the peg belongs to Head", core.peg_owner(ob, hp) == Head)
sc.frame_set(1); c1 = pts(Crown); sc.frame_set(10); c10 = pts(Crown); head_pivot = hp.matrix_world.translation.copy()
P = core.own_peg(ctx, ob, Crown)
check("own peg: Crown has a peg of its own now", core.layer_peg(Crown) == P and P != hp)
check("..it hangs on the Head's peg", P.parent == hp)
check("..the head's peg and pivot are untouched", core.layer_peg(Head) == hp and (hp.matrix_world.translation - head_pivot).length < 1e-6)
check("..its pivot is the middle of the crown", (P.matrix_world.translation - (c10[0] + c10[2]) / 2).length < 1e-4)
check("..the crown didn't move (frame 10)", all((a - b).length < 1e-4 for a, b in zip(pts(Crown), c10)))
sc.frame_set(1)
check("..and still follows the head (frame 1)", all((a - b).length < 1e-4 for a, b in zip(pts(Crown), c1)))
check("..no longer 'riding' a shared peg", not core.rides_shared_peg(ob, Crown) and core.layer_parent_layer(ob, Crown) == Head)
# the panel's Hangs on menu on a riding part: re-hangs the part, never the head's peg
Hat = part("Hat", 0.2, 2.4); core.attach_layer_to_peg(ctx, ob, Hat, hp)
gp.layers.active = Hat; sc.bh_part_selected = True
r = bpy.ops.bh.set_parent(target=P.name)
check("Hangs on > Crown for a part riding the Head's peg: it gets its own peg on the crown",
      r == {'FINISHED'} and core.layer_peg(Hat) not in (hp, P) and core.layer_peg(Hat).parent == P and hp.parent is None)
print("ALL PASS" if ok else "SOME FAIL")
