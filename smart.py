"""Smart Actions (prototype, 2026-12-02) - the user's design: the controller comes first (the other way round from
Moho), then the action it plays.

* A Smart Action = a short animation of the rig's pegs (move / turn / scale) + Switch Peg replacements, made on
  its OWN frames (not the main timeline), played by a controller: the controller's position picks the action's
  frame. Several actions add up; two actions may share a controller (left / right halves).
* Controllers (Slider · 2D Pad · Dial) are drawn on the canvas (Draw / Rig rooms) and dragged in Animate; their
  values are custom properties on the character object (keyable with Rec: a head turn can be animated).
* Playing never touches the main keys: the offsets go to each peg's DELTA transforms (delta_location /
  delta_rotation_euler / delta_scale), written whenever the frame or a controller changes. A replacement switch
  goes to the Switch Peg's bh_sa_slot / bh_sa_on, which its folder drivers read.
* Set Action: the action's frames live far past the scene (base frame 500000 + 2000 per action) in the pegs'
  normal animation while you edit - all the usual tools work there. Confirm samples them into the action (an
  offset per peg per frame, + the raw keys for a later re-edit) and clears them out again.

Storage: JSON in the character object's "bh_smart"; controller values in its "bh_c_<id>_x" / "_y"."""
import json
import math
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from . import core

KEY = "bh_smart"
EDIT = "bh_sa_edit"                  # scene: the action being edited (json)
BASE0, STEP = 500000, 2000
TYPES = (('SLIDER', "Slider", "A line with a knob, -1 to 1"),
         ('PAD', "2D Pad", "A joystick: X and Y each -1 to 1 (an action listens to X or Y)"),
         ('DIAL', "Dial", "A smart bone: turn it, the value is an angle (degrees)"))
CH = (("loc", "location", 3), ("rot", "rotation_euler", 3), ("scl", "scale", 3))
_st = {"handle": None, "busy": False, "hover": None, "live": {}, "cache": {}}


# ---------------------------------------------------------------- data
def data(ob):
    try:
        d = json.loads(ob.get(KEY, "") or "{}")
    except ValueError:
        d = {}
    d.setdefault("folders", [])
    d.setdefault("actions", [])
    d.setdefault("controllers", [])
    d.setdefault("sel", "")
    return d


def save(ob, d):
    ob[KEY] = json.dumps(d)


def peek(ob):
    """data(ob) for reading only (playing / drawing every frame): parsed once per change"""
    raw = ob.get(KEY, "") or ""
    c = _st["cache"].get(ob.as_pointer())
    if c is None or c[0] != raw:
        c = (raw, data(ob))
        _st["cache"][ob.as_pointer()] = c
    return c[1]


# ---------------------------------------------------------------- pegs by id (renaming a peg keeps its actions)
def peg_uid(p):
    u = p.get("bh_uid")
    if not u:
        import uuid
        u = uuid.uuid4().hex[:12]
        p["bh_uid"] = u
    return u


def peg_map(ob, d=None):
    """key (peg id, or the name in older actions) -> peg. A copied peg carries its original's id: the one whose
    name the actions remember keeps it, the copy gets a new one"""
    d = d if d is not None else peek(ob)
    hint = d.get("pegs", {})
    by = {}
    pegs = core.all_pegs(ob)
    for p in pegs:
        u = p.get("bh_uid")
        if u:
            by.setdefault(u, []).append(p)
    m = {}
    for u, ps in by.items():
        if len(ps) > 1:
            keep = next((p for p in ps if p.name == hint.get(u)), ps[0])
            for p in ps:
                if p is not keep:
                    try:
                        del p["bh_uid"]
                        peg_uid(p)
                    except Exception:                    # noqa: BLE001 - (read-only while rendering)
                        pass
            ps = [keep]
        m[u] = ps[0]
    for p in pegs:
        m.setdefault(p.name, p)
    return m


def _new_id(items, p):
    have = {x["id"] for x in items}
    i = 1
    while f"{p}{i}" in have:
        i += 1
    return f"{p}{i}"


def action(d, aid):
    return next((a for a in d["actions"] if a["id"] == aid), None)


def controller(d, cid):
    return next((c for c in d["controllers"] if c["id"] == cid), None)


def prop_name(cid, axis):
    return f"bh_c_{cid}_{axis.lower()}"


def value(ob, cid, axis, frame=None):
    """the controller's value now (its keys if it has any; while it is dragged: where the knob is)"""
    live = _st["live"].get((ob.as_pointer(), cid, axis))
    if live is not None:
        return live
    path = f'["{prop_name(cid, axis)}"]'
    ad = ob.animation_data
    if ad is not None and ad.action is not None:
        fc = _fcurve(ob, path, 0)
        if fc is not None and len(fc.keyframe_points):
            return float(fc.evaluate(bpy.context.scene.frame_current if frame is None else frame))
    return float(ob.get(prop_name(cid, axis), 0.0))


def _fcurves(obj):
    """every F-Curve of the object's action (Blender 5 slotted actions: its slot's channelbag)"""
    ad = obj.animation_data
    if ad is None or ad.action is None:
        return []
    act = ad.action
    try:
        slot = ad.action_slot
        for lay in act.layers:
            for st in lay.strips:
                cb = st.channelbag(slot) if slot is not None else None
                if cb is not None:
                    return list(cb.fcurves)
    except AttributeError:
        pass
    try:
        return list(act.fcurves)
    except AttributeError:
        return []


def _fcurve(obj, path, index):
    return next((f for f in _fcurves(obj) if f.data_path == path and f.array_index == index), None)


def editing(context=None):
    sc = (context or bpy.context).scene
    try:
        return json.loads(sc.get(EDIT, "") or "{}") or None
    except ValueError:
        return None


# ---------------------------------------------------------------- playing
def _u(a, v):
    s, e = float(a.get("start", 0.0)), float(a.get("end", 1.0))
    if abs(e - s) < 1e-9:
        return 0.0
    return min(1.0, max(0.0, (v - s) / (e - s)))


def _wanted(a):
    """(while a corner is posed only its controller's side actions play, at the corner)"""
    only = _st.get("only")
    return only is None or a.get("id") in only


def act_u(ob, a, c, frame=None):
    """how far along an action is now (0..1). A Pad corner (360 grid): bilinear |x|*|y| on its own quarter"""
    force = _st.get("force") or {}

    def val(ax):
        if c["id"] == force.get("cid") and ax in force:
            return force[ax]
        return value(ob, c["id"], ax, frame)
    if a.get("corner"):
        sx, sy = a["corner"]
        return min(1.0, max(0.0, val("X") * sx)) * min(1.0, max(0.0, val("Y") * sy))
    return _u(a, val(a.get("axis", "X")))


CORNERS = {(-1, 1): ("Up-Left", "\u2196"), (1, 1): ("Up-Right", "\u2197"), (-1, -1): ("Down-Left", "\u2199"),
           (1, -1): ("Down-Right", "\u2198")}


def free_corners(d, c):
    """(360 grid) the Pad corners that can get a pose: both of its sides have an action, no corner pose yet"""
    if c is None or c["type"] != 'PAD':
        return []
    sides = side_actions(d, c)
    have = {tuple(a["corner"]) for a in ctrl_actions(d, c["id"]) if a.get("corner")}
    return [k for k in CORNERS if ("X", k[0]) in sides and ("Y", k[1]) in sides and k not in have]


def add_corner(ob, cid, sx, sy, frames=12):
    """a corner pose of a Pad: plays on top of its two side actions, only toward that corner -> its id"""
    d = data(ob)
    c = controller(d, cid)
    if c is None or (sx, sy) not in free_corners(d, c):
        return None
    aid = new_action(ob, f"{c['name']} {CORNERS[(sx, sy)][0].lower()}", cid, "X", 0.0, 1.0, frames)
    d = data(ob)
    a = action(d, aid)
    a["corner"] = [sx, sy]
    a["fresh"] = True
    d["sel"] = aid
    save(ob, d)
    return aid


# ---------------------------------------------------------------- sides (12-03 plan): a controller is a knob
# with sides; each side holds one action that starts in the middle. A slider with ONE action runs start -> end
# ("full": -1 -> 1); the + beyond its start turns it into two sides.
SIDES = {'SLIDER': (("X", -1), ("X", 1)), 'DIAL': (("X", -1), ("X", 1)),
         'PAD': (("X", -1), ("X", 1), ("Y", -1), ("Y", 1))}
SIDE_NAME = {("X", -1): "Left", ("X", 1): "Right", ("Y", -1): "Down", ("Y", 1): "Up"}
ARROW = {("X", -1): "\u2190", ("X", 1): "\u2192", ("Y", -1): "\u2193", ("Y", 1): "\u2191"}


def is_full(a):
    return abs(float(a.get("start", 0)) + 1) < 1e-6 and abs(float(a.get("end", 1)) - 1) < 1e-6


def side_of(a):
    """(axis, sign) of an action that starts in the middle, else None"""
    s, e = float(a.get("start", 0.0)), float(a.get("end", 1.0))
    if abs(s) < 1e-6 and abs(e) > 1e-6:
        return (a.get("axis", "X") or "X", 1 if e > 0 else -1)
    return None


def ctrl_actions(d, cid):
    return [a for a in d["actions"] if a.get("ctrl") == cid]


def range_text(a, c):
    """an action's range in words: 'start -> end', '-> Right', 'turn left 90 deg'"""
    kind = c["type"] if c else 'SLIDER'
    if a.get("corner"):
        nm, arrow = CORNERS.get(tuple(a["corner"]), ("corner", ""))
        return f"{arrow} {nm} (corner)"
    if is_full(a):
        return "start \u2192 end"
    sd = side_of(a)
    if sd is not None:
        if kind == 'DIAL':
            return f"turn {'right' if sd[1] > 0 else 'left'} {abs(float(a['end'])):g}\u00b0"
        if kind == 'SLIDER':
            return f"{ARROW[sd]} {SIDE_NAME[sd]}"
        return f"{ARROW[sd]} {SIDE_NAME[sd]}"
    nm = {-1.0: "Left", 0.0: "Middle", 1.0: "Right"}
    s, e = float(a.get("start", 0)), float(a.get("end", 1))
    return f"{nm.get(s, f'{s:g}')} \u2192 {nm.get(e, f'{e:g}')}"


def side_actions(d, c):
    """{(axis, sign): action} of a controller ('full' slider: its action on both sides)"""
    out = {}
    for a in ctrl_actions(d, c["id"]):
        if a.get("corner"):
            continue
        if is_full(a):
            out[("X", -1)] = out[("X", 1)] = a
            continue
        sd = side_of(a)
        if sd is not None:
            out.setdefault(sd, a)
        else:                                            # an old free range: the side its end is on
            e = float(a.get("end", 1))
            out.setdefault((a.get("axis", "X") or "X", 1 if e > 0 else -1), a)
    return out


def free_sides(d, c):
    """the sides a + can add an action to"""
    acts = ctrl_actions(d, c["id"])
    if not acts:
        return []
    if c["type"] == 'SLIDER' and any(is_full(a) for a in acts):
        return [("X", -1)] if len(acts) == 1 else []
    taken = side_actions(d, c)
    return [s for s in SIDES[c["type"]] if s not in taken]


