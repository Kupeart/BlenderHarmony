"""Switch Peg + Replacement Library + part drawing library (2026-12-01b)"""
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
m = bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.show_fill = True; m.grease_pencil.fill_color = (0.9, 0.6, 0.5, 1); gp.materials.append(m)
def part(name, x, z, w=1.0, frames=(1,)):
    L = gp.layers.new(name)
    for f in frames:
        d = L.frames.new(f).drawing; d.add_strokes([4])
        for i, p in enumerate(((x, z), (x + w, z), (x + w, z + w), (x, z + w))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
        d.strokes[0].cyclic = True
        d.attributes["radius"].data.foreach_set("value", [0.02] * 4) if "radius" in d.attributes else None
    return L
sc.frame_set(1)
part("Neck", 0.4, -0.6, 0.3); part("Head", 0, 0, 1.2); part("Feye", 0.2, 0.6, 0.3); part("Fpupil", 0.3, 0.65, 0.1)
mk.split(ctx, ob, gp.layers["Feye"]); mk.add_mask(ob, gp.layers["Fpupil"], gp.layers["Feye"], False)
neck = core.create_peg(ctx, ob, gp.layers["Neck"], Vector((0.5, 0, -0.5)))
head = core.create_peg(ctx, ob, gp.layers["Head"], Vector((0.5, 0, 0))); core.set_peg_parent(ctx, head, neck)
for nm in ("Feye", "Fpupil"): core.attach_layer_to_peg(ctx, ob, gp.layers[nm], head)
G = gp.layer_groups.new("Front")
for nm in ("Head", "Feye", "Feye · Lines", "Fpupil"): gp.layers.move_to_layer_group(gp.layers[nm], G)
mk.sync_all(ob); ctx.view_layer.update()
W0 = {L.name: core.points_world(ob, L, ctx).copy() for L in gp.layers}
r = sw.make_switch(ctx, ob, "Front")
check("Make Switch Peg from 'Front'", not isinstance(r, str))
P, W = r
check("..a Switch Peg on the neck; the head's peg hangs on it", sw.is_switch(P) and P.parent == neck and head.parent == P)
check("..the switch folder holds the slot", gp.layer_groups["Front"].parent_group.name == W and sw.slots(ob, P) == ["Front"])
ctx.view_layer.update()
check("..nothing moved on screen", all(np.allclose(core.points_world(ob, gp.layers[n], ctx), v, atol=1e-4) for n, v in W0.items()))
# add a replacement (copy)
f2 = sw.add_copy(ctx, ob, P, "Three Quarter")
check("Add Replacement: a full copy as slot 2, now showing", f2 == "Three Quarter" and sw.slots(ob, P) == ["Front", "Three Quarter"] and sw.current(P) == 1)
newL = [L.name for L in gp.layers if L.parent_group and L.parent_group.name == "Three Quarter"]
check("..its parts are copies, its head peg a copy on the Switch Peg (the Switch Peg not copied)",
      len(newL) == 4 and len(sw.switch_pegs(ob)) == 1 and core.layer_peg(gp.layers[[n for n in newL if n.startswith("Head")][0]]).parent == P)
def shown(name):
    ob.data.update_tag(); ctx.view_layer.update()
    return not gp.layer_groups[name].hide
check("..only the showing slot is visible", shown("Three Quarter") and not shown("Front"))
# keys: stepped
sc.bh_autokey = True
sc.frame_set(1); sw.set_slot(ctx, ob, P, 0)
sc.frame_set(10); sw.set_slot(ctx, ob, P, 1)
fc = sw._slot_fcurve(P)
check("switch keys are stepped", fc is not None and all(k.interpolation == 'CONSTANT' for k in fc.keyframe_points))
sc.frame_set(5)
check("..frame 5: Front", shown("Front") and not shown("Three Quarter"))
sc.frame_set(12)
check("..frame 12: Three Quarter", shown("Three Quarter") and not shown("Front"))
summ = TL._summary(ob)
check("the switch keys are on the Master row", 1 in summ and 10 in summ and any(k[0] == ("peg", P.name) for k in summ[10]))
# moving the Switch Peg moves every slot
sc.bh_autokey = False
sc.frame_set(12)
b = core.points_world(ob, gp.layers[[n for n in newL if n.startswith("Head")][0]], ctx).copy()
P.location.x += 1; ctx.view_layer.update()
check("moving the Switch Peg moves the showing slot", np.allclose(core.points_world(ob, gp.layers[[n for n in newL if n.startswith("Head")][0]], ctx)[:, 0], b[:, 0] + 1, atol=1e-3))
P.location.x -= 1; ctx.view_layer.update()
# rename a slot folder: same slot index, keys still right
gp.layer_groups["Three Quarter"].name = "3-4"; sw.sync(ob, P)
sc.frame_set(12)
check("renaming a slot keeps it (slot 2, still showing at 12)", sw.slots(ob, P) == ["Front", "3-4"] and shown("3-4"))
# move slot: keys follow
sw.move_slot(ob, P, 1, -1)
sc.frame_set(12)
check("moving '3-4' to the first place: the keys follow (still showing at 12)", sw.slots(ob, P) == ["3-4", "Front"] and shown("3-4") and not shown("Front"))
sc.frame_set(5)
check("..and Front still at 5", shown("Front"))
# thumbnails
img = sw.raster(sw._strokes(ob, [gp.layers["Head"], gp.layers["Feye"]], ctx))
check("thumbnail drawn (the head's skin colour fills part of it)", (np.abs(img[..., 0] - 0.9) < 0.05).sum() > 200)
icon = sw.slot_icon(ob, P, 0, ctx)
pv = sw._pc().get(f"{ob.name}|{P.name}|{sw.slots(ob, P)[0]}")
check("..slot pictures exist (icon ids come with the GPU, in the GUI)", pv is not None and tuple(pv.image_size) == (sw.TH, sw.TH))
# nodes
t = nodes.tree_for(ob); nodes.build_tree(t)
pn = next((n for n in t.nodes if n.bl_idname == "BH_PegNode" and n.peg == P), None)
check("the tree shows the Switch Peg node", pn is not None and pn.draw_label().startswith("⇄"))
# remove slot (keep folder)
sw.remove_slot(ctx, ob, P, 1)
check("Remove a replacement: out of the switch, visible, its driver gone", sw.slots(ob, P) == ["3-4"] and (gp.layer_groups["Front"].parent_group is None or gp.layer_groups["Front"].parent_group.name != W) and shown("Front"))
# ---------------- a part's drawing library
M = part("Mouth", 0.4, 0.2, 0.2, frames=(1, 5))
d5 = next(f for f in M.frames if f.frame_number == 5).drawing; d5.attributes["position"].data[0].vector = (0.3, 0, 0.1)
sw.lib_add(M, 1, "Closed"); sw.lib_add(M, 5, "Open")
check("Drawing library: two named drawings", [(i, n) for i, n, _f in sw.library(M)] == [(0, "Closed"), (1, "Open")])
check("..not shown on the timeline (blocks start at 1)", TL._blocks(M, 40)[0][0] == 1 and len(TL._blocks(M, 40)) == 2)
sc.frame_set(7)
sw.lib_use(ctx, M, 0)
f5 = next(f for f in M.frames if f.frame_number == 5)
check("Use 'Closed' at frame 7: the exposure 5.. now shows the Closed drawing (shared)", f5.drawing.as_pointer() == next(f for f in M.frames if f.frame_number == sw.LIB_BASE).drawing.as_pointer())
check("..lib_current says Closed", sw.lib_current(ctx, M) == 0)
sc.frame_set(0)
check("..before the first drawing nothing shows (no library drawing leaks)", M.current_frame() is None or len(M.current_frame().drawing.curve_offsets) <= 1)
print("ALL OK" if ok else "SOME FAILED")
