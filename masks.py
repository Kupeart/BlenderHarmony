"""Masks, Cutters and the Line / Colour split.

* Mask   — a part is seen only inside its matte(s).         Blender: layer.mask_layers (+ use_masks)
* Cutter — a part is cut away where its matte(s) are.        Blender: the same, with invert
* Matte only — a part used only as a matte is invisible (opacity 0). A hidden layer would stop masking.
* Line / Colour split — a part becomes two: its colour (the part itself) and its lines (a locked twin layer
  "<part> · Lines" that the add-on keeps an exact copy of). Each can be masked / ordered on its own.
  Blender: two Opacity modifiers, one hiding the twin's fill, one hiding the part's lines.

The scene is the source of truth (as for pegs): the node tree shows and edits it.
"""
import bpy
import json
import numpy as np
from . import core, curvedata as cd

TWIN_SUFFIX = " · Lines"
MATTE_EDIT_OPACITY = 0.35        # a matte-only part you are drawing on shows faintly


# ================================================================ storage
def _lines(gp, key):
    return [x for x in gp.get(key, "").split("\n") if x]


def split_map(ob):
    """{part: its lines twin}"""
    out = {}
    for row in _lines(ob.data, "bh_split"):
        if "\t" in row:
            s, t = row.split("\t", 1)
            if ob.data.layers.get(s) is not None and ob.data.layers.get(t) is not None:
                out[s] = t
    return out


def _save_split(ob, m):
    ob.data["bh_split"] = "\n".join(f"{s}\t{t}" for s, t in m.items())


def is_twin(ob, L):
    return L is not None and L.name in split_map(ob).values()


def source_of(ob, L):
    """The part a lines twin belongs to (or L itself)."""
    if L is None:
        return None
    for s, t in split_map(ob).items():
        if t == L.name:
            return ob.data.layers.get(s)
    return L


def matte_only(ob):
    return set(_lines(ob.data, "bh_matte_only")) & {L.name for L in ob.data.layers}


def set_matte_only(ob, L, on):
    names = matte_only(ob)
    if on:
        names.add(L.name)
    else:
        names.discard(L.name)
        if L.opacity < 0.999:
            L.opacity = 1.0
    ob.data["bh_matte_only"] = "\n".join(sorted(names))
    update_matte_visibility(bpy.context, ob)


def used_as_matte(ob, L):
    return any(m.name == L.name for X in ob.data.layers for m in X.mask_layers)


# ================================================================ masks
def masks_of(L):
    """[(matte name, invert)]"""
    return [(m.name, bool(m.invert)) for m in L.mask_layers]


def set_masks(ob, L, entries):
    """Make L's masks exactly `entries` [(matte name, invert)]."""
    if masks_of(L) == list(entries):
        return
    while len(L.mask_layers):
        L.mask_layers.remove(L.mask_layers[0])
    for name, inv in entries:
        M = ob.data.layers.get(name)
        if M is None or M == L:
            continue
        L.mask_layers.add(M)
        L.mask_layers[-1].invert = inv
    L.use_masks = bool(len(L.mask_layers))
    ob.data.update_tag()


def add_mask(ob, L, matte, invert):
    entries = [e for e in masks_of(L) if e[0] != matte.name] + [(matte.name, invert)]
    set_masks(ob, L, entries)
    keep_lines_on_top(ob)


def remove_mask(ob, L, matte_name):
    set_masks(ob, L, [e for e in masks_of(L) if e[0] != matte_name])


def update_matte_visibility(context, ob):
    """Matte-only parts are invisible (opacity 0, they still mask); the one you draw on shows faintly."""
    only = matte_only(ob)
    act = ob.data.layers.active
    drawing = context.mode in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'}
    for L in ob.data.layers:
        if L.name in only:
            want = MATTE_EDIT_OPACITY if (drawing and L == act) else 0.0
            if abs(L.opacity - want) > 1e-4:
                L.opacity = want


# ================================================================ chained masks (Mask Out -> another Matte)
# Blender combines a layer's masks as: union of the normal ones, minus each inverted one; and a matte counts with
# its RAW drawing (its own masks don't apply). Toon Boom chains: a Mask's output used as a matte carries its cut.
# Emulated: T masked by "P after P's mask by H" = T masks (P) + (H's mask area, inverted), where the mask area
# of H is a hidden helper layer = a huge rectangle with H's shapes as holes (synced like a twin). P's own
# cutters are added to T too.  P ∩ H = P − (not H).
HOLE_SUFFIX = " · Mask Area"
HOLE_MAT = "BH Mask Area"
BIG = 1000.0


def chains(ob):
    """{part: [mattes used with their own masks]} (Mask node outputs linked into a Matte)"""
    out = {}
    for row in _lines(ob.data, "bh_chain"):
        if "\t" in row:
            t, p = row.split("\t", 1)
            out.setdefault(t, []).append(p)
    return out


def set_chains(ob, m):
    ob.data["bh_chain"] = "\n".join(f"{t}\t{p}" for t, ps in sorted(m.items()) for p in ps)


def holes_map(ob):
    """{helper layer: the matte it is the outside of}"""
    out = {}
    for row in _lines(ob.data, "bh_holes"):
        if "\t" in row:
            x, h = row.split("\t", 1)
            if ob.data.layers.get(x) is not None:
                out[x] = h
    return out


def _save_holes(ob, m):
    ob.data["bh_holes"] = "\n".join(f"{x}\t{h}" for x, h in sorted(m.items()))


def _hole_material(ob):
    mat = bpy.data.materials.get(HOLE_MAT)
    if mat is None or mat.grease_pencil is None:
        mat = bpy.data.materials.new(HOLE_MAT)
        bpy.data.materials.create_gpencil_data(mat)
        mat.grease_pencil.show_fill = True
        mat.grease_pencil.fill_color = (0, 0, 0, 1)
    for i, m in enumerate(ob.data.materials):
        if m == mat:
            return i
    ob.data.materials.append(mat)
    return len(ob.data.materials) - 1


