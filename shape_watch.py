"""Shape mode helpers that run after each Pen / move action (like Moho):

* Auto Fill: a new shape gets the current colour's style right away (line, fill or both).
* Auto Weld: let go of an end point on another point and they snap together:
    - on the other end of the same shape  -> the shape closes
    - on the end of another open shape    -> the two become one shape
    - anywhere else on a line / point      -> the point snaps exactly onto it

Blender's Pen is a modal tool we can't hook into, so a light timer looks at the active drawing
whenever no tool is busy and reacts to what changed.
"""
import bpy
import numpy as np
from mathutils import Vector
from . import core

WELD_PX = 12
_state = {}


def reset():
    """Entering Shape: forget old drawings and note the current one right away (a first Pen click that comes
    before the next timer tick must still count as a new shape)."""
    _state.clear()
    _mat["last"] = None
    try:
        prime(bpy.context)
    except Exception as e:
        print("Blender Harmony: prime:", e)


def prime(ctx):
    ob = ctx.active_object
    if ob is None or ob.type != 'GREASEPENCIL':
        return
    for L in ob.data.layers:
        _frames[(ob.name, L.name)] = {f.frame_number for f in L.frames}
    L = ob.data.layers.active
    fr = L.current_frame() if L else None
    d = fr.drawing if fr else None
    if d is None:
        return
    pos, offs, sel = _arrays(d)
    _state[(ob.name, L.name, fr.frame_number)] = {"sig": _signature(pos, offs, sel), "nc": len(offs) - 1,
                                                 "end": _end_info(d, pos, offs, sel)}


_BUSY_WORDS = ("pen", "transform", "translate", "rotate", "resize", "grease", "bh_", "bh.", "select",
               "knife", "extrude", "brush")


def _modal_busy(window):
    """Only tools that edit the drawing count (other add-ons may keep a modal running all the time)."""
    try:
        ops_ = window.modal_operators
    except AttributeError:
        return False
    for o in ops_:
        name = (getattr(o, "bl_idname", "") or "").lower()
        if any(w in name for w in _BUSY_WORDS):
            return True
    return False


def _view(context):
    """The biggest 3D view of the window: (window, area, region, rv3d)."""
    best = None
    for win in context.window_manager.windows:
        for a in win.screen.areas:
            if a.type == 'VIEW_3D':
                if best is None or a.width * a.height > best[1].width * best[1].height:
                    reg = next((r for r in a.regions if r.type == 'WINDOW'), None)
                    if reg is not None:
                        best = (win, a, reg, a.spaces.active.region_3d)
    return best


def _arrays(d):
    n = len(d.attributes["position"].data) if d.attributes.get("position") else 0
    pos = np.zeros(n * 3, dtype=np.float32)
    if n:
        d.attributes["position"].data.foreach_get("vector", pos)
    pos = pos.reshape(-1, 3)
    offs = core.offsets(d)
    sel = np.zeros(n, dtype=bool)
    a = d.attributes.get(".selection")
    if a is not None and len(a.data) == n and a.domain == 'POINT':
        a.data.foreach_get("value", sel)
    elif a is not None and a.domain == 'CURVE':
        cs = np.zeros(len(a.data), dtype=bool)
        a.data.foreach_get("value", cs)
        for c in np.nonzero(cs)[0]:
            sel[offs[c]:offs[c + 1]] = True
    return pos, offs, sel


def _signature(pos, offs, sel):
    idx = np.nonzero(sel)[0]
    return (len(offs) - 1, len(pos), tuple(idx[:8].tolist()),
            tuple(np.round(pos[idx[:8]], 5).ravel().tolist()))


_SELECT_TOOLS = ("builtin.select_box", "builtin.select_lasso", "builtin.select_circle", "builtin.select")


def _gizmo_for_selection(ctx, win, sel):
    """Select mode: Blender's move / rotate / scale gizmo only when 2+ points are selected — with one point
    the gizmo would sit on it and catch the clicks meant for its handles."""
    try:
        t = win.workspace.tools.from_space_view3d_mode('EDIT_GREASE_PENCIL', create=False)
        tid = t.idname if t else None
    except Exception:
        tid = None
    want = tid in _SELECT_TOOLS and int(sel.sum()) >= 2
    for a in win.screen.areas:
        if a.type != 'VIEW_3D':
            continue
        sp = a.spaces.active
        if getattr(sp, "show_gizmo_object_translate", want) != want:
            for attr in ("show_gizmo_object_translate", "show_gizmo_object_rotate", "show_gizmo_object_scale"):
                try:
                    setattr(sp, attr, want)
                except (AttributeError, TypeError):
                    pass
            a.tag_redraw()


