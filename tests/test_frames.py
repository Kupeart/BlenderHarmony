"""timeline frame menu (2026-11-29): Hold, Loop (linked / ping-pong / forever), Reverse, Make Independent,
Insert Blank (Backspace), envelope rows, new layer on a pegged part"""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); T = importlib.import_module(mod + ".htimeline")
OPS = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context; sc.frame_end = 60
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
def layer(name, keys, ends=()):
    L = gp.layers.new(name)
    for k in keys:
        L.frames.new(k).drawing.add_strokes([2 + k % 3])
    for e in ends:
        L.frames.new(e)
    return L
def fr(L): return sorted(f.frame_number for f in L.frames)
def ptr(L, n): return next(f for f in L.frames if f.frame_number == n).drawing.as_pointer()
def ncurves(L, n): return len(next(f for f in L.frames if f.frame_number == n).drawing.strokes)
def select(L, frames): T._st["sel"] = {(("draw", L.name), f) for f in frames}

# --- Loop, linked
A = layer("walk", [1, 2, 3, 10], ends=[4])
select(A, [1, 2, 3])
r = bpy.ops.bh.tl_loop(repeat=2, linked=True)
check("Loop ×2: 1 2 3 repeat twice right after (4..9), the end mark + next drawing move along",
      r == {'FINISHED'} and fr(A) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 16])
check("..linked: the repeats share the drawing (fix one, every cycle changes)",
      ptr(A, 4) == ptr(A, 1) == ptr(A, 7) and ptr(A, 5) == ptr(A, 2) and ptr(A, 9) == ptr(A, 3))
