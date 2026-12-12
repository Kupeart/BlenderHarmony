"""The "None" material (2026-12-02): pinned at the top of the Materials list. A shape that uses it has its OWN
look - line colour, fill colour, both opacities, line width AND tip - changed per shape, touching nothing else.
It replaces Make Unique (old unique copies are converted).

* Colours / opacities live on the shape itself (Grease Pencil vertex colours: `vertex_color` per point, `fill_color`
  / `fill_opacity` per shape), the None material is white so they show as they are.
* Line opacity and width are factors on the shape (bh_lop / bh_lw): the stroke's own pressure variation stays.
* The tip is part of a material's look, so each tip used gets one hidden look material "None · <tip>" (shapes with
  the same tip share it, their colours are still their own). Changing one shape's tip moves only that shape.
* bh_local (per shape) = it has been given its own look; a shape that comes to None gets the current None settings
  (scene bh_loc_*), a shape that leaves None loses them.
"""
import bpy
import numpy as np
from . import core

NONE_NAME = "None"
NONE_KEY = "bh_none"                 # on the None material ("") and its tip looks (the tip's name)
LOCAL = "bh_local"
LW, LOP = "bh_lw", "bh_lop"
_guard = {"load": False}


# ---------------------------------------------------------------- the materials
def is_none(m):
    return m is not None and NONE_KEY in m


def base():
    return next((m for m in bpy.data.materials if m.get(NONE_KEY) == "" and NONE_KEY in m), None)


def ensure_base():
    from . import materials as M
    m = base()
    if m is None:
        m = bpy.data.materials.new(NONE_NAME)
        bpy.data.materials.create_gpencil_data(m)
        m[NONE_KEY] = ""
        g = m.grease_pencil
        g.show_stroke = True
        g.show_fill = True
        g.color = (1.0, 1.0, 1.0, 1.0)
        g.fill_color = (1.0, 1.0, 1.0, 1.0)
        m[M.LIB_KEY] = True
        m[M.KIND_KEY] = 'BOTH'
        m[M.TIP_KEY] = ""
        m["bh_order"] = -1.0                         # (always first in the list)
    return m


def look(context, tip):
    """the None material with tip `tip` ('' = the plain None)"""
    from . import materials as M
    b = ensure_base()
    if not tip:
        return b
    m = next((x for x in bpy.data.materials if x.get(NONE_KEY) == tip), None)
    if m is None:
        m = b.copy()
        m.name = f"{NONE_NAME} · {tip}"
        m[NONE_KEY] = tip
        if M.LIB_KEY in m:
            del m[M.LIB_KEY]
        m["bh_order"] = -0.5
        try:
            M.apply_tip(context, m, tip)
        except Exception as e:                      # noqa: BLE001
            print("Blender Harmony: None tip:", e)
        m.grease_pencil.color = (1.0, 1.0, 1.0, 1.0)
        m.grease_pencil.fill_color = (1.0, 1.0, 1.0, 1.0)
    for k in (M.SIZE_KEY, M.SIZE_SCENE_KEY, M.STRENGTH_KEY, M.KIND_KEY):          # (the shared brush settings of None)
        if k in b:
            m[k] = b[k]
    return m


def none_slots(ob):
    return {i for i, m in enumerate(ob.data.materials) if is_none(m)}


# ---------------------------------------------------------------- per shape
def _arr(d, name, domain, dtype, width=1, default=0.0):
    a = d.attributes.get(name)
    n = len(d.curve_offsets) - 1 if domain == 'CURVE' else len(d.attributes["position"].data)
    out = np.full(n * width, default, dtype)
    if a is not None and a.domain == domain and len(a.data) == n:
        a.data.foreach_get("color" if width == 4 else "value", out)
    return out.reshape(-1, width) if width > 1 else out


def _set(d, name, domain, kind, arr):
    a = d.attributes.get(name)
    if a is None or a.domain != domain:
        if a is not None:
            d.attributes.remove(a)
        a = d.attributes.new(name, kind, domain)
    a.data.foreach_set("color" if kind == 'FLOAT_COLOR' else "value", np.ascontiguousarray(arr).ravel())


