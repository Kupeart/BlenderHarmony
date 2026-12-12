"""Shape editing in Select mode (Q): grab a point or a curve handle and drag it, like Moho.

* drag a point: it moves (if it is part of the selection, the whole selection moves)
* drag a handle: it moves; the opposite handle stays in line (aligned)
      Alt  = break the angle (handles become free -> sharp corner)
      Shift = put the two handles back in line
* Ctrl / Shift / Alt + click on a line: a new point there (the shape doesn't change)
* press on empty space: the normal Box / Lasso / Circle selection runs
"""
import bpy
import numpy as np
from mathutils import Vector, Matrix
from . import core

GRAB_PX = 9
FREE, AUTO, VECTOR, ALIGN = 0, 1, 2, 3


def _drawings(ob):
    """(layer, drawing) that can be edited now: visible, unlocked, current frame."""
    out = []
    for L in ob.data.layers:
        if core.hidden(L) or L.lock:
            continue
        fr = L.current_frame()
        if fr and fr.drawing:
            out.append((L, fr.drawing))
    return out


def _vec(d, name):
    a = d.attributes.get(name)
    n = len(d.attributes["position"].data)
    if a is None or len(a.data) != n:
        return None
    buf = np.zeros(n * 3, dtype=np.float32)
    a.data.foreach_get("vector", buf)
    return buf.reshape(-1, 3)


def _set_vec(d, name, arr):
    d.attributes[name].data.foreach_set("vector", np.ascontiguousarray(arr, dtype=np.float32).ravel())


def _sel(d):
    n = len(d.attributes["position"].data)
    a = d.attributes.get(".selection")
    m = np.zeros(n, dtype=bool)
    if a is None:
        return m
    if a.domain == 'POINT' and len(a.data) == n:
        a.data.foreach_get("value", m)
    else:
        offs = core.offsets(d)
        cs = np.zeros(len(a.data), dtype=bool)
        a.data.foreach_get("value", cs)
        for c in np.nonzero(cs)[0]:
            m[offs[c]:offs[c + 1]] = True
    return m


def _set_sel(d, mask):
    a = d.attributes.get(".selection")
    if a is not None and a.domain != 'POINT':
        d.attributes.remove(a)
        a = None
    if a is None:
        a = d.attributes.new(".selection", 'BOOLEAN', 'POINT')
    a.data.foreach_set("value", np.asarray(mask, dtype=bool))


def _offsets(d):
    offs = core.offsets(d)
    return offs


def _world(ob, L, pts):
    m = np.array(core.layer_world_matrix(ob, L))
    return (np.c_[pts, np.ones(len(pts))] @ m.T)[:, :3]


def hit_test(context, ob, region, rv3d, mouse):
    """Nearest point or handle under the mouse: (layer, drawing, kind, index) — kind POINT / LEFT / RIGHT.
    Handles count only on curves that have a selected point (that is where they are drawn)."""
    best, bd = None, GRAB_PX * GRAB_PX
    mx, my = mouse
    for L, d in _drawings(ob):
        pos = _vec(d, "position")
        if pos is None or not len(pos):
            continue
        scr = core.project_points(region, rv3d, _world(ob, L, pos))
        dd = (scr[:, 0] - mx) ** 2 + (scr[:, 1] - my) ** 2
        dd[np.isnan(dd)] = np.inf
        i = int(np.argmin(dd))
        if dd[i] <= bd:
            best, bd = (L, d, 'POINT', i), float(dd[i])
        sel = _sel(d)
        if not sel.any():
            continue
        offs = _offsets(d)
        ctype = core.curve_attr_array(d, "curve_type", np.int8)
        live = np.zeros(len(pos), dtype=bool)
        for c in range(len(offs) - 1):
            if ctype[c] == 2 and sel[offs[c]:offs[c + 1]].any():
                live[offs[c]:offs[c + 1]] = True
        live &= ~core.no_handle_points(d, len(pos))       # corner / helper points have no handles to grab
        for kind, name in (('LEFT', "handle_left"), ('RIGHT', "handle_right")):
            H = _vec(d, name)
            if H is None:
                continue
            hs = core.project_points(region, rv3d, _world(ob, L, H))
            hd = (hs[:, 0] - mx) ** 2 + (hs[:, 1] - my) ** 2
            hd[np.isnan(hd) | ~live] = np.inf
            j = int(np.argmin(hd))
            if hd[j] < bd:             # strictly closer than the point (a handle sitting on its point loses)
                best, bd = (L, d, kind, j), float(hd[j])
    return best


def _get_type(d, side, i):
    a = d.attributes.get(f"handle_type_{side}")
    return a.data[i].value if a is not None else ALIGN