def _remap_ctrl(ob, cid, axis, fn):
    """the controller's value and keys through fn (a full slider turning into two sides)"""
    pn = prop_name(cid, axis)
    ob[pn] = float(fn(float(ob.get(pn, 0.0))))
    fc = _fcurve(ob, f'["{pn}"]', 0)
    if fc is not None:
        for k in fc.keyframe_points:
            k.co.y = fn(k.co.y)
            k.handle_left.y = fn(k.handle_left.y)
            k.handle_right.y = fn(k.handle_right.y)
        fc.update()


def add_side(ob, cid, axis, sign, frames=12):
    """+ on a controller's empty side: a new action there -> its id (a full slider becomes two sides first)"""
    d = data(ob)
    c = controller(d, cid)
    if c is None:
        return None
    acts = ctrl_actions(d, cid)
    unsplit = None
    if c["type"] == 'SLIDER':
        for a in acts:
            if is_full(a):                               # its knob range halves: start -> middle, end stays
                a["start"], a["end"] = 0.0, 1.0
                save(ob, d)
                _remap_ctrl(ob, cid, "X", lambda v: (v + 1.0) / 2.0)
                axis, sign = "X", -1
                unsplit = a["id"]
        d = data(ob)
    end = float(sign)
    if c["type"] == 'DIAL':
        deg = next((abs(float(a["end"])) for a in acts if abs(float(a.get("end", 0))) > 1e-6), 90.0)
        end = sign * deg
    name = f"{c['name']} {SIDE_NAME[(axis, sign)].lower()}"
    aid = new_action(ob, name, cid, axis, 0.0, end, frames)
    d = data(ob)
    d["sel"] = aid
    a = action(d, aid)
    a["fresh"] = True                                    # (Cancel before its first Confirm: the + is undone)
    if unsplit:
        a["unsplit"] = unsplit
    save(ob, d)
    return aid


def undo_add_side(ob, aid):
    """Cancel right after a +: the new action goes, a slider that was split becomes one full action again"""
    d = data(ob)
    a = action(d, aid)
    if a is None or not a.get("fresh"):
        return
    other = action(d, a.get("unsplit", ""))
    cid = a.get("ctrl")
    d["actions"].remove(a)
    act = bl_action(ob, a)
    if act is not None:
        bpy.data.actions.remove(act)
    if other is not None:
        other["start"], other["end"] = -1.0, 1.0
    d["sel"] = other["id"] if other is not None else (d["actions"][0]["id"] if d["actions"] else "")
    save(ob, d)
    if other is not None:
        _remap_ctrl(ob, cid, "X", lambda v: v * 2.0 - 1.0)


def _sample(arr, t):
    n = len(arr)
    if n == 0:
        return None
    if n == 1:
        return np.array(arr[0], float)
    t = min(max(t, 0.0), n - 1.0)
    i = int(math.floor(t))
    j = min(i + 1, n - 1)
    f = t - i
    return np.array(arr[i], float) * (1 - f) + np.array(arr[j], float) * f


# ---------------------------------------------------------------- deformers (Envelope / Puppet) in Smart Actions
# A deformer's pose lives in its layer's keyframes (mesh points). Set Action keys it on the action's frames like a
# peg; Confirm samples the points into the action (a movement per point per frame) and takes the keys out again.
# Playing writes the summed movement into a 3rd spline of the deformer's curve, which its node group adds on top
# of the live points (no keys there: renders get it too).
def _envs(ob):
    from . import envelope as env
    return [e for e in env.envelopes(ob) if env.n_points(e) >= 3 and env.layer_of(ob, e) is not None]


def env_offsets(ob, frame=None, key="env"):
    """{deformer name: (n, 3) movement every Smart Action adds now} (key "envb": (2n, 3) edge-bend change,
    left bends then right bends)"""
    d = peek(ob)
    out = {}
    for a in d["actions"]:
        if not a.get(key):
            continue
        c = controller(d, a.get("ctrl", ""))
        if c is None:
            continue
        if not _wanted(a):
            continue
        t = act_u(ob, a, c, frame) * int(a.get("frames", 12))
        for name, rows in a[key].items():
            s_ = _sample(rows, t)
            if s_ is None:
                continue
            s_ = np.asarray(s_, float).reshape(-1, 3)
            o = out.get(name)
            out[name] = s_ if o is None or o.shape != s_.shape else o + s_
    return out


def point_offsets(ob, frame=None):
    """{layer: {attr: (n, 3)}}: the line points' movement every Smart Action adds now (Point keys)"""
    from . import pointkeys as pk
    d = peek(ob)

    def t_of(a):
        c = controller(d, a.get("ctrl", ""))
        if c is None:
            return None
        if not _wanted(a):
            return None
        return act_u(ob, a, c, frame) * int(a.get("frames", 12))
    return pk.offsets(d["actions"], t_of)


def _pk_aux(ob):
    from . import masks
    return core.deformer_layer_names(ob) | set(masks.holes_map(ob))


def _write_env_offset(e, O, Bd=None):
    """O: the points' movement; Bd (2n, 3): the edge bends' change (the 3rd spline's handles - its points)"""
    from . import envelope as env
    cu = e.data
    n = env.n_points(e)
    if len(cu.splines) < 2 or n < 3:
        return
    if O is None or O.shape != (n, 3):
        O = np.zeros((n, 3))
    if Bd is None or Bd.shape != (2 * n, 3):
        Bd = np.zeros((2 * n, 3))
    HL, HR = O + Bd[:n], O + Bd[n:]
    sp = cu.splines[2] if len(cu.splines) > 2 else None
    if sp is not None and len(sp.bezier_points) != n:
        cu.splines.remove(sp)
        sp = None
    if sp is None:
        if not max(np.abs(O).max(), np.abs(Bd).max()) > 1e-9:
            return
        sp = cu.splines.new('BEZIER')
        sp.bezier_points.add(n - 1)
        for bp in sp.bezier_points:
            bp.handle_left_type = bp.handle_right_type = 'FREE'
    now = np.array([bp.co[:] for bp in sp.bezier_points], float).reshape(-1, 3)
    nl = np.array([bp.handle_left[:] for bp in sp.bezier_points], float).reshape(-1, 3)
    nr = np.array([bp.handle_right[:] for bp in sp.bezier_points], float).reshape(-1, 3)
    if max(np.abs(now - O).max(), np.abs(nl - HL).max(), np.abs(nr - HR).max()) < 1e-7:
        return
    for bp, o, hl, hr in zip(sp.bezier_points, O, HL, HR):
        bp.co, bp.handle_left, bp.handle_right = Vector(o), Vector(hl), Vector(hr)
    cu.update_tag()


def _env_pose_at(e, frame):
    from . import envelope as env
    env._set_live_now(e, frame)
    return env.live_array(e)


def _env_bends_at(e, frame):
    """(2n, 3): left then right edge bends at this frame (call right after _env_pose_at)"""
    from . import envelope as env
    BL, BR = env.bends(e)
    return np.concatenate([BL, BR])


def _env_unlocked(ob, e, fn):
    from . import envelope as env
    L = env.layer_of(ob, e)
    was = L.lock
    L.lock = False
    try:
        fn(L)
    finally:
        L.lock = was


# ---------------------------------------------------------------- the Blender Action behind each Smart Action
# (12-03, user: 'it should work on EVERYTHING animated within the timeframe, like Moho'). Each Smart Action is a
# real Blender Action ('SA · <name>', in the Dope Sheet's Action Editor), one slot per rig item it moves (pegs,
# the character object, its Grease Pencil data - layer opacity / tint / transforms -, its materials). Keys live on
# the action's own far frames (base B .. B + frames). Playing adds each channel's change since frame B on top of
# your own animation: pegs through their DELTA transforms, anything else through a small additive F-Modifier on
# its own F-Curve (or straight onto the value when it isn't animated). Written before each frame is evaluated:
# no lag, renders get it. Deformers: the 3rd-spline bridge above.
SA_PREFIX = "SA · "
PEG_PATHS = {"location": "loc", "rotation_euler": "rot", "scale": "scl"}
APPLIED = "bh_sa_applied"            # character object: json {channel: offset written straight on / "m" = modifier}


def bl_action(ob, a, create=False):
    act = bpy.data.actions.get(a.get("bl", "")) if a.get("bl") else None
    if act is None and create:
        act = bpy.data.actions.new(f"{SA_PREFIX}{a['name']}")
        act.use_fake_user = True
        a["bl"] = act.name
    return act


def _bag(act, slot, create=False):
    if not len(act.layers):
        if not create:
            return None
        act.layers.new("Layer")
    lay = act.layers[0]
    if not len(lay.strips):
        if not create:
            return None
        lay.strips.new(type='KEYFRAME')
    try:
        return lay.strips[0].channelbag(slot, ensure=create)
    except (TypeError, RuntimeError):
        return None


def _ref_key(ref):
    return json.dumps(ref, sort_keys=True)


def _rig_ids(ob):
    """[(ref, ID)] every rig item a Smart Action may animate"""
    out = [({"k": "ob"}, ob), ({"k": "data"}, ob.data)]
    out += [({"k": "peg", "uid": peg_uid(p)}, p) for p in core.all_pegs(ob)]
    out += [({"k": "mat", "n": m.name}, m) for m in ob.data.materials if m is not None]
    return out


def _resolve(ob, ref, pm=None):
    k = ref.get("k")
    if k == "ob":
        return ob
    if k == "data":
        return ob.data
    if k == "peg":
        return (pm if pm is not None else peg_map(ob)).get(ref.get("uid", ""))
    if k == "mat":
        return bpy.data.materials.get(ref.get("n", ""))
    return None


def _slot_of(act, ident):
    return next((s for s in act.slots if s.identifier == ident), None)


def _slot_for(act, a, ref, idb, create=False):
    key = _ref_key(ref)
    for ident, r in (a.get("smap") or {}).items():
        if _ref_key(r) == key:
            s = _slot_of(act, ident)
            if s is not None:
                return s
    if not create:
        return None
    s = act.slots.new(id_type=idb.id_type, name=idb.name[:60])
    a.setdefault("smap", {})[s.identifier] = ref
    return s


def _channels(ob, a, pm=None):
    """[(ID, ref, F-Curve)] the action's keys"""
    act = bl_action(ob, a)
    if act is None:
        return []
    out = []
    slots = {s.identifier: s for s in act.slots}                 # (12-05 speed: one look, not one per channel)
    if not len(act.layers) or not len(act.layers[0].strips):
        return []
    strip = act.layers[0].strips[0]
    for ident, ref in (a.get("smap") or {}).items():
        s = slots.get(ident)
        idb = _resolve(ob, ref, pm)
        if s is None or idb is None:
            continue
        try:
            cb = strip.channelbag(s, ensure=False)
        except (TypeError, RuntimeError):
            cb = None
        if cb is not None:
            out += [(idb, ref, fc) for fc in cb.fcurves]
    return out


