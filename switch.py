"""Switch Pegs (2026-12-01): a peg whose children are complete rigs (slots: front, 3/4, back...) and exactly one
shows at a time. Moho's Vitruvian bones / Toon Boom's group swapping, done with our own pegs and folders.

* The Switch Peg is a normal peg (moves / turns / scales like any) + `bh_switch`.
* Its switch folder (`bh_switch_folder`) holds one folder per slot; the slot list (`bh_slots`, slot index ->
  folder name) keeps the keys stable when a folder is renamed or moved.
* The showing slot = the peg's custom property `bh_slot`, keyed STEPPED (it shows on the peg's timeline row and
  on the Master row). Each slot folder's visibility is a driver on that number (no Python: a simple expression).
* Replacement Library thumbnails are drawn here (a tiny rasterizer of the evaluated strokes), no render needed.

Later (Smart Actions) a controller drives `bh_slot` like any other keyable value.
"""
import json
import bpy
import numpy as np
from mathutils import Vector
from . import core

SLOT_PROP = "bh_slot"
FLAG = "bh_switch"
VAR = "bh_sw"                              # the driver variable name (marks our drivers)


# ---------------------------------------------------------------- what is where
def is_switch(obj):
    return core.is_peg(obj) and bool(obj.get(FLAG))


def switch_pegs(ob):
    return [p for p in core.all_pegs(ob) if is_switch(p)]


def switch_folder(ob, P):
    return ob.data.layer_groups.get(P.get("bh_switch_folder", ""))


def slot_node(ob, name):
    """a replacement: a folder, or (12-03, user: 'no extra folder') one part right in the switch folder"""
    gp = ob.data
    return gp.layer_groups.get(name) or gp.layers.get(name)


def is_part_slot(ob, name):
    return ob.data.layer_groups.get(name) is None and ob.data.layers.get(name) is not None


def slot_layers(ob, name):
    """the parts of a replacement (no lines twins / deformer layers)"""
    gp = ob.data
    aux = set(core.aux_layer_names(ob))
    G = gp.layer_groups.get(name)
    if G is not None:
        return [L for L in _folder_layers(G) if L.name not in aux]
    L = gp.layers.get(name)
    return [L] if L is not None and L.name not in aux else []


def _hide_targets(ob, name):
    """what a replacement's driver hides: its folder, or its part + the part's lines twin"""
    gp = ob.data
    if gp.layer_groups.get(name) is not None:
        return [name]
    from . import masks
    tw = masks.split_map(ob).get(name)
    return [name] + ([tw] if tw and gp.layers.get(tw) is not None else [])


def slots(ob, P):
    """slot index -> replacement name (folder or part; only ones that exist)"""
    return [n for n in json.loads(P.get("bh_slots", "[]")) if slot_node(ob, n) is not None]


def _save_slots(P, names):
    P["bh_slots"] = json.dumps(list(names))


def current(P):
    return int(P.get(SLOT_PROP, 0))


def switch_of_folder(ob, gname):
    """the Switch Peg whose switch folder (or one of whose slots) is `gname`"""
    for P in switch_pegs(ob):
        if P.get("bh_switch_folder") == gname or gname in slots(ob, P):
            return P
    return None


def _kids(gp, g):
    return [c for c in g.children]


def _folder_layers(g):
    out = []
    for c in g.children:
        if isinstance(c, bpy.types.GreasePencilLayerGroup):
            out += _folder_layers(c)
        else:
            out.append(c)
    return out


# ---------------------------------------------------------------- the drivers (which slot shows)
def _path(name, gp=None):
    if gp is not None and gp.layer_groups.get(name) is None and gp.layers.get(name) is not None:
        return f'layers["{bpy.utils.escape_identifier(name)}"].hide'
    return f'layer_groups["{bpy.utils.escape_identifier(name)}"].hide'


def _our_drivers(gp, P):
    ad = gp.animation_data
    if ad is None:
        return []
    out = []
    for fc in ad.drivers:
        d = fc.driver
        if fc.data_path.startswith(("layer_groups[", "layers[")) and any(
                v.name == VAR and v.targets[0].id == P for v in d.variables):
            out.append(fc)
    return out


