"""stress: random moves through every route on a rig with Line / Colour, masked riders, folders, pegs.
After each step the rig must be consistent and nothing may move on screen."""
import bpy, addon_utils, importlib, random, numpy as np
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); mk = importlib.import_module(mod + ".masks"); nodes = importlib.import_module(mod + ".nodes")
TL = importlib.import_module(mod + ".htimeline"); OPS = importlib.import_module(mod + ".ops")
import sys
SEED = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 1
random.seed(SEED)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def part(name, x, z):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([4])
    for i, p in enumerate(((x, z), (x + 1, z), (x + 1, z + 1), (x, z + 1))): d.attributes["position"].data[i].vector = (p[0], 0, p[1])
    d.strokes[0].cyclic = True; return L
for i, nm in enumerate(["Head", "Nose", "Feye", "Fpupil", "Fbrow", "Beye", "Bpupil", "Mouth", "Teeth", "Neck"]):
    part(nm, i * 0.3, (i % 3) * 0.4)
for nm in ("Head", "Feye", "Beye", "Mouth"):
    mk.split(ctx, ob, gp.layers[nm])
mk.add_mask(ob, gp.layers["Fpupil"], gp.layers["Feye"], False)
mk.add_mask(ob, gp.layers["Bpupil"], gp.layers["Beye"], False)
mk.add_mask(ob, gp.layers["Teeth"], gp.layers["Mouth"], False)
hp = core.create_peg(ctx, ob, gp.layers["Head"], Vector((0, 0, 0)))
for nm in ("Nose", "Mouth", "Teeth"): core.attach_layer_to_peg(ctx, ob, gp.layers[nm], hp)
ep = core.create_peg(ctx, ob, gp.layers["Feye"], Vector((1, 0, 1))); core.set_peg_parent(ctx, ep, hp)
for nm in ("Fpupil", "Fbrow"): core.attach_layer_to_peg(ctx, ob, gp.layers[nm], ep)
hp.location.x += 0.3; hp.rotation_euler.y = 0.2; ctx.view_layer.update()
mk.sync_all(ob)
t = nodes.tree_for(ob); nodes.build_tree(t)
twins = lambda: mk.split_map(ob)
def world():
    ctx.view_layer.update()
    return {L.name: core.points_world(ob, L, ctx).round(4) for L in gp.layers if L.name not in core.aux_layer_names(ob) or L.name in twins().values()}