def _hole_drawing(ob, src_d):
    """H's shapes as holes in a huge rectangle (fills only)."""
    data = cd.read(src_d)
    rect = cd.Drawing()
    rect.offs = np.array([0, 4], np.int32)
    rect.set_p("position", np.array([(-BIG, 0, -BIG), (BIG, 0, -BIG), (BIG, 0, BIG), (-BIG, 0, BIG)], np.float32),
               'FLOAT_VECTOR')
    rect.set_p("radius", np.full(4, 0.01, np.float32), 'FLOAT')
    rect.set_p("opacity", np.ones(4, np.float32), 'FLOAT')
    rect.set_c("curve_type", np.array([1], np.int8), 'INT8')
    rect.set_c("cyclic", np.array([True]), 'BOOLEAN')
    out = rect.append(data) if data.n_points else rect
    nc = out.n_curves
    out.set_c("fill_id", np.ones(nc, np.int32), 'INT')
    out.set_c("hide_stroke", np.ones(nc, bool), 'BOOLEAN')
    out.set_c("cyclic", np.ones(nc, bool), 'BOOLEAN')
    out.set_c("material_index", np.full(nc, _hole_material(ob), np.int32), 'INT')
    for k in (".selection", ".selection_handle_left", ".selection_handle_right"):
        out.point.pop(k, None)
        out.curve.pop(k, None)
    return out


def hole_for(context, ob, H):
    m = holes_map(ob)
    for x, h in m.items():
        if h == H.name:
            return ob.data.layers[x]
    gp = ob.data
    act = gp.layers.active
    X = gp.layers.new(H.name + HOLE_SUFFIX, set_active=False)
    for _ in range(len(gp.layers)):                 # at the bottom (it only masks, never shows)
        names = [x.name for x in gp.layers]
        if names.index(X.name) == 0:
            break
        gp.layers.move(X, 'DOWN')
    if H.parent is not None:
        w = core.layer_world_matrix(ob, H)
        X.parent = H.parent
        context.view_layer.update()
        core.keep_layer_world(ob, X, w)
    else:
        X.translation, X.rotation, X.scale = H.translation, H.rotation, H.scale
    X.opacity = 0.0                                  # invisible, still masks
    X.lock = True
    gp.layers.move_top(X)                            # worked last (see raise_holes)
    try:
        X.use_onion_skinning = False
    except AttributeError:
        pass
    m[X.name] = H.name
    _save_holes(ob, m)
    if act is not None:
        gp.layers.active = act
    sync_hole(ob, X, H, force=True)
    return X


def sync_hole(ob, X, H, force=False):
    src = {f.frame_number: f for f in H.frames}
    dst = {f.frame_number: f for f in X.frames}
    was = X.lock
    unl = [False]

    def _u():
        if was and not unl[0]:
            X.lock = False
            unl[0] = True
    try:
        for fn in [fn for fn in dst if fn not in src]:
            _u()
            X.frames.remove(fn)
        for fn, f in src.items():
            g = dst.get(fn)
            if g is None:
                _u()
                g = X.frames.new(fn)
            key = (ob.name, X.name, fn)
            if f.drawing is None or g.drawing is None:
                continue
            s = _drawing_sig(f.drawing)
            if force or _sig.get(key) != s:
                _u()
                cd.write(g.drawing, _hole_drawing(ob, f.drawing))
                _sig[key] = s
        # it follows H wherever H hangs
        if X.parent != H.parent:
            _u()
            X.parent = H.parent
        for attr in ("translation", "rotation", "scale"):
            if tuple(getattr(X, attr)) != tuple(getattr(H, attr)):
                _u()
                setattr(X, attr, tuple(getattr(H, attr)))
        if X.opacity != 0.0:
            X.opacity = 0.0
    finally:
        if unl[0]:
            X.lock = was


def update_chains(context, ob, busy=False):
    """Make each chained part's masks match: (P) + the mask areas of P's mattes (inverted) + P's cutters."""
    gp = ob.data
    ch = chains(ob)
    holes = holes_map(ob)
    hole_of = {h: x for x, h in holes.items()}
    needed = set()
    for T_name, ps in ch.items():
        T = gp.layers.get(T_name)
        if T is None:
            continue
        cur = masks_of(T)
        base_ = [(n, inv) for n, inv in cur if n not in holes]
        extra = []
        for P_name in ps:
            P = gp.layers.get(P_name)
            if P is None:
                continue
            for n, inv in masks_of(P):
                if inv:
                    if all(e[0] != n for e in base_ + extra):
                        extra.append((n, True))              # P's cutters cut T too
                else:
                    H = gp.layers.get(n)
                    if H is None:
                        continue
                    if n not in hole_of:
                        if busy:
                            continue
                        X = hole_for(context, ob, H)
                        hole_of[n] = X.name
                    needed.add(hole_of[n])
                    extra.append((hole_of[n], True))
        want = base_ + [e for e in extra if e not in base_]
        if want != cur:
            set_masks(ob, T, want)
    for v in _json(gp, "bh_inherited").values():           # Mask Areas used by nested folder masks
        for m, i in v:
            if m in holes:
                needed.add(m)
    for x, h in list(holes.items()):
        H = gp.layers.get(h)
        X = gp.layers.get(x)
        if x not in needed or H is None:
            if not busy and X is not None:
                for Y in gp.layers:
                    if any(e[0] == x for e in masks_of(Y)):
                        set_masks(ob, Y, [e for e in masks_of(Y) if e[0] != x])
                gp.layers.remove(X)
                holes.pop(x, None)
                _save_holes(ob, holes)
            continue
        if not busy:
            sync_hole(ob, X, H)
    if not busy:
        raise_holes(ob)