def _end_info(d, pos, offs, sel):
    """(curve, its point count, position) when exactly one end point of an open curve is selected."""
    idx = np.nonzero(sel)[0]
    if len(idx) != 1:
        return None
    e = int(idx[0])
    c = int(np.searchsorted(offs, e, side='right') - 1)
    a, b = offs[c], offs[c + 1]
    if e not in (a, b - 1) or core.curve_attr_array(d, "cyclic", bool, False)[c]:
        return None
    return (c, int(b - a), pos[e].copy())


def tick():
    try:
        _tick()
    except Exception as e:          # never break the user's session
        print("Blender Harmony: shape watch:", e)
    try:
        ob = core.get_character(bpy.context)
        split = bool(ob is not None and ob.data.get("bh_split"))
    except Exception:
        split = False
    return 0.04 if (bpy.context.mode == 'EDIT_GREASE_PENCIL' or split) else 0.2


_mode = {"last": None}
_active = {"last": None}


def set_point_select(ctx):
    """Edit works on points (not whole strokes / segments)."""
    try:
        ts = ctx.scene.tool_settings
        if ts.gpencil_selectmode_edit != 'POINT':
            ts.gpencil_selectmode_edit = 'POINT'
    except (AttributeError, TypeError):
        pass
_mat = {"last": None}
_frames = {}            # (object, layer) -> frame numbers seen last time


def _watch_mode(ctx, win):
    """Also when the mode/tool is changed with Blender's own menus (not the Harmony buttons):
    Auto Lock in Draw / Shape, Dope Sheet in Animate, Timeline back otherwise."""
    from . import ops
    try:
        tool = win.workspace.tools.from_space_view3d_mode(ctx.mode, create=False)
        tid = tool.idname if tool else None
    except Exception:
        tid = None
    ob = core.get_character(ctx)
    act = ((ob.name, ob.data.layers.active.name, tuple(L.name for L in ob.data.layers if L.select))
           if ob is not None and ob.data.layers.active else None)
    if act != _active["last"]:
        # the active part changed (also from the layer list / dope sheet): Auto Lock follows it
        _active["last"] = act
        if ob is not None and ctx.mode in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'}:
            ops.apply_autolock(ctx, ob)
    now = (ctx.mode, tid)
    if now == _mode["last"]:
        return
    prev_mode = _mode["last"][0] if _mode["last"] else None
    _mode["last"] = now
    ob = core.get_character(ctx)
    if ob is None:
        return
    if ctx.mode == 'EDIT_GREASE_PENCIL' and prev_mode != 'EDIT_GREASE_PENCIL':
        set_point_select(ctx)
    if ctx.mode in {'PAINT_GREASE_PENCIL', 'EDIT_GREASE_PENCIL'}:
        ops.apply_autolock(ctx, ob)
        ops.bottom_to_timeline(ctx, win.screen)
        if prev_mode == 'OBJECT':
            ops.animate_teardown(ctx, win.screen)
    elif ctx.mode == 'OBJECT' and tid == "bh.animate_tool":
        ops.bottom_to_dopesheet(ctx, win.screen)
        ops.animate_setup(ctx, win.screen)
    else:
        ops.bottom_to_timeline(ctx, win.screen)


_peg_pose = {}


def rebase_peg(peg):
    """A change made by the add-on itself (pivot, parent): not an animation move, don't key it."""
    try:
        _peg_pose[peg.name] = (bpy.context.scene.frame_current,
                               tuple(round(v, 6) for row in core.basis(peg) for v in row))
    except Exception:
        pass


_left = {"frame": None}


@bpy.app.handlers.persistent
def _frame_seen(scene, *_a):
    _left["frame"] = scene.frame_current