def sync(ob, P):
    """slots list <-> the switch folder's child folders (renames kept), one driver per slot"""
    gp = ob.data
    W = switch_folder(ob, P)
    if W is None:
        W = _repair_folder(ob, P)
    if W is None:
        return
    aux = set(core.aux_layer_names(ob))
    kids = [c.name for c in W.children if isinstance(c, bpy.types.GreasePencilLayerGroup) or c.name not in aux]
    names = json.loads(P.get("bh_slots", "[]"))
    gone = [n for n in names if n not in kids]
    new = [k for k in kids if k not in names]
    if len(gone) == 1 and len(new) == 1:                 # a renamed slot: same index
        names[names.index(gone[0])] = new[0]
        gone, new = [], []
    if gone:                                             # a slot folder deleted: the later slots move up,
        for n in gone:                                   # their keys follow
            i = names.index(n)
            _remap_keys(P, lambda v, i=i: v - 1 if v > i else (0 if v == i else v))
            names.pop(i)
    names += new
    if names != json.loads(P.get("bh_slots", "[]")):
        _save_slots(P, names)
    want = {_path(t, gp): i for i, n in enumerate(names) for t in _hide_targets(ob, n)}
    for fc in _our_drivers(gp, P):
        if fc.data_path not in want:
            gp.driver_remove(fc.data_path)
    have = {fc.data_path: fc for fc in _our_drivers(gp, P)}
    changed = False
    for k in ("bh_sa_on", "bh_sa_slot"):                 # (a Smart Action may pick the replacement instead)
        if k not in P:
            P[k] = 0
            changed = True
    for path, i in want.items():
        expr = f"(sa if on else {VAR}) != {i}"
        fc = have.get(path)
        if fc is None:
            try:
                fc = gp.driver_add(path)
            except TypeError:
                continue
            d = fc.driver
            d.type = 'SCRIPTED'
            for v in list(d.variables):
                d.variables.remove(v)
            v = d.variables.new()
            v.name = VAR
            v.type = 'SINGLE_PROP'
            v.targets[0].id = P
            v.targets[0].data_path = f'["{SLOT_PROP}"]'
            changed = True
        d = fc.driver
        for nm, prop in (("on", "bh_sa_on"), ("sa", "bh_sa_slot")):
            if d.variables.get(nm) is None:
                v = d.variables.new()
                v.name = nm
                v.type = 'SINGLE_PROP'
                v.targets[0].id = P
                v.targets[0].data_path = f'["{prop}"]'
                changed = True
        if fc.driver.expression != expr:
            fc.driver.expression = expr
            changed = True
    revived = False
    for fc in _our_drivers(gp, P):                       # Blender switches a driver off for good after ONE failed
        if not fc.driver.is_valid:                       # evaluation - and every folder added / moved makes the
            fc.driver.is_valid = True                    # others fail once (stale lookup). Off = that replacement
            revived = True                               # never hides (user 2026-12-02: 'the first one shows')
    if revived:
        gp.update_tag()
    if changed:
        # new properties / variables: Blender's working copy of the peg doesn't have them until it is updated,
        # the drivers fail once in between - and Blender switches them OFF for good (the switch stops switching;
        # seen upgrading the user's switches). Update the peg, switch them back on after that evaluation.
        P.update_tag()
        gp.update_tag()
        _revive_later(ob.name, P.name)


def revive(ob, P):
    """our drivers back on (Blender turns a driver off after one failed evaluation)"""
    n = 0
    for fc in _our_drivers(ob.data, P):
        if not fc.driver.is_valid:
            fc.driver.is_valid = True
            n += 1
    if n:
        ob.data.update_tag()
    return n


def _revive_later(obn, pn):
    def go():
        ob, P = bpy.data.objects.get(obn), bpy.data.objects.get(pn)
        if ob is not None and P is not None and ob.type == 'GREASEPENCIL':
            revive(ob, P)
        return None
    try:
        bpy.app.timers.register(go, first_interval=0.05)
    except Exception:                                    # noqa: BLE001
        pass


def sync_all(ob):
    for P in switch_pegs(ob):
        try:
            sync(ob, P)
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: switch peg:", e)


def _repair_folder(ob, P):
    """the switch folder was lost (an out-of-date node view applied over it, before 2026-12-02): make it again
    where its first replacement is and take back the replacements - its listed slot folders, and the folders
    beside them holding only parts on this Switch Peg (a New / Duplicate made while the folder was gone)"""
    gp = ob.data
    listed = [slot_node(ob, n) for n in json.loads(P.get("bh_slots", "[]"))]
    listed = [g for g in listed if g is not None]
    if not listed:
        return None
    first = listed[0]
    parent = first.parent_group
    pegs = {P}
    k = list(pegs)
    while k:
        q = k.pop()
        for c in core.all_pegs(ob):
            if c.parent == q and c not in pegs:
                pegs.add(c)
                k.append(c)
    aux = set(core.aux_layer_names(ob))

    def ours_(g):
        ls = [L for L in _folder_layers(g) if L.name not in aux]
        return bool(ls) and all(core.layer_peg(L) in pegs for L in ls) and switch_of_folder(ob, g.name) is None

    sibs = [g for g in gp.layer_groups if g.parent_group == parent and g not in listed and ours_(g)]
    from .ops import free_folder_name
    want = P.get("bh_switch_folder") or f"{core.peg_short_name(ob, P)} switches"
    name = want if gp.layer_groups.get(want) is None and gp.layers.get(want) is None else free_folder_name(gp, want)
    W = gp.layer_groups.new(name, parent_group=parent) if parent is not None else gp.layer_groups.new(name)
    for _ in range(len(gp.layers) + len(gp.layer_groups) + 4):
        pv = W.prev_node
        if pv is None or pv.name == first.name:
            break
        gp.layer_groups.move(W, 'DOWN')
    from . import masks
    smap = masks.split_map(ob)
    for g in listed + sibs:
        if isinstance(g, bpy.types.GreasePencilLayerGroup):
            gp.layer_groups.move_to_layer_group(g, W)
        else:                                            # a one-part replacement (+ its lines twin)
            for nm in (smap.get(g.name), g.name):
                X = gp.layers.get(nm) if nm else None
                if X is not None:
                    gp.layers.move_to_layer_group(X, W)
    P["bh_switch_folder"] = W.name
    print(f"Blender Harmony: switch folder of '{P.name}' was missing - rebuilt with {len(listed) + len(sibs)} "
          f"replacement(s)")
    return W


def _slot_fcurve(P):
    for fc in core.anim_fcurves(P):
        if fc.data_path == f'["{SLOT_PROP}"]':
            return fc
    return None