def recorded(ob, a):
    """{peg id: {"loc" / "rot" / "scl" / "slot"}} what the action moves on the pegs"""
    out = {}
    for _idb, ref, fc in _channels(ob, a):
        if ref.get("k") != "peg":
            continue
        kind = PEG_PATHS.get(fc.data_path) or ("slot" if fc.data_path == '["bh_slot"]' else None)
        ys = [k.co.y for k in fc.keyframe_points]
        if kind and ys and max(ys) - min(ys) > 1e-6:
            out.setdefault(ref["uid"], set()).add(kind)
    return out


def has_content(ob, a):
    return bool(a.get("env") or a.get("envb") or a.get("pts")) or any(True for _x in _channels(ob, a))


def _migrate(ob):
    """actions from before 12-03 (sampled peg offsets + raw keys) -> a Blender Action with the same keys"""
    d0 = peek(ob)
    if not any(not a.get("bl") and (a.get("raw") or a.get("deltas") or a.get("slots")) for a in d0["actions"]):
        return
    d = data(ob)
    pm = peg_map(ob, d)
    for a in d["actions"]:
        if a.get("bl") or not (a.get("raw") or a.get("deltas") or a.get("slots")):
            continue
        act = bl_action(ob, a, create=True)
        B = int(a.get("base", 0))

        def curve(uid, path, i):
            p = pm.get(uid)
            if p is None:
                return None
            cb = _bag(act, _slot_for(act, a, {"k": "peg", "uid": peg_uid(p)}, p, create=True), create=True)
            return cb.fcurves.find(path, index=i) or cb.fcurves.new(path, index=i)
        if a.get("raw"):
            for r in a["raw"]:
                fc = curve(r["peg"], r["path"], r["index"])
                if fc is None:
                    continue
                for k in r["keys"]:
                    kp = fc.keyframe_points.insert(B + k[0], k[1])
                    if len(k) > 2:
                        try:
                            kp.interpolation = k[2]
                        except TypeError:
                            pass
        else:
            for uid, ch in (a.get("deltas") or {}).items():
                for k, path, n in CH:
                    rows = ch.get(k)
                    for i in range(n if rows else 0):
                        fc = curve(uid, path, i)
                        if fc is not None:
                            for f, row in enumerate(rows):
                                fc.keyframe_points.insert(B + f, row[i])
            for uid, sl in (a.get("slots") or {}).items():
                fc = curve(uid, '["bh_slot"]', 0)
                if fc is not None:
                    for f, x in enumerate(sl):
                        fc.keyframe_points.insert(B + f, float(x)).interpolation = 'CONSTANT'
        for k in ("raw", "deltas", "slots"):
            a.pop(k, None)
    save(ob, d)


# ---- playing
def _gather(ob, frame=None):
    """-> ({peg name: {"loc","rot","scl","slot"}}, {channel: offset}, {channel: ID}) of every Smart Action now"""
    d = peek(ob)
    pm = peg_map(ob, d)
    pegs, gen, ids = {}, {}, {}
    for a in d["actions"]:
        if not a.get("bl"):
            continue
        c = controller(d, a.get("ctrl", ""))
        if c is None:
            continue
        if not _wanted(a):
            continue
        u = act_u(ob, a, c, frame)
        B = int(a["base"])
        t = u * int(a.get("frames", 12))
        for idb, ref, fc in _channels(ob, a, pm):
            path, i = fc.data_path, fc.array_index
            v0, vt = fc.evaluate(B), fc.evaluate(B + t)
            if ref["k"] == "peg" and path in PEG_PATHS:
                o = pegs.get(idb.name) or pegs.setdefault(idb.name, {"loc": np.zeros(3), "rot": np.zeros(3), "scl": np.ones(3),
                                               "slot": None})
                k = PEG_PATHS[path]
                if k == "scl":
                    o[k][i] *= vt / v0 if abs(v0) > 1e-9 else 1.0
                else:
                    o[k][i] += vt - v0
            elif ref["k"] == "peg" and path == '["bh_slot"]':
                if u > 1e-6 and any(abs(k.co.y - v0) > 1e-6 for k in fc.keyframe_points):
                    o = pegs.get(idb.name) or pegs.setdefault(idb.name, {"loc": np.zeros(3), "rot": np.zeros(3), "scl": np.ones(3),
                                                   "slot": None})
                    o["slot"] = int(round(vt))
            elif abs(vt - v0) > 1e-9:
                ch = f"{_ref_key(ref)}\t{path}\t{i}"
                gen[ch] = gen.get(ch, 0.0) + (vt - v0)
                ids[ch] = idb
    return pegs, gen, ids


def offsets(ob, frame=None):
    """{peg name: {"loc","rot","scl","slot"}} - what every Smart Action adds to the pegs now"""
    return _gather(ob, frame)[0]


def _owner(idb, path):
    if path.startswith('["'):
        return idb, path
    head, sep, attr = path.rpartition('.')
    if not sep:
        return idb, path
    try:
        return idb.path_resolve(head), attr
    except ValueError:
        return None, None


def _get(idb, path, i):
    o, attr = _owner(idb, path)
    if o is None:
        return None
    try:
        v = o[attr[2:-2]] if attr.startswith('["') else getattr(o, attr)
    except (KeyError, AttributeError, TypeError):
        return None
    try:
        return float(v[i])
    except TypeError:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    except (IndexError, ValueError):
        return None


def _cast(val, cur):
    if isinstance(cur, bool):
        return bool(round(val))
    if isinstance(cur, int):
        return int(round(val))
    return float(val)


def _set(idb, path, i, val):
    o, attr = _owner(idb, path)
    if o is None:
        return
    try:
        if attr.startswith('["'):
            key = attr[2:-2]
            cur = o[key]
            if hasattr(cur, "__len__") and not isinstance(cur, str):
                cur[i] = _cast(val, cur[i])
            else:
                o[key] = _cast(val, cur)
            return
        cur = getattr(o, attr)
        if hasattr(cur, "__len__") and not isinstance(cur, str):
            arr = list(cur)
            arr[i] = _cast(val, arr[i])
            setattr(o, attr, arr)
        else:
            setattr(o, attr, _cast(val, cur))
    except (AttributeError, TypeError, KeyError, IndexError, ValueError):
        pass


def _our_mod(fc):
    for m in fc.modifiers:
        if m.type == 'GENERATOR' and m.use_additive and m.mode == 'POLYNOMIAL' and m.poly_order == 1 \
                and abs(m.coefficients[1]) < 1e-12 and not m.use_restricted_range:
            return m
    return None


def _set_mod(fc, val):
    m = _our_mod(fc)
    if abs(val) < 1e-12:
        if m is not None:
            fc.modifiers.remove(m)
        return
    if m is None:
        m = fc.modifiers.new('GENERATOR')
        m.use_additive = True
        m.poly_order = 1
        m.coefficients[1] = 0.0
        m.show_expanded = False
    if abs(m.coefficients[0] - val) > 1e-9:
        m.coefficients[0] = val


def _apply_generic(ob, gen, ids):
    reg = json.loads(ob.get(APPLIED, "{}") or "{}")
    pm = None
    for ch in set(reg) | set(gen):
        new = float(gen.get(ch, 0.0))
        rk, path, i = ch.split("\t")
        i = int(i)
        idb = ids.get(ch)
        if idb is None:
            pm = pm if pm is not None else peg_map(ob)
            try:
                idb = _resolve(ob, json.loads(rk), pm)
            except ValueError:
                idb = None
        if idb is None:
            reg.pop(ch, None)
            continue
        fc = _fcurve(idb, path, i)                       # its own animation: an additive modifier on it
        if fc is not None:
            _set_mod(fc, new)
            if abs(new) < 1e-12:
                reg.pop(ch, None)
            else:
                reg[ch] = "m"
            continue
        last = reg.get(ch, 0.0)
        last = last if isinstance(last, (int, float)) else 0.0
        if abs(new - last) > 1e-9:
            cur = _get(idb, path, i)
            if cur is None:
                reg.pop(ch, None)
                continue
            _set(idb, path, i, cur - last + new)
        if abs(new) < 1e-12:
            reg.pop(ch, None)
        else:
            reg[ch] = new
    s = json.dumps(reg, sort_keys=True)
    if (ob.get(APPLIED, "{}") or "{}") != s:
        ob[APPLIED] = s


def _corner_context(ob, ed):
    """posing a Pad corner: its two side actions play at full underneath (what you key = the corner's own
    change on top) -> (forced values, action ids) or None"""
    d = peek(ob)
    a = action(d, ed.get("id", ""))
    if a is None or not a.get("corner"):
        return None
    c = controller(d, a.get("ctrl", ""))
    if c is None:
        return None
    sx, sy = a["corner"]
    sides = side_actions(d, c)
    ids = {x["id"] for k, x in sides.items() if k in (("X", sx), ("Y", sy))}
    return {"cid": c["id"], "X": float(sx), "Y": float(sy)}, ids


def apply(ob, frame=None):
    """write every Smart Action's change onto the rig (only what changed - no endless updates)"""
    if ob is None or _st["busy"]:
        return
    _st["busy"] = True
    try:
        _migrate(ob)
        ed = editing()
        corner = _corner_context(ob, ed) if ed else None
        if corner:
            _st["force"], _st["only"] = corner
        try:
            offs, gen, ids = _gather(ob, frame) if (not ed or corner) else ({}, {}, {})
            if corner:
                gen, ids = {}, {}                        # (pegs, switches, deformers, points only)
            eoffs = env_offsets(ob, frame) if (not ed or corner) else {}
            eboffs = env_offsets(ob, frame, "envb") if (not ed or corner) else {}
            poffs = point_offsets(ob, frame) if (not ed or corner) else {}
        finally:
            _st["force"] = _st["only"] = None
        for p in core.all_pegs(ob):
            o = offs.get(p.name)
            loc = o["loc"] if o else np.zeros(3)
            rot = o["rot"] if o else np.zeros(3)
            scl = o["scl"] if o else np.ones(3)
            if any(abs(a - b) > 1e-7 for a, b in zip(p.delta_location, loc)):
                p.delta_location = tuple(loc)
            if any(abs(a - b) > 1e-7 for a, b in zip(p.delta_rotation_euler, rot)):
                p.delta_rotation_euler = tuple(rot)
            if any(abs(a - b) > 1e-7 for a, b in zip(p.delta_scale, scl)):
                p.delta_scale = tuple(scl)
            if p.get("bh_switch"):
                on = 1 if (o and o["slot"] is not None) else 0
                sl = int(o["slot"]) if on else 0
                if int(p.get("bh_sa_on", -1)) != on or int(p.get("bh_sa_slot", -1)) != sl:
                    p["bh_sa_on"] = on
                    p["bh_sa_slot"] = sl
                    p.update_tag()                       # (the folder drivers read these: re-evaluate)
                    ob.data.update_tag()
        _apply_generic(ob, gen, ids)
        from . import envelope as env
        if env.has_riders(ob):                           # deformers riding on deformers
            f_ = (bpy.context.scene.frame_current if frame is None else frame) if _st.get("in_frame") else None
            env.ride(ob, eoffs, eboffs, f_)              # (a frame change: the keyed poses of that frame)
        for e in _envs(ob):
            _write_env_offset(e, eoffs.get(e.name), eboffs.get(e.name))
        from . import pointkeys as pk
        f = bpy.context.scene.frame_current if frame is None else frame
        pk.write(ob, poffs, f)
    finally:
        _st["busy"] = False