@bpy.app.handlers.persistent
def _key_before_leaving(scene, *_a):
    """(12-11) REC: a peg posed by hand and the frame changed before the watcher's next look (0.2 s): key the pose
    on the frame you are LEAVING (it was lost, or ended on another frame's key)"""
    old = _left["frame"]
    if old is None or old == scene.frame_current or not _peg_pose or not getattr(scene, "bh_autokey", False):
        return
    try:
        ctx = bpy.context
        if ctx.screen is not None and ctx.screen.is_animation_playing:
            return
        ob = core.get_character(ctx)
        for peg in (core.selected_pegs(ctx, ob) if ob else []):
            before = _peg_pose.get(peg.name)
            if before is None or before[0] != old:
                continue
            pose = tuple(round(v, 6) for row in core.basis(peg) for v in row)
            if pose == before[1] or core.pose_is_animation(peg, old):
                continue
            for path in ("location", "rotation_euler", "scale"):
                peg.keyframe_insert(path, frame=old, group="Peg")
            _peg_pose[peg.name] = (old, pose)
    except Exception:                                    # noqa: BLE001 (never break a frame change)
        pass


def _autokey_pegs(ctx, win):
    """Animate: when a peg was moved / turned / scaled with the gizmo, key it (Auto Key)."""
    try:
        t = win.workspace.tools.from_space_view3d_mode('OBJECT', create=False)
    except Exception:
        return
    if t is None or t.idname != "bh.animate_tool":
        _peg_pose.clear()
        return
    ob = core.get_character(ctx)
    for peg in (core.selected_pegs(ctx, ob) if ob else []):         # (several when Shift-picked)
        pose = tuple(round(v, 6) for row in core.basis(peg) for v in row)
        before = _peg_pose.get(peg.name)
        if before is None or before[0] != ctx.scene.frame_current:
            _peg_pose[peg.name] = (ctx.scene.frame_current, pose)   # new frame / peg: just remember
            continue
        if before[1] == pose or _modal_busy(win):
            continue
        _peg_pose[peg.name] = (ctx.scene.frame_current, pose)
        if core.pose_is_animation(peg, ctx.scene.frame_current):
            continue                             # the keys moved (timeline), not the peg: nothing to key
        if ctx.scene.bh_autokey:
            core.key_peg(peg)
        elif not core.peg_is_animated(peg):
            core.store_rest(peg)                 # Build (REC off): the move is the new rest pose
        else:                                    # (12-12 rq1) ..also with keys: rest + every key shift along
            core.shift_rest_and_keys(peg, ctx.scene.frame_current)
            _peg_pose[peg.name] = (ctx.scene.frame_current, tuple(round(v, 6) for row in core.basis(peg) for v in row))


def _masks_tick(ctx, win):
    """Lines twins follow their part; matte-only parts stay invisible (faint while you draw on them)."""
    from . import masks
    ob = core.get_character(ctx)
    if ob is None:
        return
    smap = masks.split_map(ob)
    act = ob.data.layers.active
    if act is not None and act.name in smap.values():          # picked the twin (dope sheet / list)
        src = masks.source_of(ob, act)
        if src is not None and src != act:
            ob.data.layers.active = src
    if smap:                                     # also while dragging (in place): the lines follow the colour live
        masks.sync_all(ob, busy=bool(win is not None and _modal_busy(win)))
        from . import switch
        switch.sync_all(ob)
    from . import envelope, envelope_ui
    from .ops import hide_twin_rows
    hide_twin_rows(ctx)
    busy = bool(win is not None and _modal_busy(win))
    envelope_ui.edit_tick(ctx, ob, busy)
    envelope.sync_all(ob, busy=busy)
    if masks.matte_only(ob):
        masks.update_matte_visibility(ctx, ob)
    from . import rig_doctor
    try:
        rig_doctor.tick(ob, busy=busy)
    except Exception as ex:                      # (the doctor must never break the tick)
        print("Blender Harmony · Rig Doctor failed:", ex)


_drawn = {}

# (stage 10, idle CPU) the rig checks below (lines twins, deformers, None colours, Rig Doctor) run only when
# something changed: any depsgraph update / frame change / undo / load marks it; once a second anyway (a safety net)
import time as _time
_dirty = {"v": True, "t": 0.0}