def _remap_keys(P, fn):
    fc = _slot_fcurve(P)
    if fc is not None:
        for kp in fc.keyframe_points:
            kp.co.y = float(fn(int(round(kp.co.y))))
            kp.handle_left.y = kp.handle_right.y = kp.co.y
        fc.update()
    P[SLOT_PROP] = int(fn(current(P)))


# ---------------------------------------------------------------- switching
def set_slot(context, ob, P, i, key=None):
    names = slots(ob, P)
    if not names:
        return False
    i = max(0, min(len(names) - 1, int(i)))
    P[SLOT_PROP] = i
    if key is None:
        key = context.scene.bh_autokey
    if key:
        P.keyframe_insert(f'["{SLOT_PROP}"]', frame=context.scene.frame_current, group="Switch")
        fc = _slot_fcurve(P)
        if fc is not None:
            for kp in fc.keyframe_points:
                kp.interpolation = 'CONSTANT'        # stepped only
    P.update_tag()
    ob.data.update_tag()
    context.view_layer.update()
    return True


# ---------------------------------------------------------------- making one
def _roots(ob, layers, exclude=()):
    """the pegs that carry these parts from the top (and the loose parts): what hangs on the Switch Peg.
    A parent peg counts only when everything on it belongs to these parts."""
    names = {L.name for L in layers}
    pegs = core.all_pegs(ob)
    memo = {}

    def belongs(p):
        if p in memo:
            return memo[p]
        memo[p] = False                                  # (cycles)
        us = [u.name for u in core.peg_users(ob, p)]
        kids = [q for q in pegs if q.parent == p]
        memo[p] = bool(us or kids) and all(u in names for u in us) and all(belongs(q) for q in kids)
        return memo[p]
    roots, loose = [], []
    for L in layers:
        p = core.layer_peg(L)
        if p is None:
            loose.append(L)
            continue
        while core.is_peg(p.parent) and p.parent not in exclude and belongs(p.parent):
            p = p.parent
        if p not in roots:
            roots.append(p)
    return roots, loose


def _center(ob, layers, context):
    context.view_layer.update()
    pts = [core.points_world(ob, L, context) for L in layers]
    pts = [P for P in pts if len(P)]
    if not pts:
        return ob.matrix_world.translation.copy()
    a = np.concatenate(pts)
    return Vector(((a[:, 0].min() + a[:, 0].max()) / 2, float(a[:, 1].mean()), (a[:, 2].min() + a[:, 2].max()) / 2))


def _hang(context, ob, P, layers):
    """the slot's top pegs and loose parts onto the Switch Peg (nothing moves on screen, keys kept)"""
    from . import masks
    roots, loose = _roots(ob, layers, exclude=(P,))
    for r in roots:
        if r != P and r.parent != P:
            core.set_peg_parent(context, r, P)
    aux = core.aux_layer_names(ob)
    for L in loose:
        if L.name not in aux:
            core.attach_layer_to_peg(context, ob, L, P)
    masks.keep_twins_on_peg(ob)


def make_switch(context, ob, gname):
    """folder `gname` becomes the first slot of a new Switch Peg -> (peg, switch folder name) or a reason"""
    from .ops import free_folder_name
    gp = ob.data
    S = gp.layer_groups.get(gname)
    if S is None:
        return "Pick a folder (a Sub-Composite) first"
    if switch_of_folder(ob, gname) is not None:
        return f"'{gname}' is already in a Switch Peg"
    layers = [L for L in _folder_layers(S) if L.name not in core.aux_layer_names(ob)]
    if not layers:
        return f"'{gname}' has no parts"
    base = gname[:-6] if gname.endswith(" group") else gname
    wname = free_folder_name(gp, f"{base} switch")
    parent = S.parent_group
    W = gp.layer_groups.new(wname, parent_group=parent) if parent is not None else gp.layer_groups.new(wname)
    for _ in range(len(gp.layers) + len(gp.layer_groups) + 4):       # where the slot was
        pv = W.prev_node
        if pv is None or (isinstance(pv, bpy.types.GreasePencilLayerGroup) and pv.name == gname):
            break
        gp.layer_groups.move(W, 'DOWN')
    gp.layer_groups.move_to_layer_group(S, W)
    roots, loose = _roots(ob, layers)
    up = roots[0].parent if roots and core.is_peg(roots[0].parent) else \
        next((core.layer_peg(L) for L in loose if core.layer_peg(L) is not None), None)
    anchor = loose[0] if loose else layers[0]
    own = core.layer_peg(anchor)
    P = core.create_peg(context, ob, anchor, _center(ob, layers, context))
    P.name = f"{ob.name} · {base} switch"
    P[FLAG] = True
    P[SLOT_PROP] = 0
    P["bh_switch_folder"] = W.name
    _save_slots(P, [gname])
    if up is not None and up != P:
        core.set_peg_parent(context, P, up)
    for r in roots:
        if r != P:
            core.set_peg_parent(context, r, P)
    if not loose and own is not None and own != P:
        core.attach_layer_to_peg(context, ob, anchor, own)
    for L in loose:
        if core.layer_peg(L) != P:
            core.attach_layer_to_peg(context, ob, L, P)
    from . import masks
    masks.keep_twins_on_peg(ob)
    sync(ob, P)
    core.refresh_deps(ob)
    return P, W.name


