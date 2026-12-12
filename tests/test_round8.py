"""Round 8 (2026-12-02): per-shape Make Unique, assign button, Auto Layout on selected, new peg node placement,
Tween on everything, Master interpolation, empty replacement, Flip in place, Smooth, rename a copy"""
import bpy, addon_utils, importlib, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
MAT = importlib.import_module(mod + ".materials"); TL = importlib.import_module(mod + ".htimeline"); OPS = importlib.import_module(mod + ".ops")
sw = importlib.import_module(mod + ".switch"); TW = importlib.import_module(mod + ".tween"); T2 = importlib.import_module(mod + ".tools2d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context; sc.frame_end = 40
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def mat(n):
    m = bpy.data.materials.new(n); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m); MAT.ensure_order(); return m
Skin, Eye = mat("Skin"), mat("Eye")
def part(name, x, n_strokes=1, frames=(1,)):
    L = gp.layers.new(name)
    for f in frames:
        d = L.frames.new(f).drawing; d.add_strokes([4] * n_strokes)
        for k in range(n_strokes):
            for i, p in enumerate(((x + k, 0), (x + k + 0.8, 0), (x + k + 0.8, 0.8), (x + k, 0.8))):
                d.attributes["position"].data[k * 4 + i].vector = (p[0], 0, p[1])
            d.strokes[k].cyclic = True
    return L
L = part("face", 0, n_strokes=3)
gp.layers.active = L
# ---- #6 per-shape Make Unique + #5 assign
bpy.ops.object.mode_set(mode='EDIT')
d = L.current_frame().drawing
def select(ks):
    for k in range(len(d.strokes)): d.strokes[k].select = k in ks
def mi():
    a = np.zeros(len(d.strokes), np.int32); d.attributes["material_index"].data.foreach_get("value", a) if d.attributes.get("material_index") else None; return a
select([0, 1, 2]); ob.active_material_index = 0; bpy.ops.bh.assign_material(name="Skin")
check("#5 assign: the selected shapes get 'Skin' from its row", (mi() == list(gp.materials).index(Skin)).all())
select([1, 2]); bpy.ops.bh.assign_material(name="Eye")
check("..and 'Eye' on two of them", list(mi()) == [0, 1, 1])
MAT._follow_sel.clear(); select([0]); MAT.follow_selection(ctx, ob)
check("#6 selecting a shape: the current material follows it (Skin)", ob.active_material == Skin)
bpy.ops.bh.material_unique()
u1 = ob.active_material
check("..Make Unique: shape 0 gets its own unique copy", MAT.is_child(u1) and gp.materials[mi()[0]] == u1)
MAT._follow_sel.clear(); select([1]); MAT.follow_selection(ctx, ob)
check("..selecting a normal shape: Make Unique shows OFF", not MAT.is_child(ob.active_material) and ob.active_material == Eye)
bpy.ops.bh.material_unique()
u2 = ob.active_material; u2n = u2.name
check("..a second unique copy in the same layer (shape 1)", MAT.is_child(u2) and u2 != u1 and gp.materials[mi()[1]] == u2)
MAT._follow_sel.clear(); select([1]); MAT.follow_selection(ctx, ob); bpy.ops.bh.material_unique()
check("..Make Unique off on shape 1 brings back ONLY shape 1 (shape 0 stays unique)", gp.materials[mi()[1]] == Eye and gp.materials[mi()[0]] == u1 and MAT.is_child(u1))
check("..and the unused copy is gone", bpy.data.materials.get(u2n) is None)
bpy.ops.object.mode_set(mode='OBJECT')
# ---- #3 Smooth
check("#3 Smooth defaults to 0.1 and switches off in one click", abs(sc.bh_smooth - 0.1) < 1e-6 and abs(T2.brush_smooth(ctx) - 0.1) < 1e-6)
sc.bh_smooth_on = False
check("..off: no smoothing", T2.brush_smooth(ctx) == 0.0)
sc.bh_smooth_on = True
# ---- rig for the rest
A = part("arm", 3); B = part("hand", 5, frames=(1, 10)); C = part("leg", 7)
d10 = next(f for f in B.frames if f.frame_number == 10).drawing
P = np.zeros((len(d10.attributes["position"].data), 3), np.float32); d10.attributes["position"].data.foreach_get("vector", P.ravel()); P[:, 2] += 1; d10.attributes["position"].data.foreach_set("vector", P.ravel())
pa = core.create_peg(ctx, ob, A, Vector((3, 0, 0))); pb = core.create_peg(ctx, ob, B, Vector((5, 0, 0))); pc = core.create_peg(ctx, ob, C, Vector((7, 0, 0)))
G = gp.layer_groups.new("Arm group"); gp.layers.move_to_layer_group(A, G); gp.layers.move_to_layer_group(B, G)
sc.frame_set(1); pa.rotation_euler.y = 0; core.key_peg(pa); pc.location.x = 7; core.key_peg(pc)
sc.frame_set(10); pa.rotation_euler.y = 1.0; core.key_peg(pa); pc.location.x = 9; core.key_peg(pc)
# ---- #19 Master interpolation
sc.frame_set(1)
rows = TL.build_rows(ctx); TL._st["rows"] = rows
master = next(r for r in rows if r["kind"] == "master")
check("#18 the Master row shows drawings too (the hand's new drawing on 10)", (("draw", "hand"), 10) in master["summary"].get(10, set()))
TL._st["sel"] = {(master["id"], 1)}
class _O: type = 'CONSTANT'
TL.BH_OT_tl_interp.execute(_O(), ctx)
check("#19 interpolation on a Master key = every peg key on that frame", all(kp.interpolation == 'CONSTANT' for p in (pa, pc) for fc in core.anim_fcurves(p) for kp in fc.keyframe_points if int(kp.co.x) == 1))
for p in (pa, pc):
    for fc in core.anim_fcurves(p):
        for kp in fc.keyframe_points: kp.interpolation = 'LINEAR'