def _offs(d):
    o = np.zeros(len(d.curve_offsets), np.int32)
    d.curve_offsets.foreach_get("value", o)
    return o


def current_settings(sc):
    return {"line": tuple(sc.bh_loc_line), "fill": tuple(sc.bh_loc_fill), "lop": sc.bh_loc_lop,
            "fop": sc.bh_loc_fop, "lw": sc.bh_loc_lw}


def seed_from(context, m):
    """Switching to None from a regular material `m`: the next shape starts from ITS look (colour, opacity,
    width), not whatever None settings happen to be left over from a different part (12-12: a brand new
    part's first None shape was coming out black - the leftover line colour of an unrelated earlier part)."""
    if m is None or is_none(m) or m.grease_pencil is None:
        return
    from . import materials as M
    g = m.grease_pencil
    sc = context.scene
    _guard["load"] = True
    try:
        sc.bh_loc_line = tuple(g.color[:3]) + (1.0,)
        sc.bh_loc_fill = tuple(g.fill_color[:3]) + (1.0,)
        sc.bh_loc_lop = g.color[3]
        sc.bh_loc_fop = g.fill_color[3]
        sc.bh_loc_lw = M.width_of(m)
    finally:
        _guard["load"] = False


def write_local(d, pick, st, keys=None):
    """shapes `pick` (bool per shape) of drawing d get these own settings (keys: only those)"""
    if not pick.any():
        return
    keys = keys or ("line", "fill", "lop", "fop", "lw")
    offs = _offs(d)
    pts = np.zeros(len(d.attributes["position"].data), bool)
    for c in np.nonzero(pick)[0]:
        pts[offs[c]:offs[c + 1]] = True
    if "line" in keys:
        vc = _arr(d, "vertex_color", 'POINT', np.float32, 4)
        vc[pts] = list(st["line"][:3]) + [1.0]
        _set(d, "vertex_color", 'POINT', 'FLOAT_COLOR', vc)
    if "fill" in keys:
        fc = _arr(d, "fill_color", 'CURVE', np.float32, 4)
        fc[pick] = list(st["fill"][:3]) + [1.0]
        _set(d, "fill_color", 'CURVE', 'FLOAT_COLOR', fc)
    if "fop" in keys:
        fo = _arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0)
        fo[pick] = st["fop"]
        _set(d, "fill_opacity", 'CURVE', 'FLOAT', fo)
    for key, attr, pt in (("lw", LW, "radius"), ("lop", LOP, "opacity")):
        if key not in keys:
            continue
        f_old = _arr(d, attr, 'CURVE', np.float32, 1, 1.0)
        f_old[f_old <= 1e-6] = 1.0
        f_new = np.where(pick, max(1e-4, float(st[key])), f_old).astype(np.float32)
        ratio = f_new / f_old
        vals = _arr(d, pt, 'POINT', np.float32, 1, 1.0 if pt == "opacity" else 0.01)
        for c in np.nonzero(pick)[0]:
            vals[offs[c]:offs[c + 1]] *= ratio[c]
        if pt == "opacity":
            vals = np.clip(vals, 0.0, 1.0)
        _set(d, pt, 'POINT', 'FLOAT', vals)
        _set(d, attr, 'CURVE', 'FLOAT', f_new)
    flag = _arr(d, LOCAL, 'CURVE', np.int32, 1, 0)
    flag[pick] = 1
    _set(d, LOCAL, 'CURVE', 'INT', flag)