def peg_parts(ob, P):
    """every part hanging on peg P or a peg below it (+ their lines twins)"""
    from . import masks
    pegs = [P]
    k = 0
    while k < len(pegs):
        pegs += [q for q in core.all_pegs(ob) if q.parent == pegs[k] and q not in pegs]
        k += 1
    skip = set(core.aux_layer_names(ob))
    names = {L.name for L in ob.data.layers if core.layer_peg(L) in pegs and L.name not in skip}
    smap = masks.split_map(ob)
    names |= {smap[n] for n in list(names) if n in smap}
    return [L for L in ob.data.layers if L.name in names]


def _place_above(gp, G, node_name):
    """move folder G (same parent) to sit right above the node `node_name`"""
    for _ in range(len(gp.layers) + len(gp.layer_groups) + 4):
        pv = G.prev_node
        if pv is None or pv.name == node_name:
            break
        gp.layer_groups.move(G, 'DOWN')


def make_switch_from_peg(context, ob, P):
    """THIS peg becomes the Switch Peg - no new peg, nothing re-hung. What hangs on it becomes its first
    replacement (a folder named after the peg; reused when the parts already fill one folder), held in a
    switch folder '<peg> switches' -> (peg, switch folder name) or a reason"""
    from .ops import free_folder_name
    gp = ob.data
    short = core.peg_short_name(ob, P)
    if is_switch(P):
        return f"'{short}' is a Switch Peg already"
    layers = peg_parts(ob, P)
    if not layers:
        return f"Nothing hangs on '{short}' yet"
    if any(switch_of_folder(ob, g.name) is not None for L in layers for g in _ancestors(L)):
        return f"'{short}' is inside a Switch Peg's replacement"
    names = {L.name for L in layers}
    skip = set(core.aux_layer_names(ob))
    top = layers[-1]
    main = [L for L in layers if L.name not in skip]
    S0 = top.parent_group
    own_folder = S0 is not None and all(L.parent_group == S0 for L in layers) and \
        {L.name for L in _folder_layers(S0) if L.name not in skip} == names
    if len(main) == 1 and not own_folder:                # one part: it IS the first replacement (no extra folder)
        parent = top.parent_group
        wname = free_folder_name(gp, f"{short} switches")
        W = gp.layer_groups.new(wname, parent_group=parent) if parent is not None else gp.layer_groups.new(wname)
        _place_above(gp, W, top.name)
        for L in layers:                                 # bottom -> top keeps their order
            gp.layers.move_to_layer_group(L, W)
        P[FLAG] = True
        P[SLOT_PROP] = 0
        P["bh_switch_folder"] = W.name
        _save_slots(P, [main[0].name])
        sync(ob, P)
        core.refresh_deps(ob)
        return P, W.name
    S = top.parent_group
    if not (S is not None and all(L.parent_group == S for L in layers) and
            {L.name for L in _folder_layers(S) if L.name not in skip} == names):
        parent = top.parent_group
        sname = free_folder_name(gp, short)
        S = gp.layer_groups.new(sname, parent_group=parent) if parent is not None else gp.layer_groups.new(sname)
        _place_above(gp, S, top.name)
        for L in layers:                                 # bottom -> top keeps their order
            gp.layers.move_to_layer_group(L, S)
    parent = S.parent_group
    wname = free_folder_name(gp, f"{short} switches")
    W = gp.layer_groups.new(wname, parent_group=parent) if parent is not None else gp.layer_groups.new(wname)
    _place_above(gp, W, S.name)
    gp.layer_groups.move_to_layer_group(S, W)
    P[FLAG] = True
    P[SLOT_PROP] = 0
    P["bh_switch_folder"] = W.name
    _save_slots(P, [S.name])
    sync(ob, P)
    core.refresh_deps(ob)
    return P, W.name


def _ancestors(L):
    g = L.parent_group
    while g is not None:
        yield g
        g = g.parent_group


_last_copy = {}


def add_copy(context, ob, P, new_name=""):
    """a new slot = a full copy of the showing one (redraw it as the 3/4...) -> its folder name"""
    from .ops import duplicate_folder
    names = slots(ob, P)
    if not names:
        return None
    src = names[min(current(P), len(names) - 1)]
    base = src[:-6] if src.endswith(" group") else src
    if is_part_slot(ob, src):
        new_f = _copy_part_slot(context, ob, src, new_name or f"{base} {len(names) + 1}")
        _last_copy.update(src=src, new=new_f, lmap={src: new_f}, pmap={}, gmap={})
        sync(ob, P)
        names = slots(ob, P)
        if new_f in names:
            set_slot(context, ob, P, names.index(new_f))
        return new_f
    new_f, _l, _p, _s, _g = duplicate_folder(context, ob, src, new_name or f"{base} {len(names) + 1}",
                                            rename=False)
    _last_copy.update(src=src, new=new_f, lmap=dict(_l), pmap=dict(_p), gmap=dict(_g))   # (node layout)
    sync(ob, P)
    names = slots(ob, P)
    if new_f in names:
        set_slot(context, ob, P, names.index(new_f))
    return new_f


def _free_layer_name(gp, nm):
    i, out = 1, nm
    while gp.layers.get(out) is not None or gp.layer_groups.get(out) is not None:
        out, i = f"{nm}.{i:03d}", i + 1
    return out