# ---- #18 Tween on everything (a Master key picked)
sc.frame_set(5); TL._st["sel"] = {(master["id"], 1)}
class _Ev: pass
op_ctx = None
tw = TW.BH_OT_tween.__new__(TW.BH_OT_tween) if False else None
jobs_pegs = TW.PegTween(ctx, core.all_pegs(ob))
mt = TW.MultiTween(ctx, ob)
check("#18 Tween can do pegs and drawings at once (both have work at frame 5)", jobs_pegs.ok and mt.ok)
# ---- #9 Auto Layout on selected only
t = nodes.tree_for(ob); nodes.build_tree(t); nodes.auto_layout(t)
leg = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "leg")
leg.location_absolute = (-900, 700)
arm = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "arm")
hand = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "hand")
arm.location_absolute = (500, 500); hand.location_absolute = (520, 505)
for n in t.nodes: n.select = False
arm.select = hand.select = True
nodes.layout_selected(t)
check("#9 Auto Layout with nodes selected: the others stay put", tuple(leg.location_absolute) == (-900.0, 700.0))
check("..the selected ones are tidied (no longer on top of each other), near where they were", abs(arm.location_absolute.y - hand.location_absolute.y) > 30 and abs(min(arm.location_absolute.x, hand.location_absolute.x) - 500) < 1)
# ---- #20 a new peg's node: next to its child
N = part("tail", 9); nodes.build_tree(t)
tn = next(n for n in t.nodes if n.bl_idname == "BH_DrawingNode" and n.layer_name == "tail"); tn.location_absolute = (300, -800)
P2 = core.create_peg(ctx, ob, N, Vector((9, 0, 0))); nodes.build_tree(t)
pn = next(n for n in t.nodes if n.bl_idname == "BH_PegNode" and n.peg == P2)
check("#20 a new peg's node appears just left of its child", abs(pn.location_absolute.x - (300 - 230)) < 1 and abs(pn.location_absolute.y + 800) < 1)
# ---- empty replacement + flip in place
r = sw.make_switch(ctx, ob, "Arm group"); Pw = r[0]
f = sw.add_empty(ctx, ob, Pw, "Arm side")
check("#15 New Empty Replacement: a new slot with one empty part on the Switch Peg, showing",
      f in sw.slots(ob, Pw) and sw.current(Pw) == sw.slots(ob, Pw).index(f) and gp.layers.get(f) is not None and gp.layers[f].parent == Pw and gp.layers[f].parent_group == sw.switch_folder(ob, Pw))
sw.set_slot(ctx, ob, Pw, 0, key=False)
sc.frame_set(1); ctx.view_layer.update()
W0 = core.points_world(ob, A, ctx).copy()
OPS.flip_folder(ctx, ob, "Arm group")
W1 = core.points_world(ob, A, ctx)
allx = np.concatenate([W0[:, 0], core.points_world(ob, B, ctx)[:, 0]])
check("#10 Flip in place (right-click a group): mirrored left <-> right", abs(W1[:, 0].min() + W1[:, 0].max() - (W0[:, 0].min() + W0[:, 0].max())) > 0.5 or not np.allclose(np.sort(W1[:, 0]), np.sort(W0[:, 0])))
check("..no negative scale anywhere", all(min(p.scale) > 0 for p in core.all_pegs(ob)))
# ---- rename a copy afterwards (the box after Shift+D)
nf, lmap, pmap, sk, gmap = OPS.duplicate_folder(ctx, ob, "Arm group", "Arm group.001", rename=False)
rule = lambda nm: nm.replace("arm", "leftarm") if "arm" in nm else None
nl, npm, ng = nodes.rename_copy(ob, lmap, pmap, gmap, rule)
check("rename a copy afterwards: Replace 'arm' -> 'leftarm' in the copy only", gp.layers.get("leftarm") is not None and gp.layers.get("arm") is not None)
print("ALL OK" if ok else "SOME FAILED")
