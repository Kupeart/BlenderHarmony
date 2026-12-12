"""3D Order: parts are drawn in the order of their real depth (front = closer to the camera), so a part moved
back in depth really goes behind — also while animating (the order follows the pegs every frame, also in renders).

How: Blender keeps drawing by the layer list (the clean 2D way: no flicker between lines and fills, masks exact);
the add-on re-orders the layer list by each part's depth (the average depth of its drawing, in the world) whenever
the frame or the scene changes. Inside a part the shape order is as usual (later = in front, PgUp / PgDn).
A part's lines twin always stays right above its colour.
"""
import bpy
import numpy as np
from . import core

FLAG = "bh_depth_sort"
NUDGE = 0.01              # PgUp / PgDn in 3D Order: a part moves this far past its neighbour in depth


def is_on(ob):
    return ob is not None and ob.type == 'GREASEPENCIL' and bool(ob.data.get(FLAG))


def _layer_depth(ob, L):
    """Average depth (world Y; the camera looks along +Y, so smaller = in front) of the part's current drawing."""
    fr = L.current_frame()
    d = fr.drawing if fr else None
    pos = d.attributes.get("position") if d is not None else None
    M = np.array(core.layer_world_matrix(ob, L))
    if pos is None or not len(pos.data):
        return float(M[1, 3])
    P = np.zeros(len(pos.data) * 3, np.float32)
    pos.data.foreach_get("vector", P)
    c = P.reshape(-1, 3).mean(0)
    return float((M @ np.r_[c, 1.0])[1])


def depths(ob):
    return {L.name: _layer_depth(ob, L) for L in ob.data.layers}


def wanted_order(ob):
    """Layer names bottom -> top: far parts first; ties keep the current order; twins right above their part."""
    from . import masks
    from . import envelope
    smap = masks.split_map(ob)
    twins = set(smap.values())
    rider = {}                                       # part -> deformer layers that sit right above it
    defs = set()
    for e in envelope.envelopes(ob):
        D = envelope.layer_of(ob, e)
        if D is None:
            continue
        defs.add(D.name)
        names = envelope.env_layers(e)
        if names:
            rider.setdefault(names[0], []).append(D.name)
    cur = [L.name for L in ob.data.layers]
    ride = {s: masks.stack_of(ob, s)[1:] for s in smap}        # masked parts + lines, right above the colour
    riding = {n for v in ride.values() for n in v}
    holes = set(masks.holes_map(ob))
    base = [n for n in cur if n not in twins and n not in defs and n not in riding and n not in holes]
    dep = {L.name: _layer_depth(ob, L) for L in ob.data.layers if L.name in base}
    order = sorted(base, key=lambda n: (-round(dep[n], 4), cur.index(n)))
    out = []
    for n in order:
        out.append(n)
        if n in smap:
            out += [x for x in ride[n] if x not in out]
        out += rider.pop(n, [])
    for n in cur:                                    # deformers of no part / anything left: keep them (on top)
        if n not in out:
            out.append(n)
    return out


def sort_layers(ob):
    want = wanted_order(ob)
    cur = [L.name for L in ob.data.layers]
    if want == cur:
        return False
    layers = ob.data.layers
    act = layers.active
    for name in want:                                   # bottom first, each to the top
        layers.move_top(layers[name])
    if act is not None:
        layers.active = act
    ob.data.update_tag()
    return True


def nudge(ob, L, direction):
    """3D Order: PgUp / PgDn / ▲▼ move the part in depth past its neighbour (the list follows the depth)."""
    from . import masks
    dep = depths(ob)
    twins = core.aux_layer_names(ob)
    others = [d for n, d in dep.items() if n != L.name and n not in twins]
    me = dep[L.name]
    if direction in {'UP', 'TOP'}:                      # forward = smaller Y
        front = [d for d in others if d <= me]
        if not front:
            return False
        target = (min(front) if direction == 'TOP' else max(front)) - NUDGE
    else:
        back = [d for d in others if d >= me]
        if not back:
            return False
        target = (max(back) if direction == 'BOTTOM' else min(back)) + NUDGE
    for X in (L, ob.data.layers.get(masks.split_map(ob).get(L.name, ""))):
        if X is not None:
            t = list(X.translation)
            t[1] += target - me
            X.translation = t
    sort_layers(ob)
    return True