def _has_riders(ob):
    from . import envelope as env
    return env.has_riders(ob)


def apply_all(scene=None):
    for ob in bpy.data.objects:
        if ob.type == 'GREASEPENCIL' and (ob.get(KEY) or _has_riders(ob)):
            try:
                apply(ob)
            except Exception as e:                       # noqa: BLE001
                print("Blender Harmony: smart actions:", e)


@bpy.app.handlers.persistent
def _on_frame(scene, *_a):
    """(frame_change_PRE: the offsets are in before the frame is evaluated - a render gets them on time)"""
    _st["in_frame"] = True
    try:
        apply_all(scene)
    finally:
        _st["in_frame"] = False


def upgrade_switches():
    """Switch Pegs made before Smart Actions (2026-12-02) have the old drivers ('bh_sw != i'): a Smart Action
    couldn't pick their replacement. Their drivers are brought up to date once, on load."""
    from . import switch as sw
    n = 0
    for ob in bpy.data.objects:
        if ob.type != 'GREASEPENCIL':
            continue
        for P in sw.switch_pegs(ob):
            try:
                if any("sa if on" not in fc.driver.expression for fc in sw._our_drivers(ob.data, P)):
                    sw.sync(ob, P)
                    P.update_tag()
                    bpy.context.view_layer.update()      # (the peg's working copy gets the new properties)
                    sw.revive(ob, P)
                    n += 1
            except Exception as e:                       # noqa: BLE001
                print("Blender Harmony: switch upgrade:", e)
    return n


@bpy.app.handlers.persistent
def _on_load(*_a):
    def go():
        upgrade_switches()
        apply_all()
        return None
    bpy.app.timers.register(go, first_interval=0.3)


# ---------------------------------------------------------------- making / editing
def new_controller(ob, kind, name, pos=(0.0, 0.0), size=0.5):
    d = data(ob)
    c = {"id": _new_id(d["controllers"], "c"), "name": name, "type": kind, "pos": list(pos), "size": float(size)}
    d["controllers"].append(c)
    save(ob, d)
    for ax in ("X", "Y"):
        ob[prop_name(c["id"], ax)] = 0.0
    return c["id"]


def new_action(ob, name, ctrl, axis="X", start=0.0, end=1.0, frames=12, folder=""):
    d = data(ob)
    base = max([a.get("base", BASE0 - STEP) for a in d["actions"]] + [BASE0 - STEP]) + STEP
    a = {"id": _new_id(d["actions"], "a"), "name": name, "ctrl": ctrl, "axis": axis, "start": float(start),
         "end": float(end), "frames": int(frames), "base": int(base), "folder": folder}
    d["actions"].append(a)
    d["sel"] = a["id"]
    save(ob, d)
    return a["id"]


def delete_action(ob, aid):
    d = data(ob)
    a = action(d, aid)
    if a is None:
        return
    d["actions"].remove(a)
    act = bl_action(ob, a)
    if act is not None:
        bpy.data.actions.remove(act)
    cid = a.get("ctrl")
    if cid and not any(x.get("ctrl") == cid for x in d["actions"]):        # (nobody else plays it)
        c = controller(d, cid)
        if c is not None:
            d["controllers"].remove(c)
        for ax in ("X", "Y"):
            if prop_name(cid, ax) in ob:
                del ob[prop_name(cid, ax)]
    if d.get("sel") == aid:
        d["sel"] = d["actions"][0]["id"] if d["actions"] else ""
    save(ob, d)
    apply(ob)


def _static(p):
    return {"loc": tuple(p.location), "rot": tuple(p.rotation_euler), "scl": tuple(p.scale),
            "slot": int(p.get("bh_slot", 0))}


def _set_key(obj, path, index, frame, val, interp=None):
    """a key on obj's own F-Curve (made if missing)"""
    fc = _fcurve(obj, path, index)
    if fc is None:
        try:
            obj.keyframe_insert(path, index=index, frame=frame)
        except TypeError:
            obj.keyframe_insert(path, frame=frame)
        fc = _fcurve(obj, path, index)
        if fc is None:
            return None
    k = fc.keyframe_points.insert(frame, val, options={'FAST'})
    if interp:
        k.interpolation = interp
    fc.update()
    return k


def _snapshot(idb):
    """{(path, index): value} of the item's keyable values (+ its layers / folders / material colours)"""
    out = {}

    def walk(st, pre, depth):
        for p in st.bl_rna.properties:
            ident = p.identifier
            if ident == "rna_type":
                continue
            if p.type in {'FLOAT', 'INT', 'BOOLEAN'}:
                if p.is_readonly or not p.is_animatable:
                    continue
                try:
                    v = getattr(st, ident)
                except AttributeError:
                    continue
                if hasattr(v, "__len__"):
                    for i, x in enumerate(v):
                        try:
                            out[(pre + ident, i)] = float(x)
                        except (TypeError, ValueError):
                            pass
                else:
                    out[(pre + ident, 0)] = float(v)
            elif depth > 0 and p.type == 'POINTER' and ident == "grease_pencil":
                sub = getattr(st, ident, None)
                if sub is not None:
                    walk(sub, pre + ident + ".", depth - 1)
            elif depth > 0 and p.type == 'COLLECTION' and ident in {"layers", "layer_groups"}:
                for it in getattr(st, ident):
                    walk(it, f'{pre}{ident}["{bpy.utils.escape_identifier(it.name)}"].', depth - 1)
    walk(idb, "", 1)
    for k in idb.keys():
        v = idb[k]
        if isinstance(v, (int, float)):
            out[(f'["{k}"]', 0)] = float(v)
    return out


def _shown(L, f):
    best = None
    for fr in L.frames:
        if fr.frame_number <= f and (best is None or fr.frame_number > best.frame_number):
            best = fr
    return best


def _hold_drawings(ob, f0, B):
    """(user 12-03: 'Set Action hid everything') the action's far frames are past every drawing's exposure end:
    each part shows there the drawing it shows now (the same drawing, not a copy) -> the layers given one"""
    aux = set(core.deformer_layer_names(ob))
    out = []
    for L in ob.data.layers:
        if L.name in aux:
            continue
        src, at = _shown(L, f0), _shown(L, B)
        if src is None or at is src or (at is not None and at.frame_number >= B):
            continue
        was = L.lock
        L.lock = False
        try:
            L.frames.copy(src.frame_number, B, instance_drawing=True)
            out.append(L.name)
        except (TypeError, RuntimeError, AttributeError) as e:
            print("Blender Harmony: Set Action:", L.name, e)
        finally:
            L.lock = was
    return out


def _unhold_drawings(ob, names, B):
    for nm in names:
        L = ob.data.layers.get(nm)
        if L is not None and any(fr.frame_number == B for fr in L.frames):
            was = L.lock
            L.lock = False
            L.frames.remove(B)
            L.lock = was


def begin_edit(context, ob, aid):
    """Set Action: the action's own Blender Action goes on the whole rig, on its own frames, Rec on - key anything"""
    sc = context.scene
    if editing(context):
        return "A Smart Action is being edited already: Confirm or Cancel it first"
    _migrate(ob)
    d = data(ob)
    a = action(d, aid)
    if a is None:
        return "Pick a Smart Action first"
    B, N = int(a["base"]), int(a["frames"])
    act = bl_action(ob, a, create=True)
    bk = act.copy()                                     # (Cancel: back to this)
    bk.use_fake_user = True
    state = {"id": aid, "ob": ob.name, "base": B, "frame": sc.frame_current, "mode": _mode_now(),
             "preview": [sc.use_preview_range, sc.frame_preview_start, sc.frame_preview_end],
             "rec": bool(getattr(sc, "bh_autokey", False)), "backup": bk.name, "smap0": dict(a.get("smap") or {}),
             "stash": {}}
    sc[EDIT] = json.dumps(state)
    apply(ob)                                            # the plain pose (no smart offsets) while editing
    _st["snap"] = {_ref_key(ref): _snapshot(idb) for ref, idb in _rig_ids(ob)}
    stash = {}
    for ref, idb in _rig_ids(ob):                       # the action on every rig item (yours put aside)
        had = idb.animation_data is not None
        ad = idb.animation_data or idb.animation_data_create()
        main = ad.action
        stash[_ref_key(ref)] = [main.name if main is not None else "",
                                ad.action_slot.identifier if main is not None and ad.action_slot is not None else "",
                                had]
        s = _slot_for(act, a, ref, idb, create=True)
        try:
            ad.action = act
            ad.action_slot = s
        except (TypeError, RuntimeError, AttributeError) as e:
            print("Blender Harmony: Set Action:", idb.name, e)
    save(ob, d)

    def has_start(fc):
        return fc is not None and any(abs(k.co.x - B) < 0.5 for k in fc.keyframe_points)
    for p in core.all_pegs(ob):                         # the pose you have now is its start
        for _k, path, n in CH:
            for i in range(n):
                if not has_start(_fcurve(p, path, i)):
                    _set_key(p, path, i, B, getattr(p, path)[i])
        if p.get("bh_switch") and not has_start(_fcurve(p, '["bh_slot"]', 0)):
            _set_key(p, '["bh_slot"]', 0, B, float(p.get("bh_slot", 0)), 'CONSTANT')
    from . import envelope as env
    for e in _envs(ob):                                  # deformers: the pose now is the start, old keys back
        P0 = env.live_array(e)
        raw = (a.get("env_raw") or {}).get(e.name, [])
        loops = env.loops_of(e)

        def put(L, e=e, P0=P0, raw=raw, loops=loops):
            n = env.n_points(e)
            rows = [(B + int(r[0]), np.array(r[1], float).reshape(-1, 3),
                     np.array(r[2], float).reshape(-1, 3) if len(r) > 2 else None) for r in raw]
            rows = [r for r in rows if len(r[1]) == n]
            if not any(fn == B for fn, _P, _b in rows) and env.frame_at(L, B) is None:
                rows.insert(0, (B, P0, None))
            for fn, P, bd in rows:
                fr = env.frame_at(L, fn) or L.frames.new(fn)
                env.write_mesh(ob, fr.drawing, P, loops)
                if bd is not None and len(bd) == 2 * n:
                    env._write_bend_attrs(fr.drawing, bd[:n], bd[n:])
        _env_unlocked(ob, e, put)
        env.rebuild_keys(ob, e, force=True)
    state["stash"] = stash
    state["held"] = _hold_drawings(ob, sc.frame_current, B)
    from . import pointkeys as pk
    pk.restore_keys(ob, a.get("pts"), B)                # point keys back as drawings on the action frames
    sc[EDIT] = json.dumps(state)
    _preview(sc, True, B, B + N)
    sc.frame_set(B)
    try:
        sc.bh_autokey = True
    except (AttributeError, TypeError):
        pass
    sc.bh_sa_frames = N
    if state["mode"] != 'animate':                       # posing = Animate (like the top bar's REC Animate)
        _to_mode('animate')
    _frame_timelines()
    return None