# ================================================================ rename
def rename_layer(ob, L, new):
    """Rename a part (its lines twin too) and every reference to it: masks, split, matte-only, modifiers,
    deformers, nodes. Returns the name it got."""
    from . import envelope
    gp = ob.data
    old = L.name
    new = (new or "").strip()
    if not new or new == old:
        return old
    taken = {x.name for x in gp.layers} - {old}
    base, k = new, 2
    while new in taken:
        new = f"{base} {k}"
        k += 1
    m = split_map(ob)
    only = matte_only(ob)
    renames = {old: new}
    tw = gp.layers.get(m.get(old, ""))
    if tw is not None and tw.name == old + TWIN_SUFFIX:
        renames[tw.name] = new + TWIN_SUFFIX
    refs = [(X, masks_of(X)) for X in gp.layers]
    envs = [(e, envelope.env_layers(e), e.get("bh_layer", "")) for e in envelope.envelopes(ob)]
    for a, b in renames.items():
        X = gp.layers.get(a)
        if X is not None:
            X.name = b
    mp = lambda n: renames.get(n, n)
    for X, ent in refs:
        want = [(mp(n), inv) for n, inv in ent]
        if masks_of(X) != want:
            set_masks(ob, X, want)
    _save_split(ob, {mp(s): mp(t) for s, t in m.items()})
    set_chains(ob, {mp(t): [mp(p) for p in ps] for t, ps in chains(ob).items()})
    hm = {}
    for x, h in holes_map(ob).items():
        X = gp.layers.get(x)
        if h in renames and X is not None:
            X.name = renames[h] + HOLE_SUFFIX
        hm[X.name if X is not None else x] = mp(h)
    _save_holes(ob, hm)
    try:
        pm_ = json.loads(gp.get("bh_patches", "") or "{}")      # (raw: the old names don't exist any more)
    except ValueError:
        pm_ = {}
    if pm_:
        _save_patches(ob, {mp(b): {"layer": v["layer"], "over": mp(v["over"])} for b, v in pm_.items()})
    ob.data["bh_matte_only"] = "\n".join(sorted(mp(n) for n in only))
    for md in ob.modifiers:
        f = getattr(md, "tree_node_filter", None)
        if f in renames:
            md.tree_node_filter = renames[f]
        for a, b in renames.items():
            for kind in ("Colour", "Lines"):
                if md.name == _mod_name(kind, a):
                    md.name = _mod_name(kind, b)
    for e, names, lay in envs:
        if lay in renames:
            e["bh_layer"] = renames[lay]
        if any(n in renames for n in names):
            e["bh_layers"] = "\n".join(mp(n) for n in names)
        envelope.ensure_modifier(ob, e)
    from . import nodes
    t = nodes.tree_for(ob, create=False)
    if t is not None:
        for n in t.nodes:
            if n.bl_idname == "BH_DrawingNode" and n.layer_name in renames:
                n.layer_name = renames[n.layer_name]
            elif n.bl_idname == "BH_SplitNode" and n.source in renames:
                n.source = renames[n.source]
            elif n.get("bh_target", "") in renames:
                n["bh_target"] = renames[n["bh_target"]]
        for key in ("bh_known_layers",):
            if key in t:
                t[key] = "\n".join(mp(x) for x in t[key].split("\n") if x)
        nodes.build_tree(t)
    from . import reference
    reference.renamed(ob, old, new)
    gp.update_tag()
    return new


# ================================================================ line / colour split
def _mod_name(kind, layer_name):
    return f"BH {kind} · {layer_name}"


def _opacity_mod(ob, name, layer_name, mode):
    md = ob.modifiers.get(name)
    if md is None:
        md = ob.modifiers.new(name, 'GREASE_PENCIL_OPACITY')
    md.color_mode = mode
    md.color_factor = 0.0
    md.tree_node_filter = layer_name
    md.show_in_editmode = True
    return md


def place_above(gp, T, L):
    """Move layer T to sit right above layer L in the list."""
    for _ in range(len(gp.layers) + 2):
        names = [x.name for x in gp.layers]
        i, j = names.index(T.name), names.index(L.name)
        if i == j + 1:
            return
        gp.layers.move(T, 'DOWN' if i > j + 1 else 'UP')


def split(context, ob, L):
    """Make part L a colour part + a locked lines twin above it."""
    m = split_map(ob)
    if L.name in m or is_twin(ob, L):
        return ob.data.layers.get(m.get(L.name, L.name))
    gp = ob.data
    act = gp.layers.active
    T = gp.layers.new(L.name + TWIN_SUFFIX, set_active=False)
    place_above(gp, T, L)
    for attr in ("opacity", "use_lights", "blend_mode", "tint_color", "tint_factor"):
        try:
            setattr(T, attr, getattr(L, attr))
        except (AttributeError, TypeError):
            pass
    if L.parent is not None:
        w = core.layer_world_matrix(ob, L)
        T.parent = L.parent
        context.view_layer.update()
        core.keep_layer_world(ob, T, w)
    else:
        T.translation, T.rotation, T.scale = L.translation, L.rotation, L.scale
    T.lock = True
    T.use_onion_skinning = L.use_onion_skinning
    m[L.name] = T.name
    _save_split(ob, m)
    sync_twin(ob, L, T, force=True)
    _opacity_mod(ob, _mod_name("Colour", L.name), L.name, 'STROKE')     # the part: colour only
    _opacity_mod(ob, _mod_name("Lines", T.name), T.name, 'FILL')        # the twin: lines only
    if act is not None:
        gp.layers.active = act
    from . import depth
    if depth.is_on(ob):
        depth.refresh(ob)
    gp.update_tag()
    return T


def unsplit(ob, L):
    m = split_map(ob)
    tname = m.pop(L.name, None)
    _save_split(ob, m)
    for name in (_mod_name("Colour", L.name), _mod_name("Lines", tname or "")):
        md = ob.modifiers.get(name)
        if md is not None:
            ob.modifiers.remove(md)
    T = ob.data.layers.get(tname) if tname else None
    if T is not None:
        for X in ob.data.layers:                       # masks that used the twin now use the part
            if any(e[0] == T.name for e in masks_of(X)):
                set_masks(ob, X, [(L.name if n == T.name else n, inv) for n, inv in masks_of(X)])
        ob.data.layers.remove(T)
    ob.data.update_tag()


_sig = {}


def _drawing_sig(d):
    if d is None:                                # (a key with no drawing: an empty / end key)
        return (-1,)
    pos = d.attributes.get("position")
    n = len(pos.data) if pos is not None else 0
    if not n:
        return (0,)
    P = np.zeros(n * 3, np.float32)
    pos.data.foreach_get("vector", P)
    extra = []
    for name in ("handle_left", "handle_right", "radius", "opacity", "material_index", "fill_id"):
        a = d.attributes.get(name)
        if a is None:
            continue
        k = 3 if a.data_type == 'FLOAT_VECTOR' else 1
        buf = np.zeros(len(a.data) * k, np.float64)
        try:
            a.data.foreach_get("vector" if k == 3 else "value", buf)
        except TypeError:
            continue
        extra.append(round(float(buf.sum()), 5))
    return (n, len(d.curve_offsets), round(float(P.sum()), 5), round(float(np.abs(P).sum()), 5), tuple(extra))