def _set_type(d, side, i, v):
    a = d.attributes.get(f"handle_type_{side}")
    if a is None:
        a = d.attributes.new(f"handle_type_{side}", 'INT8', 'POINT')
    a.data[i].value = v


def insert_on_line(context, ob, region, rv3d, mouse, px=10):
    """Shift / Alt + click on a line in Edit: a new point there. The curve is split exactly (de Casteljau), so the
    shape doesn't change. Returns True when a point was added."""
    from . import curvedata as cd, shapes_extra as sx
    best = None
    mx, my = mouse
    T = np.linspace(0, 1, 33)
    for L, d in _drawings(ob):
        pos = _vec(d, "position")
        if pos is None or not len(pos):
            continue
        offs = _offsets(d)
        cyc = core.curve_attr_array(d, "cyclic", bool, False)
        ctype = core.curve_attr_array(d, "curve_type", np.int8)
        HL, HR = _vec(d, "handle_left"), _vec(d, "handle_right")
        M = np.array(core.layer_world_matrix(ob, L))
        for c in range(len(offs) - 1):
            a, b = offs[c], offs[c + 1]
            idx = list(range(a, b))
            segs = list(zip(idx[:-1], idx[1:])) + ([(idx[-1], idx[0])] if cyc[c] and len(idx) > 2 else [])
            for k, i in segs:
                if ctype[c] == 2 and HL is not None:
                    p0, p1, p2, p3 = pos[k], HR[k], HL[i], pos[i]
                    t = T[:, None]
                    pts = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
                else:
                    pts = pos[k] + (pos[i] - pos[k]) * T[:, None]
                scr = core.project_points(region, rv3d, _world(ob, L, pts))
                dd = (scr[:, 0] - mx) ** 2 + (scr[:, 1] - my) ** 2
                dd[np.isnan(dd)] = np.inf
                j = int(np.argmin(dd))
                if 0 < j < len(T) - 1 and dd[j] <= px * px and (best is None or dd[j] < best[0]):
                    best = (float(dd[j]), d, c, k - a, i - a, float(T[j]), ctype[c] == 2 and HL is not None)
    if best is None:
        return False
    _, d, c, k, i, t, bez = best
    data = cd.read(d)
    per = sx._split_lists(data)
    pc = per[c]
    at = sx._insert_helper(pc, k, i, t, bez)
    for key in ("bh_helper", "bh_helper_t"):
        if key in pc:
            pc[key][at] = 0
    out = sx._join_lists(data, per)
    mask = np.zeros(out.n_points, dtype=bool)
    mask[out.offs[c] + at] = True
    sx._set_selection(out, mask)
    cd.write(d, out)
    for L2, d2 in _drawings(ob):                       # only the new point is selected
        if d2 != d:
            _set_sel(d2, np.zeros(len(d2.attributes["position"].data), dtype=bool))
    ob.data.update_tag()
    return True