def _copy_part_slot(context, ob, src, name):
    """a copy of a one-part replacement (+ its lines twin), on the same peg, right above it -> its name"""
    from .ops import copy_layer_data
    from .masks import place_above, split_map, _save_split
    gp = ob.data
    L = gp.layers[src]
    smap = split_map(ob)
    top = gp.layers.get(smap.get(src, "")) or L
    w = core.layer_world_matrix(ob, L)
    N = copy_layer_data(gp, L, _free_layer_name(gp, name.strip() or src))
    if L.parent_group is not None:
        gp.layers.move_to_layer_group(N, L.parent_group)
    place_above(gp, N, top)
    N.parent = L.parent
    context.view_layer.update()
    core.keep_layer_world(ob, N, w)
    tw = gp.layers.get(smap.get(src, ""))
    if tw is not None:
        T = copy_layer_data(gp, tw, _free_layer_name(gp, f"{N.name} · Lines"))
        if tw.parent_group is not None:
            gp.layers.move_to_layer_group(T, tw.parent_group)
        place_above(gp, T, N)
        wt = core.layer_world_matrix(ob, tw)
        T.parent = tw.parent
        context.view_layer.update()
        core.keep_layer_world(ob, T, wt)
        m = dict(smap)
        m[N.name] = T.name
        _save_split(ob, m)
    for X in (N, tw and gp.layers.get(smap.get(N.name, ""))):
        if X is not None:
            X.hide = False
    return N.name


def add_empty(context, ob, P, name):
    """a new empty replacement: one empty part on the Switch Peg, right in the switch folder, showing -> its name"""
    gp = ob.data
    W = switch_folder(ob, P)
    if W is None:
        return None
    nm = name.strip() or "Replacement"                  # (12-03: a part right in the switch folder, no folder)
    nm = nm[:-6] if nm.endswith(" group") else nm
    lname = fname = _free_layer_name(gp, nm)
    L = gp.layers.new(lname, set_active=True)
    gp.layers.move_to_layer_group(L, W)
    L.frames.new(context.scene.frame_start)
    w = core.layer_world_matrix(ob, L)
    L.parent = P
    context.view_layer.update()
    core.keep_layer_world(ob, L, w)
    sync(ob, P)
    names = slots(ob, P)
    if fname in names:
        set_slot(context, ob, P, names.index(fname))
    return fname


def add_folder(context, ob, P, gname):
    """an existing folder becomes a slot"""
    gp = ob.data
    W, G = switch_folder(ob, P), gp.layer_groups.get(gname)
    if W is None or G is None or G == W:
        return False
    g = W
    while g is not None:                                 # (not one of its own parents)
        if g.name == gname:
            return False
        g = g.parent_group
    gp.layer_groups.move_to_layer_group(G, W)
    _hang(context, ob, P, [L for L in _folder_layers(G) if L.name not in core.aux_layer_names(ob)])
    sync(ob, P)
    return True


def remove_slot(context, ob, P, i, delete=False):
    """take slot i out of the switch (its folder goes back next to the switch folder) or delete it"""
    gp = ob.data
    names = slots(ob, P)
    if not (0 <= i < len(names)) or len(names) < 2:
        return False
    G, W = slot_node(ob, names[i]), switch_folder(ob, P)
    if G is None or W is None:
        return False
    targets = _hide_targets(ob, names[i])
    if gp.animation_data is not None:
        for t in targets:
            try:
                gp.driver_remove(_path(t, gp))
            except TypeError:
                pass
    for t in targets:
        X = slot_node(ob, t)
        if X is not None:
            X.hide = False
    part = is_part_slot(ob, names[i])
    if delete:
        from .nodes import delete_part
        for L in (slot_layers(ob, names[i]) if part else _folder_layers(G)):
            if gp.layers.get(L.name) is not None:
                delete_part(ob, L)
        if not part and gp.layer_groups.get(names[i]) is not None:
            gp.layer_groups.remove(gp.layer_groups[names[i]], keep_children=False)
    elif part:
        for t in targets:
            X = gp.layers.get(t)
            if X is not None:
                if W.parent_group is not None:
                    gp.layers.move_to_layer_group(X, W.parent_group)
                else:
                    _layer_out(gp, X, W)
    else:
        gp.layer_groups.move_to_layer_group(G, W.parent_group)
    sync(ob, P)
    return True


def _layer_out(gp, X, W):
    """a part out of folder W to the top level, right above W"""
    try:
        gp.layers.move_to_layer_group(X, None)
    except (TypeError, RuntimeError):
        while X.parent_group is not None:
            gp.layers.move(X, 'UP')
            if X.parent_group is not None and X.parent_group != W:
                break


def move_slot(ob, P, i, d):
    """slot i one place left / right: its keys follow"""
    names = json.loads(P.get("bh_slots", "[]"))
    j = i + d
    if not (0 <= i < len(names) and 0 <= j < len(names)):
        return False
    names[i], names[j] = names[j], names[i]
    _remap_keys(P, lambda v: j if v == i else (i if v == j else v))
    _save_slots(P, names)
    sync(ob, P)
    return True


# ---------------------------------------------------------------- a part's drawing library (mouth shapes...)
# Like Toon Boom's drawing substitution: the library keeps named drawings on far-away frames of the layer
# (LIB_BASE + i, never shown: an empty frame at LIB_END follows them). Picking one swaps the drawing of the
# exposure under the playhead for it - shared, so fixing the drawing fixes every place it is exposed.
LIB_BASE = -100000
LIB_END = -50000
LIB_CUT = -40000                                         # frames before this are the library's, not the timeline's