def _main_view():
    """(window, 3D area, its region) of the main window"""
    for w in bpy.context.window_manager.windows:
        a = next((a for a in w.screen.areas if a.type == 'VIEW_3D'), None)
        if a is not None:
            return w, a, next((x for x in a.regions if x.type == 'WINDOW'), None)
    return None, None, None


def _mode_now():
    """which Harmony mode you are in: draw / shape / animate / other"""
    m = bpy.context.mode
    if m == 'PAINT_GREASE_PENCIL':
        return 'draw'
    if m == 'EDIT_GREASE_PENCIL':
        return 'shape'
    w, a, r = _main_view()
    try:
        t = w.workspace.tools.from_space_view3d_mode('OBJECT', create=False) if w else None
        return 'animate' if t is not None and t.idname == "bh.animate_tool" else 'other'
    except Exception:                                    # noqa: BLE001
        return 'other'


def _to_mode(which):
    """(timer: a click in the pop-up can't reach the main window) Draw / Shape / Animate, like the top bar"""
    op = {'draw': "mode_draw", 'shape': "mode_shape", 'animate': "mode_animate"}.get(which)
    if op is None:
        return

    def go():
        w, a, r = _main_view()
        if a is None or core.get_character(bpy.context) is None:
            return None
        try:
            with bpy.context.temp_override(window=w, screen=w.screen, area=a, region=r):
                getattr(bpy.ops.bh, op)()
        except Exception as e:                           # noqa: BLE001
            print("Blender Harmony: smart action mode:", e)
        return None
    try:                                                 # right now - unless the click came from a pop-up
        from .repl_window import ours                    # (its temporary window can't reach the main one)
        later = ours(bpy.context)
    except Exception:                                    # noqa: BLE001
        later = False
    if later:
        bpy.app.timers.register(go, first_interval=0.02)
    else:
        go()


def _frame_timelines():
    """the timelines show the frames being worked on (the action's own range / the scene again) - from a timer:
    a click in the pop-up runs in a temporary window that can't reach the others"""
    def go():
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type not in {'DOPESHEET_EDITOR', 'GRAPH_EDITOR'}:
                    continue
                r = next((x for x in a.regions if x.type == 'WINDOW'), None)
                try:
                    with bpy.context.temp_override(window=w, screen=w.screen, area=a, region=r):
                        bpy.ops.anim.scene_range_frame()
                except Exception:                        # noqa: BLE001
                    pass
        return None
    bpy.app.timers.register(go, first_interval=0.05)


def _preview(sc, on, start, end):
    """Blender's setters fight each other (turning it on resets the start; with it off a value sets the other
    end): on first, then end, start, end again"""
    sc.use_preview_range = True
    sc.frame_preview_end = max(int(end), int(start))
    sc.frame_preview_start = int(start)
    sc.frame_preview_end = int(end)
    sc.use_preview_range = bool(on)


def _clear_range(p, B):
    """the action's keys out of the peg's normal animation again"""
    for fc in _fcurves(p):
        idx = [i for i, k in enumerate(fc.keyframe_points) if B - 0.5 <= k.co.x <= B + STEP - 1]
        for i in reversed(idx):
            fc.keyframe_points.remove(fc.keyframe_points[i], fast=True)
        fc.update()


def _drop_empty(p, made):
    for name, path, i in made:
        if name != p.name:
            continue
        fc = _fcurve(p, path, i)
        if fc is not None and len(fc.keyframe_points) == 0:
            try:
                fc.id_data.fcurves.remove(fc)
            except Exception:                            # noqa: BLE001 - (Blender 5: the channelbag owns it)
                try:
                    ad = p.animation_data
                    for lay in ad.action.layers:
                        for st in lay.strips:
                            cb = st.channelbag(ad.action_slot)
                            if cb is not None and fc in list(cb.fcurves):
                                cb.fcurves.remove(fc)
                except Exception:                        # noqa: BLE001
                    pass


def end_edit(context, confirm=True):
    """Confirm: the keys stay in the action; Cancel: the action as it was. Your own animation comes back."""
    sc = context.scene
    st = editing(context)
    if not st:
        return "Nothing is being edited"
    ob = edit_object(st)
    if ob is None:                                       # (gone: at least the scene comes back as it was)
        _preview(sc, *st["preview"])
        try:
            sc.bh_autokey = st["rec"]
        except (AttributeError, TypeError):
            pass
        del sc[EDIT]
        sc.frame_set(int(st["frame"]))
        return "The character is gone"
    from . import envelope as env
    d = data(ob)
    a = action(d, st["id"])
    B = int(a["base"]) if a else int(st.get("base", 0))
    N = max(1, int(getattr(sc, "bh_sa_frames", a["frames"] if a else 12)))
    act = bl_action(ob, a) if a else None
    bk = bpy.data.actions.get(st.get("backup", ""))
    pm = peg_map(ob, d)
    snap = _st.get("snap") or {}
    if confirm and a is not None:
        a["frames"] = N
        if act is not None:
            for idb, ref, fc in _channels(ob, a, pm):
                kp = fc.keyframe_points
                if len(kp) and not any(abs(k.co.x - B) < 0.5 for k in kp):    # its start = the value before
                    base = snap.get(_ref_key(ref), {}).get((fc.data_path, fc.array_index))
                    kp.insert(B, fc.evaluate(B) if base is None else base)
        envd, envb, envraw = {}, {}, {}
        for e in _envs(ob):
            env.rebuild_keys(ob, e, force=True)
            P, Bs = [], []
            for f in range(N + 1):
                P.append(_env_pose_at(e, B + f))
                Bs.append(_env_bends_at(e, B + f))
            P, Bs = np.array(P), np.array(Bs)
            dv, db = P - P[0], Bs - Bs[0]
            moved, bent = np.abs(dv).max() > 1e-6, np.abs(db).max() > 1e-6
            if moved or bent:
                L = env.layer_of(ob, e)
                n = env.n_points(e)
                if moved:
                    envd[e.name] = np.round(dv, 6).reshape(N + 1, -1).tolist()
                if bent:
                    envb[e.name] = np.round(db, 6).reshape(N + 1, -1).tolist()
                raw = []
                for fr in L.frames:
                    if not (B - 0.5 <= fr.frame_number <= B + STEP - 1):
                        continue
                    Pf = env.frame_positions(fr.drawing, n)
                    if Pf is None:
                        continue
                    bl, br = env._bend_attrs(fr.drawing, n)
                    raw.append([fr.frame_number - B, np.round(Pf, 6).ravel().tolist(),
                                np.round(np.concatenate([bl, br]), 6).ravel().tolist()])
                envraw[e.name] = raw
        a["env"], a["envb"], a["env_raw"] = envd, envb, envraw
        from . import pointkeys as pk
        a["pts"] = pk.record(ob, B, N, B + STEP - 1, _pk_aux(ob))
        a.pop("fresh", None)
        a.pop("unsplit", None)
    touched = [(idb, ref, fc.data_path, fc.array_index) for idb, ref, fc in _channels(ob, a, pm)] if a else []
    stash = st.get("stash", {})
    for ref, idb in _rig_ids(ob):                       # your own animation back on every rig item
        ad = idb.animation_data
        if ad is None:
            continue
        s = stash.get(_ref_key(ref))
        if s is None:
            if ad.action is not None and ad.action == act:
                ad.action = None
            continue
        main = bpy.data.actions.get(s[0]) if s[0] else None
        try:
            ad.action = main
            if main is not None and s[1]:
                sl = _slot_of(main, s[1])
                if sl is not None:
                    ad.action_slot = sl
        except (TypeError, RuntimeError, AttributeError):
            pass
        if not s[2] and main is None and not len(ad.drivers) and not len(ad.nla_tracks):
            idb.animation_data_clear()
    for idb, ref, path, i in touched:                    # values without keys of their own: as they were
        if _fcurve(idb, path, i) is None:
            v = snap.get(_ref_key(ref), {}).get((path, i))
            if v is not None:
                _set(idb, path, i, v)
    if confirm and act is not None and a is not None:   # tidy: channels that don't move, empty slots
        for ident in list((a.get("smap") or {}).keys()):
            s = _slot_of(act, ident)
            cb = _bag(act, s) if s is not None else None
            if cb is not None:
                for fc in list(cb.fcurves):
                    ys = [k.co.y for k in fc.keyframe_points]
                    if not ys or max(ys) - min(ys) < 1e-7:
                        cb.fcurves.remove(fc)
            if s is None or cb is None or not len(cb.fcurves):
                if s is not None:
                    try:
                        act.slots.remove(s)
                    except (TypeError, RuntimeError, AttributeError):
                        pass
                a["smap"].pop(ident, None)
        if bk is not None:
            bpy.data.actions.remove(bk)
    elif not confirm and a is not None and act is not None and bk is not None:
        name = act.name
        bpy.data.actions.remove(act)
        bk.name = name
        a["bl"] = bk.name
        a["smap"] = st.get("smap0", {})
    save(ob, d)
    for e in _envs(ob):                                  # the deformers' action keys out again
        def drop(L):
            for fr in [f for f in L.frames if B - 0.5 <= f.frame_number <= B + STEP - 1]:
                L.frames.remove(fr.frame_number)
        _env_unlocked(ob, e, drop)
        env.rebuild_keys(ob, e, force=True)
    _st["snap"] = None
    from . import pointkeys as pk
    pk.drop_keys(ob, B, B + STEP - 1, _pk_aux(ob))
    _unhold_drawings(ob, st.get("held", []), B)
    _preview(sc, *st["preview"])
    try:
        sc.bh_autokey = st["rec"]
    except (AttributeError, TypeError):
        pass
    del sc[EDIT]
    sc.frame_set(int(st["frame"]))
    if not confirm and a is not None and a.get("fresh"):
        undo_add_side(ob, a["id"])
    apply(ob)
    if st.get("mode") in {'draw', 'shape'}:              # back to drawing / shapes if that's where you were
        _to_mode(st["mode"])
    _frame_timelines()
    return None


def edit_object(st):
    """the character being edited - found by its action when it was renamed meanwhile"""
    ob = bpy.data.objects.get(st["ob"])
    if ob is not None and ob.get(KEY) and action(data(ob), st["id"]) is not None:
        return ob
    for o in bpy.data.objects:
        if o.type == 'GREASEPENCIL' and o.get(KEY):
            a = action(data(o), st["id"])
            if a is not None and int(a.get("base", -1)) == int(st.get("base", a.get("base", -1))):
                return o
    return ob


def _frames_update(self, context):
    st = editing(context)
    if not st:
        return
    ob = edit_object(st)
    a = action(data(ob), st["id"]) if ob else None
    if a is None:
        return
    B = int(a["base"])
    context.scene.frame_preview_end = B + max(1, int(self.bh_sa_frames))


# ---------------------------------------------------------------- controllers on the canvas
def _plane(ob):
    from .harmony_tools import _canvas
    return _canvas(ob)


def _w(ob, x, z):
    o, ex, ez, _n = _plane(ob)
    return o + ex * x + ez * z