def order(): return [(L.name, L.parent_group.name if L.parent_group else None, L.parent.name if L.parent else None) for L in gp.layers]
fails = []
def invariant(tag, W0):
    m = twins(); names = [L.name for L in gp.layers]
    src_of_ = {tw: so for so, tw in m.items()}
    gn = lambda nm: (gp.layers[nm].parent_group.name if gp.layers[nm].parent_group else None)
    for want in mk.enforced_stacks(ob):
        s_ = want[0]
        skip = {n for F in mk.masked_folders(ob, s_) for n in mk.layers_under(gp, F)}   # (12-04: a folder masked by the
        nm = [n for n in names if n not in skip]          # colour sits right on it, under its lines: one block)
        i = nm.index(s_)
        if nm[i:i + len(want)] != want:
            if "-v" in sys.argv:
                print("STK names", names); print("STK stacks", mk.stacks(ob)); print("STK masks", {L.name: mk.masks_of(L) for L in gp.layers if mk.masks_of(L)}); print("STK groups", {L.name: (L.parent_group.name if L.parent_group else None) for L in gp.layers})
            fails.append(f"{tag}: stack of {s_} broken: {nm[i:i+len(want)]} != {want}")
    for s_, tw in m.items():
        S, T_ = gp.layers[s_], gp.layers[tw]
        if T_.parent != S.parent: fails.append(f"{tag}: {tw} on another peg than {s_}")
        if (T_.parent_group.name if T_.parent_group else None) != (S.parent_group.name if S.parent_group else None):
            fails.append(f"{tag}: {tw} in another folder than {s_}")
    W = world()
    for k, v in (W0 or {}).items():
        if k in W and len(v) and len(W[k]) and (v.shape != W[k].shape or np.abs(v - W[k]).max() > 1e-3):
            fails.append(f"{tag}: {k} moved on screen by {float(np.abs(v - W[k]).max()):.3f}")
    n_before = len(gp.layers); names_before = [L.name for L in gp.layers]
    if "-v" in sys.argv and mk.holes_map(ob):
        print("HOLES PRE", mk.holes_map(ob), {L.name: mk.masks_of(L) for L in gp.layers if any("Mask Area" in m for m, _ in mk.masks_of(L))}, "inh", gp.get("bh_inherited"), "grp", {L.name: (L.parent_group.name if L.parent_group else None) for L in gp.layers if "Neck" in L.name or "Head" in L.name})
    o1 = order(); mk.sync_all(ob); o2 = order()
    if o1 != o2: fails.append(f"{tag}: sync not stable (a second sync changed {[a for a, b in zip(o1, o2) if a != b][:3]})")
    m3 = {L.name: mk.masks_of(L) for L in gp.layers}
    nodes.build_tree(t); o3 = order(); nodes.apply_tree(t); mk.sync_all(ob); o4 = order()
    m4 = {L.name: mk.masks_of(L) for L in gp.layers}
    if o3 != o4 and "-v" in sys.argv:
        print("MASKDIFF", {k: (m3.get(k), m4.get(k)) for k in set(m3) | set(m4) if m3.get(k) != m4.get(k)})
        print("HIDDEN", nodes.hidden_parts(t, ob)[:2], "inherited", gp.get("bh_inherited"), "fm", gp.get("bh_folder_masks"))
    if o3 != o4:
        fails.append(f"{tag}: build+apply of the nodes changed the rig {[ (a, b) for a, b in zip(o3, o4) if a != b][:3]}")
        if "-v" in sys.argv:
            print("BEFORE", [ (a[0], a[1]) for a in o3]); print("AFTER ", [(a[0], a[1]) for a in o4])
    if len(gp.layers) != n_before:
        fails.append(f"{tag}: layers count changed {n_before} -> {len(gp.layers)}")
        if "-v" in sys.argv:
            print("GONE", set(names_before) - {L.name for L in gp.layers}, "NEW", {L.name for L in gp.layers} - set(names_before),
                  "inherited", gp.get("bh_inherited"), "holes", gp.get("bh_holes"), "fm", gp.get("bh_folder_masks"), "chain", gp.get("bh_chain"))