def _lib_names(gp):
    try:
        return json.loads(gp.get("bh_sublib", "{}"))
    except ValueError:
        return {}


def library(L):
    """[(index, name, frame number)]"""
    names = _lib_names(L.id_data).get(L.name, [])
    frames = sorted(f.frame_number for f in L.frames if LIB_BASE <= f.frame_number < LIB_END)
    out = []
    for fn in frames:
        i = fn - LIB_BASE
        out.append((i, names[i] if i < len(names) and names[i] else f"Drawing {i + 1}", fn))
    return out


def _set_name(gp, layer_name, i, name):
    d = _lib_names(gp)
    lst = d.setdefault(layer_name, [])
    while len(lst) <= i:
        lst.append("")
    lst[i] = name
    gp["bh_sublib"] = json.dumps(d)


def _exposure_start(L, f):
    starts = sorted(x.frame_number for x in L.frames if x.frame_number > LIB_CUT and x.frame_number <= f)
    return starts[-1] if starts else None


def lib_add(L, f, name=""):
    """the drawing showing at frame f joins the library -> its index (None: nothing there)"""
    s0 = _exposure_start(L, f)
    fr = next((x for x in L.frames if x.frame_number == s0), None) if s0 is not None else None
    if fr is None or fr.drawing is None:
        return None
    ptr = fr.drawing.as_pointer()
    for i, _n, fn in library(L):
        g = next(x for x in L.frames if x.frame_number == fn)
        if g.drawing is not None and g.drawing.as_pointer() == ptr:
            return i                                     # already in it
    used = {fn - LIB_BASE for _i, _n, fn in library(L)}
    i = next(k for k in range(10000) if k not in used)
    lock = L.lock
    L.lock = False
    L.frames.copy(s0, LIB_BASE + i, instance_drawing=True)
    if not any(x.frame_number == LIB_END for x in L.frames):
        L.frames.new(LIB_END)                            # (the library never shows before the first drawing)
    L.lock = lock
    _set_name(L.id_data, L.name, i, name)
    return i


def lib_add_all(L):
    seen = set()
    n = 0
    for fr in sorted(L.frames, key=lambda x: x.frame_number):
        if fr.frame_number <= LIB_CUT or fr.drawing is None or len(fr.drawing.curve_offsets) <= 1:
            continue
        if fr.drawing.as_pointer() in seen:
            continue
        seen.add(fr.drawing.as_pointer())
        before = len(library(L))
        lib_add(L, fr.frame_number)
        n += len(library(L)) - before
    return n


def lib_use(context, L, i):
    """the exposure under the playhead shows library drawing i (a new exposure when there is none)"""
    fn = LIB_BASE + i
    if not any(x.frame_number == fn for x in L.frames):
        return False
    f = context.scene.frame_current
    s0 = _exposure_start(L, f)
    lock = L.lock
    L.lock = False
    try:
        at = s0 if s0 is not None else f
        if any(x.frame_number == at for x in L.frames):
            L.frames.remove(at)
        L.frames.copy(fn, at, instance_drawing=True)
    finally:
        L.lock = lock
    L.id_data.update_tag()
    return True


def lib_remove(L, i):
    fn = LIB_BASE + i
    if any(x.frame_number == fn for x in L.frames):
        lock = L.lock
        L.lock = False
        L.frames.remove(fn)
        if not library(L) and any(x.frame_number == LIB_END for x in L.frames):
            L.frames.remove(LIB_END)
        L.lock = lock
    d = _lib_names(L.id_data)
    if L.name in d and i < len(d[L.name]):
        d[L.name][i] = ""
        L.id_data["bh_sublib"] = json.dumps(d)


def lib_current(context, L):
    """index of the library drawing showing now (or None)"""
    s0 = _exposure_start(L, context.scene.frame_current)
    fr = next((x for x in L.frames if x.frame_number == s0), None) if s0 is not None else None
    if fr is None or fr.drawing is None:
        return None
    ptr = fr.drawing.as_pointer()
    for i, _n, fn in library(L):
        g = next(x for x in L.frames if x.frame_number == fn)
        if g.drawing is not None and g.drawing.as_pointer() == ptr:
            return i
    return None


def _drawing_strokes(ob, L, fn):
    """(as _strokes) of one drawing of L (not deformed), on the character's plane"""
    fr = next((x for x in L.frames if x.frame_number == fn), None)
    if fr is None or fr.drawing is None:
        return []
    d = fr.drawing
    n = len(d.attributes["position"].data) if "position" in d.attributes else 0
    if n == 0:
        return []
    P = np.zeros(n * 3, np.float32)
    d.attributes["position"].data.foreach_get("vector", P)
    P = P.reshape(-1, 3)
    M = np.array(ob.matrix_world.inverted() @ core.layer_world_matrix(ob, L))
    W = P @ M[:3, :3].T + M[:3, 3]
    offs = [d.curve_offsets[i].value for i in range(len(d.curve_offsets))]
    mi = d.attributes.get("material_index")
    midx = np.zeros(len(offs) - 1, np.int32)
    if mi is not None and len(mi.data) == len(offs) - 1:
        mi.data.foreach_get("value", midx)
    rad = d.attributes.get("radius")
    R = np.full(n, 0.01, np.float32)
    if rad is not None and len(rad.data) == n:
        rad.data.foreach_get("value", R)
    mats = ob.data.materials
    out = []
    for k in range(len(offs) - 1):
        a, b = offs[k], offs[k + 1]
        if b - a < 2:
            continue
        m = mats[int(midx[k])] if int(midx[k]) < len(mats) else None
        g = m.grease_pencil if m is not None else None
        fill = tuple(g.fill_color) if g is not None and g.show_fill else None
        line = tuple(g.color) if g is not None and g.show_stroke else ((0, 0, 0, 1) if g is None else None)
        out.append((W[a:b][:, [0, 2]], fill, line, float(R[a:b].mean())))
    return out


