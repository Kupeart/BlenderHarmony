"""The add-on's pop-up windows (2026-12-02): small separate windows, always on top (unless minimized / closed),
reopening at the size and place you left them (xwin.py, X11). Kinds:
* 'switch' - Replacements: the Switch Peg you stand on (the selected peg / the active part's own peg) - big
  pictures, click to show one, double-click to rename, Duplicate · New · Delete · ◀ ▶ · Refresh. Nothing when
  the peg you stand on is not a Switch Peg.
* 'lib' - Drawings: the active part's drawing library.

Blender has no free-standing add-on windows: a small window is opened (the Preferences one) and its one area
becomes an empty Text Editor that we draw over completely (gpu) and take the clicks of (a keymap item that
only answers in our window)."""
import json
import os
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_texture_2d
from . import core, switch as sw, xwin

# wins: window pointer -> {"kind", "xid", "state"} ; pending: X windows before an open (to spot the new one)
_st = {"wins": {}, "peg": "", "rects": [], "tex": {}, "handle": None, "pending": [], "geo": None,
       "scroll": {}, "maxscroll": {}, "dirty": False, "hot": None}
HOT_BG = (0.24, 0.26, 0.31, 1.0)
TITLES = {"switch": "Replacements", "lib": "Drawings"}
BG = (0.11, 0.12, 0.14, 1.0)
TILE_BG = (0.17, 0.18, 0.21, 1.0)
MINT = (0.33, 0.87, 0.73, 1.0)
TEXT = (0.92, 0.93, 0.95, 1.0)
QUIET = (0.62, 0.65, 0.70, 1.0)


def _ui():
    return bpy.context.preferences.system.ui_scale


def ours(context):
    w = getattr(context, "window", None)
    return w is not None and w.as_pointer() in _st["wins"]


def kind_of(context):
    w = getattr(context, "window", None)
    rec = _st["wins"].get(w.as_pointer()) if w is not None else None
    return rec["kind"] if rec else None


def standing_peg(context, ob):
    """the peg you stand on: the selected peg (Animate), else the active part's own peg"""
    if ob is None:
        return None
    P = core.selected_peg(context, ob)
    if P is None:
        L = core.active_layer(ob)
        P = core.layer_peg(L) if L is not None else None
    return P


def _peg(context):
    """the Switch Peg the window shows: the peg you stand on, when it is one (else nothing)"""
    ob = core.get_character(context)
    if ob is None:
        return None, None
    P = standing_peg(context, ob)
    return ob, (P if sw.is_switch(P) else None)


def _part(context, ob):
    """(no Switch Peg) the active part: its drawing library"""
    return core.active_layer(ob) if ob is not None else None