def _copy_in_place(src, dst):
    """Same shapes / points: copy the values only (no rebuild — safe while a tool is dragging)."""
    if len(src.curve_offsets) != len(dst.curve_offsets):
        return False
    ps, pd = src.attributes.get("position"), dst.attributes.get("position")
    if ps is None or pd is None or len(ps.data) != len(pd.data):
        return False
    so, do = np.zeros(len(src.curve_offsets), np.int32), np.zeros(len(dst.curve_offsets), np.int32)
    if len(so) > 1:
        src.curve_offsets.foreach_get("value", so)
        dst.curve_offsets.foreach_get("value", do)
        if not np.array_equal(so, do):
            return False
    for a in src.attributes:
        if a.domain not in {'POINT', 'CURVE'} or a.name.startswith(".sel"):
            continue
        b = dst.attributes.get(a.name)
        if b is None or b.data_type != a.data_type or b.domain != a.domain or len(b.data) != len(a.data):
            return False
        key, k, dt = cd._KINDS.get(a.data_type, (None, 0, None))
        if key is None:
            continue
        buf = np.zeros(len(a.data) * k, dtype=dt)
        a.data.foreach_get(key, buf)
        b.data.foreach_set(key, buf)
    if hasattr(dst, "tag_positions_changed"):
        dst.tag_positions_changed()
    return True


def sync_twin(ob, L, T, force=False, busy=False):
    """Keep the lines twin an exact copy of its part (all frames). While a tool is busy only an in-place copy is
    done (a rebuild waits until the tool is done)."""
    src = {f.frame_number: f for f in L.frames}
    dst = {f.frame_number: f for f in T.frames}
    changed = False
    was_locked = T.lock
    # (stage 10) unlocked only when something is written: an RNA write - even of the same value - marks the
    # drawing changed, and the idle check would never rest
    unl = [False]

    def _u():
        if was_locked and not unl[0]:
            T.lock = False
            unl[0] = True
    try:
        for fn in [fn for fn in dst if fn not in src]:
            if busy:
                continue
            _u()
            T.frames.remove(fn)
            changed = True
        for fn, f in src.items():
            g = dst.get(fn)
            if g is None:
                if busy:
                    continue
                _u()
                g = T.frames.new(fn)
                changed = True
            key = (ob.name, T.name, fn)
            if f.drawing is None or g.drawing is None:
                continue
            s = _drawing_sig(f.drawing)
            if force or changed or _sig.get(key) != s or _drawing_sig(g.drawing) != s:
                _u()
                if _copy_in_place(f.drawing, g.drawing):
                    _sig[key] = s
                    changed = True
                elif not busy:
                    cd.write(g.drawing, cd.read(f.drawing))
                    _sig[key] = s
                    changed = True
            try:
                if g.keyframe_type != f.keyframe_type:
                    _u()
                    g.keyframe_type = f.keyframe_type
            except (AttributeError, TypeError):
                pass
    finally:
        if unl[0]:
            T.lock = was_locked
    if abs(T.opacity - L.opacity) > 1e-4:           # the lines show as much as their colour (a copied eye's
        T.opacity = L.opacity                        # lines were stuck at opacity 0)
        changed = True
    if changed:
        ob.data.update_tag()
    return changed


# ================================================================ Auto-Patch (Toon Boom): hide the seam at a joint
# A patch is the BACK part's colour (no lines), put right above the FRONT part's lines: where the two overlap
# (the joint), the front part's outline disappears under the back part's colour, the two read as one piece.
# The patch layer ('<back> · Patch') is a synced copy like a lines twin: same peg, same deformers, same masks.
PATCH_SUFFIX = " · Patch"


def patch_map(ob):
    """{back part: {"layer": patch layer, "over": front part}} (only the ones whose layers all exist)"""
    try:
        d = json.loads(ob.data.get("bh_patches", "") or "{}")
    except ValueError:
        d = {}
    gp = ob.data
    return {b: v for b, v in d.items() if gp.layers.get(b) is not None and gp.layers.get(v.get("layer", "")) is not None
            and gp.layers.get(v.get("over", "")) is not None}


def _save_patches(ob, d):
    if d:
        ob.data["bh_patches"] = json.dumps(d)
    elif "bh_patches" in ob.data:
        del ob.data["bh_patches"]


def patch_layers(ob):
    return {v["layer"] for v in patch_map(ob).values()}


def _top_of(ob, F):
    """the topmost layer of the front part: its lines twin when it is split"""
    t = split_map(ob).get(F.name)
    return ob.data.layers.get(t) if t else F


def make_patch(context, ob, B, F):
    """Auto-Patch: back part B's colour over front part F's lines. -> the patch layer"""
    gp = ob.data
    if B.name == F.name:
        return None
    d = patch_map(ob)
    if B.name in d:
        d[B.name]["over"] = F.name
        _save_patches(ob, d)
        keep_patches(ob)
        return gp.layers.get(d[B.name]["layer"])
    act = gp.layers.active
    name = B.name + PATCH_SUFFIX
    k = 2
    while gp.layers.get(name) is not None:
        name = f"{B.name}{PATCH_SUFFIX} {k}"
        k += 1
    T = gp.layers.new(name, set_active=False)
    if B.parent is not None:
        w = core.layer_world_matrix(ob, B)
        T.parent = B.parent
        context.view_layer.update()
        core.keep_layer_world(ob, T, w)
    else:
        T.translation, T.rotation, T.scale = B.translation, B.rotation, B.scale
    T.lock = True
    T.use_onion_skinning = False
    d[B.name] = {"layer": T.name, "over": F.name}
    _save_patches(ob, d)
    _opacity_mod(ob, _mod_name("Patch", T.name), T.name, 'STROKE')       # colour only
    keep_patches(ob)
    if act is not None:
        gp.layers.active = act
    from . import envelope
    for e in envelope.envelopes(ob):
        if B.name in envelope.env_layers(e):
            envelope.ensure_modifier(ob, e)
    gp.update_tag()
    return T


def remove_patch(ob, back_name):
    d = patch_map(ob)
    v = d.pop(back_name, None)
    _save_patches(ob, d)
    if v is None:
        return False
    md = ob.modifiers.get(_mod_name("Patch", v["layer"]))
    if md is not None:
        ob.modifiers.remove(md)
    T = ob.data.layers.get(v["layer"])
    if T is not None:
        ob.data.layers.remove(T)
    from . import envelope
    for e in envelope.envelopes(ob):
        if back_name in envelope.env_layers(e):
            envelope.ensure_modifier(ob, e)
    ob.data.update_tag()
    return True


