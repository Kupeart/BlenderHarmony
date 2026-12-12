"""The Harmony timeline (Draw and Rig rooms): our own rows drawn over Blender's sheet, like Toon Boom.

Rows: folders (layer groups, fold to one row) · each peg on the row ABOVE the drawings it moves · drawing rows
show their exposures · pegs / camera show keys. The current frame is lit across every row.

Keys & drawings: click · Shift+click · drag on empty space = box · drag = move (live, Esc cancels) · drag a
drawing's right edge = longer / shorter (the next drawings move along) · X / Delete · Ctrl+C / Ctrl+V (at the
current frame) · + / − = exposure ±1 · right click = menu (interpolation, onion marker…).
Names: click · Shift+click = range · Ctrl+click = add / remove · Shift+drag = select along · drag = move into a
folder / above a layer · Ctrl+G = folder from the selection · double click = rename · right click = menu
(rename, duplicate, delete, folder, colour tag) · M mute (not rendered) · S solo · eye · lock.
Wheel = scroll the rows (or the scrollbar) · Ctrl+wheel = zoom the frames · Shift+wheel = slide · Home = fit.
☰ → Harmony Timeline switches back to Blender's own sheet."""
import json
import math
import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from . import core

_st = {"scroll": 0, "rows": [], "drag": None, "sel": set(), "lsel": set(), "anchor": None, "clip": None,
       "h_win": None, "h_ch": None}

MINT, AMBER, VIOLET, BLUE, RED = (0.37, 0.89, 0.75), (1.0, 0.72, 0.30), (0.71, 0.55, 1.0), (0.44, 0.66, 1.0), (1.0, 0.33, 0.41)
TRACK = {"folder": (0.106, 0.122, 0.153), "peg": (0.122, 0.106, 0.078), "draw": (0.082, 0.118, 0.110),
         "cam": (0.082, 0.106, 0.149), "master": (0.13, 0.13, 0.15)}
DOT = {"folder": (0.42, 0.45, 0.52), "peg": AMBER, "draw": MINT, "cam": BLUE, "master": (0.92, 0.92, 0.95)}
SUMMARY = ("master", "folder")             # rows whose diamonds stand for every key underneath
TAGS = {'COLOR1': (0.90, 0.33, 0.33), 'COLOR2': (0.95, 0.60, 0.25), 'COLOR3': (0.95, 0.85, 0.30),
        'COLOR4': (0.40, 0.80, 0.40), 'COLOR5': (0.35, 0.65, 0.95), 'COLOR6': (0.70, 0.45, 0.95),
        'COLOR7': (0.95, 0.50, 0.75), 'COLOR8': (0.60, 0.45, 0.35)}
MUTE_VL = "__bh_muted__"                 # a view layer that doesn't exist: the layer is left out of renders


def _prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a else None


def active(context):
    p = _prefs()
    if p is None or not p.harmony_timeline:
        return False
    area = context.area
    if area is None or area.type != 'DOPESHEET_EDITOR':
        return False
    try:
        from .shell import in_room
        if not (in_room(context, 'DRAW') or in_room(context, 'RIG')):
            return False
    except Exception:                                   # noqa: BLE001
        return False
    return core.get_character(context) is not None


def _redraw(context=None):
    _st["dirty"] = True                                 # our own edits: rebuild the rows on the next draw
    context = context or bpy.context
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type in {'DOPESHEET_EDITOR', 'VIEW_3D'}:
                a.tag_redraw()


# ---------------------------------------------------------------- the rows
def _fcurves(obj):
    return core.anim_fcurves(obj)


def _peg_keys(obj):
    keys = {}
    for fc in _fcurves(obj):
        for kp in fc.keyframe_points:
            keys.setdefault(int(round(kp.co.x)), kp.interpolation)
    return sorted(keys.items())


def _summary(ob, names=None):
    """{frame: the keys on it} of the pegs, deformers and drawings of the parts `names` (None = the whole character):
    the Master row and a folder's row show these, and picking one picks them all"""
    from . import envelope
    out = {}
    if names is None:
        pegs = core.all_pegs(ob)
        envs = envelope.envelopes(ob)
    else:
        pegs = {core.layer_peg(ob.data.layers[n]) for n in names if ob.data.layers.get(n) is not None} - {None}
        envs = [e for e in envelope.envelopes(ob) if set(envelope.env_layers(e)) & set(names)]
    for p in pegs:
        for f, _i in _peg_keys(p):
            out.setdefault(f, set()).add((("peg", p.name), f))
    for e in envs:
        DL = envelope.layer_of(ob, e)
        if DL is None:
            continue
        for fr in DL.frames:
            out.setdefault(fr.frame_number, set()).add((("draw", DL.name), fr.frame_number))
    aux = core.aux_layer_names(ob)                       # the drawings too (each new drawing = a key)
    for L in ob.data.layers:
        if L.name in aux or (names is not None and L.name not in names):
            continue
        for fr in L.frames:
            if fr.frame_number > -40000:
                out.setdefault(fr.frame_number, set()).add((("draw", L.name), fr.frame_number))
    return out


def _under_folder(g):
    out = []
    for c in g.children:
        if isinstance(c, bpy.types.GreasePencilLayerGroup):
            out += _under_folder(c)
        else:
            out.append(c.name)
    return out


def _blocks(L, end):
    fr = sorted((f for f in L.frames if f.frame_number > -40000), key=lambda f: f.frame_number)   # (not the library)
    out = []
    first = {}                                          # drawing -> its number (linked repeats share it)
    k = 0
    for i, f in enumerate(fr):
        stop = fr[i + 1].frame_number - 1 if i + 1 < len(fr) else max(end, f.frame_number)
        empty = len(f.drawing.curve_offsets) <= 1 if f.drawing is not None else True
        ptr = f.drawing.as_pointer() if f.drawing is not None else 0
        if ptr not in first or empty:
            k += 1
            first[ptr] = str(k)
        out.append((f.frame_number, stop, first[ptr], f.select, empty))
    return out


def _linked(L):
    """frames whose drawing is shared with another frame (a loop's linked repeats)"""
    return {f.frame_number for f in L.frames if f.drawing is not None and f.drawing.user_count > 1}


def _tagged(gp):
    return set(gp.get("bh_tagged", []))


def build_rows(context):
    sc = context.scene
    ob = core.get_character(context)
    rows = []
    cam = sc.camera
    if cam is not None and cam.animation_data and cam.animation_data.action:
        rows.append({"kind": "cam", "name": "Camera", "id": ("cam", cam.name), "depth": 0, "ref": cam,
                     "keys": _peg_keys(cam)})
    if ob is None:
        return rows
    summ = _summary(ob)
    rows.append({"kind": "master", "name": "Master · " + ob.name, "id": ("master", ob.name), "depth": 0,
                 "ref": ob, "keys": [(f, 'BEZIER') for f in sorted(summ)], "summary": summ})
    aux = core.aux_layer_names(ob)
    from . import reference
    refn = reference.ref_layer_names(ob)
    shown_pegs = set()
    end = sc.frame_end
    tagged = _tagged(ob.data)
    muted = set(ob.data.get("bh_muted", []))
    pfold = set(ob.data.get("bh_peg_fold", []))
    solo = ob.data.get("bh_solo", "")

    defs = {}
    try:
        from . import envelope
        for e in envelope.envelopes(ob):
            DL = envelope.layer_of(ob, e)
            parts = envelope.env_layers(e)
            if DL is not None and parts:
                defs.setdefault(parts[0], []).append((e, DL))
    except Exception:                                   # noqa: BLE001
        pass

    def layer_rows(node, d):
        rows.append({"kind": "draw", "name": node.name, "id": ("draw", node.name), "depth": d, "ref": node,
                     "blocks": _blocks(node, end), "muted": node.name in muted, "solo": node.name == solo,
                     "linked": _linked(node),
                     "dot": tuple(node.channel_color[:3]) if node.name in tagged else DOT["draw"]})
        for e, DL in defs.get(node.name, []):           # its deformers (Envelope...): their keys, under it
            rows.append({"kind": "draw", "name": _env_label(e), "id": ("draw", DL.name),
                         "depth": d + 1, "ref": DL, "blocks": _blocks(DL, end), "muted": False, "solo": False,
                         "linked": set(), "deformer": True, "dot": VIOLET})

    def tree_rows(t, d):
        pg = t["peg"]
        shown_pegs.add(pg.name)
        own = next((x for k, x in t["kids"] if k == "layer" and core.layer_peg(x) == pg), None) \
            or next(iter(core.peg_layers(ob, pg)), None)
        rows.append({"kind": "peg", "name": "Peg · " + core.peg_short_name(ob, pg),
                     "id": ("peg", pg.name), "depth": d, "ref": pg, "keys": _peg_keys(pg),
                     "layer": own, "open": pg.name not in pfold})
        if pg.name in pfold:                            # a folded peg hides everything that hangs on it
            return
        for k, x in t["kids"]:
            if k == "tree":
                tree_rows(x, d + 1)
            else:
                layer_rows(x, d + 1)

    def walk(nodes, depth):
        """(12-12, r6) a real peg tree, like Harmony: every peg row holds the pegs and drawings that hang on it,
        in the order of the layer stack (top first) - not the peg of whichever drawing happened to come first"""
        seq, tn = [], {}
        for node in reversed(list(nodes)):              # top of the list first
            if isinstance(node, bpy.types.GreasePencilLayerGroup):
                seq.append(("folder", node, depth))
                continue
            if node.name in refn:
                seq.append(("ref", node, depth))
                continue
            if node.name in aux:
                continue
            peg = core.layer_peg(node)
            if peg is None:
                seq.append(("layer", node, depth))
                continue
            chain = [peg]                               # the peg and the pegs it hangs on (root first)
            p = peg.parent
            while p is not None and core.is_peg(p) and len(chain) < 32:
                chain.insert(0, p)
                p = p.parent
            k0 = 0                                      # pegs already shown in an earlier folder stay there
            while k0 < len(chain) and chain[k0].name in shown_pegs:
                k0 += 1
            sub = chain[k0:]
            if not sub:
                seq.append(("layer", node, depth + len(chain)))
                continue
            if sub[0].name not in tn:
                tn[sub[0].name] = {"peg": sub[0], "kids": []}
                seq.append(("tree", tn[sub[0].name], depth + k0))
            t = tn[sub[0].name]
            for pg in sub[1:]:
                if pg.name not in tn:
                    tn[pg.name] = {"peg": pg, "kids": []}
                    t["kids"].append(("tree", tn[pg.name]))
                t = tn[pg.name]
            t["kids"].append(("layer", node))
        for kind, x, d in seq:
            if kind == "folder":
                fs = _summary(ob, _under_folder(x))
                rows.append({"kind": "folder", "name": x.name, "id": ("folder", x.name), "depth": d,
                             "ref": x, "open": x.is_expanded,
                             "dot": TAGS.get(x.color_tag, DOT["folder"]),
                             "keys": [(f, 'BEZIER') for f in sorted(fs)], "summary": fs})
                if x.is_expanded:
                    walk(x.children, d + 1)
            elif kind == "ref":
                snd = reference.is_sound(ob, x.name)
                rows.append({"kind": "draw", "name": x.name, "id": ("draw", x.name), "depth": d,
                             "ref": x, "blocks": [], "muted": False, "solo": False, "linked": set(),
                             "reference": True, "sound": snd,
                             "dot": (0.45, 0.75, 0.98) if snd else (0.95, 0.75, 0.30)})
            elif kind == "tree":
                tree_rows(x, d)
            else:
                layer_rows(x, d)
    walk(ob.data.root_nodes, 0)
    return rows


def _env_label(e):
    from . import envelope
    try:
        return envelope.label(e)
    except Exception:                                   # noqa: BLE001
        return e.name.split(" · ")[-1]


def _refresh_rows(ctx):
    """the rows are rebuilt after our own edits, at most every 0.3 s while you work, and never during playback
    (a big rig took ~33 ms per rebuild: every redraw at 24 fps would stutter)"""
    import time
    now = time.monotonic()
    ob = core.get_character(ctx)
    # (the rows hold layers: a layer / folder deleted since - even by Blender's own buttons, even while playing -
    # would be freed memory on the next draw, and reading it closes Blender: their count is part of the owner)
    owner = (ob.name, ob.as_pointer(), ob.data.as_pointer(), len(ob.data.layers), len(ob.data.layer_groups)) \
        if ob and ob.type == 'GREASEPENCIL' else ""
    playing = bool(ctx.screen and ctx.screen.is_animation_playing)
    stale = _st.get("owner") != owner or not _st["rows"]
    if stale or _st.get("dirty") or (not playing and now - _st.get("rows_t", 0.0) > 0.3):
        _st["rows"] = build_rows(ctx)
        _st["rows_t"] = now
        _st["owner"] = owner
        _st["dirty"] = False