@bpy.app.handlers.persistent
def _on_change(*_a):
    _dirty["v"] = True


def _poke_sig(ctx):
    """what changes without a depsgraph update: a click / tool that only set a value, the mode, the pick"""
    wm = ctx.window_manager
    try:
        last = wm.operators[-1].as_pointer() if len(wm.operators) else 0
    except (IndexError, AttributeError):
        last = 0
    sc = ctx.scene
    return (last, len(wm.operators), ctx.mode, sc.frame_current if sc else 0,
            sc.get(core.SEL_PEG, "") if sc else "", sc.get(core.SEL_LAYER, "") if sc else "",
            ctx.view_layer.objects.active.name if ctx.view_layer and ctx.view_layer.objects.active else "")


def _rig_check_due(win):
    now = _time.monotonic()
    try:
        ps = _poke_sig(bpy.context)
    except Exception:                            # noqa: BLE001
        ps = None
    if ps != _dirty.get("p"):
        _dirty["p"] = ps
        _dirty["v"] = True
    if _dirty["v"] or now - _dirty["t"] > 1.0 or (win is not None and _modal_busy(win)):
        _dirty["v"] = False                      # (cleared BEFORE the checks: what they change marks it again once)
        _dirty["t"] = now
        return True
    return False


def _depth_for_drawn(ctx):
    """3D Order in Draw: a freshly drawn stroke gets its depth (in front of its part's other shapes)."""
    from . import depth
    ob = ctx.active_object
    if not depth.is_on(ob):
        return
    L = ob.data.layers.active
    fr = L.current_frame() if L else None
    d = fr.drawing if fr else None
    if d is None:
        return
    key = (ob.name, L.name, fr.frame_number)
    nc = len(d.curve_offsets) - 1 if len(d.curve_offsets) > 1 else 0
    before = _drawn.get(key)
    _drawn[key] = nc
    if before is not None and nc > before:
        depth.new_curves(ob, L, d, range(before, nc))
        ob.data.update_tag()


def _pegs_in_local_view(ctx):
    """Local view (numpad /) with the character in it: its pegs are in it too - Blender won't move / turn a
    peg that isn't (pegs made after you went into Local view were left out: the gizmo did nothing)."""
    ob = core.get_character(ctx)
    if ob is None:
        return
    pegs = None
    for w in ctx.window_manager.windows:
        for a in w.screen.areas:
            if a.type != 'VIEW_3D':
                continue
            sp = a.spaces.active
            if sp.local_view is None:
                continue
            try:
                if not ob.local_view_get(sp):
                    continue
                pegs = pegs if pegs is not None else core.all_pegs(ob)
                for p in pegs:
                    if not p.local_view_get(sp):
                        p.local_view_set(sp, True)
            except (RuntimeError, ReferenceError, TypeError):
                pass