def keep_patches(ob, busy=False):
    """each patch: the back part's drawings (all frames), its peg, its masks, right above the front part's lines"""
    from .ops import same_peg_relation
    gp = ob.data
    raw = {}
    try:
        raw = json.loads(gp.get("bh_patches", "") or "{}")
    except ValueError:
        pass
    good = patch_map(ob)
    for b, v in raw.items():                         # a part gone: its patch goes too
        if b not in good:
            T = gp.layers.get(v.get("layer", ""))
            if T is not None and not busy:
                md = ob.modifiers.get(_mod_name("Patch", T.name))
                if md is not None:
                    ob.modifiers.remove(md)
                gp.layers.remove(T)
    if not busy and set(raw) != set(good):
        _save_patches(ob, good)
    for b, v in good.items():
        B, T, F = gp.layers[b], gp.layers[v["layer"]], gp.layers[v["over"]]
        sync_twin(ob, B, T, busy=busy)
        if busy:
            continue
        lock = T.lock
        T.lock = False
        if not (T.parent == B.parent and _rel_close(T, B)):
            if B.parent is not None:
                same_peg_relation(T, B, B.parent)
            else:
                T.parent = None
                T.translation, T.rotation, T.scale = B.translation, B.rotation, B.scale
        want = masks_of(B)
        if masks_of(T) != want:
            set_masks(ob, T, want)
        top = _top_of(ob, F)
        if top is not None:
            if T.parent_group != top.parent_group:
                gp.layers.move_to_layer_group(T, top.parent_group)
            sib_above(gp, T, top)
        T.lock = lock


# ================================================================ group masks (a Sub-Composite into a Mask)
# A folder's masks apply to every layer inside it (lines included, later parts too). They are kept apart
# from each layer's own masks: bh_folder_masks {folder: [[matte, invert]]}, and what was added to each layer
# for them: bh_inherited {layer: [[matte, invert]]}.
def _json(gp, key):
    import json
    try:
        return json.loads(gp.get(key, "{}"))
    except ValueError:
        return {}


def folder_masks(ob):
    return {f: [(m, bool(i)) for m, i in v] for f, v in _json(ob.data, "bh_folder_masks").items()
            if ob.data.layer_groups.get(f) is not None}


def set_folder_masks(ob, d):
    import json
    ob.data["bh_folder_masks"] = json.dumps({f: [[m, bool(i)] for m, i in v] for f, v in d.items() if v})


def inherited(ob, L):
    return [(m, bool(i)) for m, i in _json(ob.data, "bh_inherited").get(L.name, [])]


def folder_entries(ob, L, fm=None):
    """(alpha stress test) every mask L's folders give it: (matte, inv) and the Mask Area form (helper, True) -
    so a folder's mask is never taken for the part's own one, even when the record of it was lost"""
    fm = folder_masks(ob) if fm is None else fm
    hole_of = {h: x for x, h in holes_map(ob).items()}
    out = set()
    g = L.parent_group
    while g is not None:
        for m, i in fm.get(g.name, []):
            if m != L.name:
                out.add((m, bool(i)))
                if not i and m in hole_of:
                    out.add((hole_of[m], True))
        g = g.parent_group
    return out


def own_masks(ob, L):
    """L's masks that are its own (not brought by a folder mask)"""
    inh = set(inherited(ob, L)) | folder_entries(ob, L)
    return [e for e in masks_of(L) if e not in inh]


def apply_folder_masks(ob):
    """every layer inside a masked folder gets the folder's masks (and loses them when it leaves)"""
    import json
    gp = ob.data
    fm = folder_masks(ob)
    rec = _json(gp, "bh_inherited")
    out = {}
    holes = holes_map(ob)
    hole_of = {h: x for x, h in holes.items()}
    for L in gp.layers:
        if L.name in holes:
            continue
        old = [(m, bool(i)) for m, i in rec.get(L.name, [])]
        fe = folder_entries(ob, L, fm)
        own = [e for e in masks_of(L) if e not in set(old) and e not in fe]
        # levels: the part's own masks, then each folder up the tree. Inside one level normal mattes add up
        # (union); BETWEEN levels they must all hold (a pupil inside its eye AND inside the head). Blender only
        # unions a layer's normal masks, so every level after the first one with normal mattes is turned into
        # "cut away the outside of that matte" (its Mask Area helper, inverted).
        have_normal = any(not i for _, i in own)
        want = []
        g = L.parent_group
        while g is not None:
            lvl = [e for e in fm.get(g.name, []) if e[0] != L.name]
            lvl_normal = any(not i for _, i in lvl)
            for m, i in lvl:
                e = (m, i)
                if not i and have_normal:
                    H = gp.layers.get(m)
                    if H is None:
                        continue
                    if m not in hole_of:
                        X = hole_for(bpy.context, ob, H)
                        hole_of[m] = X.name
                    e = (hole_of[m], True)
                if e not in want:
                    want.append(e)
            have_normal = have_normal or lvl_normal
            g = g.parent_group
        new = own + [e for e in want if e not in own]
        if new != masks_of(L):
            set_masks(ob, L, new)
        if want:
            out[L.name] = [[m, i] for m, i in want if e_not_own(m, i, own)]
    gp["bh_inherited"] = json.dumps(out)
    if holes_map(ob):                                  # a Mask Area nothing uses any more goes right away
        update_chains(bpy.context, ob)


def e_not_own(m, i, own):
    return (m, i) not in own


def drop_orphan_twins(ob):
    """a lines layer no part owns, next to the real lines of that part ('eye.001 · Lines' beside the
    'eye.001 · Lines.001' the part uses) is left over from a copy: removed. -> how many"""
    import re
    m = split_map(ob)
    owned = set(m.values())
    gp = ob.data
    gone = []
    for L in list(gp.layers):
        if L.name in owned or TWIN_SUFFIX not in L.name:
            continue
        base = re.sub(r"\.\d{3}$", "", L.name)
        if not base.endswith(TWIN_SUFFIX):
            continue
        src = base[:-len(TWIN_SUFFIX)]
        if src in m and m[src] != L.name and not any(n == L.name for X in gp.layers for n, _i in masks_of(X)):
            gone.append(L.name)
    for n in gone:
        gp.layers.remove(gp.layers[n])
    return len(gone)