@bpy.app.handlers.persistent
def _forget_rows(*_a):
    """a file opens / undo restores the data: every row's layer / peg is freed memory now - reading one crashes
    Blender (not a Python error: the whole app quits). Rebuild from scratch on the next draw."""
    _st["rows"] = []
    _st["owner"] = None
    _st["drag"] = None


_LOAD_HANDLERS = ("load_pre", "load_post", "undo_pre", "undo_post", "redo_pre", "redo_post")


def _row_by_id(rid):
    return next((r for r in _st["rows"] if r["id"] == rid), None)


# ---------------------------------------------------------------- geometry
def _ui():
    return bpy.context.preferences.system.ui_scale


def _top(region):
    return region.height - int(26 * _ui())


def _row_h():
    return int(24 * _ui())


def _sbw():
    return int(14 * _ui())


def _visible(region):
    return max(1, int(_top(region) // _row_h()))


def _clamp_scroll(region):
    n = len(_st["rows"])
    _st["scroll"] = max(0, min(max(0, n - _visible(region) + 1), _st["scroll"]))


def _zone(region, i, row, y):
    """where in the row the drop lands: above / on (into the folder, onto the peg) / below"""
    if row is None:
        return "on"
    frac = (_top(region) - (i - _st["scroll"]) * _row_h() - y) / _row_h()
    if row["kind"] == "draw":
        return "above" if frac < 0.5 else "below"
    if row["kind"] in ("folder", "peg"):
        return "above" if frac < 0.28 else ("below" if frac > 0.72 and row["kind"] == "folder" else "on")
    return "above"


def row_at(region, y):
    if y >= _top(region):
        return None, None
    i = int((_top(region) - y) // _row_h()) + _st["scroll"]
    rows = _st["rows"]
    return (i, rows[i]) if 0 <= i < len(rows) else (None, None)


def _x(region, frame):
    return region.view2d.view_to_region(frame, 0, clip=False)[0]


def _frame(region, x):
    return region.view2d.region_to_view(x, 0)[0]


def _rect(x, y, w, h, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]})
    sh.uniform_float("color", col)
    b.draw(sh)


def _poly(pts, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRI_FAN', {"pos": pts})
    sh.uniform_float("color", col)
    b.draw(sh)


def _diamond(cx, cy, r, col):
    _poly([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], col)


def _text(x, y, s, size, col):
    blf.size(0, size)
    blf.color(0, *col)
    blf.position(0, x, y, 0)
    blf.draw(0, s)


# ---------------------------------------------------------------- drawing
def _draw_wave(region, sc, row, y, rh, ui):
    from . import reference
    ob = core.get_character(bpy.context)
    st = reference.strip_of(sc, ob, row["name"]) if ob is not None else None
    wv = reference.waveform(sc, st) if st is not None else None
    if wv is None:
        return
    start, peaks = wv
    cy, half = y + rh / 2, rh / 2 - 3 * ui
    col = (0.45, 0.75, 0.98, 0.35 if st.mute else 0.85)
    fw = _x(region, 1) - _x(region, 0)                 # one frame's width
    step = max(1, int(math.ceil(2 / max(fw, 1e-3))))   # (zoomed out: one bar per few frames)
    f_lo = max(0, int(_frame(region, 0) - start) - 1)
    f_hi = min(len(peaks), int(_frame(region, region.width) - start) + 2)
    tris = []
    bw = max(1.0, fw * step - 1.0)
    for i in range(f_lo - f_lo % step, f_hi, step):
        p = float(peaks[i:i + step].max())
        hgt = max(1.0, p * half)
        x0 = _x(region, start + i - 0.5) + 0.5
        a, b, c, d = (x0, cy - hgt), (x0 + bw, cy - hgt), (x0 + bw, cy + hgt), (x0, cy + hgt)
        tris += [a, b, c, a, c, d]
    if tris:
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        bt = batch_for_shader(sh, 'TRIS', {"pos": tris})
        sh.bind()
        sh.uniform_float("color", col)
        bt.draw(sh)


def _draw_window():
    ctx = bpy.context
    if not active(ctx):
        return
    region = ctx.region
    sc = ctx.scene
    _refresh_rows(ctx)
    _clamp_scroll(region)
    ui, rh, top = _ui(), _row_h(), _top(region)
    sel = _st["sel"]
    gpu.state.blend_set('ALPHA')
    _rect(0, 0, region.width, top, (0.075, 0.086, 0.11, 1.0))
    rec = bool(getattr(sc, "bh_autokey", False))
    f0 = sc.frame_current
    on_head = []                                        # keys on the current frame: drawn again over its line
    for n, row in enumerate(_st["rows"][_st["scroll"]:]):
        y = top - (n + 1) * rh
        if y + rh < 0:
            break
        _rect(0, y + 1, region.width, rh - 1, (*TRACK[row["kind"]], 1.0))
        cy = y + rh / 2
        rid = row["id"]
        if row.get("sound"):                            # (12-11) a Sound reference: its waveform, frame by frame
            _draw_wave(region, sc, row, y, rh, ui)
        if row["kind"] == "draw":
            for (a, b, label, marked, empty) in row["blocks"]:
                x0, x1 = _x(region, a - 0.5), _x(region, b + 0.5)
                if x1 < 0 or x0 > region.width:
                    continue
                on = (rid, a) in sel
                fill = (0.17, 0.42, 0.36, 1.0) if on else ((0.12, 0.16, 0.16, 1.0) if empty else (0.118, 0.29, 0.25, 1.0))
                _rect(x0, y + 4 * ui, max(2, x1 - x0 - 2), rh - 8 * ui, fill)
                _rect(x0, y + 4 * ui, 3 * ui, rh - 8 * ui, ((1, 1, 1) if on else MINT) + (1.0,))
                _rect(x1 - 3 * ui, y + 6 * ui, 2 * ui, rh - 12 * ui, (0.37, 0.89, 0.75, 0.35))   # the edge you drag
                if x1 - x0 > 18 * ui and not empty:
                    _text(x0 + 7 * ui, y + 8 * ui, label, 11 * ui, (0.75, 0.96, 0.9, 1.0))
                    if b > a and x1 - x0 > 40 * ui and b - a < 9999:      # the exposure: how many frames it shows
                        ln = str(b - a + 1)
                        blf.size(0, 10 * ui)
                        _text(x1 - blf.dimensions(0, ln)[0] - 7 * ui, y + 8 * ui, ln, 10 * ui, (0.55, 0.75, 0.7, 1.0))
                if a in row.get("linked", ()) and not empty:                             # a linked repeat
                    _rect(x0 + 2 * ui, y + 4 * ui, max(2, x1 - x0 - 4 * ui), 2 * ui, (*VIOLET, 0.9))
                if marked:                                                               # onion marker
                    _poly([(x0 + 2 * ui, y + rh - 2 * ui), (x0 + 10 * ui, y + rh - 2 * ui), (x0 + 6 * ui, y + rh - 8 * ui)],
                          (1.0, 0.55, 0.85, 1.0))
            for lp in _loops_of(row["ref"]):                                            # loop bracket
                lx0, lx1 = _x(region, lp["start"] - 0.5), _x(region, lp["end"] + 0.5)
                if lx1 < 0 or lx0 > region.width:
                    continue
                _rect(lx0, y + 1 * ui, lx1 - lx0, 1.5 * ui, (*VIOLET, 1.0))
                tag = f"loop ×{lp['n']}" + (" · ping-pong" if lp.get("pp") else "")
                blf.size(0, 10 * ui)
                _text(lx1 - blf.dimensions(0, tag)[0] - 4 * ui if blf.dimensions(0, tag)[0] < lx1 - lx0 else lx0 + 4 * ui,
                      y + rh - 12 * ui, tag, 10 * ui, (*VIOLET, 1.0))
        elif row["kind"] in SUMMARY:
            for k, _interp in row.get("keys", ()):
                on = (rid, k) in sel
                c_ = ((1, 1, 1) if on else DOT["master"] if row["kind"] == "master"
                      else (0.62, 0.66, 0.75)) + (1.0 if on else 0.85,)
                _diamond(_x(region, k), cy, 5 * ui, c_)
                if k == f0:
                    on_head.append(("d", _x(region, k), cy, 5 * ui, c_))
        elif row["kind"] in ("peg", "cam"):
            ks = row["keys"]
            col = AMBER if row["kind"] == "peg" else BLUE
            for i in range(len(ks) - 1):
                (ka, ia), (kb, _ib) = ks[i], ks[i + 1]
                if ia == 'CONSTANT':
                    continue
                _rect(_x(region, ka), cy - 1, _x(region, kb) - _x(region, ka), 2,
                      (0.42, 0.33, 0.19, 1.0) if ia == 'BEZIER' else (0.35, 0.37, 0.42, 1.0))
            for k, interp in ks:
                on = (rid, k) in sel
                r = 6 * ui
                if interp == 'CONSTANT':
                    _rect(_x(region, k) - r * 0.8, cy - r * 0.8, r * 1.6, r * 1.6, ((1, 1, 1) if on else col) + (1.0,))
                else:
                    _diamond(_x(region, k), cy, r, ((1, 1, 1) if on else col) + (1.0,))
                if k == f0:
                    on_head.append(("s" if interp == 'CONSTANT' else "d", _x(region, k), cy, r,
                                    ((1, 1, 1) if on else col) + (1.0,)))
    # the current frame, lit across every row
    cx0, cx1 = _x(region, f0 - 0.5), _x(region, f0 + 0.5)
    _rect(cx0, 0, cx1 - cx0, top, (RED if rec else MINT) + (0.035,))    # (a hint: the keys stay readable)
    px = _x(region, f0)
    _rect(px - 1, 0, 2, top, (RED if rec else MINT) + (0.9,))
    for shape, kx, ky, r, c_ in on_head:                # (12-12: a key under the playhead looked missing)
        if shape == "s":
            _rect(kx - r - 1.5 * ui, ky - r - 1.5 * ui, 2 * r + 3 * ui, 2 * r + 3 * ui, (0.05, 0.05, 0.07, 1.0))
            _rect(kx - r * 0.8, ky - r * 0.8, r * 1.6, r * 1.6, c_)
        else:
            _diamond(kx, ky, r + 2 * ui, (0.05, 0.05, 0.07, 1.0))
            _diamond(kx, ky, r, c_[:3] + (1.0,))
    _draw_sa_range(region, sc, ui, top)
    d = _st["drag"]
    if d is not None and d.get("loop"):                 # dragging a loop bracket: how many repeats on release
        lp = d["loop"]
        xe = _x(region, lp["start"] + d["n"] * lp["cycle"] - 0.5)
        _rect(xe - 1, 0, 2, top, (*VIOLET, 0.9))
        _text(xe + 6 * ui, top - 18 * ui, f"×{d['n']}", 12 * ui, (*VIOLET, 1.0))
    if d is not None and d.get("box"):
        bx0, by0, bx1, by1 = d["box"]
        gpu.state.blend_set('ALPHA')                    # (text drawing can leave blending off: it was solid)
        x0, x1 = min(bx0, bx1), max(bx0, bx1)
        y0, y1 = min(by0, by1), min(max(by0, by1), top)  # (never over the frame numbers)
        _rect(x0, y0, x1 - x0, y1 - y0, (0.37, 0.89, 0.75, 0.10))
        for (rx, ry, rw, rh_) in ((x0, y0, x1 - x0, 1), (x0, y1 - 1, x1 - x0, 1), (x0, y0, 1, y1 - y0),
                                  (x1 - 1, y0, 1, y1 - y0)):
            _rect(rx, ry, rw, rh_, (0.37, 0.89, 0.75, 0.8))
    _draw_scrollbar(region)
    gpu.state.blend_set('NONE')
    from .shell import _draw_recording
    _draw_recording(force=True)


def _draw_sa_range(region, sc, ui, top):
    """Set Action: the action's first and last frame marked, the frames outside it dimmed (12-03)"""
    try:
        from . import smart
        est = smart.editing()
    except Exception:                                    # noqa: BLE001
        est = None
    if not est or est.get("base") is None:
        return
    B = int(est["base"])
    E = B + max(1, int(getattr(sc, "bh_sa_frames", 12)))
    xa, xb = _x(region, B - 0.5), _x(region, E + 0.5)
    gpu.state.blend_set('ALPHA')
    if xa > 0:
        _rect(0, 0, min(xa, region.width), top, (0.0, 0.0, 0.0, 0.45))
    if xb < region.width:
        _rect(max(0, xb), 0, region.width - max(0, xb), top, (0.0, 0.0, 0.0, 0.45))
    col = (1.0, 0.74, 0.3)
    blf.size(0, 10 * ui)
    for f_, lab in ((B, "Start"), (E, "End")):
        x = _x(region, f_)
        if x < -40 * ui or x > region.width + 40 * ui:
            continue
        _rect(x - 1.5 * ui, 0, 3 * ui, top, (*col, 0.9))
        w = blf.dimensions(0, lab)[0] + 8 * ui
        bx = x + 4 * ui if lab == "Start" else x - 4 * ui - w
        _rect(bx, top - 17 * ui, w, 15 * ui, (*col, 1.0))
        _text(bx + 4 * ui, top - 13 * ui, lab, 10 * ui, (0.1, 0.08, 0.05, 1.0))
        gpu.state.blend_set('ALPHA')


def _opacity_span(region, x_name):
    """under the name: from the name's start to just before M / S"""
    ui = _ui()
    return x_name, region.width - 92 * ui


def _scroll_geom(region):
    top, rh, w = _top(region), _row_h(), _sbw()
    n = max(1, len(_st["rows"]))
    vis = _visible(region)
    track_y0, track_y1 = w, top - w
    th = max(16 * _ui(), (track_y1 - track_y0) * min(1.0, vis / n))
    span = max(1, n - vis + 1)
    frac = _st["scroll"] / span if n > vis else 0.0
    ty1 = track_y1 - (track_y1 - track_y0 - th) * frac
    return region.width - w, track_y0, track_y1, ty1 - th, ty1


def _draw_scrollbar(region):
    x, t0, t1, th0, th1 = _scroll_geom(region)
    w = _sbw()
    _rect(x, 0, w, _top(region), (0.06, 0.07, 0.09, 1.0))
    _rect(x + 3, th0, w - 6, th1 - th0, (0.42, 0.45, 0.52, 1.0))
    c = (0.6, 0.63, 0.7, 1.0)
    _poly([(x + 3, t1 + 4), (x + w - 3, t1 + 4), (x + w / 2, t1 + w - 4)], c)          # up
    _poly([(x + 3, t0 - 4), (x + w - 3, t0 - 4), (x + w / 2, 4)], c)                     # down


def _draw_channels():
    ctx = bpy.context
    if not active(ctx):
        return
    region = ctx.region
    _refresh_rows(ctx)                                   # (throttled; a deleted layer rebuilds at once)
    rows = _st["rows"]
    ui, rh, top = _ui(), _row_h(), _top(region)
    lsel = _st["lsel"]
    ob = core.get_character(ctx)
    act = ob.data.layers.active if ob else None
    gpu.state.blend_set('ALPHA')
    _rect(0, 0, region.width, region.height, (0.086, 0.098, 0.125, 1.0))
    _text(10 * ui, top + 8 * ui, "Layers", 12 * ui, (0.63, 0.66, 0.72, 1.0))     # (over Blender's search box)
    for n, row in enumerate(rows[_st["scroll"]:]):
        y = top - (n + 1) * rh
        if y + rh < 0:
            break
        picked = row["id"] in lsel or (row["kind"] == "draw" and row["ref"] == act and not lsel)
        bg = (0.14, 0.23, 0.21, 1.0) if picked else ((0.106, 0.122, 0.153, 1.0) if row["kind"] == "folder"
                                                    else (0.086, 0.098, 0.125, 1.0))
        _rect(0, y + 1, region.width, rh - 1, bg)
        x = (8 + row["depth"] * 10) * ui
        cy = y + rh / 2
        show_ms = row["kind"] == "draw" and not row.get("reference") and (picked or row.get("muted") or row.get("solo"))
        if row["kind"] in ("folder", "peg"):
            _text(x, y + 7 * ui, "▾" if row["open"] else "▸", 12 * ui, (0.6, 0.63, 0.7, 1.0))
        x += 14 * ui
        dot = row.get("dot", DOT[row["kind"]])
        if row["kind"] == "peg":
            _diamond(x + 4 * ui, cy, 5 * ui, (*DOT["peg"], 1.0))
        else:
            _rect(x, cy - 4 * ui, 9 * ui, 9 * ui, (*dot, 1.0))
        bright = row["kind"] == "folder" or picked
        col = (0.93, 0.94, 0.96, 1.0) if bright else (0.79, 0.81, 0.85, 1.0)
        if row.get("muted"):
            col = (0.5, 0.52, 0.56, 1.0)
        name = row["name"]
        blf.size(0, 12 * ui)
        room = region.width - x - 16 * ui - (90 * ui if show_ms else (50 * ui if row["kind"] in ("draw", "folder") else 6 * ui))
        while len(name) > 3 and blf.dimensions(0, name)[0] > room:
            name = name[:-2] + "…" if not name.endswith("…") else name[:-2] + "…"
        _text(x + 16 * ui, y + 7 * ui, name, 12 * ui, col)
        if row["kind"] == "draw":                        # opacity: a thin line under the name - drag it
            ox0, ox1 = _opacity_span(region, x)
            ox1 = min(ox1, region.width - (92 if show_ms else 52) * ui)
            _rect(ox0, y + 2 * ui, ox1 - ox0, 2 * ui, (0.20, 0.22, 0.27, 1.0))
            _rect(ox0, y + 2 * ui, (ox1 - ox0) * row["ref"].opacity, 2 * ui, (*MINT, 0.85))
        if row["kind"] in ("draw", "folder"):
            ref = row["ref"]
            on, off = (0.79, 0.81, 0.85, 1.0), (0.35, 0.37, 0.42, 1.0)
            if show_ms:                                 # M / S: on the picked row, or when they're on
                _text(region.width - 86 * ui, y + 7 * ui, "M", 11 * ui, RED + (1.0,) if row.get("muted") else off)
                _text(region.width - 66 * ui, y + 7 * ui, "S", 11 * ui, MINT + (1.0,) if row.get("solo") else off)
            ex, lx = region.width - 44 * ui, region.width - 20 * ui
            _rect(ex, cy - 4 * ui, 10 * ui, 8 * ui, off if ref.hide else on)          # eye
            _rect(ex + 3 * ui, cy - 2 * ui, 4 * ui, 4 * ui, bg)
            _rect(lx, cy - 5 * ui, 9 * ui, 8 * ui, on if ref.lock else off)          # lock
            _rect(lx + 2 * ui, cy + 3 * ui, 5 * ui, 3 * ui, on if ref.lock else off)
    d = _st["drag"]
    if d is not None and d.get("reorder") and d.get("target") is not None:
        ty = top - (d["target"] - _st["scroll"]) * rh
        trow = rows[d["target"]] if 0 <= d["target"] < len(rows) else None
        zone = d.get("zone", "on")
        if trow is not None and trow["kind"] in ("peg", "folder") and d["target"] != d["start"] and zone == "on":
            # dropping ON a peg (hang on it) / a folder (into it): the whole row lights up + what will happen
            colr = AMBER if trow["kind"] == "peg" else MINT
            yb = ty - rh
            gpu.state.blend_set('ALPHA')                # (text drawing can leave blending off)
            for (rx, ry, rw, rhh) in ((0, yb, region.width, 2), (0, ty - 2, region.width, 2),
                                       (0, yb, 2, rh), (region.width - 2, yb, 2, rh)):
                _rect(rx, ry, rw, rhh, (*colr, 1.0))
            _rect(0, yb, region.width, rh, (*colr, 0.12))
            hint = "Hang on this peg" if trow["kind"] == "peg" else "Into this folder"
            blf.size(0, 11 * ui)
            hw = blf.dimensions(0, hint)[0]
            blf.size(0, 12 * ui)
            nw = blf.dimensions(0, trow["name"])[0] + (40 + trow["depth"] * 10) * ui
            if nw + hw + 16 * ui < region.width:        # (only when it fits beside the name)
                _text(region.width - hw - 10 * ui, yb + 7 * ui, hint, 11 * ui, (*colr, 1.0))
        else:
            _rect(0, (ty - rh if zone == "below" else ty) - 1, region.width, 2, (*MINT, 1.0))
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------- editing helpers
def _layer(ob, name):
    return ob.data.layers.get(name) if ob else None


def _obj_of(row):
    return row["ref"]


def _move_key(obj, f, d):
    for fc in _fcurves(obj):
        for kp in fc.keyframe_points:
            if int(round(kp.co.x)) == f:
                kp.co.x += d
                kp.handle_left.x += d
                kp.handle_right.x += d
        fc.update()


def _delete_key(obj, f):
    for fc in _fcurves(obj):
        for kp in reversed(list(fc.keyframe_points)):
            if int(round(kp.co.x)) == f:
                fc.keyframe_points.remove(kp)
        fc.update()


def move_selection(d):
    """move every selected key / drawing by d frames; False when a drawing would land on another one"""
    if d == 0:
        return True
    sel = sorted(_st["sel"], key=lambda k: k[1], reverse=d > 0)
    ob = core.get_character(bpy.context)
    for rid, f in sel:                                  # check first: drawings can't land on other drawings
        if rid[0] == "draw":
            L = _layer(ob, rid[1])
            if L is None:
                continue
            mine = {ff for r2, ff in _st["sel"] if r2 == rid}
            if any(fr.frame_number == f + d and fr.frame_number not in mine for fr in L.frames):
                return False
    new = set()
    for rid, f in sel:
        if rid[0] in SUMMARY:
            pass                                        # (stands for the keys under it: they move themselves)
        elif rid[0] == "draw":
            L = _layer(ob, rid[1])
            if L is not None:
                core.frame_move(L, f, f + d)
        else:
            obj = bpy.data.objects.get(rid[1])
            if obj is not None:
                _move_key(obj, f, d)
        new.add((rid, f + d))
    _st["sel"] = new
    return True


def _set_end_mark(L, n):
    if n > bpy.context.scene.frame_end or any(f.frame_number == n for f in L.frames):
        return
    was = L.lock
    L.lock = False
    try:
        fr = L.frames.new(n)
        try:
            fr.keyframe_type = core.END_MARK
        except (AttributeError, TypeError):
            pass
    finally:
        L.lock = was


def ripple(L, start, new_end):
    """drawing `start` now shows until `new_end`: the drawings after it move along. Its own automatic end mark
    is absorbed - stretched up to the next drawing they touch (no 1-frame gap), further on it pushes it"""
    frames = sorted(f.frame_number for f in L.frames)
    if start not in frames:
        return
    new_end = max(start, new_end)
    later = [f for f in frames if f > start]
    def _empty(n):
        f = next((x for x in L.frames if x.frame_number == n), None)
        return f is not None and (f.drawing is None or len(f.drawing.curve_offsets) <= 1)
    if later and _empty(later[0]):              # (any empty frame right after it: stretching covers it)
        mark = later[0]
        rest = later[1:]
        was = L.lock
        L.lock = False
        try:
            L.frames.remove(mark)
        finally:
            L.lock = was
        if not rest:
            _set_end_mark(L, new_end + 1)               # still ends there (a loose layer's drawing)
            return
        nxt = rest[0]
        if new_end + 1 < nxt:
            _set_end_mark(L, new_end + 1)               # shorter than the gap: the empty part stays empty
            return
        if new_end + 1 == nxt:
            return                                      # touching: no gap
        later = rest                                    # past it: push the next drawings along
    if later:
        delta = (new_end + 1) - later[0]
        if delta == 0:
            return
        for f in (sorted(later, reverse=True) if delta > 0 else later):
            core.frame_move(L, f, f + delta)
    else:
        if new_end < bpy.context.scene.frame_end:
            L.frames.new(new_end + 1)                   # an empty drawing ends the exposure


def _next_drawing(L, start):
    """the first drawing (not an empty end) after `start`"""
    for fr in sorted(L.frames, key=lambda x: x.frame_number):
        if fr.frame_number > start and fr.drawing is not None and len(fr.drawing.curve_offsets) > 1:
            return fr.frame_number
    return None


def _block_end(L, start):
    frames = sorted(f.frame_number for f in L.frames)
    later = [f for f in frames if f > start]
    return later[0] - 1 if later else bpy.context.scene.frame_end


def _pick_layer(context, ob, L):
    try:
        from .ops import select_part
        select_part(context, ob, L)
    except Exception:                                   # noqa: BLE001
        ob.data.layers.active = L


def _hit_key(region, row, mx):
    """('key'|'block'|'edge', frame) under the mouse"""
    tol = 7 * _ui()
    if row["kind"] in ("peg", "cam") or row["kind"] in SUMMARY:
        for k, _i in row["keys"]:
            if abs(_x(region, k) - mx) <= tol:
                return 'key', k
    elif row["kind"] == "draw":
        # the right edge of a drawing (= its exposure). Even a 1-frame drawing has a grab zone: the inner 40% of
        # its width + 5 px outside; an empty stretch (a gap) has none - drag the drawing before it instead
        best = None
        for k, (a, b, _l, _m, empty) in enumerate(row["blocks"]):
            if empty and k > 0:
                continue                                # (a gap / end after a drawing: not an exposure)
            x0, x1 = _x(region, a - 0.5), _x(region, b + 0.5)
            inner = min(5 * _ui(), 0.4 * (x1 - x0))
            if x1 - inner <= mx <= x1 + 5 * _ui():
                dist = abs(mx - x1)
                if best is None or dist < best[0]:
                    best = (dist, a)
        if best is not None:
            return 'edge', best[1]
        for (a, b, _l, _m, _e) in row["blocks"]:
            x0, x1 = _x(region, a - 0.5), _x(region, b + 0.5)
            if x0 <= mx <= x1:
                return 'block', a
    return None, None


# ---------------------------------------------------------------- operators: keys and drawings
class _TL:
    @classmethod
    def poll(cls, context):
        return active(context)


class BH_OT_tl_click(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_click"
    bl_label = "Timeline Click"
    bl_description = "Harmony timeline: select / drag keys and drawings, drag an edge = exposure, box select"
    bl_options = {'UNDO'}

    def invoke(self, context, event):
        region = context.region
        mx, my = event.mouse_region_x, event.mouse_region_y
        if mx >= region.width - _sbw():
            return self._scrollbar(context, event, mx, my)
        if my >= _top(region):
            return {'PASS_THROUGH'}                     # the frame ruler: Blender scrubs
        _i, row = row_at(region, my)
        ob = core.get_character(context)
        kind, f = (None, None) if row is None else _hit_key(region, row, mx)
        if row is not None and row["kind"] == "draw":
            _pick_layer(context, ob, row["ref"])
        elif row is not None and row["kind"] == "peg" and row.get("layer") is not None:
            _pick_layer(context, ob, row["layer"])
        lp_hit = None
        if row is not None and row["kind"] == "draw":
            i_row = _st["rows"].index(row)
            y_row = _top(region) - (i_row - _st["scroll"] + 1) * _row_h()
            if my <= y_row + 7 * _ui():                 # the bracket under a loop: drag its end = repeats
                for lp in _loops_of(row["ref"]):
                    if abs(mx - _x(region, lp["end"] + 0.5)) <= 8 * _ui() and lp.get("src") and not lp.get("pp"):
                        lp_hit = lp
                        break
        if lp_hit is not None:
            _st["drag"] = {"loop": lp_hit, "row": row["id"], "n": lp_hit["n"]}
        elif kind == 'edge' and len({ff for rid, ff in _st["sel"] if rid == row["id"]}) > 1 and \
                (row["id"], f) in _st["sel"]:
            # the end of a picked run of drawings: stretch their timing (all of them), the later ones move along
            L = row["ref"]
            picked = sorted(ff for rid, ff in _st["sel"] if rid == row["id"])
            snap = sorted(x.frame_number for x in L.frames)
            _st["drag"] = {"stretch": True, "row": row["id"], "anchor": picked[0], "old_end": _block_end(L, f),
                           "snap": snap, "cur": {ff: ff for ff in snap if ff >= picked[0]}}
        elif kind == 'edge':
            end0 = _block_end(row["ref"], f)
            nxt = _next_drawing(row["ref"], f)
            stop = nxt - 1 if (nxt is not None and nxt > end0 + 1) else None    # a gap: stop on touching
            _st["drag"] = {"edge": True, "row": row["id"], "start": f, "end0": end0, "stop": stop}
        elif kind is not None and event.ctrl:
            k = (row["id"], f)
            _st["sel"] ^= {k}                           # Ctrl: pick without dragging; Ctrl + drag = a box
            _st["drag"] = {"box": [mx, my, mx, my], "shift": True, "toggled": True}
        elif kind is not None:
            k = (row["id"], f)
            grp = {k} | set(row.get("summary", {}).get(f, ())) if row["kind"] in SUMMARY else {k}
            if event.shift:
                _st["sel"] = (_st["sel"] - grp) if k in _st["sel"] else (_st["sel"] | grp)
            elif k not in _st["sel"]:
                _st["sel"] = grp
            _st["drag"] = {"move": True, "frame": int(round(_frame(region, mx))), "applied": 0}
        else:
            if not event.shift:
                _st["sel"] = set()
            _st["drag"] = {"box": [mx, my, mx, my], "shift": event.shift}
        context.window_manager.modal_handler_add(self)
        _redraw(context)
        return {'RUNNING_MODAL'}

    def _scrollbar(self, context, event, mx, my):
        region = context.region
        x, t0, t1, th0, th1 = _scroll_geom(region)
        if my > t1:
            _st["scroll"] -= 1
        elif my < t0:
            _st["scroll"] += 1
        elif th0 <= my <= th1:
            _st["drag"] = {"thumb": True, "y0": my, "s0": _st["scroll"]}
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        else:
            _st["scroll"] += _visible(region) if my < th0 else -_visible(region)
        _clamp_scroll(region)
        _redraw(context)
        return {'FINISHED'}

    def modal(self, context, event):
        region = context.region
        d = _st["drag"]
        if d is None:
            return {'CANCELLED'}
        mx, my = event.mouse_region_x, event.mouse_region_y
        if event.type == 'MOUSEMOVE':
            f = int(round(_frame(region, mx)))
            if d.get("thumb"):
                n, vis = len(_st["rows"]), _visible(region)
                x, t0, t1, th0, th1 = _scroll_geom(region)
                span = (t1 - t0) - (th1 - th0)
                if span > 1:
                    _st["scroll"] = d["s0"] + int(round((d["y0"] - my) / span * max(0, n - vis + 1)))
                    _clamp_scroll(region)
            elif d.get("move"):
                want = f - d["frame"]
                if want != d["applied"] and move_selection(want - d["applied"]):
                    d["applied"] = want
            elif d.get("loop"):
                lp = d["loop"]
                d["n"] = max(1, int(round((f - lp["start"] + 1) / max(1, lp["cycle"]))))
            elif d.get("stretch"):
                row = _row_by_id(d["row"])
                if row is not None:
                    new_end = max(d["anchor"] + 1, f)
                    tgt = _retime(row["ref"], [ff for ff in d["snap"] if ff >= d["anchor"]], d["anchor"],
                                  d["old_end"], new_end)
                    _apply_targets(row["ref"], d["cur"], tgt)
                    d["cur"] = tgt
            elif d.get("edge"):
                row = _row_by_id(d["row"])
                if row is not None:
                    want = max(d["start"], f)
                    if d.get("stop") is not None:
                        want = min(want, d["stop"])     # magnetic: the gap closes, the next drawing stays
                    ripple(row["ref"], d["start"], want)
            elif d.get("box"):
                d["box"][2], d["box"][3] = mx, my
            _redraw(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and d.get("loop"):
            row = _row_by_id(d["row"])
            if row is not None and d["n"] != d["loop"]["n"]:
                reloop(row["ref"], d["loop"], d["n"])
            _st["drag"] = None
            _refresh_rows(context)
            _redraw(context)
            return {'FINISHED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and d.get("stretch"):
            pick = {(rid, d["cur"].get(ff, ff)) for rid, ff in _st["sel"] if rid == d["row"]}
            _st["sel"] = {k for k in _st["sel"] if k[0] != d["row"]} | pick
            _st["drag"] = None
            _refresh_rows(context)
            _redraw(context)
            return {'FINISHED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if d.get("box"):
                bx0, by0, bx1, by1 = d["box"]
                if abs(bx1 - bx0) < 4 and abs(by1 - by0) < 4:
                    if not d.get("toggled"):
                        context.scene.frame_set(int(round(_frame(region, mx))))
                else:
                    self._box_select(region, d)
            _st["drag"] = None
            _redraw(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if d.get("move") and d["applied"]:
                move_selection(-d["applied"])
            elif d.get("stretch"):
                row = _row_by_id(d["row"])
                if row is not None:
                    _apply_targets(row["ref"], d["cur"], {ff: ff for ff in d["cur"]})
            elif d.get("edge"):
                row = _row_by_id(d["row"])
                if row is not None:
                    ripple(row["ref"], d["start"], d["end0"])
            _st["drag"] = None
            _redraw(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _box_select(self, region, d):
        bx0, by0, bx1, by1 = d["box"]
        fa, fb = sorted((_frame(region, bx0), _frame(region, bx1)))
        ya, yb = sorted((by0, by1))
        top, rh = _top(region), _row_h()
        for n, row in enumerate(_st["rows"][_st["scroll"]:]):
            y0 = top - (n + 1) * rh
            if y0 + rh < ya or y0 > yb:
                continue
            if row["kind"] in SUMMARY:
                for k, _i in row.get("keys", ()):
                    if fa <= k <= fb:
                        _st["sel"] |= {(row["id"], k)} | set(row["summary"].get(k, ()))
            elif row["kind"] in ("peg", "cam"):
                _st["sel"] |= {(row["id"], k) for k, _i in row["keys"] if fa <= k <= fb}
            elif row["kind"] == "draw":
                # a drawing only when it STARTS inside the box (a long exposure merely passing through the box
                # stays out - else X after boxing some keys deleted whole drawings)
                _st["sel"] |= {(row["id"], a) for (a, b, *_r) in row["blocks"] if fa <= a <= fb}


class BH_OT_tl_delete(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_delete"
    bl_label = "Delete Keys / Drawings"
    bl_description = "Delete the selected keys and drawings (a drawing used only there goes too)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        for rid, f in list(_st["sel"]):
            if rid[0] in SUMMARY:
                continue
            if rid[0] == "draw":
                L = _layer(ob, rid[1])
                if L is not None and any(fr.frame_number == f for fr in L.frames):
                    L.frames.remove(f)
            else:
                obj = bpy.data.objects.get(rid[1])
                if obj is not None:
                    _delete_key(obj, f)
        _st["sel"] = set()
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_copy(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_copy"
    bl_label = "Copy Keys / Drawings"
    bl_description = "Copy the selected keys and drawings (paste at the current frame with Ctrl+V)"

    def execute(self, context):
        if not _st["sel"]:
            return {'CANCELLED'}
        base = min(f for _r, f in _st["sel"])
        clip = []
        for rid, f in _st["sel"]:
            if rid[0] in SUMMARY:
                continue
            if rid[0] == "draw":
                clip.append(("draw", rid[1], f - base, f))
            else:
                obj = bpy.data.objects.get(rid[1])
                vals = []
                for fc in _fcurves(obj) if obj else []:
                    for kp in fc.keyframe_points:
                        if int(round(kp.co.x)) == f:
                            vals.append((fc.data_path, fc.array_index, kp.co.y, kp.interpolation))
                clip.append(("key", rid[1], f - base, vals))
        _st["clip"] = clip
        self.report({'INFO'}, f"Copied {len(clip)}")
        return {'FINISHED'}


class BH_OT_tl_paste(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_paste"
    bl_label = "Paste Keys / Drawings"
    bl_description = ("Paste the copied keys and drawings at the current frame - into the layer / peg you picked "
                      "(copied from one layer or one peg), else back where they came from")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        clip = _st["clip"]
        if not clip:
            return {'CANCELLED'}
        ob = core.get_character(context)
        base = context.scene.frame_current
        new = set()
        # copied from ONE layer / ONE peg -> paste into the layer / peg picked now (else back where it came from)
        src_layers = {it[1] for it in clip if it[0] == "draw"}
        src_pegs = {it[1] for it in clip if it[0] == "key"}
        to_layer = ob.data.layers.active if len(src_layers) == 1 else None
        pick_peg = next((bpy.data.objects.get(n) for k, n in _st["lsel"] if k == "peg"), None) or core.selected_peg(context, ob)
        to_peg = pick_peg if (len(src_pegs) == 1 and pick_peg is not None) else None
        from . import curvedata as cdata
        for item in clip:
            if item[0] == "draw":
                _k, name, rel, src = item
                S_ = _layer(ob, name)
                L = to_layer or S_
                srcfr = next((fr for fr in S_.frames if fr.frame_number == src), None) if S_ else None
                if L is None or srcfr is None:
                    continue
                dst = base + rel
                if L == S_ and dst == src:
                    continue
                was = L.lock
                L.lock = False
                try:
                    if any(fr.frame_number == dst for fr in L.frames):
                        L.frames.remove(dst)
                    if L == S_:
                        L.frames.copy(src, dst)
                    else:                               # into another layer: its own copy of the drawing
                        cdata.write(L.frames.new(dst).drawing, cdata.read(srcfr.drawing))
                finally:
                    L.lock = was
                new.add((("draw", L.name), dst))
            else:
                _k, name, rel, vals = item
                obj = to_peg or bpy.data.objects.get(name)
                if obj is None:
                    continue
                for path, idx, val, interp in vals:
                    try:
                        obj.keyframe_insert(path, index=idx, frame=base + rel)
                        fc = next((c for c in _fcurves(obj) if c.data_path == path and c.array_index == idx), None)
                        if fc is not None:
                            for kp in fc.keyframe_points:
                                if int(round(kp.co.x)) == base + rel:
                                    kp.co.y = val
                                    kp.interpolation = interp
                            fc.update()
                    except Exception:                   # noqa: BLE001
                        pass
                new.add((("peg" if core.is_peg(obj) else "cam", obj.name), base + rel))
        _st["sel"] = new
        context.scene.frame_set(context.scene.frame_current)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_exposure(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_exposure"
    bl_label = "Exposure"
    bl_description = "+ / −: the selected drawings (or the one on the current frame) show one frame longer / shorter"
    bl_options = {'REGISTER', 'UNDO'}
    step: bpy.props.IntProperty(default=1)

    def execute(self, context):
        ob = core.get_character(context)
        targets = [(rid[1], f) for rid, f in _st["sel"] if rid[0] == "draw"]
        if not targets and ob is not None and ob.data.layers.active is not None:
            L = ob.data.layers.active
            cur = [fr.frame_number for fr in L.frames if fr.frame_number <= context.scene.frame_current]
            if cur:
                targets = [(L.name, max(cur))]
        for name, f in sorted(targets, key=lambda t: -t[1]):
            L = _layer(ob, name)
            if L is not None:
                ripple(L, f, _block_end(L, f) + self.step)
        _redraw(context)
        return {'FINISHED'}


INTERP = [('CONSTANT', "Stepped", "Hold the pose until the next key"), ('LINEAR', "Linear", "Even motion"),
          ('BEZIER', "Ease", "Slow in and out")]


class BH_OT_tl_interp(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_interp"
    bl_label = "Key Interpolation"
    bl_description = "How the selected keys move to the next key"
    bl_options = {'REGISTER', 'UNDO'}
    type: bpy.props.EnumProperty(items=INTERP)

    def execute(self, context):
        from . import envelope
        ob = core.get_character(context)
        keys = set(_st["sel"])
        for row in _st.get("rows", []):                  # a Master / folder key = every key under it
            if row["kind"] in SUMMARY:
                for rid, f in list(keys):
                    if rid == row["id"]:
                        keys |= set(row.get("summary", {}).get(f, ()))
        for rid, f in keys:
            if rid[0] in SUMMARY:
                continue
            if rid[0] == "draw":                         # a deformer's key: its cache curve's keys
                e = next((x for x in envelope.envelopes(ob) if envelope.layer_of(ob, x) is not None
                          and envelope.layer_of(ob, x).name == rid[1]), None) if ob else None
                ad = e.data.animation_data if e is not None else None
                fcs = core.anim_fcurves(e.data) if (ad and ad.action) else []
            else:
                obj = bpy.data.objects.get(rid[1])
                fcs = _fcurves(obj) if obj else []
            for fc in fcs:
                if fc.data_path == '["bh_slot"]':
                    continue                             # (switch keys stay stepped)
                for kp in fc.keyframe_points:
                    if int(round(kp.co.x)) == f:
                        kp.interpolation = self.type
                fc.update()
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_interp_all(bpy.types.Operator):
    bl_idname = "bh.tl_interp_all"
    bl_label = "All Keys"
    bl_description = "New keys use this, and every key of the character (pegs) and the camera changes to it"
    bl_options = {'REGISTER', 'UNDO'}
    type: bpy.props.EnumProperty(items=INTERP)

    def execute(self, context):
        context.preferences.edit.keyframe_new_interpolation_type = self.type
        ob = core.get_character(context)
        objs = (core.all_pegs(ob) if ob else []) + ([context.scene.camera] if context.scene.camera else [])
        for obj in objs:
            for fc in _fcurves(obj):
                for kp in fc.keyframe_points:
                    kp.interpolation = self.type
                fc.update()
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_onion_marker(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_onion_marker"
    bl_label = "Onion Marker"
    bl_description = "Mark the selected drawings for onion skin (Onion: Marked shows only these)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        for rid, f in _st["sel"]:
            L = _layer(ob, rid[1]) if rid[0] == "draw" else None
            fr = next((x for x in L.frames if x.frame_number == f), None) if L else None
            if fr is not None:
                fr.select = not fr.select
        _redraw(context)
        return {'FINISHED'}


def _clip_items(lay):
    lay.operator("bh.tl_copy", text="Copy  (Ctrl+C)")
    lay.operator("bh.tl_paste", text="Paste  (Ctrl+V)")
    lay.operator("bh.tl_delete", text="Delete  (X)")


class BH_MT_tl_draws(bpy.types.Menu):
    """right click on a drawing: its exposure, onion marker"""
    bl_idname = "BH_MT_tl_draws"
    bl_label = "Drawings"

    def draw(self, context):
        lay = self.layout
        lay.operator("bh.tl_exposure", text="Longer  (+)").step = 1
        lay.operator("bh.tl_exposure", text="Shorter  (−)").step = -1
        lay.operator("bh.tl_onion_marker", text="Onion Marker")
        lay.separator()
        lay.operator("bh.tl_hold", text="Set as Hold…")
        lay.operator("bh.tl_loop", text="Set as Loop…")
        lay.operator("bh.tl_reverse", text="Reverse")
        op = lay.operator("bh.tl_loop", text="Ping-pong")
        op.pingpong, op.repeat, op.direct, op.bounce = True, 1, True, True
        lay.operator("bh.insert_blank", text="Insert Blank  (Backspace)")
        lay.operator("bh.split_here", text="Split Here  (K)")
        lay.operator("bh.tl_independent", text="Make Independent")
        lay.separator()
        _clip_items(lay)


class BH_MT_tl_keys(bpy.types.Menu):
    """right click on a peg / camera key: how it moves to the next key"""
    bl_idname = "BH_MT_tl_keys"
    bl_label = "Keys"

    def draw(self, context):
        lay = self.layout
        for k, label, _d in INTERP:
            lay.operator("bh.tl_interp", text=label).type = k
        lay.separator()
        _clip_items(lay)


class BH_OT_tl_context(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_context"
    bl_label = "Timeline Menu"

    def invoke(self, context, event):
        region = context.region
        _i, row = row_at(region, event.mouse_region_y)
        on_drawing = False
        if row is not None:
            kind, f = _hit_key(region, row, event.mouse_region_x)
            if kind is not None and (row["id"], f) not in _st["sel"]:
                _st["sel"] = {(row["id"], f)}
            on_drawing = row["kind"] == "draw"
        elif _st["sel"]:
            on_drawing = all(rid[0] == "draw" for rid, _f in _st["sel"])
        bpy.ops.wm.call_menu(name="BH_MT_tl_draws" if on_drawing else "BH_MT_tl_keys")
        return {'FINISHED'}


# ---------------------------------------------------------------- operators: the names column
def _selected_layers(ob):
    names = [rid[1] for rid in _st["lsel"] if rid[0] == "draw"]
    if not names and ob.data.layers.active is not None:
        names = [ob.data.layers.active.name]
    return [ob.data.layers[n] for n in names if n in ob.data.layers]


def picked_nodes(ob):
    """the layers / folders picked in the timeline's names column (while that pick is current - a part picked
    on the canvas afterwards makes it stale), else just the active layer. Top of the stack first."""
    gp = ob.data
    act = gp.layers.active
    out = []
    if act is None or _st.get("lsel_act") == act.name:
        for k, n in _st.get("lsel", ()):
            x = gp.layers.get(n) if k == "draw" else gp.layer_groups.get(n) if k == "folder" else None
            if x is not None and x not in out:
                out.append(x)
    if not out and act is not None:
        out = [act]
    # drop items inside a picked folder (the folder carries them); order: top of the stack first
    fold = {x.name for x in out if _is_group(x)}

    def inside_picked(x):
        g = x.parent_group
        while g is not None:
            if g.name in fold:
                return True
            g = g.parent_group
        return False
    out = [x for x in out if not inside_picked(x)]
    order = {}
    for i, L in enumerate(gp.layers):                    # (bottom first) a folder ranks by its top layer
        order[("L", L.name)] = i
        g = L.parent_group
        while g is not None:
            order[("G", g.name)] = max(order.get(("G", g.name), -1), i)
            g = g.parent_group
    return sorted(out, key=lambda x: -order.get(("G" if _is_group(x) else "L", x.name), -1))


def _siblings(gp, parent):
    return list(parent.children) if parent is not None else list(gp.root_nodes)


def _is_group(node):
    return isinstance(node, bpy.types.GreasePencilLayerGroup)


def _inside(node, group):
    """node is `group` itself or somewhere inside it"""
    p = node
    while p is not None:
        if p == group:
            return True
        p = p.parent_group
    return False


def place_below(gp, L, T):
    place_above(gp, L, T, below=True)


def place_above(gp, L, T, below=False):
    """move layer or folder L to sit right above (below) node T (in T's folder)"""
    if L == T or (_is_group(L) and _inside(T, L)):
        return                                          # (a folder can't go inside itself)
    api = gp.layer_groups if _is_group(L) else gp.layers
    tp = T.parent_group
    if L.parent_group != tp:
        try:
            api.move_to_layer_group(L, tp)
        except Exception:                               # noqa: BLE001
            return
    for _ in range(400):
        sib = _siblings(gp, tp)
        try:
            i, j = sib.index(L), sib.index(T)
        except ValueError:
            return
        want = j - 1 if below else j + 1
        if i == want:
            return
        api.move(L, 'UP' if i < want else 'DOWN')


class BH_OT_tl_channel(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_channel"
    bl_label = "Timeline Row"
    bl_description = "Harmony timeline names: pick · Shift range · Ctrl add · drag = move into a folder"
    bl_options = {'UNDO'}

    def invoke(self, context, event):
        region = context.region
        mx, my = event.mouse_region_x, event.mouse_region_y
        if my >= _top(region):
            return {'FINISHED'}                         # Blender's search box sits there: hidden, not used
        i, row = row_at(region, my)
        if row is None:
            _st["lsel"] = set()
            _redraw(context)
            return {'FINISHED'}
        ui, w = _ui(), region.width
        ref = row["ref"]
        ob = core.get_character(context)
        if row["kind"] in ("draw", "folder") and mx >= w - 48 * ui:
            if mx >= w - 24 * ui:
                ref.lock = not ref.lock
            else:
                ref.hide = not ref.hide
            _redraw(context)
            return {'FINISHED'}
        x_name = (8 + row["depth"] * 10) * ui + 14 * ui
        ox0, ox1 = _opacity_span(region, x_name)
        y_row = _top(region) - (i - _st["scroll"] + 1) * _row_h()
        if row["kind"] == "draw" and my <= y_row + 7 * ui and ox0 <= mx <= ox1:     # the bottom strip = opacity
            # (only a DRAG along it changes opacity: a press here was the first click of a double-click
            # rename and set the opacity to ~50%)
            _st["drag"] = {"opacity": ref.name, "x0": ox0, "x1": ox1, "mx0": mx, "moved": False}
            context.window_manager.modal_handler_add(self)
            _redraw(context)
            return {'RUNNING_MODAL'}
        ms_shown = row["kind"] == "draw" and not row.get("reference") and (row["id"] in _st["lsel"] or ref == ob.data.layers.active
                                              or row.get("muted") or row.get("solo"))
        if ms_shown and w - 90 * ui <= mx < w - 48 * ui:
            (toggle_mute if mx < w - 70 * ui else toggle_solo)(ob, ref)
            _redraw(context)
            return {'FINISHED'}
        if row["kind"] == "folder" and mx < (22 + row["depth"] * 10) * ui:
            ref.is_expanded = not ref.is_expanded
            _redraw(context)
            return {'FINISHED'}
        if row["kind"] == "peg" and mx < (22 + row["depth"] * 10) * ui:
            fold = set(ob.data.get("bh_peg_fold", []))
            fold ^= {ref.name}
            ob.data["bh_peg_fold"] = sorted(fold)
            _redraw(context)
            return {'FINISHED'}
        rid = row["id"]
        if row["kind"] == "master":                     # the Master row: nothing to pick or move
            _st["lsel"] = set()
            _redraw(context)
            return {'FINISHED'}
        if row.get("deformer"):                         # an Envelope row: shows its keys, isn't moved here
            _st["lsel"] = {rid}
            _redraw(context)
            return {'FINISHED'}
        was_selected = rid in _st["lsel"]
        if event.ctrl:
            _st["lsel"] ^= {rid}
        elif event.shift and _st["anchor"] is not None:
            ids = [r["id"] for r in _st["rows"]]
            if _st["anchor"] in ids:
                a, b = sorted((ids.index(_st["anchor"]), i))
                _st["lsel"] = set(ids[a:b + 1])
        else:
            if rid not in _st["lsel"]:
                _st["lsel"] = {rid}
            _st["anchor"] = rid
        if row["kind"] == "draw":
            _pick_layer(context, ob, ref)
        elif row["kind"] == "folder" and not (event.ctrl or event.shift) and context.mode == 'OBJECT':
            from .tool import tool_active                # (alpha) Animate: a folder row = the whole folder
            if tool_active(context):
                try:
                    from .ops import folder_top_peg, select_peg
                    P_ = folder_top_peg(context, ob, ref.name)
                    if P_ is not None:
                        select_peg(context, ob, P_)
                except Exception as ex:                  # noqa: BLE001
                    print("Blender Harmony: pick folder:", ex)
        elif row["kind"] == "peg" and row.get("layer") is not None:
            _pick_layer(context, ob, row["layer"])
        act = ob.data.layers.active
        _st["lsel_act"] = act.name if act else None      # (a part picked on the canvas later = stale pick)
        if event.ctrl or event.shift:                    # several peg rows picked: they move together
            pegs_l = [bpy.data.objects.get(n) for k, n in _st["lsel"] if k == "peg"]
            pegs_l = [p for p in pegs_l if core.is_peg(p)]
            if len(pegs_l) > 1:
                main = core.selected_peg(context, ob)
                core.set_extra_pegs(context, [p for p in pegs_l if p != main])
        # a plain drag always MOVES (the picked rows, or this one); Shift + drag selects along
        move = not event.shift and not event.ctrl
        if move and not was_selected:
            _st["lsel"] = {rid}
        _st["drag"] = {"reorder": move, "paint": event.shift, "y0": my, "start": i, "target": None}
        context.window_manager.modal_handler_add(self)
        _redraw(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        region = context.region
        d = _st["drag"]
        if d is None:
            return {'CANCELLED'}
        if d.get("opacity"):
            ob = core.get_character(context)
            Lr = ob.data.layers.get(d["opacity"]) if ob else None
            if event.type == 'MOUSEMOVE' and Lr is not None:
                if not d.get("moved") and abs(event.mouse_region_x - d.get("mx0", 0)) < 4 * _ui():
                    return {'RUNNING_MODAL'}
                d["moved"] = True
                Lr.opacity = max(0.0, min(1.0, (event.mouse_region_x - d["x0"]) / (d["x1"] - d["x0"])))
                _redraw(context)
                return {'RUNNING_MODAL'}
            if event.type in {'LEFTMOUSE', 'ESC', 'RIGHTMOUSE'} and event.value in {'RELEASE', 'PRESS'}:
                moved = d.get("moved")
                _st["drag"] = None
                _redraw(context)
                return {'FINISHED'} if moved else {'CANCELLED'}
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            i, row = row_at(region, event.mouse_region_y)
            if d.get("paint") and row is not None:
                _st["lsel"].add(row["id"])
            elif d["reorder"] and abs(event.mouse_region_y - d["y0"]) > 6 * _ui():
                d["target"] = i
                d["zone"] = _zone(region, i, row, event.mouse_region_y)
            _redraw(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if d["reorder"] and d["target"] is not None and d["target"] != d["start"]:
                self._drop(context, d["target"], d.get("zone", "on"))
            if d["reorder"] and d["target"] is None and not event.ctrl and not event.shift:
                _i, row = row_at(region, event.mouse_region_y)
                if row is not None:
                    _st["lsel"] = {row["id"]}           # a plain click on a selected row: just that one
            _st["drag"] = None
            _redraw(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            _st["drag"] = None
            _redraw(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _drop(self, context, target, zone="on"):
        ob = core.get_character(context)
        rows = _st["rows"]
        if not (0 <= target < len(rows)):
            return
        trow = rows[target]
        gp = ob.data
        groups = [gp.layer_groups[n] for k, n in _st["lsel"] if k == "folder" and gp.layer_groups.get(n)]
        layers = [L for L in _selected_layers(ob) if not any(_inside(L, g) for g in groups)]
        if zone in ("above", "below"):                   # (12-03: between rows - out of / under folders and pegs)
            T = trow["ref"]
            if trow["kind"] == "peg":                    # above a peg = above the first part under it
                T = next((r["ref"] for r in rows[target + 1:] if r["kind"] == "draw"), None)
                zone = "above"
            elif trow["kind"] not in ("draw", "folder"):
                T = trow.get("layer")
            if T is None:
                return
            for X in (layers + groups) if zone == "above" else reversed(layers + groups):
                (place_above if zone == "above" else place_below)(gp, X, T)
            return
        if trow["kind"] == "peg":
            target = trow["ref"]
            pegs = [bpy.data.objects[n] for k, n in _st["lsel"] if k == "peg" and bpy.data.objects.get(n)]
            done = 0
            for L in layers:
                own = core.layer_peg(L)
                if own == target:
                    continue
                if own is None:
                    core.attach_layer_to_peg(context, ob, L, target)    # a loose drawing: on the peg
                    done += 1
                elif own not in pegs:
                    pegs.append(own)                    # its own peg hangs under the target (keeps its keys)
            for P in pegs:
                if P != target and P.parent != target and core.set_peg_parent(context, P, target):
                    done += 1
            if done and trow.get("open") is False:
                fold = set(ob.data.get("bh_peg_fold", []))
                fold.discard(target.name)
                ob.data["bh_peg_fold"] = sorted(fold)
            return
        if trow["kind"] == "folder":
            for L in layers:
                try:
                    gp.layers.move_to_layer_group(L, trow["ref"])
                except Exception as e:                  # noqa: BLE001
                    print("Blender Harmony: into folder:", e)
            for g in groups:                             # folders into a folder (never into themselves)
                if not _inside(trow["ref"], g):
                    gp.layer_groups.move_to_layer_group(g, trow["ref"])
            trow["ref"].is_expanded = True
        else:
            T = trow["ref"] if trow["kind"] == "draw" else trow.get("layer")
            if T is None:
                return
            for X in layers + groups:
                place_above(gp, X, T)


def toggle_mute(ob, L):
    gp = ob.data
    muted = list(gp.get("bh_muted", []))
    prev = dict(gp.get("bh_mute_prev", {}))
    if L.name in muted:
        muted.remove(L.name)
        L.viewlayer_render = prev.pop(L.name, "")
    else:
        muted.append(L.name)
        prev[L.name] = L.viewlayer_render
        L.viewlayer_render = MUTE_VL
    gp["bh_muted"] = muted
    gp["bh_mute_prev"] = prev


def toggle_solo(ob, L):
    """show only this layer (the others hide); again = everything as it was"""
    gp = ob.data
    cur = gp.get("bh_solo", "")
    if cur:
        prev = dict(gp.get("bh_solo_prev", {}))
        for X in gp.layers:
            if X.name in prev:
                X.hide = bool(prev[X.name])
        gp["bh_solo"] = ""
        if cur == L.name:
            return
    gp["bh_solo_prev"] = {X.name: int(X.hide) for X in gp.layers}
    aux = core.aux_layer_names(ob)
    for X in gp.layers:
        if X.name not in aux:
            X.hide = X != L
    gp["bh_solo"] = L.name


class BH_OT_tl_rename(bpy.types.Operator):
    bl_idname = "bh.tl_rename"
    bl_label = "Rename"
    bl_description = "Rename this layer or folder (masks, its Lines twin, deformers and nodes follow)"
    bl_options = {'REGISTER', 'UNDO'}
    # SKIP_SAVE: Blender remembers an operator's last values - the 2nd rename used to rename the 1st layer again
    kind: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    old: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    new_name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        row = None
        if context.region is not None and context.region.type == 'CHANNELS':
            _i, row = row_at(context.region, event.mouse_region_y)
        if row is None or row["kind"] not in ("draw", "folder"):          # (from the menu: the picked row)
            ob = core.get_character(context)
            pick = next((rid for rid in _st["lsel"] if rid[0] in ("draw", "folder")), None)
            if pick is None and ob is not None and ob.data.layers.active is not None:
                pick = ("draw", ob.data.layers.active.name)
            if pick is None:
                return {'CANCELLED'}
            self.kind, self.old = pick
        else:
            self.kind, self.old = row["kind"], row["ref"].name
        self.new_name = self.old
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        ob = core.get_character(context)
        new = self.new_name.strip()
        if ob is None or not new or not self.old:
            return {'CANCELLED'}
        if self.kind == "draw":
            L = ob.data.layers.get(self.old)
            if L is None:
                return {'CANCELLED'}
            from .masks import rename_layer
            got = rename_layer(ob, L, new)                   # masks, Lines twin, deformers, nodes follow
        else:
            g = ob.data.layer_groups.get(self.old)
            if g is None:
                return {'CANCELLED'}
            g.name = new
            got = g.name
        _st["lsel"] = {(self.kind, got)}
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_layer_props(bpy.types.Operator):
    bl_idname = "bh.tl_layer_props"
    bl_label = "Layer Properties"
    bl_description = "Blend mode, opacity, tint, lights, onion skin and render of this layer"
    bl_options = {'REGISTER', 'UNDO'}
    layer: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        name = next((n for k, n in _st["lsel"] if k == "draw"), None)
        if name is None and ob.data.layers.active is not None:
            name = ob.data.layers.active.name
        if name is None or ob.data.layers.get(name) is None:
            return {'CANCELLED'}
        self.layer = name
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        ob = core.get_character(context)
        L = ob.data.layers.get(self.layer) if ob else None
        if L is None:
            return
        from . import reference
        if L.name in reference.ref_layer_names(ob):
            reference.draw_props(self.layout, context, ob, L)
            return
        col = self.layout.column()
        col.label(text=f"Layer · {L.name}", icon='OUTLINER_DATA_GP_LAYER')
        col.prop(L, "blend_mode", text="Blend")
        col.prop(L, "opacity", text="Opacity", slider=True)
        r = col.row(align=True)
        r.prop(L, "tint_color", text="Tint")
        r.prop(L, "tint_factor", text="", slider=True)
        col.prop(L, "radius_offset", text="Line thickness ±")
        col.separator()
        r = col.row(align=True)
        r.prop(L, "use_lights", text="Lit", toggle=True)
        r.prop(L, "use_onion_skinning", text="Onion skin", toggle=True)
        r.prop(L, "use_masks", text="Masks", toggle=True)

    def execute(self, context):
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_group(bpy.types.Operator):
    bl_idname = "bh.tl_group"
    bl_label = "Folder from Selection"
    bl_description = "Put the selected layers in a new folder (Ctrl+G)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return core.get_character(context) is not None

    def execute(self, context):
        ob = core.get_character(context)
        gp = ob.data
        layers = _selected_layers(ob)
        if not layers:
            return {'CANCELLED'}
        n = 1
        while gp.layer_groups.get(f"Folder {n}") is not None:
            n += 1
        parent = layers[0].parent_group
        try:
            grp = gp.layer_groups.new(f"Folder {n}", parent_group=parent) if parent else gp.layer_groups.new(f"Folder {n}")
        except TypeError:
            grp = gp.layer_groups.new(f"Folder {n}")
        grp.is_expanded = True
        for L in layers:
            gp.layers.move_to_layer_group(L, grp)
        _st["lsel"] = {("folder", grp.name)}
        _redraw(context)
        return {'FINISHED'}


LAYER_ACTIONS = [('DUPLICATE', "Duplicate", "Copy the selected layers (with their pegs)"),
                 ('DELETE', "Delete", "Delete the selected layers"),
                 ('UNGROUP', "Move out of Folder", "Take the selected layers out of their folder"),
                 ('MUTE', "Mute", "Leave the selected layers out of the render (still shown while you work)"),
                 ('SOLO', "Solo", "Show only this layer (again: everything back)")]


class BH_OT_tl_layer_op(bpy.types.Operator):
    bl_idname = "bh.tl_layer_op"
    bl_label = "Layer"
    bl_options = {'REGISTER', 'UNDO'}
    action: bpy.props.EnumProperty(items=LAYER_ACTIONS)

    @classmethod
    def description(cls, context, props):
        return {k: d for k, _l, d in LAYER_ACTIONS}.get(props.action, "")

    @classmethod
    def poll(cls, context):
        return core.get_character(context) is not None

    def execute(self, context):
        ob = core.get_character(context)
        gp = ob.data
        layers = _selected_layers(ob)
        if self.action == 'DUPLICATE':
            from .ops import duplicate_part
            for L in layers:
                duplicate_part(context, ob, L)
        elif self.action == 'DELETE':
            for L in layers:
                gp.layers.remove(L)
            _st["lsel"] = set()
        elif self.action == 'UNGROUP':
            for L in layers:
                g = L.parent_group
                if g is not None:
                    try:
                        gp.layers.move_to_layer_group(L, g.parent_group)
                    except Exception:                   # noqa: BLE001
                        pass
        elif self.action == 'MUTE':
            for L in layers:
                toggle_mute(ob, L)
        elif self.action == 'SOLO' and layers:
            toggle_solo(ob, layers[0])
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_delete_layers(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_delete_layers"
    bl_label = "Delete Layers"
    bl_description = "Delete every selected layer"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        gp = ob.data
        groups = [gp.layer_groups[n] for k, n in _st["lsel"] if k == "folder" and gp.layer_groups.get(n)]
        if groups:                                      # a picked folder goes with everything in it
            layers = [gp.layers[n] for k, n in _st["lsel"] if k == "draw" and n in gp.layers]
            for g in groups:
                for L in list(gp.layers):
                    if _inside(L, g) and L not in layers:
                        layers.append(L)
        else:
            layers = _selected_layers(ob)
        for L in layers:
            gp.layers.remove(L)
        for g in sorted(groups, key=lambda g: -len(g.name)):
            try:
                if gp.layer_groups.get(g.name) is not None:
                    gp.layer_groups.remove(g, keep_children=False)
            except (TypeError, RuntimeError, ReferenceError):
                try:
                    gp.layer_groups.remove(g)
                except (RuntimeError, ReferenceError):
                    pass
        _st["lsel"] = set()
        _refresh_rows(context)
        _redraw(context)
        return {'FINISHED'}


def nest_new_layer(context, ob, L, act=None):
    """a new layer goes where you stand: a picked folder -> inside it; a picked peg -> on that peg (like a
    folder); a part on a peg -> its own child peg under that peg (it already sits in the part's folder).
    -> the new peg made, if any"""
    gp = ob.data
    stale = act is not None and _st.get("lsel_act") != act.name
    picked = set() if stale else {k for k, _n in _st["lsel"]}
    if act is not None and "folder" not in picked and "peg" not in picked:
        act_peg = core.layer_peg(act)
        _st["lsel"] = {("draw", L.name)}
        if act_peg is not None and core.layer_peg(L) is None:
            core.attach_layer_to_peg(context, ob, L, act_peg)      # nested on that peg, no peg of its own
        return None
    for kind, name in _st["lsel"]:
        if kind == "folder" and gp.layer_groups.get(name) is not None:
            try:
                gp.layers.move_to_layer_group(L, gp.layer_groups[name])
                gp.layer_groups[name].is_expanded = True
            except Exception as e:                      # noqa: BLE001
                print("Blender Harmony: new layer in folder:", e)
            break
        if kind == "peg" and bpy.data.objects.get(name) is not None:
            peg = bpy.data.objects[name]
            act = next((X for X in gp.layers if core.layer_peg(X) == peg), None)
            if act is not None and act.parent_group is not None and L.parent_group != act.parent_group:
                try:
                    gp.layers.move_to_layer_group(L, act.parent_group)
                except Exception:                       # noqa: BLE001
                    pass
            core.attach_layer_to_peg(context, ob, L, peg)
            break
    _st["lsel"] = {("draw", L.name)}
    return None


class BH_OT_tl_tag(bpy.types.Operator):
    bl_idname = "bh.tl_tag"
    bl_label = "Colour Tag"
    bl_description = "A colour for the selected layers / folders, to find them at a glance"
    bl_options = {'REGISTER', 'UNDO'}
    tag: bpy.props.StringProperty()

    def execute(self, context):
        ob = core.get_character(context)
        gp = ob.data
        tagged = _tagged(gp)
        for kind, name in (_st["lsel"] or {("draw", gp.layers.active.name)}):
            if kind == "folder" and gp.layer_groups.get(name):
                gp.layer_groups[name].color_tag = self.tag
            elif kind == "draw" and name in gp.layers:
                L = gp.layers[name]
                if self.tag == 'NONE':
                    tagged.discard(name)
                else:
                    L.channel_color = TAGS[self.tag]
                    tagged.add(name)
        gp["bh_tagged"] = sorted(tagged)
        _redraw(context)
        return {'FINISHED'}


class BH_MT_tl_tags(bpy.types.Menu):
    bl_idname = "BH_MT_tl_tags"
    bl_label = "Colour Tag"

    def draw(self, context):
        self.layout.operator("bh.tl_tag", text="None", icon='X').tag = 'NONE'
        for i in range(1, 9):
            self.layout.operator("bh.tl_tag", text=f"Colour {i}", icon=f'COLORSET_{i:02d}_VEC').tag = f'COLOR{i}'


class BH_MT_tl_layers(bpy.types.Menu):
    bl_idname = "BH_MT_tl_layers"
    bl_label = "Layers"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'INVOKE_DEFAULT'
        lay.operator("bh.tl_rename", text="Rename…  (double click)")
        lay.operator("bh.tl_layer_props", text="Properties…  (blend mode, tint…)")
        lay.operator_context = 'EXEC_DEFAULT'
        lay.operator("bh.tl_layer_op", text="Duplicate").action = 'DUPLICATE'
        lay.operator("bh.tl_layer_op", text="Delete").action = 'DELETE'
        lay.separator()
        lay.operator("bh.tl_group", text="Folder from Selection  (Ctrl+G)")
        lay.operator("bh.tl_layer_op", text="Move out of Folder").action = 'UNGROUP'
        lay.separator()
        lay.menu("BH_MT_tl_tags")
        lay.operator("bh.tl_layer_op", text="Mute (not rendered)").action = 'MUTE'
        lay.operator("bh.tl_layer_op", text="Solo").action = 'SOLO'


class BH_OT_tl_channel_menu(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_channel_menu"
    bl_label = "Layer Menu"

    def invoke(self, context, event):
        _i, row = row_at(context.region, event.mouse_region_y)
        if row is not None and row["id"] not in _st["lsel"]:
            _st["lsel"] = {row["id"]}
        if row is not None and row["kind"] in ("draw", "folder"):
            bpy.ops.wm.call_menu(name="BH_MT_tl_layers")
        return {'FINISHED'}


class BH_PT_onion(bpy.types.Panel):
    bl_idname = "BH_PT_onion"
    bl_label = "Onion"
    bl_space_type = 'DOPESHEET_EDITOR'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 12

    def draw(self, context):
        lay = self.layout
        sc = context.scene
        lay.prop(sc, "bh_onion_mode", expand=True)
        ob = core.get_character(context)
        if ob is not None and sc.bh_onion_mode == 'KEYS':
            r = lay.row(align=True)
            r.prop(ob.data, "ghost_before_range", text="Before")
            r.prop(ob.data, "ghost_after_range", text="After")
        elif sc.bh_onion_mode == 'MARKED':
            lay.label(text="Right click a drawing → Onion Marker", icon='INFO')
        if ob is not None:
            lay.prop(ob.data, "onion_factor", text="Strength", slider=True)


class BH_MT_tl_interp(bpy.types.Menu):
    bl_idname = "BH_MT_tl_interp"
    bl_label = "Keys"

    def draw(self, context):
        lay = self.layout
        lay.label(text="New keys and every key:")
        for k, label, _d in INTERP:
            lay.operator("bh.tl_interp_all", text=label, icon='IPO_CONSTANT' if k == 'CONSTANT' else
                         ('IPO_LINEAR' if k == 'LINEAR' else 'IPO_EASE_IN_OUT')).type = k


class BH_OT_tl_scroll(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_scroll"
    bl_label = "Timeline Scroll"
    bl_description = "Wheel: scroll the rows · Ctrl: zoom the frames · Shift: slide along the frames"
    step: bpy.props.IntProperty(default=1)

    def invoke(self, context, event):
        win = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if event.ctrl or event.shift:
            if win is None:
                return {'CANCELLED'}
            with context.temp_override(region=win):
                if event.ctrl:
                    bpy.ops.view2d.zoom_in() if self.step < 0 else bpy.ops.view2d.zoom_out()
                else:
                    bpy.ops.view2d.scroll_left() if self.step < 0 else bpy.ops.view2d.scroll_right()
            return {'FINISHED'}
        _st["scroll"] += self.step
        if win is not None:
            _clamp_scroll(win)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_home(_TL, bpy.types.Operator):
    bl_idname = "bh.tl_home"
    bl_label = "Fit the Timeline"
    bl_description = "Show all frames of the scene (Home)"

    def execute(self, context):
        win = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if win is not None:
            with context.temp_override(region=win):
                try:
                    bpy.ops.action.view_all()
                except Exception:                       # noqa: BLE001
                    pass
        _st["scroll"] = 0
        _redraw(context)
        return {'FINISHED'}


# ---------------------------------------------------------------- frame menu: Hold, Loop, Reverse, Independent
def _loops_of(L):
    """loop records of a layer (start, end of the repeats, n, ping-pong) - for the bracket"""
    try:
        gp = L.id_data
        return [lp for lp in json.loads(gp.get("bh_loops", "[]")) if lp.get("layer") == L.name]
    except (ValueError, AttributeError, ReferenceError):
        return []


def _add_loop(L, rec):
    gp = L.id_data
    try:
        lst = json.loads(gp.get("bh_loops", "[]"))
    except ValueError:
        lst = []
    lst = [x for x in lst if not (x.get("layer") == L.name and x["start"] <= rec["end"] and rec["start"] <= x["end"])]
    lst.append(rec)
    gp["bh_loops"] = json.dumps(lst)


def _sel_by_layer(ob):
    """{layer: sorted selected drawing starts}"""
    out = {}
    for rid, f in _st["sel"]:
        if rid[0] == "draw":
            L = _layer(ob, rid[1])
            if L is not None and any(x.frame_number == f for x in L.frames):
                out.setdefault(L, []).append(f)
    return {L: sorted(v) for L, v in out.items()}


def _nonempty(L, n):
    fr = next((x for x in L.frames if x.frame_number == n), None)
    return fr is not None and fr.drawing is not None and len(fr.drawing.curve_offsets) > 1


def _is_last(L, f):
    """no drawing (with content) after frame f"""
    return not any(x.frame_number > f and _nonempty(L, x.frame_number) for x in L.frames)


def _unlocked(L):
    class _U:
        def __enter__(self):
            self.was = L.lock
            L.lock = False

        def __exit__(self, *a):
            L.lock = self.was
    return _U()


class BH_OT_tl_hold(bpy.types.Operator):
    bl_idname = "bh.tl_hold"
    bl_label = "Hold"
    bl_description = "Each selected drawing lasts this many frames (the drawings after it move along)"
    bl_options = {'REGISTER', 'UNDO'}

    frames: bpy.props.IntProperty(name="Frames", default=2, min=1, max=10000)
    forever: bpy.props.BoolProperty(name="Forever", default=False,
                                    description="Hold to the end of the scene (only on the layer's last drawing)")

    @classmethod
    def poll(cls, context):
        return any(rid[0] == "draw" for rid, _f in _st["sel"])

    def _can_forever(self, context):
        ob = core.get_character(context)
        sel = _sel_by_layer(ob) if ob else {}
        return bool(sel) and all(len(v) == 1 and _is_last(L, v[0]) for L, v in sel.items())

    def invoke(self, context, event):
        self.forever = self._can_forever(context)       # (the last drawing holds forever by default)
        return context.window_manager.invoke_props_dialog(self, width=240, title="Hold")

    def draw(self, context):
        col = self.layout.column()
        r = col.row()
        r.label(text="Frames")
        r.prop(self, "frames", text="")
        sub = col.row()
        sub.enabled = self._can_forever(context)
        sub.prop(self, "forever", text="Forever", toggle=True)
        if not sub.enabled:
            col.label(text="Forever: only on the last drawing", icon='INFO')

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        forever = self.forever and self._can_forever(context)
        for L, starts in _sel_by_layer(ob).items():
            with _unlocked(L):
                for s0 in reversed(starts):             # last first: earlier ones keep their place
                    if forever:
                        for x in [x.frame_number for x in L.frames if x.frame_number > s0]:
                            L.frames.remove(x)          # (its end marks): it holds to the end
                    else:
                        ripple(L, s0, s0 + self.frames - 1)
        ob.data.update_tag()
        _refresh_rows(context)
        _redraw(context)
        return {'FINISHED'}


def loop_layer(L, starts, repeat, pingpong=False, linked=True, forever=False, end_frame=250, bounce=False):
    """repeat the run of drawings from starts[0] to the end of starts[-1]'s exposure -> (cycle length, added)"""
    frames = sorted(x.frame_number for x in L.frames)
    s0 = starts[0]
    after = [f for f in frames if f > starts[-1]]
    if after:
        E = after[0] - 1
    else:                                               # the last drawing holds forever: give it one beat
        E = starts[-1] + (starts[-1] - starts[-2] if len(starts) > 1 else 1) - 1
    seq = []                                            # (source frame, duration) of one forward pass
    run = [f for f in frames if s0 <= f <= E]
    for i, f in enumerate(run):
        nxt = run[i + 1] if i + 1 < len(run) else E + 1
        seq.append((f, nxt - f))
    back = list(reversed(seq[1:-1])) if pingpong else []
    unit = seq + back
    if bounce:                                          # one bounce that comes back to the start: 1 2 3 4 3 2 1
        tail = list(reversed(seq[:-1]))
    elif pingpong:
        tail = back + (seq + back) * max(0, repeat - 1)
    else:
        tail = seq * repeat
    if forever:
        ulen = max(1, sum(d for _f, d in unit))
        tail = list(back)
        while E + 1 + sum(d for _f, d in tail) <= end_frame:
            tail += seq + back if pingpong else seq
    A = sum(d for _f, d in tail)
    if A <= 0:
        return 0, 0
    with _unlocked(L):
        later = [f for f in frames if f > E]
        if forever:
            for f in later:
                L.frames.remove(f)
        else:
            for f in sorted(later, reverse=True):       # make room: the drawings after it move along
                L.frames.move(f, f + A)
        pos = E + 1
        for src, d in tail:
            if forever and pos > end_frame:
                break
            if not any(x.frame_number == pos for x in L.frames):
                L.frames.copy(src, pos, instance_drawing=linked)
            pos += d
    return sum(d for _f, d in seq), A


def reloop(L, rec, n):
    """a loop gets n repeats: its repeats are taken out (the drawings after it move back) and made again"""
    if not rec.get("src") or not rec.get("cycle") or rec.get("pp"):
        return False
    A_old = rec["end"] - rec["start"] + 1
    with _unlocked(L):
        for f in [x.frame_number for x in L.frames if rec["start"] <= x.frame_number <= rec["end"]]:
            L.frames.remove(f)
        for f in sorted(x.frame_number for x in L.frames if x.frame_number > rec["end"]):
            L.frames.move(f, f - A_old)
    c, A = loop_layer(L, rec["src"], n, False, rec.get("linked", True))
    rec2 = dict(rec, end=rec["start"] + A - 1, n=n)
    _add_loop(L, rec2)
    return True


def _retime(L, snap, anchor, old_end, new_end):
    """stretch the timing of the drawings from anchor..old_end to end at new_end; the later ones move along"""
    k = (new_end - anchor + 1) / max(1, (old_end - anchor + 1))
    inner = [f for f in snap if anchor <= f <= old_end]
    later = [f for f in snap if f > old_end]
    target = {}
    last = anchor - 1
    for f in inner:
        t = anchor + int(round((f - anchor) * k))
        t = max(t, last + 1)
        target[f] = t
        last = t
    shift = new_end - old_end
    for f in later:
        target[f] = max(f + shift, last + 1)
        last = target[f]
    return target


def _apply_targets(L, cur, target):
    """frames at cur[f] go to target[f] (through a far place, so they never land on each other)"""
    with _unlocked(L):
        for f, at in cur.items():
            L.frames.move(at, 100000 + f)
        for f in cur:
            L.frames.move(100000 + f, target[f])


def loop_keys(obj, keys, cycle, repeat):
    """peg keys at `keys` copied `repeat` times, `cycle` frames apart"""
    for fc in core.anim_fcurves(obj):
        pts = [kp for kp in fc.keyframe_points if int(round(kp.co.x)) in keys]
        src = [(kp.co.x, kp.co.y, kp.interpolation) for kp in pts]
        for r in range(1, repeat + 1):
            for x, y, ip in src:
                kp = fc.keyframe_points.insert(x + r * cycle, y)
                kp.interpolation = ip
        fc.update()


class BH_OT_tl_loop(bpy.types.Operator):
    bl_idname = "bh.tl_loop"
    bl_label = "Loop"
    bl_description = "Repeat the selected drawings (and peg keys) right after themselves"
    bl_options = {'REGISTER', 'UNDO'}

    repeat: bpy.props.IntProperty(name="Repeat", default=2, min=1, max=500)
    forever: bpy.props.BoolProperty(name="Forever", default=False,
                                    description="Repeat to the end of the scene (only when nothing comes after)")
    pingpong: bpy.props.BoolProperty(name="Ping-pong", default=False,
                                     description="Forward then back (1 2 3 4 3 2)")
    linked: bpy.props.BoolProperty(name="Linked copies", default=True,
                                   description="The repeats share their drawings: fix one, every cycle changes")
    direct: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    bounce: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return bool(_st["sel"])

    def _can_forever(self, context):
        ob = core.get_character(context)
        sel = _sel_by_layer(ob) if ob else {}
        return bool(sel) and all(_is_last(L, v[-1]) for L, v in sel.items())

    def invoke(self, context, event):
        if self.direct:
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=260, title="Loop")

    def draw(self, context):
        col = self.layout.column()
        r = col.row()
        r.label(text="Repeat")
        r.prop(self, "repeat", text="")
        sub = col.row()
        sub.enabled = self._can_forever(context)
        sub.prop(self, "forever", text="Forever", toggle=True)
        col.prop(self, "pingpong", text="Ping-pong", toggle=True)
        col.prop(self, "linked", text="Linked copies", toggle=True)
        col.label(text="Selected peg keys loop too", icon='INFO')

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        forever = self.forever and self._can_forever(context)
        end = context.scene.frame_end
        cycle = 0
        new_sel = set(_st["sel"])
        for L, starts in _sel_by_layer(ob).items():
            c, A = loop_layer(L, starts, self.repeat, self.pingpong, self.linked, forever, end, bounce=self.bounce)
            if A:
                cycle = cycle or c
                frames = sorted(x.frame_number for x in L.frames)
                E = starts[0] + c - 1
                _add_loop(L, {"layer": L.name, "start": E + 1, "end": E + A, "n": self.repeat if not forever else 0,
                              "pp": self.pingpong or self.bounce, "src": list(starts), "cycle": c,
                              "linked": self.linked})
        pegs = {}
        for rid, f in _st["sel"]:
            if rid[0] in ("peg", "cam"):
                pegs.setdefault(rid[1], set()).add(f)
        for name, ks in pegs.items():
            obj = bpy.data.objects.get(name)
            if obj is None:
                continue
            cyc = cycle or (max(ks) - min(ks)) or 1
            loop_keys(obj, ks, cyc, self.repeat)
        _st["sel"] = new_sel
        ob.data.update_tag()
        _refresh_rows(context)
        _redraw(context)
        if not cycle and not pegs:
            self.report({'INFO'}, "Nothing to repeat: select at least one drawing (two for a ping-pong)")
            return {'CANCELLED'}
        self.report({'INFO'}, "Looped" + (" (linked)" if self.linked else ""))
        return {'FINISHED'}


class BH_OT_tl_reverse(bpy.types.Operator):
    bl_idname = "bh.tl_reverse"
    bl_label = "Reverse"
    bl_description = "Flip the order of the selected drawings (their timing stays)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(rid[0] == "draw" for rid, _f in _st["sel"])

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        for L, starts in _sel_by_layer(ob).items():
            if len(starts) < 2:
                continue
            with _unlocked(L):
                base = max(x.frame_number for x in L.frames) + 1000
                tmp = [base + i for i in range(len(starts))]
                for f, t in zip(starts, tmp):
                    L.frames.copy(f, t, instance_drawing=True)
                for f in starts:
                    L.frames.remove(f)
                for f, t in zip(starts, reversed(tmp)):
                    L.frames.copy(t, f, instance_drawing=True)
                for t in tmp:
                    L.frames.remove(t)
        ob.data.update_tag()
        _refresh_rows(context)
        _redraw(context)
        return {'FINISHED'}


class BH_OT_tl_independent(bpy.types.Operator):
    bl_idname = "bh.tl_independent"
    bl_label = "Make Independent"
    bl_description = "The selected linked repeats get drawings of their own (editing them no longer changes the others)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(rid[0] == "draw" for rid, _f in _st["sel"])

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        n = 0
        for L, starts in _sel_by_layer(ob).items():
            with _unlocked(L):
                base = max(x.frame_number for x in L.frames) + 1000
                for f in starts:
                    fr = next((x for x in L.frames if x.frame_number == f), None)
                    if fr is None or fr.drawing is None or fr.drawing.user_count < 2:
                        continue
                    L.frames.copy(f, base, instance_drawing=False)
                    L.frames.remove(f)
                    L.frames.move(base, f)
                    n += 1
        ob.data.update_tag()
        _refresh_rows(context)
        _redraw(context)
        self.report({'INFO'}, f"{n} drawing(s) made independent" if n else "Nothing linked in the selection")
        return {'FINISHED'}


classes = (BH_OT_tl_click, BH_OT_tl_delete, BH_OT_tl_copy, BH_OT_tl_paste, BH_OT_tl_exposure, BH_OT_tl_interp,
           BH_OT_tl_interp_all, BH_OT_tl_onion_marker, BH_MT_tl_keys, BH_MT_tl_draws, BH_OT_tl_context, BH_OT_tl_channel,
           BH_OT_tl_rename, BH_OT_tl_group, BH_OT_tl_layer_op, BH_OT_tl_tag, BH_MT_tl_tags, BH_MT_tl_layers,
           BH_OT_tl_channel_menu, BH_OT_tl_scroll, BH_OT_tl_home, BH_PT_onion, BH_MT_tl_interp,
           BH_OT_tl_delete_layers, BH_OT_tl_layer_props, BH_OT_tl_hold, BH_OT_tl_loop, BH_OT_tl_reverse,
           BH_OT_tl_independent)


def add_keys(add):
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name="Dopesheet", space_type='DOPESHEET_EDITOR')
    add(km, "bh.tl_click", 'LEFTMOUSE', 'PRESS', any=True)
    add(km, "bh.tl_context", 'RIGHTMOUSE', 'PRESS')
    add(km, "bh.tl_delete", 'X', 'PRESS')
    add(km, "bh.tl_delete", 'DEL', 'PRESS')
    add(km, "bh.tl_copy", 'C', 'PRESS', ctrl=True)
    add(km, "bh.tl_paste", 'V', 'PRESS', ctrl=True)
    for key, step in (('NUMPAD_PLUS', 1), ('EQUAL', 1), ('NUMPAD_MINUS', -1), ('MINUS', -1)):
        add(km, "bh.tl_exposure", key, 'PRESS', props={"step": step})
    add(km, "bh.tl_home", 'HOME', 'PRESS')
    add(km, "bh.split_here", 'K', 'PRESS')
    add(km, "bh.insert_blank", 'BACK_SPACE', 'PRESS')      # (timeline only: on the canvas it stays Delete)
    add(km, "bh.tl_group", 'G', 'PRESS', ctrl=True)
    km = kc.keymaps.new(name="Animation Channels", space_type='EMPTY')
    add(km, "bh.tl_channel", 'LEFTMOUSE', 'PRESS', any=True)
    add(km, "bh.tl_rename", 'LEFTMOUSE', 'DOUBLE_CLICK')
    add(km, "bh.tl_channel_menu", 'RIGHTMOUSE', 'PRESS')
    add(km, "bh.tl_delete_layers", 'X', 'PRESS')
    add(km, "bh.tl_delete_layers", 'DEL', 'PRESS')
    add(km, "bh.tl_group", 'G', 'PRESS', ctrl=True)
    # the wheel: View2D's own keymap is checked before the editor's — ours go there (only act on our rows)
    km = kc.keymaps.new(name="View2D", space_type='EMPTY')
    for mod in ({}, {"ctrl": True}, {"shift": True}):
        add(km, "bh.tl_scroll", 'WHEELDOWNMOUSE', 'PRESS', props={"step": 2}, **mod)
        add(km, "bh.tl_scroll", 'WHEELUPMOUSE', 'PRESS', props={"step": -2}, **mod)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    S = bpy.types.SpaceDopeSheetEditor
    _st["h_win"] = S.draw_handler_add(_draw_window, (), 'WINDOW', 'POST_PIXEL')
    _st["h_ch"] = S.draw_handler_add(_draw_channels, (), 'CHANNELS', 'POST_PIXEL')
    for h in _LOAD_HANDLERS:
        hl = getattr(bpy.app.handlers, h)
        if _forget_rows not in hl:
            hl.append(_forget_rows)
    bpy.types.Scene.bh_onion_mode = bpy.props.EnumProperty(
        name="Onion", default='KEYS', update=lambda self, ctx: apply_onion_mode(ctx),
        items=[('KEYS', "Previous / next drawings", "Onion shows the drawings before and after (how many: Onion menu)"),
               ('MARKED', "Marked drawings", "Onion shows only the drawings you marked (right click a drawing)")])


def apply_onion_mode(context):
    ob = core.get_character(context)
    if ob is None:
        return
    gp = ob.data
    gp.onion_mode = 'SELECTED' if context.scene.bh_onion_mode == 'MARKED' else 'RELATIVE'
    _redraw(context)


def unregister():
    for h in _LOAD_HANDLERS:
        hl = getattr(bpy.app.handlers, h)
        if _forget_rows in hl:
            hl.remove(_forget_rows)
    S = bpy.types.SpaceDopeSheetEditor
    for k, reg in (("h_win", 'WINDOW'), ("h_ch", 'CHANNELS')):
        if _st[k] is not None:
            S.draw_handler_remove(_st[k], reg)
            _st[k] = None
    if hasattr(bpy.types.Scene, "bh_onion_mode"):
        del bpy.types.Scene.bh_onion_mode
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