def _tick():
    ctx = bpy.context
    due = True
    win0 = ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)
    if win0 is not None and getattr(ctx, "scene", None) is not None:
        try:
            _watch_mode(ctx, win0)
        except Exception as e:
            print("Blender Harmony: mode watch:", e)
    try:
        _pegs_in_local_view(ctx)
    except Exception as e:
        print("Blender Harmony: local view:", e)
    if ctx.mode == 'OBJECT' and win0 is not None:
        try:
            _autokey_pegs(ctx, win0)
        except Exception as e:
            print("Blender Harmony: auto key:", e)
    if win0 is not None:
        try:
            from . import tools2d
            tools2d.follow_tool(ctx, win0)
            tools2d.watch_brush(ctx, win0)
            tools2d.check_split(ctx, win0)
        except Exception as e:
            print("Blender Harmony: tools:", e)
        try:
            from .harmony_tools import watch_tool
            watch_tool(ctx, win0)
        except Exception as e:
            print("Blender Harmony: tool watch:", e)
        try:
            from .canvas_extra import keep_onion
            keep_onion(ctx)
        except Exception as e:
            print("Blender Harmony: onion:", e)
        due = _rig_check_due(win0)
        try:
            if due and not (win0 is not None and _modal_busy(win0)):
                from .localcol import tick as _loc_tick
                _loc_tick(ctx)
        except Exception as e:
            print("Blender Harmony: None material:", e)
        try:
            from .materials import follow_selection
            follow_selection(ctx, core.get_character(ctx))
        except Exception as e:
            print("Blender Harmony: material follows selection:", e)
        try:                                     # Animate: only the picked peg selected (Blender's click-select
            from .tool import tool_active          # re-selected the character: R turned all of it)
            if ctx.mode == 'OBJECT' and tool_active(ctx) and ctx.scene.bh_part_selected:
                pn = ctx.scene.get(core.SEL_PEG, "")
                ch = core.get_character(ctx)
                if pn and ch is not None and ch.select_get():
                    from .ops import _only_peg_selected
                    _only_peg_selected(pn, ch.name)
        except Exception as e:
            print("Blender Harmony: animate selection:", e)
        try:
            from . import materials
            materials.follow_brush(ctx, win0)
            materials.ensure_order()
        except Exception as e:
            print("Blender Harmony: material brush:", e)
    try:
        if win0 is None or due:
            _masks_tick(ctx, win0)
    except Exception as e:
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        print("Blender Harmony: masks:", e, f"({tb.filename.rsplit('/', 1)[-1]}:{tb.lineno})")
    if ctx.mode == 'PAINT_GREASE_PENCIL':
        try:
            _depth_for_drawn(ctx)
        except Exception as e:
            print("Blender Harmony: depth:", e)
    if ctx.mode != 'EDIT_GREASE_PENCIL':
        if _state:
            _state.clear()
        _mat["last"] = None
        return
    ob = ctx.active_object
    if ob is None or ob.type != 'GREASEPENCIL':
        return
    win = ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)
    if win is None or _modal_busy(win):
        return
    L = ob.data.layers.active
    if L is None:
        return
    lkey = (ob.name, L.name)
    frames_now = {f.frame_number for f in L.frames}
    frames_before = _frames.get(lkey)
    _frames[lkey] = frames_now              # (also while the layer is still empty: its first drawing is new)
    fr = L.current_frame()
    d = fr.drawing if fr else None
    if d is None:
        return
    key = (ob.name, L.name, fr.frame_number)
    pos, offs, sel = _arrays(d)
    _gizmo_for_selection(ctx, win, sel)
    # like Moho: picking another colour while shapes are selected gives them that colour
    mi = ob.active_material_index
    if _mat["last"] is not None and _mat["last"] != (ob.name, mi) and _mat["last"][0] == ob.name and sel.any():
        v = _view(ctx)
        if v is not None:
            from .ops import paint_selected
            with _ops(ctx, v):
                paint_selected(bpy.context)
            pos, offs, sel = _arrays(d)
    _mat["last"] = (ob.name, mi)
    sig = _signature(pos, offs, sel)
    prev = _state.get(key)
    just_made = (fr.frame_number not in frames_before) if frames_before is not None else len(frames_now) == 1
    if prev is None and just_made:
        # the Pen just made this frame (auto-key / drawing on an empty frame). It is either blank or a copy
        # of the previous frame; anything after the copied shapes is the new shape.
        nc_now = len(offs) - 1
        older = [f for f in L.frames if f.frame_number < fr.frame_number and f.drawing]
        base = 0
        if older:
            src = max(older, key=lambda f: f.frame_number).drawing
            n_src = len(src.curve_offsets) - 1
            base = n_src if nc_now >= n_src else 0       # (an exact copy: none of its shapes is new)
        prev = {"sig": (0, 0, (), ()), "nc": base, "end": None}
    _state[key] = {"sig": sig, "nc": len(offs) - 1, "end": _end_info(d, pos, offs, sel)}
    if prev is None or prev["sig"] == sig:
        return
    sc = ctx.scene
    changed = False
    # Our Pen click never grabs other shapes (select_point off), but then Blender drops the selection
    # after adding a point: select the new end again so the next click continues the same shape.
    if not sel.any() and prev.get("end"):
        c, n_before, old_pos = prev["end"]
        if c < len(offs) - 1 and offs[c + 1] - offs[c] == n_before + 1:
            a, b = offs[c], offs[c + 1]
            new_end = a if np.abs(pos[b - 1] - old_pos).sum() < 1e-6 else b - 1
            _select_points(d, [new_end])
            pos, offs, sel = _arrays(d)
            sig = _signature(pos, offs, sel)
            _state[key] = {"sig": sig, "nc": len(offs) - 1, "end": _end_info(d, pos, offs, sel)}
            changed = True
    # Clicking right on another shape's point while drawing: Blender starts a new one-point curve there.
    # The user meant "next point of my shape" -> attach it to the shape in progress (Auto Weld snaps it).
    nc = len(offs) - 1
    if nc == prev["nc"] + 1 and prev.get("end") and offs[-1] - offs[-2] == 1 and sel.sum() == 1 and sel[-1]:
        c, n_before, old_pos = prev["end"]
        if c < nc - 1 and offs[c + 1] - offs[c] == n_before:
            a, b = offs[c], offs[c + 1]
            e = b - 1 if np.abs(pos[b - 1] - old_pos).sum() < 1e-6 else a
            v = _view(ctx)
            if v is not None:
                new_pos = pos[-1].copy()
                _join(ctx, ob, d, v, c, int(e), nc - 1, int(offs[-2]), move=False)
                pos, offs, sel = _arrays(d)
                hit = np.nonzero(np.abs(pos - new_pos).sum(1) < 1e-6)[0]
                if len(hit):
                    _select_points(d, [int(hit[-1])], ob)
                pos, offs, sel = _arrays(d)
                prev = dict(prev, nc=len(offs) - 1)       # not a new shape: no auto fill
                changed = True
    nc = len(offs) - 1
    if nc > prev["nc"]:
        changed |= auto_fill(ob, d, range(prev["nc"], nc))
        from . import depth
        if depth.is_on(ob):
            depth.new_curves(ob, L, d, range(prev["nc"], nc))
            changed = True
    from . import depth as _depth
    if _depth.is_on(ob) and sel.any():
        sel_curves = sorted({int(np.searchsorted(offs, i, side='right') - 1) for i in np.nonzero(sel)[0]})
        if _depth.unify(d, sel_curves):
            pos, offs, sel = _arrays(d)
            changed = True
    moved_or_added = sig[1] > prev["sig"][1] or (sig[2] == prev["sig"][2] and sig[3] != prev["sig"][3])
    if sc.bh_autoweld and sel.sum() == 1 and moved_or_added:
        v = _view(ctx)
        if v is not None:
            changed |= auto_weld(ctx, ob, L, d, v)
    if changed:
        pos, offs, sel = _arrays(d)
        _state[key] = {"sig": _signature(pos, offs, sel), "nc": len(offs) - 1,
                       "end": _end_info(d, pos, offs, sel)}
        ob.data.update_tag()
        for a in win.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()


