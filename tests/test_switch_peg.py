"""right-click a PEG -> Set as Switch Peg: that peg becomes the switch (2026-12-02): no new peg / nodes"""
import bpy, addon_utils, importlib
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
sw = importlib.import_module(mod + ".switch")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, 0), (x + 1, 0), (x + 1, 1), (x, 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
part("Body", 0); part("Square", 0.2); part("Dot", 0.3); part("Top", 0.5)
mk.split(ctx, ob, gp.layers["Square"])
sp = core.create_peg(ctx, ob, gp.layers["Square"], Vector((0.5, 0, 0)))
sp.name = "Bob · Shapes"
dp = core.create_peg(ctx, ob, gp.layers["Dot"], Vector((0.3, 0, 0)))
core.set_peg_parent(ctx, dp, sp)
mk.sync_all(ob)
pegs0 = sorted(p.name for p in core.all_pegs(ob))
order0 = [L.name for L in gp.layers]
pos0 = sp.matrix_world.translation.copy()
t = nodes.tree_for(ob); nodes.build_tree(t)
pn = next(n for n in t.nodes if n.bl_idname == "BH_PegNode" and n.peg == sp)
# the node menu: a plain peg node offers Set as Switch Peg
class L_:
    def __init__(s): s.items = []
    def separator(s): pass
    def label(s, **k): s.items.append(("label", k.get("text")))
    def operator(s, op, **k):
        class O: pass
        o = O(); s.items.append((op, k.get("text"))); return o
    operator_context = ''
r = bpy.ops.bh.make_switch(peg=sp.name)
check("operator finished", r == {'FINISHED'})
check("no peg was added", sorted(p.name for p in core.all_pegs(ob)) == pegs0)
check("that peg is the switch", sw.is_switch(sp))
W = gp.layer_groups.get(sp["bh_switch_folder"])
print("switch folder", W and W.name, "slots", sw.slots(ob, sp))
check("switch folder named from the peg: 'Shapes switches'", W is not None and W.name == "Shapes switches")
check("one replacement named from the peg: 'Shapes'", sw.slots(ob, sp) == ["Shapes"])
S = gp.layer_groups.get("Shapes")
inS = sorted(L.name for L in gp.layers if L.parent_group == S)
print("in slot", inS)
check("the slot holds Square, its lines and Dot (the peg below)", inS == sorted(["Square", "Square · Lines", "Dot"]))
check("Body and Top stay outside", gp.layers["Body"].parent_group is None and gp.layers["Top"].parent_group is None)
check("drawing order unchanged", [L.name for L in gp.layers] == order0)
check("peg did not move", (sp.matrix_world.translation - pos0).length < 1e-6)
check("parts still hang where they did", core.layer_peg(gp.layers["Dot"]) == dp and core.layer_peg(gp.layers["Square"]) == sp)
sw.add_copy(ctx, ob, sp, "Square2")
check("duplicate replacement works", len(sw.slots(ob, sp)) == 2 and sw.current(sp) == 1)
nodes.build_tree(t)
pn2 = [n for n in t.nodes if n.bl_idname == "BH_PegNode" and n.peg == sp]
check("still one node for the peg", len(pn2) == 1)
check("second time: refused", isinstance(sw.make_switch_from_peg(ctx, ob, sp), str))
# a peg with its parts already in their own folder reuses it
part("Hat", 0.6); hp = core.create_peg(ctx, ob, gp.layers["Hat"], Vector((0.6, 0, 0))); hp.name = "Bob · HatPeg"
G = gp.layer_groups.new("Hats"); gp.layers.move_to_layer_group(gp.layers["Hat"], G)
r = sw.make_switch_from_peg(ctx, ob, hp)
check("folder already holding exactly its parts is reused as the slot", not isinstance(r, str) and sw.slots(ob, hp) == ["Hats"]
      and gp.layer_groups["Hats"].parent_group.name == "HatPeg switches")
# an out-of-date node view applied right after Set as Switch Peg must not undo it (user: New made nothing)
part("Cap", 0.8); cp = core.create_peg(ctx, ob, gp.layers["Cap"], Vector((0.8, 0, 0))); cp.name = "Bob · CapPeg"
t2 = nodes.tree_for(ob); nodes.build_tree(t2)
sw.make_switch_from_peg(ctx, ob, cp)
nodes.apply_tree(t2)                                     # (the stale picture)
capg = gp.layers["Cap"].parent_group
check("stale node apply keeps the new switch folder + the part inside it",
      gp.layer_groups.get("CapPeg switches") is not None and capg is not None and capg.name == "CapPeg switches")

# a switch whose folder got lost (files damaged before the fix) is rebuilt, taking back its replacements
sw.add_empty(ctx, ob, cp, "Cap 2")
gp.layer_groups.remove(gp.layer_groups["CapPeg switches"], keep_children=True)
sw.sync(ob, cp)
W2 = sw.switch_folder(ob, cp)
print("repaired", W2 and W2.name, sw.slots(ob, cp))
check("lost switch folder is rebuilt with both replacements", W2 is not None and len(sw.slots(ob, cp)) == 2)
print("ALL OK" if ok else "SOME FAILED")