def riders(ob, src):
    """Parts masked by split part `src`'s colour, bottom first (not their lines). They sit between that colour
    and its lines (like Toon Boom: colour art under the line art), so the mask never covers the lines."""
    m = split_map(ob)
    twins = set(m.values())
    inh = _json(ob.data, "bh_inherited") if ob.data.get("bh_inherited") else {}
    order = [L.name for L in ob.data.layers]
    lo = order.index(src) if src in order else -1
    t = m.get(src)
    hi = order.index(t) if t in order else len(order)
    # (alpha 12-05, user: "the mask must not decide the order"): only a part that sits BETWEEN the colour and its
    # lines is kept there; one the user put above the lines (or anywhere else) keeps its own place, like Toon Boom
    return [L.name for i, L in enumerate(ob.data.layers)
            if lo < i < hi
            and L.name != src and L.name not in twins and (src, False) in masks_of(L)
            and [src, False] not in inh.get(L.name, [])]      # (a group mask doesn't pull it out of its folder)


def stack_of(ob, src, _seen=None):
    """Bottom -> top: the colour, the parts it masks (a masked part that is split brings its OWN stack: its
    colour, what it masks, its lines - one block), its lines. Each part only once."""
    seen = set() if _seen is None else _seen
    seen.add(src)
    m = split_map(ob)
    out = [src]
    for r in riders(ob, src):
        if r in seen:
            continue
        if r in m:
            out += stack_of(ob, r, seen)
        else:
            seen.add(r)
            out.append(r)
    t = m.get(src)
    if t:
        out.append(t)
    return out


def stacks(ob):
    """every block that must stay together, bottom -> top: one per split part that rides on no other
    (parts masked by two colours go with the first)"""
    m = split_map(ob)
    ridden = {r for s_ in m for r in riders(ob, s_) if r in m}
    seen, out = set(), []
    order = [L.name for L in ob.data.layers]
    for s_ in sorted(m, key=lambda x: (x in ridden, order.index(x) if x in order else 0)):
        if s_ in seen:
            continue
        out.append(stack_of(ob, s_, seen))
    return out


def raise_holes(ob):
    """Blender works a layer's masks in the order of the layer list (bottom first): a normal matte adds, an
    inverted one takes away from what is there so far. Mask areas cut what the normal mattes gave: they must come
    last = at the top of the list (they are invisible, so it changes nothing else)."""
    gp = ob.data
    holes = holes_map(ob)
    if not holes:
        return
    names = [x.name for x in gp.layers]
    top = names[-len(holes):]
    if set(top) == set(holes):
        return
    for x in holes:
        X = gp.layers.get(x)
        if X is not None:
            if X.parent_group is not None:           # (top of the WHOLE list, not of a folder)
                gp.layers.move_to_layer_group(X, None)
            gp.layers.move_top(X)


def enforced_stacks(ob):
    """the blocks keep_lines_on_top keeps together, each inside ONE folder: a part's stack (colour, the parts
    it masks, its lines) without what lives in another folder - a masked colour in another folder takes the
    parts IT masks along (they belong to its own stack, kept in its folder)"""
    gp = ob.data
    src_of = {t: s_ for s_, t in split_map(ob).items()}

    def gname(x):
        g = x.parent_group
        return g.name if g is not None else None

    def per_folder(want):
        if gp.layers.get(want[0]) is None or any(gp.layers.get(n) is None for n in want):
            return None
        g0 = gname(gp.layers[want[0]])
        out, dropped = [want[0]], set()
        for n in want[1:]:
            owner = src_of.get(n, n)
            rides_dropped = any(m in dropped and not inv for m, inv in masks_of(gp.layers[owner]))
            if gname(gp.layers[owner]) != g0 or owner in dropped or rides_dropped:
                dropped.add(owner)
                continue
            out.append(n)
        return out

    todo = [w for w in (per_folder(w) for w in stacks(ob)) if w]
    placed = {x for w in todo for x in w}
    for s_ in split_map(ob):                                # a colour left out (other folder): its own stack,
        if s_ not in placed and gp.layers.get(s_) is not None:   # in its folder
            w = per_folder(stack_of(ob, s_, set(placed) - {s_}))
            if w:
                todo.append(w)
                placed |= set(w)
    return todo


def keep_lines_on_top(ob):
    """each enforced stack stays together, lines on top; a part's own lines always follow it"""
    raise_holes(ob)
    gp = ob.data

    def gname(x):
        g = x.parent_group
        return g.name if g is not None else None
    todo = enforced_stacks(ob)
    for want in todo:
        s = want[0]
        g0 = gname(gp.layers[s])
        skip = set()
        for F in masked_folders(ob, s):
            skip |= set(layers_under(gp, F))
        names = [x.name for x in gp.layers if x.name not in skip]
        i = names.index(s)
        if names[i:i + len(want)] == want and all(gname(gp.layers[n]) == g0 for n in want):
            continue
        prev = gp.layers[s]
        g = prev.parent_group
        for n in want[1:]:
            X = gp.layers[n]
            if gname(X) != g0:
                gp.layers.move_to_layer_group(X, g)  # (a part's own lines, left in another folder)
            place_above(gp, X, prev)
            prev = X
    for s_, t in split_map(ob).items():                 # last word: a part's lines are in its folder, always
        S, T = gp.layers.get(s_), gp.layers.get(t)       # directly above it (a Composite drop can pull them apart)
        if S is None or T is None:
            continue
        if gname(T) != gname(S):
            gp.layers.move_to_layer_group(T, S.parent_group)
        w = next((w for w in todo if t in w), None)
        prev = gp.layers.get(w[w.index(t) - 1]) if w and w.index(t) > 0 else S
        if prev is None or gname(prev) != gname(S):
            prev = S
        place_above(gp, T, prev)
    for s_, t in split_map(ob).items():                 # a folder masked by a colour sits under its lines
        S, T = gp.layers.get(s_), gp.layers.get(t)
        if S is None or T is None or gname(T) != gname(S):
            continue
        w = next((w for w in todo if t in w), None)     # colour, what it masks, the folders it masks, its lines
        prev = gp.layers.get(w[w.index(t) - 1]) if w and w.index(t) > 0 else S
        if prev is None or gname(prev) != gname(S):
            prev = S
        first = prev
        for F in masked_folders(ob, s_):
            sib_above(gp, F, prev)
            prev = F
        if prev is not first:
            sib_above(gp, T, prev)


def masked_folders(ob, s_):
    """folders whose folder mask uses colour s_ (normal) and that sit next to s_ (same parent folder)"""
    gp = ob.data
    S = gp.layers.get(s_)
    if S is None:
        return []
    pg = S.parent_group.name if S.parent_group is not None else None
    out = []
    for f, v in folder_masks(ob).items():
        F = gp.layer_groups.get(f)
        if F is None or (s_, False) not in v:
            continue
        fp = F.parent_group.name if F.parent_group is not None else None
        if fp == pg:
            out.append(F)
    return out