# ---------------------------------------------------------------- auto fill
def auto_fill(ob, d, new_curves):
    """New curves fresh from the Pen get the active colour's style."""
    from .ops import stroke_type_for
    mat = ob.active_material
    if mat is None:
        return False
    kind = stroke_type_for(mat)
    offs = core.offsets(d)
    fill = core.curve_attr_array(d, "fill_id", np.int32)
    idx = [c for c in new_curves if offs[c + 1] - offs[c] <= 4 and fill[c] == 0]
    if not idx:
        return False
    core.style_curves(d, idx, kind, material_index=ob.active_material_index)
    return True


# ---------------------------------------------------------------- auto weld
def _bezier_samples(pos, hl, hr, a, b, cyclic, n=12):
    """Points along a bezier curve (world-free, layer space) with their segment index."""
    out = []
    idx = list(range(a, b))
    segs = list(zip(idx[:-1], idx[1:])) + ([(idx[-1], idx[0])] if cyclic and len(idx) > 2 else [])
    t = np.linspace(0, 1, n)[:, None]
    for i, j in segs:
        p0, p1, p2, p3 = pos[i], hr[i], hl[j], pos[j]
        pts = ((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + (t ** 3) * p3
        out.append(pts)
    return np.vstack(out) if out else np.zeros((0, 3))


def auto_weld(ctx, ob, L, d, view):
    win, area, region, rv3d = view
    pos, offs, sel = _arrays(d)
    e = int(np.nonzero(sel)[0][0])
    c = int(np.searchsorted(offs, e, side='right') - 1)
    a, b = offs[c], offs[c + 1]
    cyc = core.curve_attr_array(d, "cyclic", bool, False)
    if cyc[c] or e not in (a, b - 1):
        return False
    m = np.array(core.layer_world_matrix(ob, L))
    world = (np.c_[pos, np.ones(len(pos))] @ m.T)[:, :3]
    scr = core.project_points(region, rv3d, world)
    me = scr[e]
    if np.isnan(me).any():
        return False

    def near(i):
        return not np.isnan(scr[i]).any() and float(((scr[i] - me) ** 2).sum()) <= WELD_PX ** 2

    other_end = a if e == b - 1 else b - 1
    # 1. back on its own start: close the shape
    if b - a >= 3 and near(other_end):
        return _close_shape(ctx, ob, d, view, e)
    # 2. on the end of another open shape: join them
    for c2 in range(len(offs) - 1):
        if c2 == c or cyc[c2] or b - a < 2:
            continue
        a2, b2 = offs[c2], offs[c2 + 1]
        for t in {a2, b2 - 1}:
            if near(t):
                return _join(ctx, ob, d, view, c, e, c2, t)
    # 3. on any other point: snap onto it
    best, bd = None, WELD_PX ** 2
    for i in range(len(pos)):
        if a <= i < b:
            continue
        if not np.isnan(scr[i]).any():
            dd = float(((scr[i] - me) ** 2).sum())
            if dd <= bd:
                best, bd = i, dd
    if best is not None:
        _move_point(d, e, pos[best])
        return True
    # 4. on the line of another shape: snap onto the line
    hl = d.attributes.get("handle_left")
    hr = d.attributes.get("handle_right")
    ctype = core.curve_attr_array(d, "curve_type", np.int8)
    if hl is not None and hr is not None:
        H = np.zeros(len(pos) * 3, dtype=np.float32)
        hl.data.foreach_get("vector", H)
        HL = H.reshape(-1, 3).copy()
        hr.data.foreach_get("vector", H)
        HR = H.reshape(-1, 3).copy()
    best_p, bd = None, WELD_PX ** 2
    for c2 in range(len(offs) - 1):
        if c2 == c:
            continue
        a2, b2 = offs[c2], offs[c2 + 1]
        if b2 - a2 < 2:
            continue
        if ctype[c2] == 2 and hl is not None:
            samp = _bezier_samples(pos, HL, HR, a2, b2, cyc[c2], n=24)
        else:
            idx = list(range(a2, b2)) + ([a2] if cyc[c2] else [])
            samp = np.vstack([np.linspace(pos[i], pos[j], 16) for i, j in zip(idx[:-1], idx[1:])])
        sw = (np.c_[samp, np.ones(len(samp))] @ m.T)[:, :3]
        ss = core.project_points(region, rv3d, sw)
        dd = ((ss - me) ** 2).sum(1)
        dd[np.isnan(dd)] = np.inf
        k = int(np.argmin(dd))
        if dd[k] <= bd:
            best_p, bd = samp[k], float(dd[k])
    if best_p is not None:
        _move_point(d, e, best_p)
        return True
    return False


def _move_point(d, i, target):
    """Move point i (and its handles) so it sits exactly on target."""
    pos = d.attributes["position"]
    old = Vector(pos.data[i].vector)
    target = Vector(target)
    target.y = old.y                     # (3D Order: a point keeps its own shape's depth)
    delta = target - old
    if delta.length < 1e-7:
        return
    pos.data[i].vector = Vector(target)
    for h in ("handle_left", "handle_right"):
        a = d.attributes.get(h)
        if a is not None:
            a.data[i].vector = Vector(a.data[i].vector) + delta


def _ops(ctx, view):
    win, area, region, rv3d = view
    if win is None:                     # tests / background
        import contextlib
        return contextlib.nullcontext()
    return ctx.temp_override(window=win, area=area, region=region)


def _clear_selection(d):
    a = d.attributes.get(".selection")
    if a is None:
        if not len(d.attributes["position"].data) if d.attributes.get("position") else True:
            return
        a = d.attributes.new(".selection", 'BOOLEAN', 'POINT')
    a.data.foreach_set("value", np.zeros(len(a.data), dtype=bool))


def _select_points(d, idx, ob=None):
    """Select exactly these points of `d` (and nothing anywhere else: Blender's ops work on every layer)."""
    if ob is not None:
        for L in ob.data.layers:
            for fr in L.frames:
                o = fr.drawing
                if o is None or o == d:
                    continue
                _clear_selection(o)      # (no selection attribute would mean "all selected")
    n = len(d.attributes["position"].data)
    a = d.attributes.get(".selection")
    if a is not None and a.domain != 'POINT':
        d.attributes.remove(a)
        a = None
    if a is None:
        a = d.attributes.new(".selection", 'BOOLEAN', 'POINT')
    m = np.zeros(n, dtype=bool)
    m[list(idx)] = True
    a.data.foreach_set("value", m)


def _close_shape(ctx, ob, d, view, e):
    from .ops import paint_selected
    pos, offs, sel = _arrays(d)
    c = int(np.searchsorted(offs, e, side='right') - 1)
    a, b = offs[c], offs[c + 1]
    _select_points(d, [e], ob)
    with _ops(ctx, view):
        bpy.ops.grease_pencil.dissolve(type="POINTS")
    _select_points(d, [a], ob)
    with _ops(ctx, view):
        bpy.ops.grease_pencil.select_linked()
        bpy.ops.grease_pencil.cyclical_set(type='CLOSE', subdivide_cyclic_segment=False)
        if ob.active_material is not None:
            paint_selected(bpy.context)
        bpy.ops.grease_pencil.select_all(action='DESELECT')   # ready for the next shape
    return True


def _join(ctx, ob, d, view, c, e, c2, t, move=True):
    """Join curve c (end point e) to curve c2 (end point t) into one open curve."""
    pos, offs, sel = _arrays(d)
    if move:
        _move_point(d, e, pos[t])
    a, b = offs[c], offs[c + 1]
    a2, b2 = offs[c2], offs[c2 + 1]
    e_is_end = e == b - 1
    t_is_start = t == a2
    first, second = (c, c2) if c < c2 else (c2, c)
    # Blender joins curves in index order: end of `first` -> start of `second`.
    want_e_end = c == first
    flip = []
    if e_is_end != want_e_end:
        flip.append(c)
    if t_is_start != want_e_end:          # t must be the start of `second`, or the end of `first`
        flip.append(c2)
    for cc in flip:
        _select_points(d, range(offs[cc], offs[cc + 1]), ob)
        with _ops(ctx, view):
            bpy.ops.grease_pencil.stroke_switch_direction()
    pos, offs, sel = _arrays(d)
    _select_points(d, list(range(offs[c], offs[c + 1])) + list(range(offs[c2], offs[c2 + 1])), ob)
    with _ops(ctx, view):
        bpy.ops.grease_pencil.join_selection(type='JOINSTROKES')
    # drop the doubled point at the joint
    pos, offs, sel = _arrays(d)
    for k in range(len(offs) - 1):
        p = pos[offs[k]:offs[k + 1]]
        if len(p) > 2:
            dup = np.nonzero((np.abs(p[1:] - p[:-1]).sum(1) < 1e-6))[0]
            if len(dup):
                _select_points(d, [offs[k] + int(dup[0]) + 1], ob)
                with _ops(ctx, view):
                    bpy.ops.grease_pencil.dissolve(type="POINTS")
                break
    pos, offs, sel = _arrays(d)
    _select_points(d, [])
    return True


_HANDLERS = ("depsgraph_update_post", "frame_change_post", "undo_post", "redo_post", "load_post")


def register():
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=1.0, persistent=True)
    for h in _HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        if _on_change not in lst:
            lst.append(_on_change)
    for lst, fn in ((bpy.app.handlers.frame_change_pre, _key_before_leaving),
                    (bpy.app.handlers.frame_change_post, _frame_seen)):
        if fn not in lst:
            lst.append(fn)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    for h in _HANDLERS:
        lst = getattr(bpy.app.handlers, h)
        if _on_change in lst:
            lst.remove(_on_change)
    for lst, fn in ((bpy.app.handlers.frame_change_pre, _key_before_leaving),
                    (bpy.app.handlers.frame_change_post, _frame_seen)):
        if fn in lst:
            lst.remove(fn)