def lib_icon(ob, L, i, force=False):
    pc = _pc()
    key = f"{ob.name}|lib|{L.name}|{i}"
    pv = pc.get(key)
    if pv is None or force:
        if pv is None:
            pv = pc.new(key)
        try:
            img = raster(_drawing_strokes(ob, L, LIB_BASE + i))
            pv.image_size = (TH, TH)
            pv.image_pixels_float = img.ravel().tolist()
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: thumbnail:", e)
    return pv.icon_id


# ---------------------------------------------------------------- named poses (what Smart Actions will record)
def _poses(gp):
    try:
        return json.loads(gp.get("bh_poses", "{}"))
    except ValueError:
        return {}


def capture_pose(ob):
    """everything that makes the pose now: each peg's transform, each deformer's points, each switch's slot"""
    from . import envelope
    pose = {"pegs": {}, "deformers": {}, "switches": {}}
    for p in core.all_pegs(ob):
        pose["pegs"][p.name] = [list(p.location), list(p.rotation_euler), list(p.scale)]
        if is_switch(p):
            pose["switches"][p.name] = current(p)
    for e in envelope.envelopes(ob):
        if not envelope.is_empty(e):
            pose["deformers"][e.name] = envelope.live_array(e).round(6).tolist()
    return pose


def save_pose(ob, name):
    d = _poses(ob.data)
    d[name] = capture_pose(ob)
    ob.data["bh_poses"] = json.dumps(d)


def apply_pose(context, ob, name, key=None, parts=None):
    """the saved pose back (keyed with Rec on). `parts`: only the pegs / deformers of these parts"""
    from . import envelope
    pose = _poses(ob.data).get(name)
    if pose is None:
        return False
    if key is None:
        key = context.scene.bh_autokey
    keep = None
    if parts is not None:
        keep = {core.layer_peg(ob.data.layers[n]).name for n in parts
                if ob.data.layers.get(n) is not None and core.layer_peg(ob.data.layers[n]) is not None}
    for pn, (loc, rot, scl) in pose.get("pegs", {}).items():
        p = bpy.data.objects.get(pn)
        if p is None or (keep is not None and pn not in keep):
            continue
        p.location, p.rotation_euler, p.scale = loc, rot, scl
        if key:
            core.key_peg(p)
    for en, pts in pose.get("deformers", {}).items():
        e = bpy.data.objects.get(en)
        if e is None or not envelope.is_envelope(e) or (keep is not None and not set(envelope.env_layers(e)) & set(parts)):
            continue
        for bp, q in zip(envelope.live(e), pts):
            bp.co = Vector(q)
        if key:
            envelope.key_current(context, ob, e, force=True)
        e.data.update_tag()
    for pn, i in pose.get("switches", {}).items():
        p = bpy.data.objects.get(pn)
        if p is not None and is_switch(p) and keep is None:
            set_slot(context, ob, p, i, key=key)
    ob.data.update_tag()
    context.view_layer.update()
    return True


def delete_pose(ob, name):
    d = _poses(ob.data)
    d.pop(name, None)
    ob.data["bh_poses"] = json.dumps(d)


def pose_names(ob):
    return list(_poses(ob.data))


# ---------------------------------------------------------------- thumbnails
_previews = {"pc": None, "sig": {}}
TH = 96


def _pc():
    if _previews["pc"] is None:
        import bpy.utils.previews
        _previews["pc"] = bpy.utils.previews.new()
    return _previews["pc"]


def _strokes(ob, layers, context):
    """(2D outline points, fill rgba or None, line rgba or None, line radius) per stroke, bottom first, on the
    character's plane (evaluated: deformers and pegs applied)"""
    dg = context.evaluated_depsgraph_get()
    oe = ob.evaluated_get(dg)
    inv = ob.matrix_world.inverted()
    mats = ob.data.materials
    out = []
    order = {L.name: i for i, L in enumerate(ob.data.layers)}
    for L in sorted(layers, key=lambda x: order.get(x.name, 0)):
        le = oe.data.layers.get(L.name)
        fr = le.current_frame() if le is not None else None
        if fr is None or fr.drawing is None:
            continue
        d = fr.drawing
        n = len(d.attributes["position"].data) if "position" in d.attributes else 0
        if n == 0:
            continue
        P = np.zeros(n * 3, np.float32)
        d.attributes["position"].data.foreach_get("vector", P)
        P = P.reshape(-1, 3)
        M = np.array(inv @ core.layer_world_matrix(ob, L))
        W = P @ M[:3, :3].T + M[:3, 3]
        offs = list(d.curve_offsets[i].value for i in range(len(d.curve_offsets)))
        mi = d.attributes.get("material_index")
        midx = np.zeros(len(offs) - 1, np.int32)
        if mi is not None and len(mi.data) == len(offs) - 1:
            mi.data.foreach_get("value", midx)
        rad = d.attributes.get("radius")
        R = np.full(n, 0.01, np.float32)
        if rad is not None and len(rad.data) == n:
            rad.data.foreach_get("value", R)
        for k in range(len(offs) - 1):
            a, b = offs[k], offs[k + 1]
            if b - a < 2:
                continue
            m = mats[int(midx[k])] if int(midx[k]) < len(mats) else None
            g = m.grease_pencil if m is not None else None
            fill = tuple(g.fill_color) if g is not None and g.show_fill else None
            line = tuple(g.color) if g is not None and g.show_stroke else ((0, 0, 0, 1) if g is None else None)
            out.append((W[a:b][:, [0, 2]], fill, line, float(R[a:b].mean()) * L.opacity))
    return out