def _rect(x, y, w, h, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRIS', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y), (x + w, y + h), (x, y + h)]})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)


def _frame(x, y, w, h, col, t=2):
    _rect(x, y, w, t, col)
    _rect(x, y + h - t, w, t, col)
    _rect(x, y, t, h, col)
    _rect(x + w - t, y, t, h, col)


def _text(x, y, s, size, col, center_w=None):
    import blf
    blf.size(0, size)
    if center_w is not None:
        tw = blf.dimensions(0, s)[0]
        while tw > center_w - 6 and len(s) > 3:
            s = s[:-2] + "…"
            tw = blf.dimensions(0, s)[0]
        x += (center_w - tw) / 2
    blf.color(0, *col)
    blf.position(0, x, y, 0)
    blf.draw(0, s)


def _lib_texture(ob, L, i, force=False):
    key = ("lib", L.name, i)
    if force or key not in _st["tex"]:
        img = sw.raster(sw._drawing_strokes(ob, L, sw.LIB_BASE + i), size=160, bg=TILE_BG)
        buf = gpu.types.Buffer('FLOAT', len(img.ravel()), img.ravel().tolist())
        _st["tex"][key] = gpu.types.GPUTexture((160, 160), format='RGBA32F', data=buf)
    return _st["tex"][key]


def _texture(ob, P, i, context, force=False):
    names = sw.slots(ob, P)
    key = (P.name, names[i] if i < len(names) else i)
    if force or key not in _st["tex"]:
        layers = sw.slot_layers(ob, names[i]) if i < len(names) else []
        img = sw.raster(sw._strokes(ob, layers, context), size=160, bg=TILE_BG)
        buf = gpu.types.Buffer('FLOAT', len(img.ravel()), img.ravel().tolist())
        _st["tex"][key] = gpu.types.GPUTexture((160, 160), format='RGBA32F', data=buf)
    return _st["tex"][key]


def _scroll(kind):
    return _st["scroll"].get(kind, 0.0)


def _clip(ui, H, top_pad=62, bottom=46):
    """the list / tiles draw only between the title and the button bar (scrolled out of the way: not drawn)"""
    lo, hi = int(bottom * ui), int(H - top_pad * ui)
    _st["clip"] = (lo, hi)
    try:
        gpu.state.scissor_test_set(True)
        gpu.state.scissor_set(0, lo, 100000, max(1, hi - lo))
    except Exception:                                    # noqa: BLE001
        pass
    return lo, hi


def _unclip():
    try:
        gpu.state.scissor_test_set(False)
    except Exception:                                    # noqa: BLE001
        pass


def _visible(y, h, lo, hi):
    return y + h > lo and y < hi


def _fresh(ob, P, L, context):
    """a drawing changed (you drew on it): the picture of the one showing is made again"""
    if not _st["dirty"]:
        return
    _st["dirty"] = False
    if P is not None:
        names = sw.slots(ob, P)
        cur = sw.current(P)
        if cur is not None and cur < len(names):
            _st["tex"].pop((P.name, names[cur]), None)
    if L is not None:
        cur = sw.lib_current(context, L)
        if cur is not None:
            _st["tex"].pop(("lib", L.name, cur), None)


BUTTONS = (("dup", "Duplicate"), ("new", "New"), ("del", "Delete"), ("left", "◀"), ("right", "▶"), ("ref", "Refresh"))
LIB_BUTTONS = (("ladd", "Add Drawing"), ("lall", "Add All"), ("ldel", "Remove"), ("ref", "Refresh"))


def draw():
    context = bpy.context
    if not ours(context) or context.area is None or context.area.type != 'TEXT_EDITOR':
        return
    region = context.region
    W, H = region.width, region.height
    ui = _ui()
    gpu.state.blend_set('ALPHA')
    _rect(0, 0, W, H, BG)
    ob, P = _peg(context)
    _st["rects"] = []
    _st["clip"] = (-1e9, 1e9)
    if kind_of(context) == 'lib':
        _draw_library(context, ob, W, H, ui)
        gpu.state.blend_set('NONE')
        return
    if kind_of(context) == 'smart':
        _draw_smart(context, core.get_character(context), W, H, ui)
        gpu.state.blend_set('NONE')
        return
    if P is None:                                        # (the peg you stand on has no replacements)
        p = standing_peg(context, ob)
        _text(16 * ui, H - 30 * ui, "Replacements", 15 * ui, TEXT)
        _text(16 * ui, H - 50 * ui, (f"'{core.peg_short_name(ob, p)}' is not a Switch Peg" if p is not None
                                     else "Stand on a Switch Peg to see its replacements"), 11 * ui, QUIET)
        gpu.state.blend_set('NONE')
        return
    _fresh(ob, P, None, context)
    names = sw.slots(ob, P)
    cur = sw.current(P)
    _text(16 * ui, H - 30 * ui, f"Replacements · {core.peg_short_name(ob, P)}", 15 * ui, TEXT)
    _text(16 * ui, H - 50 * ui, "click: show it (keyed with Rec) · ← →: the next one · double-click: rename · "
                                "wheel: scroll", 11 * ui, QUIET)
    tile, gap, top = 132 * ui, 14 * ui, H - 70 * ui + _scroll('switch')
    cols = max(1, int((W - 16 * ui) // (tile + gap)))
    lo, hi = _clip(ui, H)
    _st["maxscroll"]['switch'] = max(0.0, -((top - _scroll('switch')) - ((len(names) + cols - 1) // cols) *
                                            (tile + 30 * ui) - lo))
    for i, nm in enumerate(names):
        r, c = divmod(i, cols)
        x = 16 * ui + c * (tile + gap)
        y = top - (r + 1) * (tile + 30 * ui)
        if not _visible(y, tile + 22 * ui, lo, hi):
            continue
        _rect(x, y, tile, tile + 22 * ui, HOT_BG if _st["hot"] == ("tile", i) else TILE_BG)
        try:
            draw_texture_2d(_texture(ob, P, i, context), (x + 6 * ui, y + 22 * ui), tile - 12 * ui, tile - 12 * ui)
        except Exception:                               # noqa: BLE001
            pass
        _text(x, y + 6 * ui, nm, 12 * ui, TEXT if i == cur else QUIET, center_w=tile)
        if i == cur:
            _frame(x, y, tile, tile + 22 * ui, MINT, t=max(2, int(2 * ui)))
        _st["rects"].append(("tile", i, x, y, tile, tile + 22 * ui))
    _unclip()
    if not names:
        _text(16 * ui, top - 20 * ui, "No replacements found in its switch folder - Refresh, or Duplicate / New",
              12 * ui, QUIET)
    _bar(BUTTONS, ui)
    gpu.state.blend_set('NONE')


def _bar(buttons, ui):
    bw, bh = 96 * ui, 26 * ui
    for k, (key, label) in enumerate(buttons):
        x = 16 * ui + k * (bw + 6 * ui)
        y = 12 * ui
        _rect(x, y, bw, bh, (0.30, 0.33, 0.39, 1.0) if _st["hot"] == ("button", key) else (0.22, 0.24, 0.28, 1.0))
        _text(x, y + 8 * ui, label, 12 * ui, TEXT, center_w=bw)
        _st["rects"].append(("button", key, x, y, bw, bh))


def _draw_library(context, ob, W, H, ui):
    """no Switch Peg selected: the selected part's drawing library (mouth shapes...), or how to start"""
    L = _part(context, ob)
    if L is None:
        _text(16 * ui, H - 34 * ui, "Select a part to see its drawings", 13 * ui, QUIET)
        return
    _fresh(ob, None, L, context)
    lib = sw.library(L)
    cur = sw.lib_current(context, L)
    _text(16 * ui, H - 30 * ui, f"Drawings · {L.name}", 15 * ui, TEXT)
    _text(16 * ui, H - 50 * ui, "click: this exposure shows it · double-click: rename · Add Drawing: the one "
                                "showing now", 11 * ui, QUIET)
    tile, gap, top = 132 * ui, 14 * ui, H - 70 * ui + _scroll('lib')
    cols = max(1, int((W - 16 * ui) // (tile + gap)))
    lo, hi = _clip(ui, H)
    _st["maxscroll"]['lib'] = max(0.0, -((top - _scroll('lib')) - ((len(lib) + cols - 1) // cols) *
                                         (tile + 30 * ui) - lo))
    for k, (i, nm, _fn) in enumerate(lib):
        r, c = divmod(k, cols)
        x = 16 * ui + c * (tile + gap)
        y = top - (r + 1) * (tile + 30 * ui)
        if not _visible(y, tile + 22 * ui, lo, hi):
            continue
        _rect(x, y, tile, tile + 22 * ui, HOT_BG if _st["hot"] == ("ltile", i) else TILE_BG)
        try:
            draw_texture_2d(_lib_texture(ob, L, i), (x + 6 * ui, y + 22 * ui), tile - 12 * ui, tile - 12 * ui)
        except Exception:                               # noqa: BLE001
            pass
        _text(x, y + 6 * ui, nm, 12 * ui, TEXT if i == cur else QUIET, center_w=tile)
        if i == cur:
            _frame(x, y, tile, tile + 22 * ui, MINT, t=max(2, int(2 * ui)))
        _st["rects"].append(("ltile", i, x, y, tile, tile + 22 * ui))
    _unclip()
    if not lib:
        _text(16 * ui, top - 30 * ui, "No drawings in its library yet: Add Drawing keeps the one showing now",
              12 * ui, QUIET)
    _bar(LIB_BUTTONS, ui)


SMART_BUTTONS = (("snew", "New"), ("sset", "Set Action"), ("splace", "Place"), ("sfold", "Folder"),
                 ("smove", "Move to"), ("sdel", "Delete"))
EDIT_BUTTONS = (("sok", "Confirm"), ("sno", "Cancel"), ("skey", "Key"), ("sless", "Frames -"),
                ("smore", "Frames +"))


def _draw_pct(context, a, st, W, ui):
    """Set Action: a % slider tied to the action's frames (drag = that frame; pose there, or Key)"""
    N = max(1, int(context.scene.bh_sa_frames))
    f = context.scene.frame_current - int(st["base"])
    u = min(1.0, max(0.0, f / N))
    x0, x1, y = 16 * ui, W - 16 * ui, 50 * ui
    _rect(x0, y + 8 * ui, x1 - x0, 6 * ui, (0.28, 0.30, 0.34, 1.0))
    _rect(x0, y + 8 * ui, (x1 - x0) * u, 6 * ui, MINT)
    for k in range(N + 1):                               # a tick per frame
        xx = x0 + (x1 - x0) * k / N
        _rect(xx - 0.5 * ui, y + 4 * ui, 1 * ui, 14 * ui, (0.45, 0.48, 0.55, 1.0))
    kx = x0 + (x1 - x0) * u
    _rect(kx - 5 * ui, y + 2 * ui, 10 * ui, 18 * ui, (0.95, 0.96, 0.98, 1.0))
    _text(x0, y + 24 * ui, f"{int(round(u * 100))}%  ·  frame {f} of {N}  ·  Start", 11 * ui, TEXT)
    _text(x1 - 30 * ui, y + 24 * ui, "End", 11 * ui, TEXT)
    _st["rects"].append(("button", "spct", x0, y, x1 - x0, 22 * ui))
    _st["pct"] = (x0, x1)
CTRL_NAME = {"SLIDER": "Slider", "PAD": "2D Pad", "DIAL": "Dial"}


def _smart_rows(d):
    """(kind, item, indent): folders with their actions under them, then the loose actions"""
    rows = []
    fids = {f["id"] for f in d["folders"]}
    for f in d["folders"]:
        rows.append(("sfolder", f, 0))
        if f.get("open", True):
            rows += [("saction", a, 1) for a in d["actions"] if a.get("folder") == f["id"]]
    rows += [("saction", a, 0) for a in d["actions"] if a.get("folder") not in fids]
    return rows


def _draw_smart(context, ob, W, H, ui):
    """the Smart Actions list: folders (click to fold), each action with its controller and range"""
    from . import smart
    if ob is None:
        _text(16 * ui, H - 34 * ui, "Pick a character to see its Smart Actions", 13 * ui, QUIET)
        return
    d = smart.data(ob)
    st = smart.editing(context)
    _text(16 * ui, H - 30 * ui, f"Smart Actions (Experimental) · {ob.name}", 15 * ui, TEXT)
    if st:
        a = smart.action(d, st["id"])
        n = context.scene.bh_sa_frames
        f = context.scene.frame_current - int(a["base"]) if a else 0
        _text(16 * ui, H - 50 * ui, f"Editing '{a['name'] if a else '?'}' · frame {f} of {n} - pose the pegs, "
                                    "then Confirm", 11 * ui, MINT)
    else:
        _text(16 * ui, H - 50 * ui, "click: select · double-click: Set Action · right-click: rename / delete · "
                                    "more actions: the + on the controller (Animate)", 11 * ui, QUIET)
    rh, y = 26 * ui, H - 78 * ui + _scroll('smart')
    rows = _smart_rows(d)
    lo, hi = _clip(ui, H, top_pad=56, bottom=96 if st else 46)
    _st["maxscroll"]['smart'] = max(0.0, len(rows) * rh - (H - 78 * ui - lo) - rh)
    for kind, it, ind in rows:
        if not _visible(y, rh, lo, hi):
            y -= rh
            continue
        x = 16 * ui + ind * 22 * ui
        sel = kind == "saction" and it["id"] == d.get("sel")
        _rect(16 * ui, y, W - 32 * ui, rh - 3 * ui, (0.20, 0.30, 0.28, 1.0) if sel else
              (HOT_BG if _st["hot"] == (kind, it["id"]) else TILE_BG))
        if kind == "sfolder":
            n = sum(1 for a in d["actions"] if a.get("folder") == it["id"])
            _text(x + 8 * ui, y + 7 * ui, ("▾ " if it.get("open", True) else "▸ ") + f"{it['name']}  ({n})",
                  12 * ui, TEXT)
        else:
            c = smart.controller(d, it.get("ctrl", ""))
            kind_c = c["type"] if c else "?"
            rng = smart.range_text(it, c)
            ax = ""
            set_ = smart.has_content(ob, it)
            done = "" if set_ else " · not set yet"
            if set_ and c is not None:                  # how much of it plays now (the controller's value)
                u = smart._u(it, smart.value(ob, c["id"], it.get("axis", "X")))
                bw = 40 * ui
                _rect(W - 32 * ui - bw - 6 * ui, y + 8 * ui, bw, 6 * ui, (0.28, 0.30, 0.34, 1.0))
                if u > 0:
                    _rect(W - 32 * ui - bw - 6 * ui, y + 8 * ui, bw * u, 6 * ui, MINT)
            _text(x + 8 * ui, y + 7 * ui, it["name"], 12 * ui, MINT if sel else TEXT)
            _text(x + 200 * ui, y + 7 * ui, f"{c['name'] if c else '-'} ({CTRL_NAME.get(kind_c, kind_c)}{ax}) · "
                                            f"{rng} · {it.get('frames', 12)} frames{done}", 11 * ui, QUIET)
        _st["rects"].append((kind, it["id"], 16 * ui, y, W - 32 * ui, rh - 3 * ui))
        y -= rh
    _unclip()
    if not d["actions"] and not d["folders"]:
        _text(16 * ui, H - 90 * ui, "No Smart Actions yet: New makes one (a head turn, a nod...)", 12 * ui, QUIET)
    if st:
        a_ed = smart.action(d, st["id"])
        if a_ed is not None:
            _draw_pct(context, a_ed, st, W, ui)
    _bar(EDIT_BUTTONS if st else SMART_BUTTONS, ui)


def _smart_click(context, ob, kind, what, event):
    from . import smart
    d = smart.data(ob)
    st = smart.editing(context)
    if kind == "sfolder":
        if event.value == 'DOUBLE_CLICK':
            _after_release("sa_rename", item=what)
            return
        f = next((f for f in d["folders"] if f["id"] == what), None)
        if f is not None:
            f["open"] = not f.get("open", True)
            smart.save(ob, d)
        return
    if kind == "saction":
        if st:
            return
        d["sel"] = what
        smart.save(ob, d)
        if event.type == 'RIGHTMOUSE':
            _after_release("sa_row_menu", item=what)
        elif event.value == 'DOUBLE_CLICK':
            bpy.ops.bh.sa_set()
        return
    if what == "spct":
        bpy.ops.bh.repl_pct('INVOKE_DEFAULT')
        return
    if what == "skey":
        from . import core as _core
        for p in _core.selected_pegs(context, ob):
            _core.key_peg(p)
        return
    if what == "snew":
        _after_release("sa_new")
    elif what == "sset":
        bpy.ops.bh.sa_set()
    elif what == "splace":
        a = smart.action(d, d.get("sel", ""))
        if a is not None:
            bpy.app.timers.register(lambda: smart._start_place(a["ctrl"]), first_interval=0.05)
    elif what == "sfold":
        _after_release("sa_folder")
    elif what == "smove":
        _after_release("sa_move")
    elif what == "sdel":
        _after_release("sa_delete")
    elif what in ("sok", "sno"):
        bpy.ops.bh.sa_end(confirm=(what == "sok"))
    elif what in ("sless", "smore"):
        sc = context.scene
        sc.bh_sa_frames = max(1, sc.bh_sa_frames + (1 if what == "smore" else -1))


def _hit(x, y):
    """the button / row / tile under the mouse (rows and tiles only in the part of the list you can see)"""
    lo, hi = _st.get("clip", (-1e9, 1e9))
    for kind, what, rx, ry, rw, rh in sorted(_st["rects"], key=lambda r: r[0] != "button"):
        if kind != "button" and not lo <= y <= hi:
            continue
        if rx <= x <= rx + rw and ry <= y <= ry + rh:
            return kind, what
    return None, None


def _redraw_all():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type in {'TEXT_EDITOR', 'VIEW_3D', 'NODE_EDITOR', 'DOPESHEET_EDITOR'}:
                a.tag_redraw()


# ---------------------------------------------------------------- the windows: open, on top, size remembered
def _geo_file():
    return os.path.join(bpy.utils.user_resource('CONFIG'), "blender_harmony_windows.json")


def _geos():
    if _st["geo"] is None:
        try:
            with open(_geo_file()) as f:
                _st["geo"] = json.load(f)
        except (OSError, ValueError):
            _st["geo"] = {}
    return _st["geo"]


def _save_geo(kind, g):
    geos = _geos()
    if geos.get(kind) == list(g):
        return
    geos[kind] = list(g)
    try:
        os.makedirs(os.path.dirname(_geo_file()), exist_ok=True)
        with open(_geo_file(), "w") as f:
            json.dump(geos, f)
    except OSError:
        pass


def _prune():
    live = {w.as_pointer() for w in bpy.context.window_manager.windows}
    for k in [k for k in _st["wins"] if k not in live]:
        del _st["wins"][k]


def _watch():
    """(timer) a newly opened pop-up: find its desktop window, keep it on top, put it where it was; open ones:
    remember where you leave them"""
    try:
        _prune()
    except Exception:                                    # noqa: BLE001
        return 0.5
    if not _st["wins"]:
        _st["pending"].clear()
        return 1.0
    if not xwin.available():
        return 2.0
    try:
        for ptr, rec in _st["wins"].items():
            if rec["xid"] is None:
                before = rec.get("before", set())
                new = [w for w in xwin.our_windows() if w not in before and w not in
                       {r["xid"] for r in _st["wins"].values()}]
                if not new:
                    rec["tries"] = rec.get("tries", 0) + 1
                    if rec["tries"] > 20:
                        rec["xid"] = 0                    # (not found: leave it as Blender made it)
                    continue
                rec["xid"] = new[-1]
                xwin.set_above(rec["xid"])
                g = _geos().get(rec["kind"])
                if g:
                    xwin.move_resize(rec["xid"], *g)
                    rec["state"] = ("fix", tuple(g))
                else:
                    rec["state"] = ("ok",)
            elif rec["xid"]:
                st = rec.get("state", ("ok",))
                now = xwin.geometry(rec["xid"])
                if now is None:
                    continue
                if st[0] == "fix":                        # (the frame shifts the inside: correct it once)
                    want = st[1]
                    dx, dy = now[0] - want[0], now[1] - want[1]
                    if abs(dx) > 1 or abs(dy) > 1:
                        xwin.move_resize(rec["xid"], want[0] - dx, want[1] - dy, want[2], want[3])
                    rec["state"] = ("ok",)
                    continue
                if not xwin.is_above(rec["xid"]):
                    xwin.set_above(rec["xid"])
                _save_geo(rec["kind"], now)
    except Exception as e:                               # noqa: BLE001
        print("Blender Harmony: pop-up window:", e)
    return 0.4


def open_popup(context, kind):
    """open (or bring back) the pop-up window of this kind -> the bpy window, or None"""
    wm = context.window_manager
    _prune()
    for w in wm.windows:                                 # already open: show it again, on top
        rec = _st["wins"].get(w.as_pointer())
        if rec is not None and rec["kind"] == kind:
            if rec["xid"]:
                xwin.set_above(rec["xid"])
            _redraw_all()
            return w
    before = {w.as_pointer() for w in wm.windows}
    xbefore = set(xwin.our_windows()) if xwin.available() else set()
    bpy.ops.screen.userpref_show('INVOKE_DEFAULT')
    new = [w for w in wm.windows if w.as_pointer() not in before]
    if not new:
        return None
    win = new[0]
    a = win.screen.areas[0]
    a.ui_type = 'TEXT_EDITOR'
    sp = a.spaces.active
    try:
        sp.text = None
        sp.show_region_header = False
        sp.show_region_footer = False
        sp.show_region_ui = False
    except (AttributeError, TypeError):
        pass
    _st["wins"][win.as_pointer()] = {"kind": kind, "xid": None, "before": xbefore}
    if not bpy.app.timers.is_registered(_watch):
        bpy.app.timers.register(_watch, first_interval=0.2, persistent=True)
    _redraw_all()
    return win


def _room_ok(context):
    try:
        from .shell import current_room
        return current_room(context) != '3D'
    except Exception:                                    # noqa: BLE001
        return True


class BH_OT_replacements_window(bpy.types.Operator):
    bl_idname = "bh.replacements_window"
    bl_label = "Replacements Window"
    bl_description = ("The Replacements pop-up: the replacements of the Switch Peg you stand on - big pictures, "
                      "click to show one (Shift+R). Stays on top, opens where you left it")

    peg: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _room_ok(context)

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            self.report({'INFO'}, "Pick a character first")
            return {'CANCELLED'}
        P = bpy.data.objects.get(self.peg) if self.peg else None
        if sw.is_switch(P):                              # (opened for a peg: stand on it)
            try:
                from .ops import select_peg
                select_peg(context, ob, P)
            except Exception:                            # noqa: BLE001
                pass
        _st["tex"].clear()
        if open_popup(context, 'switch') is None:
            self.report({'WARNING'}, "Couldn't open a window")
            return {'CANCELLED'}
        return {'FINISHED'}


class BH_OT_drawings_window(bpy.types.Operator):
    bl_idname = "bh.drawings_window"
    bl_label = "Drawings Window"
    bl_description = ("The Drawings pop-up: the active part's drawing library (mouth shapes, hands...) - click "
                      "to use one on this exposure. Stays on top, opens where you left it")

    @classmethod
    def poll(cls, context):
        return _room_ok(context)

    def execute(self, context):
        if core.get_character(context) is None:
            self.report({'INFO'}, "Pick a character first")
            return {'CANCELLED'}
        _st["tex"].clear()
        if open_popup(context, 'lib') is None:
            self.report({'WARNING'}, "Couldn't open a window")
            return {'CANCELLED'}
        return {'FINISHED'}


def _after_release(op, **kw):
    """open a dialog only once the click is over: Blender pushes a dialog into a small pop-up so that its Cancel
    can sit right under the mouse - the release of the same click then pressed Cancel (12-03)"""
    import json
    bpy.ops.bh.repl_later('INVOKE_DEFAULT', op=op, args=json.dumps(kw))


class BH_OT_repl_later(bpy.types.Operator):
    bl_idname = "bh.repl_later"
    bl_label = "Pop-up Window Dialog"
    bl_options = {'INTERNAL'}

    op: bpy.props.StringProperty()
    args: bpy.props.StringProperty(default="{}")

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER', 'TIMER_REPORT', 'NONE'} or \
                (event.type == 'LEFTMOUSE' and event.value in {'PRESS', 'DOUBLE_CLICK'}):
            return {'RUNNING_MODAL'}                     # (still the same click)
        import json
        try:
            getattr(bpy.ops.bh, self.op)('INVOKE_DEFAULT', **json.loads(self.args or "{}"))
        except Exception as e:                           # noqa: BLE001
            print("Blender Harmony: pop-up dialog:", e)
        _st["tex"].clear()
        _redraw_all()
        return {'FINISHED'}


class BH_OT_repl_pct(bpy.types.Operator):
    bl_idname = "bh.repl_pct"
    bl_label = "Smart Action Position"
    bl_description = "Drag: that point of the action (its frame). Pose the pegs there, or Key"
    bl_options = {'INTERNAL'}

    def _go(self, context, event):
        from . import smart
        st = smart.editing(context)
        x0, x1 = _st.get("pct", (0, 1))
        if not st or x1 <= x0:
            return
        N = max(1, int(context.scene.bh_sa_frames))
        u = min(1.0, max(0.0, (event.mouse_region_x - x0) / (x1 - x0)))
        f = int(st["base"]) + int(round(u * N))
        if context.scene.frame_current != f:
            context.scene.frame_set(f)
        _redraw_all()

    def invoke(self, context, event):
        self._go(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._go(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' or event.type in {'ESC', 'RIGHTMOUSE'}:
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


class BH_OT_repl_click(bpy.types.Operator):
    bl_idname = "bh.repl_click"
    bl_label = "Pop-up Window Click"
    bl_options = {'INTERNAL', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return ours(context)

    def invoke(self, context, event):
        # (everything runs right here in the pop-up: overriding the context to another window from a
        # temporary window is refused by Blender - the error the user saw)
        kind, what = _hit(event.mouse_region_x, event.mouse_region_y)
        ob = core.get_character(context)
        if kind is None or ob is None:
            return {'CANCELLED'}
        if event.type == 'RIGHTMOUSE' and not (kind_of(context) == 'smart' and kind == "saction"):
            return {'CANCELLED'}                         # (right-click: only a Smart Action row has a menu)
        if kind_of(context) == 'smart':
            _smart_click(context, ob, kind, what, event)
            _redraw_all()
            return {'FINISHED'}
        if kind_of(context) == 'lib':
            L = _part(context, ob)
            if L is None:
                return {'CANCELLED'}
            if kind == "ltile":
                if event.value == 'DOUBLE_CLICK':
                    _after_release("lib_rename", index=what)
                else:
                    sw.lib_use(context, L, what)
            elif what == "ladd":
                sw.lib_add(L, context.scene.frame_current)
            elif what == "lall":
                sw.lib_add_all(L)
            elif what == "ldel":
                cur = sw.lib_current(context, L)
                if cur is not None:
                    sw.lib_remove(L, cur)
            _st["tex"].clear()
            _redraw_all()
            return {'FINISHED'}
        _ob, P = _peg(context)
        if P is None:
            return {'CANCELLED'}
        if kind == "tile":
            if event.value == 'DOUBLE_CLICK':
                sw.set_slot(context, ob, P, what, key=False)
                _after_release("repl_rename", index=what)
                return {'FINISHED'}
            old = sw.current(P)
            if old != what:
                _texture(ob, P, old, context, force=True)
            sw.set_slot(context, ob, P, what)
        elif what in ("left", "right"):
            sw.move_slot(ob, P, sw.current(P), -1 if what == "left" else 1)
            _st["tex"].clear()
        elif what == "ref":
            sw.sync(ob, P)
            _st["tex"].clear()
        elif what in ("dup", "new", "del"):
            op = {"dup": "switch_add", "new": "switch_new", "del": "switch_remove"}[what]
            _after_release(op, peg=P.name)
            _st["tex"].clear()
        _redraw_all()
        return {'FINISHED'}


class BH_OT_repl_rename(bpy.types.Operator):
    bl_idname = "bh.repl_rename"
    bl_label = "Rename Replacement"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob, P = _peg(context)
        if P is None:
            return {'CANCELLED'}
        names = sw.slots(ob, P)
        self.name = names[self.index] if self.index < len(names) else ""
        return context.window_manager.invoke_props_dialog(self, title="Rename replacement", confirm_text="Rename")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob, P = _peg(context)
        if P is None:
            return {'CANCELLED'}
        names = sw.slots(ob, P)
        G = sw.slot_node(ob, names[self.index]) if self.index < len(names) else None
        new = self.name.strip()
        if G is None or not new:
            return {'CANCELLED'}
        if ob.data.layers.get(new) is None and ob.data.layer_groups.get(new) is None:
            G.name = new
            sw.sync(ob, P)
        _st["tex"].clear()
        _redraw_all()
        return {'FINISHED'}


class BH_OT_repl_scroll(bpy.types.Operator):
    bl_idname = "bh.repl_scroll"
    bl_label = "Pop-up Window Scroll"
    bl_options = {'INTERNAL'}

    step: bpy.props.FloatProperty(default=1.0)

    @classmethod
    def poll(cls, context):
        return ours(context)

    def invoke(self, context, event):
        k = kind_of(context)
        v = _st["scroll"].get(k, 0.0) + self.step * 60 * _ui()
        _st["scroll"][k] = min(max(0.0, v), _st["maxscroll"].get(k, 0.0))
        context.area.tag_redraw()
        return {'FINISHED'}


class BH_OT_repl_hover(bpy.types.Operator):
    bl_idname = "bh.repl_hover"
    bl_label = "Pop-up Window Hover"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return ours(context)

    def invoke(self, context, event):
        hot = _hit(event.mouse_region_x, event.mouse_region_y)
        hot = hot if hot[0] is not None else None
        if hot != _st["hot"]:
            _st["hot"] = hot
            context.area.tag_redraw()
        return {'PASS_THROUGH'}


class BH_OT_repl_step(bpy.types.Operator):
    bl_idname = "bh.repl_step"
    bl_label = "Next / Previous"
    bl_description = "(in the pop-up) show the next / previous replacement or drawing"
    bl_options = {'INTERNAL', 'UNDO'}

    step: bpy.props.IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return ours(context) and kind_of(context) in {'switch', 'lib'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        if kind_of(context) == 'lib':
            L = _part(context, ob)
            lib = sw.library(L) if L is not None else []
            if not lib:
                return {'CANCELLED'}
            idx = [i for i, _n, _f in lib]
            cur = sw.lib_current(context, L)
            k = idx.index(cur) if cur in idx else -1
            sw.lib_use(context, L, idx[(k + self.step) % len(idx)])
        else:
            _ob, P = _peg(context)
            if P is None:
                return {'CANCELLED'}
            n = len(sw.slots(ob, P))
            if not n:
                return {'CANCELLED'}
            old = sw.current(P)
            if 0 <= old < n:
                _texture(ob, P, old, context, force=True)
            sw.set_slot(context, ob, P, (old + self.step) % n)
        _redraw_all()
        return {'FINISHED'}


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    """a drawing changed: the pop-up's picture of the one showing is made again (no Refresh needed)"""
    if not _st["wins"]:
        return
    for u in depsgraph.updates:
        if isinstance(u.id, bpy.types.GreasePencil) and u.is_updated_geometry:
            _st["dirty"] = True
            for w in bpy.context.window_manager.windows:
                if w.as_pointer() in _st["wins"]:
                    for a in w.screen.areas:
                        a.tag_redraw()
            return


classes = (BH_OT_replacements_window, BH_OT_drawings_window, BH_OT_repl_later, BH_OT_repl_pct, BH_OT_repl_click, BH_OT_repl_rename,
           BH_OT_repl_scroll, BH_OT_repl_hover, BH_OT_repl_step)


def add_keys(add):
    """(the window is a Text Editor: these answer only in it) + Shift+R anywhere in the 3D view"""
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="Text Generic", space_type='TEXT_EDITOR')
    add(km, "bh.repl_click", 'LEFTMOUSE', 'PRESS')
    add(km, "bh.repl_click", 'LEFTMOUSE', 'DOUBLE_CLICK')
    add(km, "bh.repl_click", 'RIGHTMOUSE', 'PRESS')
    add(km, "bh.repl_scroll", 'WHEELDOWNMOUSE', 'PRESS', props={"step": 1.0})
    add(km, "bh.repl_scroll", 'WHEELUPMOUSE', 'PRESS', props={"step": -1.0})
    add(km, "bh.repl_hover", 'MOUSEMOVE', 'ANY')
    add(km, "bh.repl_step", 'RIGHT_ARROW', 'PRESS', props={"step": 1})
    add(km, "bh.repl_step", 'LEFT_ARROW', 'PRESS', props={"step": -1})
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new(name="3D View", space_type='VIEW_3D')
    add(km, "bh.replacements_window", 'R', 'PRESS', shift=True)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _st["handle"] is None:
        _st["handle"] = bpy.types.SpaceTextEditor.draw_handler_add(draw, (), 'WINDOW', 'POST_PIXEL')
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    # (the button sits in the Harmony top bar - every room; the 3D view's header cut it off when narrow)


def unregister():
    if _st["handle"] is not None:
        bpy.types.SpaceTextEditor.draw_handler_remove(_st["handle"], 'WINDOW')
        _st["handle"] = None
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(_watch):
        bpy.app.timers.unregister(_watch)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    _st["tex"].clear()
