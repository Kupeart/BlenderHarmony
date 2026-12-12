"""alpha stage 2: the USER's eye rig (copy of harmony_Test_session3 autosave). A pupil masked by its eye keeps the
place you give it (above the eye's lines too), the eye stays visible when it is also on a Composite row, and
Mask Onto Below masks without moving anything."""
import bpy, addon_utils, importlib
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
masks = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; gp = ob.data; ctx.scene.bh_character = ob
order = lambda: [L.name for L in gp.layers]
# 1. Beye's pupil: the user links the eye's colour into the Mask's Matte in the node view
gp.layers["BPupil"].hide = False
t = nodes.tree_for(ob, create=False)
mk = t.nodes["Mask.002"]; sp = t.nodes["Line / Colour.002"]
before = order()
print("before", [n for n in before if n.startswith("B")])
t.links.new(sp.outputs["Colour"], mk.inputs[1])
nodes.apply_tree(t); masks.sync(ctx, ob) if hasattr(masks, "sync") else None
after = order()
print("after ", [n for n in after if n.startswith("B")])
check("BPupil is masked by Beye", ("Beye", False) in masks.masks_of(gp.layers["BPupil"]))
check("..and stays ABOVE the eye's lines (where it was)", after.index("BPupil") > after.index("Beye · Lines"))
check("..Beye (still on its Composite row) stays visible", "Beye" not in masks.matte_only(ob) and gp.layers["Beye"].opacity > 0)
# 2. Feye's pupil sits between colour and lines; the user moves it above the lines: it stays there
F = gp.layers["FPupil"]; T = gp.layers["Feye · Lines"]
masks.place_above(gp, F, T)
for _ in range(3):
    masks._sync_all(ob)
o = order()
check("FPupil moved above Feye's lines stays there after syncs", o.index("FPupil") > o.index("Feye · Lines"))
check("..still masked by Feye", ("Feye", False) in masks.masks_of(F))
# 3. Mask Onto Below: masks without moving
gp.layers.active = gp.layers["BBrow"]
below = masks.part_below(ob, gp.layers["BBrow"])
o0 = order()
r = bpy.ops.bh.mask_below()
print("mask_below", r, "below =", below and below.name)
check("Mask Onto Below picks the part right under (lines row -> its colour)", below is not None and below.name in ("BPupil", "Beye"))
check("..and the order did not change", order() == o0)
print("ALL OK" if ok else "SOME FAILED")