def layers_under(gp, F):
    out = []
    for L in gp.layers:
        g = L.parent_group
        while g is not None:
            if g.name == F.name:
                out.append(L.name)
                break
            g = g.parent_group
    return out


def _siblings(gp, X):
    g = X.parent_group
    return list(g.children) if g is not None else list(gp.root_nodes)


def sib_above(gp, X, Y):
    """step X (a layer or a folder) among its siblings until it sits right above Y (same folder)"""
    is_g = lambda n: hasattr(n, "children")
    same = lambda a, b: a.name == b.name and is_g(a) == is_g(b)
    coll = gp.layer_groups if is_g(X) else gp.layers
    for _ in range(len(gp.layers) + len(gp.layer_groups) + 2):
        sib = _siblings(gp, X)
        ix = next((i for i, n in enumerate(sib) if same(n, X)), None)
        iy = next((i for i, n in enumerate(sib) if same(n, Y)), None)
        if ix is None or iy is None or ix == iy + 1:
            return
        coll.move(X, 'DOWN' if ix > iy else 'UP')


def _rel(L):
    from mathutils import Matrix
    return L.matrix_parent_inverse @ Matrix.LocRotScale(L.translation, L.rotation, L.scale)


def _rel_close(T, S, tol=1e-5):
    a, b = _rel(T), _rel(S)
    return all(abs(a[i][j] - b[i][j]) < tol for i in range(4) for j in range(4))


def keep_twins_on_peg(ob):
    """a part's lines hang on the same peg as the part, the same way (moving the colour to another peg - Share
    peg, Hang on, a link in the nodes - left the lines on the old one: they stopped following). -> fixed count"""
    from . import core
    from .ops import same_peg_relation
    gp = ob.data
    n = 0
    for s_, t in split_map(ob).items():
        S, T = gp.layers.get(s_), gp.layers.get(t)
        if S is None or T is None:
            continue
        if T.parent == S.parent and _rel_close(T, S):
            continue
        old = core.layer_peg(T)
        lock = T.lock
        T.lock = False
        if S.parent is not None:
            same_peg_relation(T, S, S.parent)
        else:
            T.parent = None
            T.translation, T.rotation, T.scale = S.translation, S.rotation, S.scale
        T.lock = lock
        n += 1
        if old is not None and old != S.parent and not core.peg_users(ob, old) and \
                not [o for o in bpy.data.objects if o.parent == old]:
            bpy.data.objects.remove(old, do_unlink=True)        # it only held the lines
    if n:
        core.refresh_deps(ob)
    return n


def _settle_sig(ob):
    return (tuple(sorted(holes_map(ob))),
            tuple((L.name, L.parent_group.name if L.parent_group is not None else None) for L in ob.data.layers))


def sync_all(ob, busy=False):
    if busy or not (ob.data.get("bh_folder_masks") or holes_map(ob)):
        _sync_all(ob, busy)
        return
    s0 = _settle_sig(ob)
    _sync_all(ob, busy)
    for _ in range(2):              # a Mask Area made / dropped, or lines that followed their colour into another
        s1 = _settle_sig(ob)        # folder, change what the folder masks give: settle in THIS sync
        if s1 == s0:
            break
        s0 = s1
        _sync_all(ob, busy)


def _sync_all(ob, busy=False):
    if not busy:
        drop_orphan_twins(ob)
        if ob.data.get("bh_folder_masks") or ob.data.get("bh_inherited"):
            apply_folder_masks(ob)
        keep_twins_on_peg(ob)
        keep_lines_on_top(ob)                  # the lines row stays above its colour (and what it masks)
    if ob.data.get("bh_patches"):
        keep_patches(ob, busy=busy)
    if chains(ob) or holes_map(ob):
        update_chains(bpy.context, ob, busy=busy)
    for s, t in split_map(ob).items():
        L, T = ob.data.layers.get(s), ob.data.layers.get(t)
        if L is not None and T is not None:
            sync_twin(ob, L, T, busy=busy)
        if T is not None and not T.lock:
            T.lock = True


