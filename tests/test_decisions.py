import bpy, addon_utils, importlib, math
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); T = importlib.import_module(mod + ".htimeline")
TD = importlib.import_module(mod + ".tools2d"); PO = importlib.import_module(mod + ".poseonion"); MAT = importlib.import_module(mod + ".materials")
OPS = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context; sc = ctx.scene; sc.frame_end = 60
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Mira"); ob = bpy.data.objects.new("Mira", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.show_stroke = True; gp.materials.append(m)
def part(name, x):
    L = gp.layers.new(name); sc.frame_set(1)
    TD.prepare_frame(ctx, L, 1)                                   # a fresh drawing on a loose layer
    d = L.frames[0].drawing; d.add_strokes([4])
    for i, p in enumerate(d.strokes[0].points): p.position = (x + 0.1 * (i % 2), 0, 0.1 * i)
    return L
body = part("body", 0); arm = part("arm", 0.5)
check("#4 loose layer: a fresh drawing lasts 1 frame (tagged end mark)", sorted(f.frame_number for f in arm.frames) == [1, 2])
pb = core.create_peg(ctx, ob, body, Vector((0, 0, 0))); pa = core.create_peg(ctx, ob, arm, Vector((0.5, 0, 0.3)))
check("#4 ..once it has a peg it holds to the end (end mark dropped)", sorted(f.frame_number for f in arm.frames) == [1])
TD.prepare_frame(ctx, arm, 20)
check("#4 ..and a new drawing on a pegged part holds too (no end mark)", sorted(f.frame_number for f in arm.frames) == [1, 20])
check("#8 pegs are named '<character> · <part>'", pa.name == "Mira · arm" and core.peg_short_name(ob, pa) == "arm")
core.set_peg_parent(ctx, pa, pb)
rows = [r for r in T.build_rows(ctx) if r['kind'] != 'master']
names = [(r["name"], r["depth"]) for r in rows]
check("#17 the arm's peg nests under the body's peg", ("Peg · body", 0) in names and ("Peg · arm", 1) in names and ("arm", 2) in names)
gp["bh_peg_fold"] = [pb.name]
check("#17 ..folding the parent peg hides the child peg and its drawing", [r["name"] for r in [r for r in T.build_rows(ctx) if r['kind'] != 'master']] == ["Peg · body"])
gp["bh_peg_fold"] = []
# Key All: only what changed
sc.frame_set(1); core.key_peg(pa); core.key_peg(pb)
sc.frame_set(10); pa.rotation_euler[1] = 0.5
ob.data.layers.active = arm
r = bpy.ops.bh.key_all()
keys_b = [k for k, _ in T._peg_keys(pb)]; keys_a = [k for k, _ in T._peg_keys(pa)]
check("#7 Key All keys only the changed peg (arm), not the untouched body", 10 in keys_a and 10 not in keys_b)
bpy.ops.bh.key_all(every=True)
check("#7 ..'every peg' keys them all", 10 in [k for k, _ in T._peg_keys(pb)])
# pose values from rest
sc.frame_set(10); ctx.view_layer.update()
from bpy import context as C
OPS.select_part(ctx, ob, arm)
v = list(sc.bh_pose)
check("#5 pose counted from rest: arm turned 0.5 rad -> ~28.6°, X/Y 0, scale 1", abs(v[2] - math.degrees(0.5)) < 0.05 and abs(v[0]) < 1e-4 and abs(v[1]) < 1e-4 and abs(v[3] - 1) < 1e-4)
sc.bh_pose = (0.0, 0.0, 0.0, 1.0)
check("#5 ..0 / 0 / 0 / 1 puts it back to rest", abs(pa.rotation_euler[1]) < 1e-5)
# pivot editable on an animated peg, motion kept
sc.frame_set(10); pa.rotation_euler[1] = 0.5; core.key_peg(pa)
def tip(f):
    sc.frame_set(f); ctx.view_layer.update()
    return core.layer_world_matrix(ob, arm) @ Vector((0.6, 0, 0.3))
t1, t10 = tip(1), tip(10)
sc.frame_set(1); OPS.select_part(ctx, ob, arm)
pv = list(sc.bh_pivot)
sc.bh_pivot = (pv[0] - 0.2, pv[1])
moved = (Vector(sc.bh_pivot) - Vector(pv)).length
check("#6 pivot moves on an animated peg (in the part's space)", abs(moved - 0.2) < 1e-3)
check("#6 ..the drawing stays put on frame 1", (tip(1) - t1).length < 1e-4)
check("#6 ..the pivot reads the same on another frame (it's in the part's space)", (sc.frame_set(10) or True) and (Vector(sc.bh_pivot) - Vector((pv[0] - 0.2, pv[1]))).length < 1e-3)
# rename character
r = bpy.ops.bh.rename_character(new_name="Lila")
check("#14 rename: character, pegs and their owner follow", ob.name == "Lila" and pa.name == "Lila · arm" and pa.get("bh_character") == "Lila" and len(core.all_pegs(ob)) == 2)
# palette copy
gp2 = bpy.data.grease_pencils.new("Bo"); bo = bpy.data.objects.new("Bo", gp2); sc.collection.objects.link(bo)
sc.bh_character = bo
M2 = importlib.import_module(mod + ".materials")
check("#15 (materials overhaul) Bo picks from the same file-wide list as Lila", m in M2.file_materials() and gp2.materials[M2.slot_of(bo, m)] == m)
sc.bh_character = ob
# pose onion geometry
segs1 = PO._ghost_lines(ob, 1); segs10 = PO._ghost_lines(ob, 10)
check("#2 pose onion: ghost strokes for a key frame, and the pose differs between keys", len(segs1) > 0 and any((Vector(a) - Vector(b)).length > 1e-3 for a, b in zip(segs1, segs10)))
# --- stretch / no gaps (loose layer)
LL = gp.layers.new("loose"); sc.frame_set(1)
def draw_at(f):
    sc.frame_set(f); TD.prepare_frame(ctx, LL, f)
    d = LL.current_frame().drawing; d.add_strokes([2])
fr = lambda: sorted(x.frame_number for x in LL.frames)
draw_at(1)
check("a fresh drawing: 1 frame (end mark at 2)", fr() == [1, 2])
draw_at(8)
check("a new drawing at 8: the previous one stretches up to it (no gap), the new one is 1 frame", fr() == [1, 8, 9])
T.ripple(LL, 8, 12)
check("stretch drawing 2 to 12: its end mark moves along", fr() == [1, 8, 13])
LL.frames.remove(8); LL.frames.new(8); LL.frames.remove(13)
for f in list(LL.frames):
    if f.frame_number not in (1, 8): LL.frames.remove(f.frame_number)
LL.frames.new(2).keyframe_type = core.END_MARK          # old layout with a gap: [1, 2(mark), 8]
T.ripple(LL, 1, 7)
check("stretch drawing 1 up to the next drawing: the mark is absorbed, they touch", fr() == [1, 8])
T.ripple(LL, 1, 10)
check("..stretching further pushes the next drawing", fr() == [1, 11])
print("ALL OK" if ok else "SOME FAILED")
