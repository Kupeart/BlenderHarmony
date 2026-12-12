"""r6 (12-12): the timeline is a real peg tree - a peg row holds what hangs on it, whatever the layer stack order"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); TL = importlib.import_module(mod + ".htimeline"); ops = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    return L
# stack (bottom -> top): Body, Head, Eye(no peg), Nose   - Nose hangs on Head, Head on Body
Body, Head, Eye, Nose = part("Body", 0), part("Head", 1), part("Eye", 2), part("Nose", 3)
pb = core.create_peg(ctx, ob, Body, Vector((0, 0, 0))); ph = core.create_peg(ctx, ob, Head, Vector((1, 0, 0)))
pn = core.create_peg(ctx, ob, Nose, Vector((3, 0, 0)))
core.set_peg_parent(ctx, ph, pb); core.set_peg_parent(ctx, pn, ph)
rows = [(r["kind"], r["name"], r["depth"]) for r in TL.build_rows(ctx) if r["kind"] in ("peg", "draw", "folder")]
print(rows)
names = [n for k, n, d in rows]
check("each peg once", sorted(n for n in names if n.startswith("Peg")) == ["Peg · Body", "Peg · Head", "Peg · Nose"])
check("the tree: Body > Head > (Nose peg > Nose drawing, Head drawing), Body drawing, then Eye",
      names == ["Peg · Body", "Peg · Head", "Peg · Nose", "Nose", "Head", "Body", "Eye"])
dep = {n: d for k, n, d in rows}
check("..depths follow the hierarchy", (dep["Peg · Body"], dep["Peg · Head"], dep["Peg · Nose"], dep["Nose"], dep["Head"], dep["Body"], dep["Eye"]) == (0, 1, 2, 3, 2, 1, 0))
check("..the Head drawing sits right under its own peg's subtree, not cut off at the bottom", names.index("Head") < names.index("Body"))
# folders
G = gp.layer_groups.new("Face"); gp.layers.move_to_layer_group(Nose, G); gp.layers.move_to_layer_group(Eye, G)
rows = [(r["kind"], r["name"], r["depth"]) for r in TL.build_rows(ctx) if r["kind"] in ("peg", "draw", "folder")]
print(rows)
check("a folder still shows, with its own parts; no peg shown twice", [n for k, n, d in rows].count("Peg · Head") == 1 and ("folder", "Face", 0) in [(k, n, d) for k, n, d in rows])
check("folder names: 'Group' taken -> 'Group 2' (not 'Group group')", (gp.layer_groups.new("Group") and ops.free_folder_name(gp, "Group") == "Group 2"))
check("..a part's name -> '<name> group'", ops.free_folder_name(gp, "Head") == "Head group")
print("ALL PASS" if ok else "SOME FAIL")