# ---------------------------------------------------------------- keep the order while the scene / frame changes
_busy = {"on": False}


def _tool_busy():
    """A Blender tool (move / rotate / pen…) is running: changing the layer list under it is not safe."""
    try:
        from .shape_watch import _modal_busy
        return any(_modal_busy(w) for w in bpy.context.window_manager.windows)
    except Exception:
        return False


def _resort_all():
    if _busy["on"] or _tool_busy():
        return
    _busy["on"] = True
    try:
        for ob in bpy.data.objects:
            if ob.type == 'GREASEPENCIL' and ob.data.get(FLAG):
                sort_layers(ob)
    except Exception as e:
        print("Blender Harmony: 3D order:", e)
    finally:
        _busy["on"] = False


def _rendering():
    try:
        return bpy.app.is_job_running('RENDER')
    except Exception:
        return False


def _later():
    """Re-sort right after the update, in the main loop (never while Blender is evaluating the scene), and only
    in Animate / object mode: in Draw / Shape nothing moves in depth and the drawing being edited stays put."""
    try:
        if bpy.context.mode == 'OBJECT':
            _resort_all()
    except Exception as e:
        print("Blender Harmony: 3D order:", e)
    return None


def _defer():
    if not bpy.app.timers.is_registered(_later):
        bpy.app.timers.register(_later, first_interval=0.0)


@bpy.app.handlers.persistent
def _on_frame(scene, depsgraph=None):
    if _rendering():
        _resort_all()                 # a render frame: the order must be right for this very frame
    else:
        _defer()


@bpy.app.handlers.persistent
def _on_update(scene, depsgraph=None):
    if not _rendering():
        _defer()


@bpy.app.handlers.persistent
def _on_load(*args):
    """Files from the earlier 3D Order (Blender's per-stroke depth): switch them to the clean order-by-depth."""
    for gp in bpy.data.grease_pencils:
        if getattr(gp, "stroke_depth_order", '2D') == '3D' and not gp.get(FLAG):
            gp[FLAG] = 1
            gp.stroke_depth_order = '2D'


class BH_OT_toggle_depth(bpy.types.Operator):
    bl_idname = "bh.toggle_depth"
    bl_label = "3D Order"
    bl_description = ("3D Order: parts are drawn in the order of their real depth (a part moved back goes behind, "
                      "also while animating). Off: the layer list decides, as usual")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        gp = ob.data
        if gp.get(FLAG):
            gp[FLAG] = 0
            self.report({'INFO'}, "Order: layer list")
        else:
            gp[FLAG] = 1
            sort_layers(ob)
            self.report({'INFO'}, "Order: by depth (front parts on top, follows the animation)")
        gp.stroke_depth_order = '2D'          # always drawn by the list: clean lines, exact masks
        for a in context.screen.areas:
            a.tag_redraw()
        return {'FINISHED'}


def draw_header(self, context):
    if context.mode not in {'EDIT_GREASE_PENCIL', 'PAINT_GREASE_PENCIL', 'OBJECT'}:
        return
    ob = core.get_character(context)
    if ob is None:
        return
    self.layout.operator("bh.toggle_depth", text="3D Order", icon='SORT_DESC', depress=is_on(ob))


# (the earlier per-shape depth is gone: shapes keep their plane, their order is their index)
def new_curves(ob, L, d, curves):
    return


def unify(d, curves):
    return False


def refresh(ob):
    if is_on(ob):
        sort_layers(ob)


def refresh_layer(ob, L):
    refresh(ob)


classes = (BH_OT_toggle_depth,)


def register():
    bpy.types.VIEW3D_HT_header.append(draw_header)
    bpy.app.handlers.frame_change_post.append(_on_frame)
    bpy.app.handlers.depsgraph_update_post.append(_on_update)
    bpy.app.handlers.load_post.append(_on_load)


def unregister():
    try:
        bpy.types.VIEW3D_HT_header.remove(draw_header)
    except Exception:
        pass
    for lst, fn in ((bpy.app.handlers.frame_change_post, _on_frame),
                    (bpy.app.handlers.depsgraph_update_post, _on_update),
                    (bpy.app.handlers.load_post, _on_load)):
        if fn in lst:
            lst.remove(fn)