def raster(strokes, size=TH, bg=(0.17, 0.17, 0.19, 1.0)):
    """the strokes drawn into a size x size RGBA float image (fills: even-odd; lines: round stamps)"""
    img = np.empty((size, size, 4), np.float32)
    img[:] = bg
    pts = [s[0] for s in strokes if len(s[0])]
    if not pts:
        return img
    allp = np.concatenate(pts)
    lo, hi = allp.min(0), allp.max(0)
    span = float(max(hi[0] - lo[0], hi[1] - lo[1])) or 1.0
    pad = 0.08 * size
    sc = (size - 2 * pad) / span
    off = np.array([(size - (hi[0] - lo[0]) * sc) / 2, (size - (hi[1] - lo[1]) * sc) / 2])
    to_px = lambda Q: (Q - lo) * sc + off
    yy, xx = np.mgrid[0:size, 0:size]
    cx, cy = xx + 0.5, yy + 0.5

    def blend(mask, col):
        a = col[3]
        img[mask, :3] = img[mask, :3] * (1 - a) + np.array(col[:3]) * a
        img[mask, 3] = 1.0

    for Q, fill, line, r in strokes:
        if len(Q) < 2:
            continue
        p = to_px(Q)
        if len(p) > 96:
            p = p[np.linspace(0, len(p) - 1, 96).astype(int)]
        if fill is not None and fill[3] > 0.01 and len(p) >= 3:
            x0, y0 = np.floor(p.min(0)).astype(int).clip(0, size - 1)
            x1, y1 = np.ceil(p.max(0)).astype(int).clip(0, size - 1)
            sx, sy = cx[y0:y1 + 1, x0:x1 + 1], cy[y0:y1 + 1, x0:x1 + 1]
            inside = np.zeros(sx.shape, bool)
            A, B = p, np.roll(p, -1, 0)
            for (ax, ay), (bx, by) in zip(A, B):
                if ay == by:
                    continue
                c = ((ay > sy) != (by > sy)) & (sx < (bx - ax) * (sy - ay) / (by - ay) + ax)
                inside ^= c
            m = np.zeros((size, size), bool)
            m[y0:y1 + 1, x0:x1 + 1] = inside
            blend(m, fill)
        if line is not None and line[3] > 0.01:
            rp = max(0.6, r * sc)
            seg = np.diff(p, axis=0)
            ln = np.linalg.norm(seg, axis=1)
            samples = [p[:1]]
            for (a_, s_, l_) in zip(p[:-1], seg, ln):
                k = max(1, int(l_ / 0.7))
                samples.append(a_ + s_ * (np.arange(1, k + 1)[:, None] / k))
            S = np.concatenate(samples)
            m = np.zeros((size, size), bool)
            ri = int(np.ceil(rp))
            for dy in range(-ri, ri + 1):
                for dx in range(-ri, ri + 1):
                    if dx * dx + dy * dy <= rp * rp + 0.25:
                        ix = (S[:, 0] + dx).astype(int)
                        iy = (S[:, 1] + dy).astype(int)
                        ok = (ix >= 0) & (ix < size) & (iy >= 0) & (iy < size)
                        m[iy[ok], ix[ok]] = True
            blend(m, line)
    return img


def thumb_icon(key, layers_fn, ob, context, force=False):
    """icon id of a cached thumbnail; drawn (again) when asked or the first time"""
    pc = _pc()
    pv = pc.get(key)
    if pv is None or force:
        if pv is None:
            pv = pc.new(key)
        try:
            img = raster(_strokes(ob, layers_fn(), context))
            pv.image_size = (TH, TH)
            pv.image_pixels_float = img.ravel().tolist()
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: thumbnail:", e)
    return pv.icon_id


def slot_icon(ob, P, i, context, force=False):
    names = slots(ob, P)
    if not (0 <= i < len(names)):
        return 0
    key = f"{ob.name}|{P.name}|{names[i]}"
    nm = names[i]
    return thumb_icon(key, lambda: slot_layers(ob, nm), ob, context, force)


def refresh_thumbs(ob, P, context):
    """thumbnails of every slot as it looks now (read evaluated, hidden slots too)"""
    names = slots(ob, P)
    for i in range(len(names)):
        slot_icon(ob, P, i, context, force=True)


def unregister():
    if _previews["pc"] is not None:
        import bpy.utils.previews
        bpy.utils.previews.remove(_previews["pc"])
        _previews["pc"] = None