def _region_rv3d(context):
    r = context.region
    rv = context.region_data
    if r is None or rv is None or r.type != 'WINDOW':
        a = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None) if context.screen else None
        if a is None:
            return None, None
        r = next((x for x in a.regions if x.type == 'WINDOW'), None)
        rv = a.spaces.active.region_3d
    return r, rv


def _px(context, ob, x, z):
    r, rv = _region_rv3d(context)
    p = core.project_points(r, rv, np.array([_w(ob, x, z)], np.float64))[0]
    return p


def geometry(context, ob, c, vals=None):
    """screen geometry of a controller: centre, half size (px), knob position (px)"""
    x0, z0 = c["pos"]
    s = float(c["size"])
    cen = _px(context, ob, x0, z0)
    edge = _px(context, ob, x0 + s, z0)
    if np.isnan(cen).any() or np.isnan(edge).any():
        return None
    hs = max(12.0, float(np.linalg.norm(edge - cen)))
    vx, vy = vals if vals is not None else (value(ob, c["id"], "X"), value(ob, c["id"], "Y"))
    if c["type"] == 'SLIDER':
        knob = cen + np.array([max(-1, min(1, vx)) * hs, 0.0])
    elif c["type"] == 'PAD':
        knob = cen + np.array([max(-1, min(1, vx)) * hs, max(-1, min(1, vy)) * hs])
    else:
        ang = math.radians(vx)
        knob = cen + np.array([math.sin(ang) * hs, math.cos(ang) * hs])
    return cen, hs, knob


def _plus_at(c, cen, hs, side, ui=1.0):
    off = hs + 18 * ui
    ax, sg = side
    if c["type"] == 'PAD':
        return cen + (np.array([sg * off, 0.0]) if ax == "X" else np.array([0.0, sg * off]))
    return cen + np.array([sg * off, 0.0])


def hit_plus(context, ob, mouse):
    """a + of an empty side under the mouse -> (controller id, axis, sign)"""
    if ob is None or not ob.get(KEY) or editing(context) or not _animating(context):
        return None
    m = np.array(mouse, float)
    d = peek(ob)
    ui = context.preferences.system.ui_scale
    for c in d["controllers"]:
        g = geometry(context, ob, c)
        if g is None:
            continue
        cen, hs, _k = g
        for sd in free_sides(d, c):
            if np.linalg.norm(m - _plus_at(c, cen, hs, sd, ui)) <= 11 * ui:
                return c["id"], sd[0], sd[1]
    return None


def hit(context, ob, mouse):
    """the controller under the mouse (its knob first, then its body) -> controller id"""
    if ob is None or editing(context):
        return None
    m = np.array(mouse, float)
    best = None
    for c in peek(ob)["controllers"]:
        g = geometry(context, ob, c)
        if g is None:
            continue
        cen, hs, knob = g
        if np.linalg.norm(m - knob) < 14:
            return c["id"]
        dx, dy = abs(m[0] - cen[0]), abs(m[1] - cen[1])
        inside = ((c["type"] == 'SLIDER' and dx <= hs + 8 and dy <= 10) or
                  (c["type"] == 'PAD' and dx <= hs and dy <= hs) or
                  (c["type"] == 'DIAL' and abs(np.linalg.norm(m - cen) - hs) < 10))
        if inside and best is None:
            best = c["id"]
    return best


def _shader():
    return gpu.shader.from_builtin('UNIFORM_COLOR')


def _lines(pts, col, width=2.0):
    sh = _shader()
    gpu.state.line_width_set(width)
    b = batch_for_shader(sh, 'LINES', {"pos": [tuple(p) for p in pts]})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)