check("..the timeline numbers them 1 2 3 1 2 3", [b[2] for b in T._blocks(A, 60)][:6] == ["1", "2", "3", "1", "2", "3"])
check("..and a loop bracket record", any(lp["start"] == 4 and lp["end"] == 9 and lp["n"] == 2 for lp in T._loops_of(A)))
next(f for f in A.frames if f.frame_number == 1).drawing.add_strokes([3])
check("..adding a line to frame 1 shows on 4 and 7 too", ncurves(A, 4) == ncurves(A, 1) == ncurves(A, 7))
# --- Make Independent
select(A, [4])
bpy.ops.bh.tl_independent()
check("Make Independent: frame 4 gets its own drawing (same look)", ptr(A, 4) != ptr(A, 1) and ncurves(A, 4) == ncurves(A, 1))
# --- Ping-pong
B = layer("hair", [1, 2, 3, 4], ends=[5])
select(B, [1, 2, 3, 4])
bpy.ops.bh.tl_loop(repeat=1, pingpong=True, linked=True)
check("Ping-pong: 1 2 3 4 then 3 2 (frames 5, 6)", fr(B) == [1, 2, 3, 4, 5, 6, 7] and ptr(B, 5) == ptr(B, 3) and ptr(B, 6) == ptr(B, 2))
# --- Loop forever (only when nothing comes after)
C = layer("flag", [1, 3], ends=[5])
select(C, [1, 3])
bpy.ops.bh.tl_loop(forever=True, linked=True)
cf = fr(C)
check("Loop Forever: repeats to the scene end", cf[-1] >= 57 and ptr(C, 5) == ptr(C, 1) and ptr(C, 7) == ptr(C, 3))
D = layer("tail", [1, 2, 20], ends=[3])
select(D, [1, 2])
bpy.ops.bh.tl_loop(forever=True, repeat=1, linked=True)
check("..not allowed when a drawing comes after (it loops once instead)", fr(D)[-1] < 30 and 20 not in fr(D)[:2])
# --- Hold
E = layer("blink", [1, 2, 3], ends=[4])
select(E, [1, 2, 3])
bpy.ops.bh.tl_hold(frames=2)
check("Hold 2 on three drawings: on twos (1 3 5, end at 7)", fr(E) == [1, 3, 5, 7])
select(E, [5])
bpy.ops.bh.tl_hold(forever=True)
check("Hold Forever on the last drawing: no end mark, it holds to the end", fr(E) == [1, 3, 5])
select(E, [1])
bpy.ops.bh.tl_hold(forever=True, frames=4)
check("..Forever ignored when it isn't the last (uses Frames)", fr(E) == [1, 5, 7])
# --- Reverse
F = layer("rev", [1, 2, 4], ends=[6])
p1, p2, p4 = ptr(F, 1), ptr(F, 2), ptr(F, 4)
select(F, [1, 2, 4])
bpy.ops.bh.tl_reverse()
check("Reverse: the drawings swap order, the timing slots stay", fr(F) == [1, 2, 4, 6] and ptr(F, 1) == p4 and ptr(F, 2) == p2 and ptr(F, 4) == p1)
# --- Insert Blank (Backspace)
G = layer("arm", [1, 8], ends=[])
gp.layers.active = G
T._st["sel"] = set()
sc.frame_set(4)
bpy.ops.bh.insert_blank()
check("Insert Blank inside an exposure: an empty drawing from here to the next one", fr(G) == [1, 4, 8] and ncurves(G, 4) == 0 and ncurves(G, 1) > 0)
sc.frame_set(8)
bpy.ops.bh.insert_blank()
check("..on the first frame of a drawing: its lines go, its exposure stays", fr(G) == [1, 4, 8] and ncurves(G, 8) == 0)
# --- a new layer on a pegged part: on that peg, no peg of its own
H = layer("torso", [1])
peg = core.create_peg(ctx, ob, H, ob.matrix_world.translation.copy())
gp.layers.active = H
T._st["lsel"] = set()
NL = OPS.new_part(ctx, ob, "belt")
check("new layer next to a pegged part: nested on the same peg, no peg of its own", core.layer_peg(NL) == peg and len(core.all_pegs(ob)) == 1)
# --- envelope rows
rows = T.build_rows(ctx)
check("timeline rows still build (envelope rows sit under their part when there is one)", any(r["id"] == ("draw", "torso") for r in rows))
P2 = layer("blink2", [1, 2], ends=[3])
select(P2, [1, 2])
bpy.ops.bh.tl_loop(repeat=1, pingpong=True, linked=True, direct=True, bounce=True)
check("Ping-pong from the menu with 2 drawings: 1 2 1", fr(P2) == [1, 2, 3, 4] and ptr(P2, 3) == ptr(P2, 1))
P4 = layer("wave", [1, 2, 3, 4], ends=[5])
select(P4, [1, 2, 3, 4])
bpy.ops.bh.tl_loop(repeat=1, pingpong=True, linked=True, direct=True, bounce=True)
check("..with 4: 1 2 3 4 3 2 1", fr(P4) == [1, 2, 3, 4, 5, 6, 7, 8] and ptr(P4, 5) == ptr(P4, 3) and ptr(P4, 7) == ptr(P4, 1))
# --- a loop's bracket dragged: 2 repeats -> 4
Q = layer("cycle", [1, 2, 3, 30], ends=[4])
select(Q, [1, 2, 3])
bpy.ops.bh.tl_loop(repeat=2, linked=True)
rec = [lp for lp in T._loops_of(Q)][0]
T.reloop(Q, rec, 4)
rec2 = [lp for lp in T._loops_of(Q)][0]
check("loop bracket dragged to x4: 4 repeats (frames 4..15), the next drawing moves along", rec2["n"] == 4 and rec2["end"] == 15 and fr(Q)[-1] == 30 + 12 and ptr(Q, 13) == ptr(Q, 1))
T.reloop(Q, rec2, 1)
check("..and back to x1", [lp for lp in T._loops_of(Q)][0]["end"] == 6 and fr(Q)[-1] == 30 + 3)
# --- stretch the timing of a picked run
R2 = layer("walk2", [1, 2, 3, 20], ends=[4])
snap = fr(R2)
tgt = T._retime(R2, [f for f in snap if f >= 1], 1, 3, 6)
T._apply_targets(R2, {f: f for f in snap if f >= 1}, tgt)
check("stretch timing 1-3 -> 1-6: on twos (1 3 5), the end mark and the next drawing move along", fr(R2)[:3] == [1, 3, 5] and 23 in fr(R2))
# --- Hold: Forever starts on for the last drawing
print("ALL OK" if ok else "SOME FAILED")