def clear_local(d, pick):
    """shapes that left None: no own colours any more (width / opacity factors undone)"""
    if not pick.any():
        return
    offs = _offs(d)
    pts = np.zeros(len(d.attributes["position"].data), bool)
    for c in np.nonzero(pick)[0]:
        pts[offs[c]:offs[c + 1]] = True
    vc = _arr(d, "vertex_color", 'POINT', np.float32, 4)
    vc[pts] = 0.0
    _set(d, "vertex_color", 'POINT', 'FLOAT_COLOR', vc)
    fc = _arr(d, "fill_color", 'CURVE', np.float32, 4)
    fc[pick] = 0.0
    _set(d, "fill_color", 'CURVE', 'FLOAT_COLOR', fc)
    if "fill_opacity" in d.attributes:
        fo = _arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0)
        fo[pick] = 1.0
        _set(d, "fill_opacity", 'CURVE', 'FLOAT', fo)
    for attr, pt in ((LW, "radius"), (LOP, "opacity")):
        f = _arr(d, attr, 'CURVE', np.float32, 1, 1.0)
        f[f <= 1e-6] = 1.0
        vals = _arr(d, pt, 'POINT', np.float32, 1, 1.0 if pt == "opacity" else 0.01)
        for c in np.nonzero(pick)[0]:
            vals[offs[c]:offs[c + 1]] /= f[c]
        if pt == "opacity":
            vals = np.clip(vals, 0.0, 1.0)
        _set(d, pt, 'POINT', 'FLOAT', vals)
        f[pick] = 1.0
        _set(d, attr, 'CURVE', 'FLOAT', f)
    flag = _arr(d, LOCAL, 'CURVE', np.int32, 1, 0)
    flag[pick] = 0
    _set(d, LOCAL, 'CURVE', 'INT', flag)


def read_local(d, c):
    """the own settings of shape c"""
    offs = _offs(d)
    vc = _arr(d, "vertex_color", 'POINT', np.float32, 4)
    fc = _arr(d, "fill_color", 'CURVE', np.float32, 4)
    fo = _arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0)
    lw = _arr(d, LW, 'CURVE', np.float32, 1, 1.0)
    lop = _arr(d, LOP, 'CURVE', np.float32, 1, 1.0)
    a = offs[c]
    return {"line": tuple(vc[a][:3]) + (1.0,), "fill": tuple(fc[c][:3]) + (1.0,), "fop": float(fo[c]),
            "lw": float(lw[c]) if lw[c] > 1e-6 else 1.0, "lop": float(lop[c]) if lop[c] > 1e-6 else 1.0}


def stamp(ob):
    """every shape that came to None gets the current None settings; every shape that left it loses its own"""
    sc = bpy.context.scene
    nslots = none_slots(ob)
    st = None
    changed = False
    for L in ob.data.layers:
        fr = L.current_frame()
        d = fr.drawing if fr is not None else None
        if d is None or len(d.curve_offsets) <= 1:
            continue
        n = len(d.curve_offsets) - 1
        mi = _arr(d, "material_index", 'CURVE', np.int32, 1, 0)
        flag = _arr(d, LOCAL, 'CURVE', np.int32, 1, 0)
        isn = np.isin(mi, list(nslots)) if nslots else np.zeros(n, bool)
        new = isn & (flag == 0)
        gone = (~isn) & (flag == 1)
        # a shape that is not None never has its own fill opacity; Blender gives NEW shapes 0 here once the
        # drawing holds the attribute (some shape used None) -> their fill was invisible (12-03)
        fo = _arr(d, "fill_opacity", 'CURVE', np.float32, 1, 1.0) if "fill_opacity" in d.attributes else None
        dim = (~isn) & (fo < 0.999) if fo is not None else None
        if not (new.any() or gone.any() or (dim is not None and dim.any())):
            continue
        lock = L.lock
        L.lock = False
        if dim is not None and dim.any():
            fo[dim] = 1.0
            _set(d, "fill_opacity", 'CURVE', 'FLOAT', fo)
        if new.any():
            st = st or current_settings(sc)
            write_local(d, new, st)
        if gone.any():
            clear_local(d, gone)
        L.lock = lock
        changed = True
    if changed:
        ob.data.update_tag()


def selected(ob):
    """[(layer, drawing, bool per shape)] of the selected None shapes (Shape mode)"""
    from .materials import selected_shape_materials
    nslots = none_slots(ob)
    _m, per = selected_shape_materials(ob)
    out = []
    for d, sel, arr in per:
        pick = sel & np.isin(arr, list(nslots))
        if pick.any():
            L = next((x for x in ob.data.layers if x.current_frame() is not None
                      and x.current_frame().drawing is not None
                      and x.current_frame().drawing.as_pointer() == d.as_pointer()), None)
            out.append((L, d, pick))
    return out