def _circle(c, r, col, n=40, width=2.0, fill=False):
    pts = [(c[0] + r * math.cos(2 * math.pi * i / n), c[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    sh = _shader()
    if fill:
        tris = []
        for i in range(n):
            tris += [tuple(c), pts[i], pts[(i + 1) % n]]
        b = batch_for_shader(sh, 'TRIS', {"pos": tris})
    else:
        gpu.state.line_width_set(width)
        b = batch_for_shader(sh, 'LINE_LOOP', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)


def draw():
    """(View3D POST_PIXEL) the controllers, in the Draw / Rig rooms, hidden while a Smart Action is edited"""
    context = bpy.context
    try:
        from .view2d import flat_room
        if not flat_room(context):
            return
    except Exception:                                    # noqa: BLE001
        return
    ob = core.get_character(context)
    if ob is None or not ob.get(KEY):
        return
    d = peek(ob)
    if not d["controllers"]:
        return
    ed = editing(context)
    only, over = None, None
    if ed:                                               # Set Action: only its controller, the knob at the %
        a_ed = action(d, ed.get("id", ""))
        if a_ed is None:
            return
        only = a_ed.get("ctrl")
        N = max(1, int(getattr(context.scene, "bh_sa_frames", a_ed.get("frames", 12))))
        u = min(1.0, max(0.0, (context.scene.frame_current - int(ed["base"])) / N))
        v = float(a_ed.get("start", 0)) + u * (float(a_ed.get("end", 1)) - float(a_ed.get("start", 0)))
        over = (v, 0.0) if a_ed.get("axis", "X") == "X" else (0.0, v)
    import blf
    ui = context.preferences.system.ui_scale
    gpu.state.blend_set('ALPHA')
    live = _animating(context) and not ed               # (they are dragged in Animate: faint while you draw)
    fa = 1.0 if (live or ed) else 0.35
    track = (0.20, 0.22, 0.26, 0.85 * fa)
    mint = (0.33, 0.87, 0.73, 1.0)
    rec = (1.0, 0.55, 0.15, 1.0 * fa)
    hov = _st.get("hover") if live else None
    f = context.scene.frame_current
    side_col = (0.33, 0.87, 0.73, 0.85 * fa)
    for c in d["controllers"]:
        if only is not None and c["id"] != only:
            continue
        g = geometry(context, ob, c, over if only is not None else None)
        if g is None:
            continue
        cen, hs, knob = g
        sa = side_actions(d, c)
        if c["type"] == 'SLIDER':
            _lines([(cen[0] - hs, cen[1]), (cen[0] + hs, cen[1])], track, 6)
            for sg in (-1, 1):                           # a side that plays an action: coloured
                if ("X", sg) in sa:
                    _lines([(cen[0], cen[1]), (cen[0] + sg * hs, cen[1])], side_col, 4)
            if not any(is_full(a) for a in ctrl_actions(d, c["id"])):
                _lines([(cen[0], cen[1] - 6), (cen[0], cen[1] + 6)], track, 2)
        elif c["type"] == 'PAD':
            x0, y0, x1, y1 = cen[0] - hs, cen[1] - hs, cen[0] + hs, cen[1] + hs
            _lines([(x0, y0), (x1, y0), (x1, y0), (x1, y1), (x1, y1), (x0, y1), (x0, y1), (x0, y0)], track, 2)
            _lines([(cen[0], y0), (cen[0], y1), (x0, cen[1]), (x1, cen[1])], (0.2, 0.22, 0.26, 0.4), 1)
            edge = {("X", -1): [(x0, y0), (x0, y1)], ("X", 1): [(x1, y0), (x1, y1)],
                    ("Y", -1): [(x0, y0), (x1, y0)], ("Y", 1): [(x0, y1), (x1, y1)]}
            for sd, seg in edge.items():
                if sd in sa:
                    _lines(seg, side_col, 4)
        else:
            _circle(cen, hs, track, width=3)
            for sg in (-1, 1):                           # the half you turn into
                if ("X", sg) in sa:
                    arc = [(cen[0] + sg * hs * math.sin(math.pi * i / 24), cen[1] + hs * math.cos(math.pi * i / 24))
                           for i in range(25)]
                    _lines([q for i in range(24) for q in (arc[i], arc[i + 1])], side_col, 3)
            _lines([tuple(cen), tuple(knob)], track, 2)
        if live:                                         # + on an empty side: a new action there
            for sd in free_sides(d, c):
                pc = _plus_at(c, cen, hs, sd, ui)
                on = _st.get("hover_plus") == (c["id"], *sd)
                _circle(pc, 9 * ui, (0.33, 0.87, 0.73, 1.0) if on else (0.25, 0.27, 0.32, 0.95), fill=True)
                _lines([(pc[0] - 4 * ui, pc[1]), (pc[0] + 4 * ui, pc[1]), (pc[0], pc[1] - 4 * ui),
                        (pc[0], pc[1] + 4 * ui)], (1, 1, 1, 1), 2)
            vx, vy = value(ob, c["id"], "X"), value(ob, c["id"], "Y")
            if c["type"] == 'PAD':
                sd = ("X", 1 if vx > 0 else -1) if abs(vx) >= abs(vy) else ("Y", 1 if vy > 0 else -1)
                mag = max(abs(vx), abs(vy))
            else:
                sd, mag = ("X", 1 if vx > 0 else -1), abs(vx) / (90.0 if c["type"] == 'DIAL' else 1.0)
            if mag > 0.08 and sa and sd not in sa and (hov == c["id"] or any(k[1] == c["id"] for k in _st["live"])):
                blf.size(0, 11 * ui)
                blf.color(0, 1.0, 0.62, 0.25, 1.0)
                blf.position(0, knob[0] + 14 * ui, knob[1] - 18 * ui, 0)
                blf.draw(0, "Nothing on this side: click + to add an action")
        _circle(knob, 9 * ui, mint if hov == c["id"] else (0.92, 0.93, 0.95, fa), fill=True)
        keyed = any(_key_at(ob, c["id"], ax, f) for ax in ("X", "Y"))
        _circle(knob, 9 * ui, rec if keyed else (0.1, 0.1, 0.12, fa), width=3.0 if keyed else 1.5)
        blf.size(0, 11 * ui)
        blf.enable(0, blf.SHADOW)
        blf.shadow(0, 3, 0.0, 0.0, 0.0, 0.9)
        blf.color(0, 0.92, 0.93, 0.95, fa)
        tw = blf.dimensions(0, c["name"])[0]
        blf.position(0, cen[0] - tw / 2, cen[1] + (hs if c["type"] != 'SLIDER' else 10) + 8 * ui, 0)
        blf.draw(0, c["name"])
        blf.disable(0, blf.SHADOW)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


def _animating(context):
    """the Animate tool is on (the controllers answer the mouse there)"""
    try:
        t = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        return t is not None and t.idname == "bh.animate_tool"
    except Exception:                                    # noqa: BLE001
        return False


def set_hover(context, ob, mouse):
    """(Animate's hover) the controller (or a + of it) under the mouse lights up"""
    pl = hit_plus(context, ob, mouse) if ob is not None else None
    cid = (pl[0] if pl else None) or (hit(context, ob, mouse) if ob is not None and ob.get(KEY) else None)
    if cid != _st["hover"] or pl != _st.get("hover_plus"):
        _st["hover"], _st["hover_plus"] = cid, pl
        if context.area is not None:
            context.area.tag_redraw()
    return cid


def _redraw():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type in {'VIEW_3D', 'TEXT_EDITOR', 'DOPESHEET_EDITOR', 'TOPBAR'}:
                a.tag_redraw()


def _mouse_xz(context, ob, mouse):
    from .harmony_tools import mouse_world, to_uv
    W = mouse_world(context, ob, mouse)
    uv, _dep = to_uv(ob, np.array([W]))
    return float(uv[0, 0]), float(uv[0, 1])


class BH_OT_sa_drag(bpy.types.Operator):
    bl_idname = "bh.sa_drag"
    bl_label = "Move Controller"
    bl_description = "Drag a Smart Action controller (keyed with Rec)"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    def invoke(self, context, event):
        ob = core.get_character(context)
        cid = hit(context, ob, (event.mouse_region_x, event.mouse_region_y))
        if cid is None:
            return {'PASS_THROUGH'}
        self.ob, self.cid = ob, cid
        self.c = controller(data(ob), cid)
        self.v0 = (value(ob, cid, "X"), value(ob, cid, "Y"))
        self._move(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _move(self, context, event):
        ob, c = self.ob, self.c
        x, z = _mouse_xz(context, ob, (event.mouse_region_x, event.mouse_region_y))
        s = max(1e-6, float(c["size"]))
        dx, dz = (x - c["pos"][0]) / s, (z - c["pos"][1]) / s
        if c["type"] == 'SLIDER':
            vals = {"X": max(-1.0, min(1.0, dx))}
        elif c["type"] == 'PAD':
            vals = {"X": max(-1.0, min(1.0, dx)), "Y": max(-1.0, min(1.0, dz))}
        else:
            vals = {"X": math.degrees(math.atan2(dx, dz))}
        for ax, v in vals.items():
            _set_value(ob, self.cid, ax, v)
            _st["live"][(ob.as_pointer(), self.cid, ax)] = float(v)   # (keys elsewhere: the knob still follows)
        apply(ob)
        _redraw()

    def _done(self):
        for k in [k for k in _st["live"] if k[1] == self.cid]:
            del _st["live"][k]

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._move(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            axes = ("X", "Y") if self.c["type"] == 'PAD' else ("X",)
            if getattr(context.scene, "bh_autokey", False):
                for ax in axes:
                    self.ob.keyframe_insert(f'["{prop_name(self.cid, ax)}"]', frame=context.scene.frame_current)
            elif any(_fcurve(self.ob, f'["{prop_name(self.cid, ax)}"]', 0) is not None for ax in axes) and \
                    not any(_key_at(self.ob, self.cid, ax, context.scene.frame_current) for ax in axes):
                self.report({'INFO'}, "The controller is animated: turn on Rec to key it here (it went back)")
            self._done()
            apply(self.ob)
            _redraw()
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            for ax, v in zip(("X", "Y"), self.v0):
                _set_value(self.ob, self.cid, ax, v)
            self._done()
            apply(self.ob)
            _redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def _key_at(ob, cid, axis, frame):
    fc = _fcurve(ob, f'["{prop_name(cid, axis)}"]', 0)
    return fc is not None and any(abs(k.co.x - frame) < 0.5 for k in fc.keyframe_points)


def _set_value(ob, cid, axis, v):
    """the controller's value now; with keys, the key under the playhead changes / the curve is followed"""
    ob[prop_name(cid, axis)] = float(v)
    fc = _fcurve(ob, f'["{prop_name(cid, axis)}"]', 0)
    if fc is not None and len(fc.keyframe_points):
        f = bpy.context.scene.frame_current
        k = next((k for k in fc.keyframe_points if abs(k.co.x - f) < 0.5), None)
        if k is not None:
            k.co.y = float(v)
            k.handle_left.y = k.handle_right.y = float(v)
            fc.update()


class BH_OT_sa_place(bpy.types.Operator):
    bl_idname = "bh.sa_place"
    bl_label = "Place Controller"
    bl_description = "Click where the controller goes, drag to size it (Esc: keep it where it is)"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    ctrl: bpy.props.StringProperty(options={'SKIP_SAVE'})
    then_edit: bpy.props.StringProperty(options={'SKIP_SAVE'}, description="(New) Set Action for this one next")

    def invoke(self, context, event):
        self.ob = core.get_character(context)
        if self.ob is None:
            return {'CANCELLED'}
        d = data(self.ob)
        if not self.ctrl:
            a = action(d, d.get("sel", ""))
            self.ctrl = a["ctrl"] if a else ""
        c = controller(d, self.ctrl)
        if c is None:
            self.report({'INFO'}, "Pick a Smart Action first")
            return {'CANCELLED'}
        self.old = (list(c["pos"]), c["size"])
        self.down = None
        win = context.window
        area = next((a for a in win.screen.areas if a.type == 'VIEW_3D'), None)
        if area is None:
            return {'CANCELLED'}
        self.area = area
        self.region = next(x for x in area.regions if x.type == 'WINDOW')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Place the controller: click where it goes, drag to size it · Esc: as it was")
        return {'RUNNING_MODAL'}

    def _xz(self, context, event):
        mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        with context.temp_override(area=self.area, region=self.region):
            return _mouse_xz(context, self.ob, (mx, my))

    def _set(self, pos=None, size=None):
        d = data(self.ob)
        c = controller(d, self.ctrl)
        if pos is not None:
            c["pos"] = [float(pos[0]), float(pos[1])]
        if size is not None:
            c["size"] = float(max(0.05, size))
        save(self.ob, d)
        _redraw()

    def modal(self, context, event):
        try:                                             # (an Undo / file load while placing: the character
            self.ob.name                                 # reference is gone - stop cleanly)
        except ReferenceError:
            self.ob = core.get_character(context)
            if self.ob is None or controller(data(self.ob), self.ctrl) is None:
                context.workspace.status_text_set(None)
                return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.down = self._xz(context, event)
            self._set(pos=self.down)
        elif event.type == 'MOUSEMOVE' and self.down is not None:
            x, z = self._xz(context, event)
            r = math.hypot(x - self.down[0], z - self.down[1])
            if r > 0.02:
                self._set(size=r)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.down is not None:
            context.workspace.status_text_set(None)
            self._next(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self._set(pos=self.old[0], size=self.old[1])
            context.workspace.status_text_set(None)
            self._next(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _next(self, context):
        """(a new Smart Action) straight on to animating it: New -> place -> pose -> Confirm"""
        if not self.then_edit:
            return
        r = begin_edit(context, self.ob, self.then_edit)
        if r:
            self.report({'WARNING'}, r)
        else:
            a = action(data(self.ob), self.then_edit)
            self.report({'INFO'}, f"Now pose '{a['name'] if a else ''}' on its frames, then Confirm")
        _redraw()
        try:
            from .repl_window import _redraw_all
            _redraw_all()
        except Exception:                                # noqa: BLE001
            pass


# ---------------------------------------------------------------- operators (the pop-up's buttons)
def _ctrl_items(self, context):
    return (('NEW_SLIDER', "Slider", "A slider: one action start -> end (+ on its other side: two actions)"),
            ('NEW_DIAL', "Dial", "A dial: turn it right / left (an action each way)"),
            ('NEW_PAD', "2D Pad", "A joystick: an action on each side (left, right, down, up)"))


class BH_OT_sa_new(bpy.types.Operator):
    bl_idname = "bh.sa_new"
    bl_label = "New Smart Action"
    bl_description = ("A new controller with its first action: name it, pick the kind, place it, pose it. "
                      "More actions: the + on a side of the controller (Animate)")
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", default="Head turn")
    ctrl: bpy.props.EnumProperty(name="Controller", items=_ctrl_items)
    deg: bpy.props.FloatProperty(name="Turn to (degrees)", default=90.0, description="(Dial) how far it turns")
    frames: bpy.props.IntProperty(name="Frames", default=12, min=1, soft_max=120)

    def invoke(self, context, event):
        if core.get_character(context) is None:
            self.report({'INFO'}, "Pick a character first")
            return {'CANCELLED'}
        width = 320
        try:                                             # (a narrow pop-up: the dialog fits inside it)
            ui = context.preferences.system.ui_scale
            width = max(220, min(320, int(context.window.width / ui) - 30))
        except Exception:                                # noqa: BLE001
            pass
        return context.window_manager.invoke_props_dialog(self, width=width, title="New Smart Action",
                                                          confirm_text="Create")

    def draw(self, context):
        lay = self.layout
        lay.prop(self, "name")
        lay.prop(self, "ctrl")
        if self.ctrl == 'NEW_DIAL':
            lay.prop(self, "deg")
        lay.prop(self, "frames")

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        kind = self.ctrl[4:] if self.ctrl.startswith("NEW_") else 'SLIDER'
        pos = (0.0, 0.0)
        try:                                             # (the middle of the view, on the character's sheet)
            r, rv = _region_rv3d(context)
            if r is not None and context.region and context.region.type == 'WINDOW':
                pos = _mouse_xz(context, ob, (r.width * 0.8, r.height * 0.8))
        except Exception:                                # noqa: BLE001
            pass
        nm = self.name.strip() or "Controller"
        cid = new_controller(ob, kind, nm, pos=pos)
        if kind == 'SLIDER':                             # one action: the whole slider, start -> end
            aid = new_action(ob, nm, cid, "X", -1.0, 1.0, self.frames)
            ob[prop_name(cid, "X")] = -1.0               # (rest = its start)
        elif kind == 'DIAL':
            aid = new_action(ob, f"{nm} right", cid, "X", 0.0, abs(float(self.deg)) or 90.0, self.frames)
        else:
            aid = new_action(ob, f"{nm} right", cid, "X", 0.0, 1.0, self.frames)
        _redraw()
        self.report({'INFO'}, "Now click where the controller goes on the canvas (drag to size it)")
        bpy.app.timers.register(lambda: _start_place(cid, aid), first_interval=0.05)
        return {'FINISHED'}


class BH_OT_sa_add_side(bpy.types.Operator):
    bl_idname = "bh.sa_add_side"
    bl_label = "Add Action Here"
    bl_description = "A new action on this side of the controller, straight into Set Action"
    bl_options = {'REGISTER', 'UNDO'}

    ctrl: bpy.props.StringProperty()
    axis: bpy.props.StringProperty(default="X")
    sign: bpy.props.IntProperty(default=1)

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        aid = add_side(ob, self.ctrl, self.axis, self.sign, int(getattr(context.scene, "bh_sa_frames", 12) or 12))
        if aid is None:
            return {'CANCELLED'}
        r = begin_edit(context, ob, aid)
        if r:
            self.report({'WARNING'}, r)
        else:
            a = action(data(ob), aid)
            self.report({'INFO'}, f"Now pose '{a['name']}' on its frames, then Confirm")
        _redraw()
        try:
            from .repl_window import _redraw_all
            _redraw_all()
        except Exception:                                # noqa: BLE001
            pass
        return {'FINISHED'}


class BH_OT_sa_add_corner(bpy.types.Operator):
    bl_idname = "bh.sa_add_corner"
    bl_label = "Add Corner Pose"
    bl_description = ("360 grid: a pose for this corner of the Pad (e.g. a 3/4 view looking up). It plays on top of "
                      "its two side actions, blended toward the corner - straight into Set Action")
    bl_options = {'REGISTER', 'UNDO'}

    ctrl: bpy.props.StringProperty()
    sx: bpy.props.IntProperty(default=1)
    sy: bpy.props.IntProperty(default=1)

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        aid = add_corner(ob, self.ctrl, self.sx, self.sy, int(getattr(context.scene, "bh_sa_frames", 12) or 12))
        if aid is None:
            self.report({'INFO'}, "Give both of its sides an action first")
            return {'CANCELLED'}
        r = begin_edit(context, ob, aid)
        if r:
            self.report({'WARNING'}, r)
        else:
            self.report({'INFO'}, "Its two sides show at full: pose the corner on top, then Confirm")
        _redraw()
        return {'FINISHED'}


def _start_edit(aid):
    """(timer: the New dialog / the pop-up can't reach the main window) Set Action for a new one"""
    ctx = bpy.context
    ob = core.get_character(ctx)
    if ob is not None and not editing(ctx):
        begin_edit(ctx, ob, aid)
        _redraw()
        try:
            from .repl_window import _redraw_all
            _redraw_all()
        except Exception:                                # noqa: BLE001
            pass
    return None


def _start_place(cid, then_edit=""):
    for w in bpy.context.window_manager.windows:
        a = next((a for a in w.screen.areas if a.type == 'VIEW_3D'), None)
        if a is None:
            continue
        r = next((x for x in a.regions if x.type == 'WINDOW'), None)
        try:
            with bpy.context.temp_override(window=w, screen=w.screen, area=a, region=r):
                bpy.ops.bh.sa_place('INVOKE_DEFAULT', ctrl=cid, then_edit=then_edit)
        except Exception as e:                           # noqa: BLE001
            print("Blender Harmony: place controller:", e)
        break
    return None


def _sel(context):
    ob = core.get_character(context)
    d = data(ob) if ob else None
    return ob, d, (action(d, d.get("sel", "")) if d else None)


class BH_OT_sa_set(bpy.types.Operator):
    bl_idname = "bh.sa_set"
    bl_label = "Set Action"
    bl_description = ("Animate the selected Smart Action on its own frames (not the main timeline). "
                      "Confirm when it's done")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob, d, a = _sel(context)
        if a is None:
            self.report({'INFO'}, "Pick a Smart Action first")
            return {'CANCELLED'}
        r = begin_edit(context, ob, a["id"])
        if r:
            self.report({'WARNING'}, r)
            return {'CANCELLED'}
        self.report({'INFO'}, f"Editing '{a['name']}': pose it on its frames, then Confirm")
        _redraw()
        return {'FINISHED'}


class BH_OT_sa_end(bpy.types.Operator):
    bl_idname = "bh.sa_end"
    bl_label = "Finish Smart Action"
    bl_options = {'REGISTER', 'UNDO'}

    confirm: bpy.props.BoolProperty(default=True)

    @classmethod
    def description(cls, context, props):
        return ("Keep this animation as the Smart Action and go back" if props.confirm
                else "Throw away the changes and go back")

    def execute(self, context):
        r = end_edit(context, self.confirm)
        if r:
            self.report({'WARNING'}, r)
            return {'CANCELLED'}
        _redraw()
        return {'FINISHED'}


class BH_OT_sa_delete(bpy.types.Operator):
    bl_idname = "bh.sa_delete"
    bl_label = "Delete Smart Action"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        ob, d, a = _sel(context)
        if a is None:
            return {'CANCELLED'}
        return context.window_manager.invoke_confirm(self, event, title=f"Delete '{a['name']}'?",
                                                     confirm_text="Delete")

    def execute(self, context):
        ob, d, a = _sel(context)
        if a is None or editing(context):
            return {'CANCELLED'}
        delete_action(ob, a["id"])
        _redraw()
        return {'FINISHED'}


class BH_OT_sa_folder(bpy.types.Operator):
    bl_idname = "bh.sa_folder"
    bl_label = "New Folder"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", default="Face")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, title="New folder", confirm_text="Add")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        d = data(ob)
        d["folders"].append({"id": _new_id(d["folders"], "f"), "name": self.name.strip() or "Folder", "open": True})
        save(ob, d)
        _redraw()
        return {'FINISHED'}


def _folder_items(self, context):
    ob = core.get_character(context)
    items = [('NONE', "(no folder)", "")]
    if ob is not None:
        items += [(f["id"], f["name"], "") for f in data(ob)["folders"]]
    return core.keep_items("sa_folder", items)


class BH_OT_sa_move(bpy.types.Operator):
    bl_idname = "bh.sa_move"
    bl_label = "Move to Folder"
    bl_property = "folder"
    bl_options = {'REGISTER', 'UNDO'}

    folder: bpy.props.EnumProperty(items=_folder_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        ob, d, a = _sel(context)
        if a is None:
            return {'CANCELLED'}
        a["folder"] = "" if self.folder == 'NONE' else self.folder
        save(ob, d)
        _redraw()
        return {'FINISHED'}


class BH_OT_sa_rename(bpy.types.Operator):
    bl_idname = "bh.sa_rename"
    bl_label = "Rename"
    bl_options = {'REGISTER', 'UNDO'}

    item: bpy.props.StringProperty(options={'SKIP_SAVE'})
    name: bpy.props.StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        ob = core.get_character(context)
        d = data(ob) if ob else None
        if d is None:
            return {'CANCELLED'}
        x = action(d, self.item) or next((f for f in d["folders"] if f["id"] == self.item), None)
        if x is None:
            return {'CANCELLED'}
        self.name = x["name"]
        return context.window_manager.invoke_props_dialog(self, title="Rename", confirm_text="Rename")

    def draw(self, context):
        self.layout.activate_init = True
        self.layout.prop(self, "name", text="")

    def execute(self, context):
        ob = core.get_character(context)
        d = data(ob)
        x = action(d, self.item) or next((f for f in d["folders"] if f["id"] == self.item), None)
        if x is None or not self.name.strip():
            return {'CANCELLED'}
        x["name"] = self.name.strip()
        act = bl_action(ob, x) if x in d["actions"] else None
        if act is not None:                              # (its Blender Action too)
            act.name = f"{SA_PREFIX}{x['name']}"
            x["bl"] = act.name
        if x in d["actions"]:                            # (its own controller takes the name too)
            c = controller(d, x.get("ctrl", ""))
            if c is not None and sum(1 for a in d["actions"] if a.get("ctrl") == c["id"]) == 1:
                c["name"] = x["name"]
        save(ob, d)
        _redraw()
        return {'FINISHED'}


class BH_OT_sa_row_menu(bpy.types.Operator):
    bl_idname = "bh.sa_row_menu"
    bl_label = "Smart Action"
    bl_options = {'INTERNAL'}

    item: bpy.props.StringProperty()

    def invoke(self, context, event):
        ob = core.get_character(context)
        a = action(data(ob), self.item) if ob else None
        if a is None:
            return {'CANCELLED'}
        item = self.item

        def draw_menu(menu, _ctx):
            lay = menu.layout
            lay.operator_context = 'INVOKE_DEFAULT'
            lay.operator("bh.sa_set", text="Set Action", icon='ACTION')
            lay.operator("bh.sa_rename", text="Rename", icon='GREASEPENCIL').item = item
            lay.operator("bh.sa_delete", text="Delete", icon='TRASH')
            d_ = data(ob)
            c_ = controller(d_, a.get("ctrl", ""))
            fc_ = free_corners(d_, c_)
            if fc_:
                lay.separator()
                lay.operator_context = 'EXEC_DEFAULT'
                for k in fc_:
                    op = lay.operator("bh.sa_add_corner", text=f"Add Corner Pose {CORNERS[k][1]} {CORNERS[k][0]}",
                                      icon='ADD')
                    op.ctrl, op.sx, op.sy = c_["id"], k[0], k[1]
        context.window_manager.popup_menu(draw_menu, title=a["name"], icon='ACTION')
        return {'FINISHED'}


class BH_OT_smart_window(bpy.types.Operator):
    bl_idname = "bh.smart_window"
    bl_label = "Smart Actions"
    bl_description = ("Experimental. The Smart Actions pop-up: every Smart Action (in folders), New, Set Action, Place, "
                      "Delete. Stays on top, opens where you left it")

    @classmethod
    def poll(cls, context):
        from .repl_window import _room_ok
        return _room_ok(context)

    def execute(self, context):
        if core.get_character(context) is None:
            self.report({'INFO'}, "Pick a character first")
            return {'CANCELLED'}
        from .repl_window import open_popup
        if open_popup(context, 'smart') is None:
            self.report({'WARNING'}, "Couldn't open a window")
            return {'CANCELLED'}
        return {'FINISHED'}


def draw_edit_bar(layout, context):
    """(Harmony top bar) while a Smart Action is edited: what, which frame, Frames, Confirm / Cancel"""
    st = editing(context)
    if not st:
        return False
    ob = edit_object(st)
    a = action(data(ob), st["id"]) if ob else None
    if a is None:                                        # (its character is gone: still a way out)
        row = layout.row(align=True)
        row.alert = True
        row.label(text="Smart Action edit: its character is gone", icon='ERROR')
        row.operator("bh.sa_end", text="Cancel", icon='X').confirm = False
        return True
    sc = context.scene
    row = layout.row(align=True)
    row.alert = True
    row.label(text=f"Smart Action '{a['name']}' · frame {sc.frame_current - int(a['base'])}", icon='DRIVER')
    row = layout.row(align=True)
    row.prop(sc, "bh_sa_frames", text="Frames")
    row.operator("bh.sa_key_points", text="Key Points", icon='CURVE_BEZCURVE')
    row = layout.row(align=True)
    row.operator("bh.sa_end", text="Confirm", icon='CHECKMARK').confirm = True
    row.operator("bh.sa_end", text="Cancel", icon='X').confirm = False
    return True


classes = (BH_OT_sa_drag, BH_OT_sa_place, BH_OT_sa_new, BH_OT_sa_add_side, BH_OT_sa_add_corner, BH_OT_sa_row_menu, BH_OT_sa_set, BH_OT_sa_end, BH_OT_sa_delete,
           BH_OT_sa_folder, BH_OT_sa_move, BH_OT_sa_rename, BH_OT_smart_window)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.bh_sa_frames = bpy.props.IntProperty(
        name="Frames", default=12, min=1, soft_max=240, update=_frames_update,
        description="How many frames the Smart Action has (drag for more)")
    if _st["handle"] is None:
        _st["handle"] = bpy.types.SpaceView3D.draw_handler_add(draw, (), 'WINDOW', 'POST_PIXEL')
    for hl, fn in ((bpy.app.handlers.frame_change_pre, _on_frame), (bpy.app.handlers.load_post, _on_load),
                   (bpy.app.handlers.undo_post, _on_load), (bpy.app.handlers.redo_post, _on_load)):
        if fn not in hl:
            hl.append(fn)


def unregister():
    for hl, fn in ((bpy.app.handlers.frame_change_pre, _on_frame), (bpy.app.handlers.load_post, _on_load),
                   (bpy.app.handlers.undo_post, _on_load), (bpy.app.handlers.redo_post, _on_load)):
        if fn in hl:
            hl.remove(fn)
    if _st["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_st["handle"], 'WINDOW')
        _st["handle"] = None
    del bpy.types.Scene.bh_sa_frames
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
