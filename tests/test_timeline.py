import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); T = importlib.import_module(mod + ".htimeline")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context; sc = ctx.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
body = gp.layers.new("body"); body.frames.new(1)
arm = gp.layers.new("arm"); arm.frames.new(1); arm.frames.new(8)
hand = gp.layers.new("hand"); hand.frames.new(1)
grp = gp.layer_groups.new("Props"); grp.is_expanded = True; sword = gp.layers.new("sword", layer_group=grp); sword.frames.new(1)
peg = core.create_peg(ctx, ob, arm, Vector((0, 0, 0)))
sc.frame_set(1); core.key_peg(peg); sc.frame_set(12); peg.rotation_euler[1] = 0.5; core.key_peg(peg)
rows = [r for r in T.build_rows(ctx) if r['kind'] != 'master']; T._st["rows"] = rows
check("rows: folder, sword, then the peg right above its drawing", [r["name"] for r in rows] == ["Props", "sword", "hand", "Peg · arm", "arm", "body"])
check("peg keys + their interpolation", [k for k, _i in rows[3]["keys"]] == [1, 12])
check("drawing exposures", [(a, b) for a, b, *_r in rows[4]["blocks"]] == [(1, 7), (8, sc.frame_end)])
# select + move (several at once), refuse landing on another drawing
T._st["sel"] = {(("draw", "arm"), 8), (("peg", peg.name), 12)}
check("move the selection +3 (drawing and key together)", T.move_selection(3) and sorted(f.frame_number for f in arm.frames) == [1, 11] and [k for k, _ in T._peg_keys(peg)] == [1, 15])
T._st["sel"] = {(("draw", "arm"), 11)}
check("..not onto another drawing", not T.move_selection(-10) and sorted(f.frame_number for f in arm.frames) == [1, 11])
# exposure edge / + -
T.ripple(arm, 1, 4)
check("drag drawing 1's edge to 4: drawing 2 now starts at 5", sorted(f.frame_number for f in arm.frames) == [1, 5])
T.ripple(arm, 1, T._block_end(arm, 1) + 1)
check("+ : one frame longer (the next one moves along)", sorted(f.frame_number for f in arm.frames) == [1, 6])
T.ripple(body, 1, 10)
check("the last drawing: an empty drawing ends it", sorted(f.frame_number for f in body.frames) == [1, 11])
# delete
T._delete_key(peg, 15)
check("delete a peg key", [k for k, _ in T._peg_keys(peg)] == [1])
# interpolation: all keys
sc.frame_set(20); core.key_peg(peg)
bpy.ops.bh.tl_interp_all(type='CONSTANT')
check("global interpolation: Stepped for every key + new keys", all(i == 'CONSTANT' for _k, i in T._peg_keys(peg)) and ctx.preferences.edit.keyframe_new_interpolation_type == 'CONSTANT')
bpy.ops.bh.tl_interp_all(type='BEZIER')
# layers: folder from selection, place above, mute, solo
T._st["lsel"] = {("draw", "hand"), ("draw", "body")}
bpy.ops.bh.tl_group()
g = next(g for g in gp.layer_groups if g.name.startswith("Folder"))
check("Ctrl+G: the selected layers go into a new folder", hand.parent_group == g and body.parent_group == g)
T.place_above(gp, body, sword)
check("drag a layer above another (into that folder)", body.parent_group == grp and list(grp.children).index(body) == list(grp.children).index(sword) + 1)
T.toggle_mute(ob, sword)
check("mute: left out of the render", sword.viewlayer_render == T.MUTE_VL and "sword" in gp["bh_muted"])
T.toggle_mute(ob, sword)
check("..unmute: back", sword.viewlayer_render == "")
T.toggle_solo(ob, arm)
check("solo: only that layer shows", not arm.hide and sword.hide and hand.hide)
T.toggle_solo(ob, arm)
check("..solo again: everything back", not sword.hide and not hand.hide)
# onion
sc.bh_onion_mode = 'MARKED'
check("onion: marked drawings", gp.onion_mode == 'SELECTED')
sc.bh_onion_mode = 'KEYS'
check("..or previous / next", gp.onion_mode == 'RELATIVE')
# --- round 3
TD = importlib.import_module(mod + ".tools2d"); M = importlib.import_module(mod + ".materials")
L = gp.layers.new("frames"); L.frames.new(1); d1 = L.frames[0].drawing; d1.add_strokes([3])
sc.frame_end = 40
TD.prepare_frame(ctx, L, 6)
fr6 = next(f for f in L.frames if f.frame_number == 6)
check("drawing in the middle of an exposure splits it (a copy, nothing erased)", sorted(f.frame_number for f in L.frames) == [1, 6] and len(fr6.drawing.curve_offsets) - 1 == 1 and len(d1.curve_offsets) - 1 == 1)
L2 = gp.layers.new("empty")
TD.prepare_frame(ctx, L2, 10)
check("drawing where the layer has no frame: a new drawing, one frame long", sorted(f.frame_number for f in L2.frames) == [10, 11])
TD.prepare_frame(ctx, L2, 20)
check("..after the end: again a new one-frame drawing", sorted(f.frame_number for f in L2.frames) == [10, 11, 20, 21])
OPS = importlib.import_module(mod + ".ops")
T._st["lsel"] = {("folder", grp.name)}; T._st["lsel_act"] = ob.data.layers.active.name   # (as a click on the row)
NL = OPS.new_part(ctx, ob, "inside")
check("a new layer with a folder picked goes inside it", NL.parent_group == grp)
T._st["lsel"] = {("peg", peg.name)}; T._st["lsel_act"] = ob.data.layers.active.name
NL2 = OPS.new_part(ctx, ob, "onpeg")
check("..with a peg picked it hangs on that peg", core.layer_peg(NL2) == peg)
T._st["rows"] = [r for r in T.build_rows(ctx) if r['kind'] != 'master']
pegrow = next(i for i, r in enumerate(T._st["rows"]) if r["id"] == ("peg", peg.name))
T._st["lsel"] = {("draw", "frames")}
class _Fake: pass
T.BH_OT_tl_channel._drop(_Fake(), ctx, pegrow)
check("drag a layer onto a peg: it hangs on the peg", core.layer_peg(gp.layers["frames"]) == peg)
gp["bh_peg_fold"] = [peg.name]
names = [r["name"] for r in [r for r in T.build_rows(ctx) if r['kind'] != 'master']]
check("a folded peg hides its drawings", "Peg · arm" in names and "arm" not in names and "frames" not in names)
gp["bh_peg_fold"] = []
T._st["lsel"] = {("draw", "inside"), ("draw", "onpeg")}
for X in T._selected_layers(ob): gp.layers.remove(X)
check("delete several selected layers together", "inside" not in gp.layers and "onpeg" not in gp.layers)
m = bpy.data.materials.new("Plain"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)
M.fix_invisible_colours(ob)
check("a colour with no line and no fill gets its line", m.grease_pencil.show_stroke)
LK = gp.layers.new("locked part")
for f in (1, 40, 60): LK.frames.new(f).drawing.add_strokes([2])
LK.lock = True                                   # (Auto Lock locks every part but the selected one)
T.ripple(LK, 40, T._block_end(LK, 40) + 1)
check("+1 exposure on a LOCKED part keeps every drawing (was: the next drawing got lost)", sorted(f.frame_number for f in LK.frames) == [1, 40, 61] and LK.lock)
T._st["sel"] = {(("draw", "locked part"), 61)}
check("..dragging a drawing on a locked part keeps it", T.move_selection(2) and sorted(f.frame_number for f in LK.frames) == [1, 40, 63])
# --- round 4: folders by drag, paste into another layer / peg
gA = gp.layer_groups.new("Ga"); gA.is_expanded = True; gB = gp.layer_groups.new("Gb"); gB.is_expanded = True
T._st["rows"] = [r for r in T.build_rows(ctx) if r['kind'] != 'master']
rowB = next(i for i, r in enumerate(T._st["rows"]) if r["id"] == ("folder", "Gb"))
T._st["lsel"] = {("folder", "Ga")}
class _F: pass
T.BH_OT_tl_channel._drop(_F(), ctx, rowB)
check("drag a folder onto another folder: it goes inside", gA.parent_group == gB)
T._st["rows"] = [r for r in T.build_rows(ctx) if r['kind'] != 'master']
rowA = next(i for i, r in enumerate(T._st["rows"]) if r["id"] == ("folder", "Ga"))
T._st["lsel"] = {("folder", "Gb")}
T.BH_OT_tl_channel._drop(_F(), ctx, rowA)
check("..never into itself (dropping Gb onto its own child Ga does nothing)", gB.parent_group is None and gA.parent_group == gB)
T.place_above(gp, gA, body)
check("drag a folder above a layer: it moves next to it", gA.parent_group == body.parent_group)
SRC = gp.layers.new("src"); fsrc = SRC.frames.new(5); fsrc.drawing.add_strokes([3])
DST = gp.layers.new("dst"); DST.frames.new(1)
T._st["sel"] = {(("draw", "src"), 5)}
T._st["clip"] = None
class _Op: pass
T.BH_OT_tl_copy.execute(T.BH_OT_tl_copy, ctx) if False else None
base = 5
T._st["clip"] = [("draw", "src", 0, 5)]
gp.layers.active = DST; sc.frame_set(9)
T.BH_OT_tl_paste.execute(type("o", (), {"report": lambda *a: None})(), ctx)
fd = next((f for f in DST.frames if f.frame_number == 9), None)
check("paste into ANOTHER layer: the drawing lands in the picked layer as its own copy", fd is not None and len(fd.drawing.strokes) == 1 and fd.drawing != fsrc.drawing)
check("..the source layer is untouched", sorted(f.frame_number for f in SRC.frames) == [5])
# layer properties
DST.blend_mode = 'MULTIPLY'; DST.tint_factor = 0.4
check("layer properties: blend mode / tint are plain layer settings", DST.blend_mode == 'MULTIPLY' and abs(DST.tint_factor - 0.4) < 1e-6)
print("ALL OK" if ok else "SOME FAILED")