# ================================================================ canvas: M / Shift+M
class BH_OT_pick_matte(bpy.types.Operator):
    bl_idname = "bh.pick_matte"
    bl_label = "Mask / Cut By…"
    bl_description = ("Mask (M): the selected part shows only inside the part you click. "
                      "Cut (Shift+M): the selected part is cut away where the part you click is")
    bl_options = {'REGISTER', 'UNDO'}
    invert: bpy.props.BoolProperty(default=False)

    def invoke(self, context, event):
        ob = core.get_character(context)
        L = source_of(ob, core.active_layer(ob)) if ob else None
        if L is None:
            self.report({'WARNING'}, "Select a part first")
            return {'CANCELLED'}
        self.ob, self.layer = ob, L
        self.area = context.area if context.area and context.area.type == 'VIEW_3D' else next(
            (a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
        if self.area is None:
            return {'CANCELLED'}
        what = "is cut away where" if self.invert else "shows only inside"
        self.area.header_text_set(f"'{L.name}' {what} the part you click   ·   Esc: cancel")
        context.window.cursor_modal_set('EYEDROPPER')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window.cursor_modal_restore()
        self.area.header_text_set(None)
        self.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            region = next(r for r in self.area.regions if r.type == 'WINDOW')
            mx, my = event.mouse_x - region.x, event.mouse_y - region.y
            if not (0 <= mx < region.width and 0 <= my < region.height):
                return {'RUNNING_MODAL'}
            rv3d = self.area.spaces.active.region_3d
            hits = [h for h in core.pick_layers(context, self.ob, region, rv3d, (mx, my)) if h != self.layer]
            if not hits:
                return {'RUNNING_MODAL'}
            matte = hits[0]
            was_cutting = any(inv for X in self.ob.data.layers for n, inv in masks_of(X) if n == matte.name)
            add_mask(self.ob, self.layer, matte, self.invert)
            if self.invert and not was_cutting:
                set_matte_only(self.ob, matte, True)      # a cutter's matte cuts, it isn't drawn
            self._end(context)
            kind = "cut by" if self.invert else "masked by"
            self.report({'INFO'}, f"'{self.layer.name}' {kind} '{matte.name}'")
            _rebuild_tree(self.ob)
            return {'FINISHED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


def _rebuild_tree(ob):
    from . import nodes
    t = nodes.tree_for(ob, create=False)
    if t is not None:
        nodes.build_tree(t)


class BH_OT_remove_mask(bpy.types.Operator):
    bl_idname = "bh.remove_mask"
    bl_label = "Remove Mask"
    bl_description = "Stop masking / cutting this part with that matte"
    bl_options = {'REGISTER', 'UNDO'}
    matte: bpy.props.StringProperty()

    def execute(self, context):
        ob = core.get_character(context)
        L = source_of(ob, core.active_layer(ob)) if ob else None
        if L is None:
            return {'CANCELLED'}
        remove_mask(ob, L, self.matte)
        _rebuild_tree(ob)
        return {'FINISHED'}


class BH_OT_split_lines(bpy.types.Operator):
    bl_idname = "bh.split_lines"
    bl_label = "Split Lines / Colour"
    bl_description = ("Split the selected part into its colour and its lines, so each can be masked or ordered "
                      "on its own (e.g. a shadow masked to the colour only). Again: join them back")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        L = source_of(ob, core.active_layer(ob)) if ob else None
        if L is None:
            return {'CANCELLED'}
        if L.name in split_map(ob):
            unsplit(ob, L)
            self.report({'INFO'}, f"'{L.name}': lines and colour joined again")
        else:
            split(context, ob, L)
            self.report({'INFO'}, f"'{L.name}': colour + '{L.name}{TWIN_SUFFIX}'")
        _rebuild_tree(ob)
        return {'FINISHED'}


class BH_OT_matte_only(bpy.types.Operator):
    bl_idname = "bh.matte_only"
    bl_label = "Matte Only"
    bl_description = "This part is only a matte: invisible in the picture, it still masks / cuts"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        L = source_of(ob, core.active_layer(ob)) if ob else None
        if L is None:
            return {'CANCELLED'}
        set_matte_only(ob, L, L.name not in matte_only(ob))
        _rebuild_tree(ob)
        return {'FINISHED'}


# ================================================================ showing mattes in the canvas
def mattes_to_show(context, ob):
    """Matte parts to outline: those of the Mask / Cutter node selected in the rig nodes, or all of them when
    Show Masks is on."""
    names = set()
    act = ob.data.layers.active
    if act is not None and act.name in matte_only(ob):       # working on an invisible matte: outline it
        names.add(act.name)
    if getattr(context.scene, "bh_show_masks", False):
        names |= {m.name for X in ob.data.layers for m in X.mask_layers}
        names |= matte_only(ob)
    from . import nodes
    t = nodes.tree_for(ob, create=False)
    act = t.nodes.active if t is not None else None
    if act is not None and act.select and act.bl_idname in {"BH_MaskNode", "BH_CutterNode"}:
        for lk in nodes._lk(act.inputs[1]):
            nm = nodes.layer_of_socket(ob, lk.from_socket)
            if nm:
                names.add(nm)
    return names


def draw_mattes(context, ob, region, rv3d, line_shader):
    names = mattes_to_show(context, ob)
    if not names:
        return
    from gpu_extras.batch import batch_for_shader
    line_shader.uniform_float("viewportSize", (region.width, region.height))
    line_shader.uniform_float("lineWidth", 1.6)
    line_shader.uniform_float("color", (1.0, 1.0, 1.0, 0.85))
    for nm in names:
        L = ob.data.layers.get(nm)
        if L is None or L.hide:
            continue
        data = core._curve_data(ob, L, context)
        if data is None:
            continue
        pts, offs, cyc, fill = data
        scr = core.project_points(region, rv3d, pts)
        for c in range(len(offs) - 1):
            p = scr[offs[c]:offs[c + 1]]
            p = p[~np.isnan(p).any(1)]
            if len(p) < 2:
                continue
            seq = list(p) + ([p[0]] if cyc[c] else [])
            dashes = []
            for a, b in zip(seq[:-1], seq[1:]):             # dashed: every other short piece
                seg = np.array(b) - np.array(a)
                ln = float(np.hypot(*seg))
                k = max(1, int(ln / 6))
                for j in range(0, k, 2):
                    p0 = np.array(a) + seg * j / k
                    p1 = np.array(a) + seg * min(j + 1, k) / k
                    dashes += [(float(p0[0]), float(p0[1]), 0.0), (float(p1[0]), float(p1[1]), 0.0)]
            if dashes:
                batch_for_shader(line_shader, 'LINES', {"pos": dashes}).draw(line_shader)



class BH_OT_mask_below(bpy.types.Operator):
    bl_idname = "bh.mask_below"
    bl_label = "Mask Onto Below"
    bl_description = ("The selected part shows only on the part right under it (e.g. a pupil on its eye white). "
                      "Nothing moves in the order: it stays where it is")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        L = source_of(ob, core.active_layer(ob)) if ob else None
        if L is None:
            self.report({'WARNING'}, "Select a part first")
            return {'CANCELLED'}
        M = part_below(ob, L)
        if M is None:
            self.report({'WARNING'}, f"Nothing under '{L.name}' to mask onto")
            return {'CANCELLED'}
        add_mask(ob, L, M, False)
        _rebuild_tree(ob)
        self.report({'INFO'}, f"'{L.name}' masked by '{M.name}' (order unchanged)")
        return {'FINISHED'}


def part_below(ob, L):
    """the part drawn right under L (a lines row counts as its colour; helpers, deformers, L's own lines skipped)"""
    gp = ob.data
    names = [x.name for x in gp.layers]
    if L.name not in names:
        return None
    skip = set(holes_map(ob)) | set(core.deformer_layer_names(ob)) | {split_map(ob).get(L.name, "")}
    for n in reversed(names[:names.index(L.name)]):
        if n in skip:
            continue
        X = source_of(ob, gp.layers[n])
        if X is not None and X != L:
            return X
    return None


classes = (BH_OT_mask_below, BH_OT_pick_matte, BH_OT_remove_mask, BH_OT_split_lines, BH_OT_matte_only)


def register():
    bpy.types.Scene.bh_show_masks = bpy.props.BoolProperty(
        name="Show Masks", default=False,
        description="Outline every matte (and every envelope) in the canvas, also the invisible ones")


def unregister():
    if hasattr(bpy.types.Scene, "bh_show_masks"):
        del bpy.types.Scene.bh_show_masks