def follow(context, ob):
    """the selected None shape's own look shows in the editor (without being written back)"""
    sel = selected(ob)
    if not sel:
        return
    L, d, pick = sel[0]
    st = read_local(d, int(np.nonzero(pick)[0][0]))
    sc = context.scene
    _guard["load"] = True
    try:
        sc.bh_loc_line = st["line"]
        sc.bh_loc_fill = st["fill"]
        sc.bh_loc_fop = st["fop"]
        sc.bh_loc_lop = st["lop"]
        sc.bh_loc_lw = st["lw"]
        m = ob.data.materials[int(_arr(d, "material_index", 'CURVE', np.int32)[int(np.nonzero(pick)[0][0])])]
        sc["bh_loc_tip"] = m.get(NONE_KEY, "") if m is not None else ""
    finally:
        _guard["load"] = False


def _update(key):
    def f(self, context):
        if _guard["load"]:
            return
        ob = core.get_character(context)
        if ob is not None and key in ("line", "fill"):
            sync_brush(context, ob)
        if ob is None or context.mode != 'EDIT_GREASE_PENCIL':
            return
        st = current_settings(context.scene)
        for L, d, pick in selected(ob):
            lock = L.lock if L is not None else False
            if L is not None:
                L.lock = False
            write_local(d, pick, st, keys=(key,))
            if L is not None:
                L.lock = lock
        ob.data.update_tag()
    return f


def set_tip(context, ob, tip):
    """None + tip: the selected None shapes (Shape mode) or what you draw next get this tip"""
    from .materials import slot_of, _write_index, set_current, load_brush
    m = look(context, tip)
    i = slot_of(ob, m)
    context.scene["bh_loc_tip"] = tip
    if context.mode == 'EDIT_GREASE_PENCIL':
        for L, d, pick in selected(ob):
            arr = _arr(d, "material_index", 'CURVE', np.int32)
            arr[pick] = i
            lock = L.lock if L is not None else False
            if L is not None:
                L.lock = False
            _write_index(d, arr)
            if L is not None:
                L.lock = lock
    set_current(ob, m)
    load_brush(context, m)
    ob.data.update_tag()


# ---------------------------------------------------------------- Make Unique copies -> None + their own look
def migrate(context):
    """old unique copies (Make Unique) become None shapes with their colours, and the copies go"""
    from . import materials as M
    n = 0
    for c in [m for m in bpy.data.materials if M.is_child(m)]:
        p = M.parent_of(c)
        g = c.grease_pencil
        try:
            lw = float(M.width_of(c)) / max(1e-6, float(M.width_of(p))) if p is not None else 1.0
        except Exception:                           # noqa: BLE001
            lw = 1.0
        st = {"line": tuple(g.color), "fill": tuple(g.fill_color), "lop": float(g.color[3]),
              "fop": float(g.fill_color[3]), "lw": lw}
        tip = M.tip_of(p or c)
        target = look(context, tip)
        for o in M.gp_objects():
            ci = M.slot_of(o, c, add=False)
            if ci < 0:
                continue
            ti = M.slot_of(o, target)
            for d, arr in M._material_index_arrays(o):
                pick = arr == ci
                if pick.any():
                    new = arr.copy()
                    new[pick] = ti
                    M._write_index(d, new)
                    write_local(d, pick, st)
                    n += 1
        M.replace_everywhere(c, target)
        bpy.data.materials.remove(c)
    return n


@bpy.app.handlers.persistent
def repair_tips(context):
    """materials whose tip name and look disagree (a tip given by name only, by the old ensure_tip) get the
    look of that tip; the None material itself has no tip (its looks do)"""
    from . import materials as M
    n = 0
    b = base()
    if b is not None and b.get(M.TIP_KEY):
        b[M.TIP_KEY] = ""
        n += 1
    for m in bpy.data.materials:
        if m.grease_pencil is None or m.library is not None or (is_none(m) and m is b):
            continue
        tip = M.tip_of(m)
        if not tip or M.is_child(m):
            continue
        try:
            lk = M.look_by_name(context, tip)
        except Exception:                               # noqa: BLE001
            continue
        g = m.grease_pencil
        want = (lk.grease_pencil.mode, lk.grease_pencil.stroke_style) if lk is not None else ('LINE', 'SOLID')
        if (g.mode, g.stroke_style) != want:
            M.apply_tip(context, m, tip)
            n += 1
    return n