class BH_OT_point_drag(bpy.types.Operator):
    bl_idname = "bh.point_drag"
    bl_label = "Move Point / Handle"
    bl_description = ("Drag a point or a curve handle. On a handle: Alt = sharp corner (break), "
                      "Shift = smooth again (handles in line)")
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def invoke(self, context, event):
        ob = context.active_object
        region, rv3d = context.region, context.region_data
        if ob is None or ob.type != 'GREASEPENCIL' or region is None or rv3d is None or region.type != 'WINDOW':
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        hit = hit_test(context, ob, region, rv3d, mouse)
        if hit is None:
            if (event.shift or event.alt or event.ctrl) and insert_on_line(context, ob, region, rv3d, mouse):
                context.area.tag_redraw()
                return {'FINISHED'}            # Shift / Alt + click on a line: a new point there
            return {'PASS_THROUGH'}            # empty space: box / lasso / circle select
        L, d, kind, i = hit
        self.ob, self.kind, self.i = ob, kind, i
        self.layer_name = L.name
        self.region, self.rv3d = region, rv3d
        self.start_mouse = Vector(mouse)
        self.moved = False
        self.toggle_off = False
        if kind == 'POINT':
            sel = _sel(d)
            if event.shift:
                if sel[i]:
                    self.toggle_off = True     # Shift-click on a selected point (no drag) deselects it
                else:
                    sel[i] = True
                    _set_sel(d, sel)
            elif not sel[i]:
                for L2, d2 in _drawings(ob):     # only this point
                    m = np.zeros(len(d2.attributes["position"].data), dtype=bool)
                    if d2 == d:
                        m[i] = True
                    _set_sel(d2, m)
            ob.data.update_tag()
        # remember everything we may change (Esc puts it back)
        self.saved = []
        for L2, d2 in _drawings(ob):
            item = {"layer": L2.name, "d": d2, "pos": _vec(d2, "position").copy(),
                    "hl": None if _vec(d2, "handle_left") is None else _vec(d2, "handle_left").copy(),
                    "hr": None if _vec(d2, "handle_right") is None else _vec(d2, "handle_right").copy(),
                    "sel": _sel(d2).copy(),
                    "m": np.array(core.layer_world_matrix(ob, L2))}
            self.saved.append(item)
        self.target = next(s for s in self.saved if s["d"] == d)
        if kind != 'POINT':
            side = 'left' if kind == 'LEFT' else 'right'
            self.side, self.other = side, ('right' if side == 'left' else 'left')
            self.types0 = (_get_type(d, side, i), _get_type(d, self.other, i))
            H = self.target["hl" if side == 'left' else "hr"]
            O = self.target["hr" if side == 'left' else "hl"]
            p = self.target["pos"][i]
            self.other_len = float(np.linalg.norm(O[i] - p))
            grab_local = H[i]
        else:
            grab_local = self.target["pos"][i]
        m = Matrix(self.target["m"].tolist())
        self.grab_world = m @ Vector(grab_local.tolist())
        self.normal = core.plane_normal(ob)
        self.plane0 = core.mouse_on_plane(region, rv3d, mouse, self.grab_world, self.normal)
        context.window.cursor_modal_set('SCROLL_XY')
        context.window_manager.modal_handler_add(self)
        self._header(context, event)
        return {'RUNNING_MODAL'}

    def _header(self, context, event):
        if self.kind == 'POINT':
            txt = "Move point   ·   Esc: cancel"
        else:
            txt = "Move handle   ·   Alt: sharp corner (break)   ·   Shift: smooth (in line)   ·   Esc: cancel"
        context.area.header_text_set(txt)

    def _apply(self, context, event):
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if not self.moved and (Vector(mouse) - self.start_mouse).length < 3:
            return
        self.moved = True
        now = core.mouse_on_plane(self.region, self.rv3d, mouse, self.grab_world, self.normal)
        delta_w = now - self.plane0
        if self.kind == 'POINT':
            for s in self.saved:
                d = s["d"]
                mask = _sel(d)
                if not mask.any():
                    continue
                inv3 = np.linalg.inv(s["m"][:3, :3])
                dl = inv3 @ np.array(delta_w)
                pos = s["pos"].copy()
                pos[mask] += dl
                _set_vec(d, "position", pos)
                for key, name in (("hl", "handle_left"), ("hr", "handle_right")):
                    if s[key] is not None:
                        H = s[key].copy()
                        H[mask] += dl
                        _set_vec(d, name, H)
        else:
            s = self.target
            d, i = s["d"], self.i
            inv = np.linalg.inv(s["m"])
            wt = np.array(self.grab_world + delta_w)
            local = (inv @ np.r_[wt, 1.0])[:3]
            p = s["pos"][i]
            mine_key, other_key = ("hl", "hr") if self.side == 'left' else ("hr", "hl")
            H = s[mine_key].copy()
            O = s[other_key].copy()
            H[i] = local
            t_mine, t_other = self.types0
            if event.alt:
                t_mine = t_other = FREE
            elif event.shift or t_mine != FREE or t_other != FREE:
                t_mine = t_other = ALIGN
            if t_mine == ALIGN:
                v = p - local
                ln = np.linalg.norm(v)
                if ln > 1e-9:
                    O[i] = p + v / ln * (self.other_len if self.other_len > 1e-9 else ln)
            else:
                O[i] = s[other_key][i]
            _set_type(d, self.side, i, t_mine)
            _set_type(d, self.other, i, t_other)
            _set_vec(d, "handle_left" if self.side == 'left' else "handle_right", H)
            _set_vec(d, "handle_right" if self.side == 'left' else "handle_left", O)
        for s in self.saved:
            if hasattr(s["d"], "tag_positions_changed"):
                s["d"].tag_positions_changed()
        self.ob.data.update_tag()
        context.area.tag_redraw()

    def _restore(self):
        for s in self.saved:
            d = s["d"]
            _set_vec(d, "position", s["pos"])
            if s["hl"] is not None:
                _set_vec(d, "handle_left", s["hl"])
            if s["hr"] is not None:
                _set_vec(d, "handle_right", s["hr"])
            _set_sel(d, s["sel"])
        if self.kind != 'POINT':
            d = self.target["d"]
            _set_type(d, self.side, self.i, self.types0[0])
            _set_type(d, self.other, self.i, self.types0[1])
        self.ob.data.update_tag()

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'MOUSEMOVE', 'LEFT_ALT', 'RIGHT_ALT', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self._apply(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if not self.moved and self.toggle_off:
                d = self.target["d"]
                sel = _sel(d)
                sel[self.i] = False
                _set_sel(d, sel)
                self.ob.data.update_tag()
            self._end(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._restore()
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (BH_OT_point_drag,)