def parts(): return [L for L in gp.layers if L.name not in core.aux_layer_names(ob)]
ops_log = []
for step in range(60):
    W0 = world()
    op = random.choice(["tl_move", "tl_move", "folder", "unfolder", "repeg", "comp_swap", "sub_comp", "dup", "mask",
                        "flip", "switch", "slot", "gmask"])
    P = parts()
    try:
        if op == "tl_move":
            X, T_ = random.sample(P, 2); TL.place_above(gp, X, T_); tag = f"tl_move {X.name} above {T_.name}"
        elif op == "folder":
            X = random.choice(P); g = gp.layer_groups.get("Grp") or gp.layer_groups.new("Grp")
            gp.layers.move_to_layer_group(X, g); tag = f"into folder {X.name}"
        elif op == "unfolder":
            X = random.choice(P); gp.layers.move_to_layer_group(X, None); tag = f"out of folder {X.name}"
        elif op == "repeg":
            X = random.choice(P); pegs = core.all_pegs(ob); target = random.choice(pegs)
            core.attach_layer_to_peg(ctx, ob, X, target); tag = f"repeg {X.name} -> {target.name}"
        elif op == "comp_swap":
            nodes.build_tree(t); comp = next(n for n in t.nodes if n.bl_idname == "BH_CompositeNode")
            if len(comp.inputs) < 2: continue
            i, j = random.sample(range(len(comp.inputs)), 2)
            a = comp.inputs[i].links[0].from_socket if comp.inputs[i].links else None; b = comp.inputs[j].links[0].from_socket if comp.inputs[j].links else None
            for k in (i, j):
                for l in list(comp.inputs[k].links): t.links.remove(l)
            if a: t.links.new(a, comp.inputs[j])
            if b: t.links.new(b, comp.inputs[i])
            nodes.apply_tree(t); tag = f"composite swap rows {i}<->{j}"
        elif op == "sub_comp":
            X, Y = random.sample(P, 2)
            if any(g.name == "Sub" for g in gp.layer_groups): continue
            g = gp.layer_groups.new("Sub"); gp.layers.move_to_layer_group(X, g); gp.layers.move_to_layer_group(Y, g); tag = f"sub-comp {X.name},{Y.name}"
        elif op == "dup":
            gs = [g.name for g in gp.layer_groups if any(L.parent_group and L.parent_group.name == g.name for L in gp.layers)]
            if not gs or len(gp.layers) > 40: continue
            g = random.choice(gs); OPS.duplicate_folder(ctx, ob, g, g + " B", True); tag = f"duplicate {g}"
            W0 = {k: v for k, v in W0.items()}
        elif op == "flip":
            gs = [g.name for g in gp.layer_groups if any(L.parent_group and L.parent_group.name == g.name for L in gp.layers)]
            if not gs: continue
            g = random.choice(gs); OPS.flip_folder(ctx, ob, g); OPS.flip_folder(ctx, ob, g); tag = f"flip twice {g}"
        elif op == "switch":
            SWm = importlib.import_module(mod + ".switch")
            gs = [g.name for g in gp.layer_groups if SWm.switch_of_folder(ob, g.name) is None and not g.name.endswith("switch")
                  and any(L.parent_group and L.parent_group.name == g.name for L in gp.layers)]
            if not gs or SWm.switch_pegs(ob): continue
            r = SWm.make_switch(ctx, ob, random.choice(gs))
            if isinstance(r, str): continue
            if "-v" in sys.argv:
                print("SW made", r[1], "slots", SWm.slots(ob, r[0]), "groups", [(g.name, g.parent_group.name if g.parent_group else None) for g in gp.layer_groups])
            nf_ = SWm.add_copy(ctx, ob, r[0], "Alt"); tag = f"switch {r[1]}"
            if "-v" in sys.argv:
                print("SW copy ->", nf_, "slots", SWm.slots(ob, r[0]), "cur", SWm.current(r[0]), "groups", [(g.name, g.parent_group.name if g.parent_group else None) for g in gp.layer_groups])
                print("SW layers", [(L.name, L.parent_group.name if L.parent_group else None) for L in gp.layers])
            W0 = None
        elif op == "slot":
            SWm = importlib.import_module(mod + ".switch")
            Ps = SWm.switch_pegs(ob)
            if not Ps: continue
            P_ = Ps[0]; n_ = len(SWm.slots(ob, P_))
            if n_ < 2: continue
            SWm.set_slot(ctx, ob, P_, (SWm.current(P_) + 1) % n_, key=False); nodes.build_tree(t); nodes.apply_tree(t)
            tag = "switch slot + nodes"; W0 = None
        elif op == "gmask":
            gs = [g.name for g in gp.layer_groups if any(L.parent_group and L.parent_group.name == g.name for L in gp.layers)]
            outside = [L.name for L in P if L.parent_group is None]
            if not gs or not outside: continue
            mk.set_folder_masks(ob, {random.choice(gs): [(random.choice(outside), False)]}); mk.apply_folder_masks(ob)
            tag = "group mask"
        elif op == "mask":
            X, Y = random.sample(P, 2); mk.add_mask(ob, X, Y, False); tag = f"mask {X.name} by {Y.name}"
        mk.sync_all(ob)
        ops_log.append(tag)
        invariant(f"step {step} {tag}", W0)
    except Exception as e:
        import traceback; fails.append(f"step {step} {op}: ERROR {e!r}"); print("TRACE", traceback.format_exc())
    if fails:
        break
print("OPS", ops_log[-6:])
for f in fails[:8]: print("FAIL", f)
print("ALL OK" if not fails else "SOME FAILED", "seed", SEED)