def _on_load(*_a):
    def later():
        try:
            from . import core as _c
            if any(o.type == 'GREASEPENCIL' for o in bpy.data.objects):
                ensure_base()
                n = migrate(bpy.context)
                r = repair_tips(bpy.context)
                if r:
                    print(f"Blender Harmony: {r} material tip(s) repaired")
                if n:
                    print(f"Blender Harmony: {n} unique-copy shape group(s) became None shapes")
        except Exception as e:                      # noqa: BLE001
            print("Blender Harmony: None material:", e)
        return None
    bpy.app.timers.register(later, first_interval=0.5)


def _all_looks():
    return [m for m in bpy.data.materials if is_none(m) and m.grease_pencil is not None]


def sync_brush(ctx, ob):
    """None while drawing: the brush ALWAYS draws with the material (never Blender's colour-picker mode - user
    2026-12-02: that mode painted wrong colours and could stay stuck on other materials). So the line shows its
    colour while you draw, the None materials take the current None colours; finished None shapes carry their
    own colours (vertex colour alpha 1 = the material colour doesn't show), so they don't change."""
    for b in bpy.data.brushes:                           # (repair: brushes the old way left in colour mode)
        if b.get("bh_vc"):
            try:
                if b.gpencil_settings is not None:
                    b.gpencil_settings.brush_draw_mode = 'MATERIAL'
                del b["bh_vc"]
            except (AttributeError, TypeError, ValueError):
                pass
    sc = ctx.scene
    line = tuple(sc.bh_loc_line)[:3] + (1.0,)
    fill = tuple(sc.bh_loc_fill)[:3] + (1.0,)
    for m in _all_looks():
        g = m.grease_pencil
        if any(abs(a - b) > 1e-4 for a, b in zip(g.color, line)):
            g.color = line
        if any(abs(a - b) > 1e-4 for a, b in zip(g.fill_color, fill)):
            g.fill_color = fill
    if ctx.mode != 'PAINT_GREASE_PENCIL' or not is_none(ob.active_material):
        return
    try:
        g = ctx.tool_settings.gpencil_paint.brush.gpencil_settings
        if g.brush_draw_mode != 'MATERIAL':
            g.brush_draw_mode = 'MATERIAL'
    except AttributeError:
        pass


def tick(ctx):
    """(the watcher) None exists in a character file; shapes that came to / left None get / lose their look"""
    ob = core.get_character(ctx)
    if ob is None:
        return
    if ctx.mode == 'PAINT_GREASE_PENCIL':
        from . import materials as M
        M.push_smooth(ctx)                               # (any brush: exactly the add-on's Smooth, nothing else)
    sync_brush(ctx, ob)
    if base() is None:
        ensure_base()
    if none_slots(ob):
        stamp(ob)


def register():
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    _on_load()
    S = bpy.types.Scene
    S.bh_loc_line = bpy.props.FloatVectorProperty(name="Line", subtype='COLOR', size=4, min=0, max=1,
                                                  default=(0.05, 0.05, 0.05, 1.0), update=_update("line"),
                                                  description="This shape's own line colour")
    S.bh_loc_fill = bpy.props.FloatVectorProperty(name="Fill", subtype='COLOR', size=4, min=0, max=1,
                                                  default=(1.0, 1.0, 1.0, 1.0), update=_update("fill"),
                                                  description="This shape's own fill colour")
    S.bh_loc_lop = bpy.props.FloatProperty(name="Line Opacity", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                           update=_update("lop"))
    S.bh_loc_fop = bpy.props.FloatProperty(name="Fill Opacity", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                           update=_update("fop"))
    S.bh_loc_lw = bpy.props.FloatProperty(name="Width", default=1.0, min=0.05, soft_max=4.0, update=_update("lw"),
                                          description="This shape's line width (x the drawn width)")


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for p in ("bh_loc_line", "bh_loc_fill", "bh_loc_lop", "bh_loc_fop", "bh_loc_lw"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
