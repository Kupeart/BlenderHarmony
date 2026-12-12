"""Collapsing frames in the rig nodes (round 2, the user's idea; like Houdini's network boxes).

A Frame folds into ONE box node that shows only the wires going in and out, each named after the node inside it
(Feye/p, FBrow, ...). Open it again (H, Tab, double-click, the box's Open button or right-click) and everything is
back where it was, nothing selected. The view only: the rig doesn't change.

How: the nodes inside stay in the tree (shrunk, tucked under the box) and every wire that crossed the frame's edge
goes through a port of the box instead. Everything that reads the wires (nodes._lk) looks THROUGH the box to the
real node, so applying the nodes to the scene sees exactly what it saw with the frame open. After a rebuild of
the tree from the scene (links made direct again) detour() puts the wires back through the box.

tree["bh_boxes"] = json {box node name: {"anchor": [x, y], "frames": {frame: props}, "nodes": {node: props},
                                         "in": {port id: [node, socket id]}, "out": {port id: [node, socket id]}}}
"""
import json
import bpy

BOX = "BH_FrameBoxNode"
_cache = {"k": None, "v": None}


def records(tree):
    try:
        return json.loads(tree.get("bh_boxes", "") or "{}") if tree is not None else {}
    except ValueError:
        return {}


def _save(tree, rec):
    tree["bh_boxes"] = json.dumps(rec) if rec else ""


def port_maps(tree):
    """-> (ins {(node, socket id): (box, port id)}, outs {...}, by box {box: (in {pid: (node, sid)}, out {...})})"""
    s = tree.get("bh_boxes", "") if tree is not None else ""
    if not s:
        return None
    key = (tree.as_pointer(), s)
    if _cache["k"] != key:
        rec = records(tree)
        ins, outs, by = {}, {}, {}
        for b, r in rec.items():
            i_ = {p: tuple(v) for p, v in r.get("in", {}).items()}
            o_ = {p: tuple(v) for p, v in r.get("out", {}).items()}
            by[b] = (i_, o_)
            for p, v in i_.items():
                ins[v] = (b, p)
            for p, v in o_.items():
                outs[v] = (b, p)
        _cache["k"], _cache["v"] = key, (ins, outs, by)
    return _cache["v"]


def _sock(tree, node, sid, out):
    n = tree.nodes.get(node)
    if n is None:
        return None
    for s in (n.outputs if out else n.inputs):
        if s.identifier == sid:
            return s
    return None


def _under(n, F):
    p = n.parent
    while p is not None:
        if p == F:
            return True
        p = p.parent
    return False


def _label(n, s, many):
    """a port's name: the part a drawing wire carries (Feye · Lines, FPupil), else the node's own name (Feye/p)"""
    if s.bl_idname == "BH_DrawingSocket" and n.bl_idname not in ("BH_CompositeNode", "BH_SubCompositeNode"):
        try:
            from .nodes import layer_of_socket
            ob = n.id_data.character
            nm = layer_of_socket(ob, s) if ob is not None else None
            if nm:
                return nm + (" (masked)" if n.bl_idname in ("BH_MaskNode", "BH_CutterNode") else "")
        except Exception:                               # noqa: BLE001
            pass
    try:
        base = n.label or n.draw_label()
    except Exception:                                   # noqa: BLE001
        base = n.label or n.name
    base = base or n.name
    return f"{base} · {s.name}" if many and s.name else base


def stash_spot(B):
    x, y = B.location_absolute
    return x + 24.0, y - 34.0


def _depth(name, frames):
    d, p = 0, frames.get(name, {}).get("parent", "")
    while p and p in frames and d < 64:
        d, p = d + 1, frames[p].get("parent", "")
    return d


# ---------------------------------------------------------------- collapse / expand
def collapse(tree, F):
    """fold frame F into a box -> the box node, or None"""
    if F is None or F.bl_idname != 'NodeFrame':
        return None
    inner_frames = [F] + [n for n in tree.nodes if n.bl_idname == 'NodeFrame' and _under(n, F)]
    # (12-12, rs9) a box already folded inside this frame ("Eyes" in "Face") folds in with it - left outside, the
    # two boxes wired into each other both ways: a loop, drawn as a red link
    inner = [n for n in tree.nodes if n.bl_idname != 'NodeFrame' and _under(n, F)]
    if not inner:
        return None
    ax, ay = F.location_absolute
    frames = {}
    for fr in inner_frames:
        frames[fr.name] = {"label": fr.label, "col": list(fr.color), "cc": bool(fr.use_custom_color),
                           "shrink": bool(fr.shrink), "ls": int(fr.label_size),
                           "parent": fr.parent.name if fr.parent is not None and fr != F else "",
                           "dx": fr.location_absolute[0] - ax, "dy": fr.location_absolute[1] - ay,
                           "w": fr.width, "h": fr.height}
    nodes_ = {}
    for n in inner:
        nodes_[n.name] = {"dx": n.location_absolute[0] - ax, "dy": n.location_absolute[1] - ay, "hide": bool(n.hide),
                          "parent": n.parent.name if n.parent is not None else ""}
    outer = F.parent
    title = F.label or F.name
    B = tree.nodes.new(BOX)
    B["bh_title"] = title
    B.use_custom_color = True
    B.color = tuple(F.color) if F.use_custom_color else (0.36, 0.36, 0.38)
    if outer is not None:
        B.parent = outer
    B.location_absolute = (ax, ay)
    B.width = max(220.0, min(320.0, 120.0 + 7.0 * max((len(nm) for nm in nodes_), default=10)))
    for n in inner:
        loc = n.location_absolute.copy()
        n.parent = None
        n.location_absolute = loc
        n.hide = True
        n.select = False
    for fr in sorted(inner_frames, key=lambda f: -_depth(f.name, frames)):
        tree.nodes.remove(fr)
    rec = records(tree)
    rec[B.name] = {"anchor": [ax, ay], "title": title, "frames": frames, "root": next(iter(frames)),
                   "nodes": nodes_, "in": {}, "out": {}}
    _save(tree, rec)
    sx, sy = stash_spot(B)
    for n in inner:
        n.location_absolute = (sx, sy)
    detour(tree)
    for n in tree.nodes:
        n.select = False
    B.select = True
    tree.nodes.active = B
    return B


def _undetour(tree, B, r):
    """the box's wires straight to the nodes inside again"""
    if B is None:
        return
    for pid, (nm, sid) in r.get("in", {}).items():
        so = next((s for s in B.inputs if s.identifier == pid), None)
        ts = _sock(tree, nm, sid, False)
        if so is None:
            continue
        for lk in list(so.links):
            fs = lk.from_socket
            tree.links.remove(lk)
            if ts is not None:
                tree.links.new(fs, ts)
    for pid, (nm, sid) in r.get("out", {}).items():
        so = next((s for s in B.outputs if s.identifier == pid), None)
        fs = _sock(tree, nm, sid, True)
        if so is None:
            continue
        for lk in list(so.links):
            ts = lk.to_socket
            tree.links.remove(lk)
            if fs is not None:
                tree.links.new(fs, ts)


def expand(tree, B, select=False):
    """open box B: its frame(s) and nodes back where they were (moved along if you moved the box)"""
    rec = records(tree)
    r = rec.get(B.name) if B is not None else None
    if r is None:
        return False
    _undetour(tree, B, r)
    bx, by = B.location_absolute
    outer = B.parent
    _restore(tree, r, bx, by, outer)
    del rec[B.name]
    _save(tree, rec)
    tree.nodes.remove(B)
    for n in tree.nodes:
        if n.select and not select:
            n.select = False
    return True


def _restore(tree, r, bx, by, outer):
    frames = r.get("frames", {})
    made = {}
    for name in sorted(frames, key=lambda f: _depth(f, frames)):
        p = frames[name]
        fr = tree.nodes.new("NodeFrame")
        try:
            fr.name = name
        except Exception:                               # noqa: BLE001
            pass
        fr.label = p.get("label", "")
        fr.use_custom_color = p.get("cc", False)
        if p.get("col"):
            fr.color = p["col"]
        fr.shrink = p.get("shrink", True)
        fr.label_size = p.get("ls", 20)
        par = made.get(p.get("parent", "")) or (outer if not p.get("parent") else None)
        if par is not None:
            fr.parent = par
        fr.location_absolute = (bx + p.get("dx", 0.0), by + p.get("dy", 0.0))
        if not fr.shrink:
            fr.width, fr.height = p.get("w", fr.width), p.get("h", fr.height)
        fr.select = False
        made[name] = fr
    for nm, p in r.get("nodes", {}).items():
        n = tree.nodes.get(nm)
        if n is None:
            continue
        n.hide = p.get("hide", False)
        par = made.get(p.get("parent", "")) or tree.nodes.get(p.get("parent", "") or "\0")
        n.parent = par if par is not None and par.bl_idname == 'NodeFrame' else None
        n.location_absolute = (bx + p.get("dx", 0.0), by + p.get("dy", 0.0))
        n.select = False
    return made


def lost(tree):
    """boxes whose node was deleted (X on the box): their nodes are opened back where they were"""
    rec = records(tree)
    return [b for b in rec if tree.nodes.get(b) is None or tree.nodes[b].bl_idname != BOX]


def restore_lost(tree):
    rec = records(tree)
    for b in lost(tree):
        r = rec.pop(b)
        ax, ay = r.get("anchor", (0.0, 0.0))
        _restore(tree, r, ax, ay, None)
    _save(tree, rec)


# ---------------------------------------------------------------- the wires through the box
def detour(tree):
    """every wire crossing a box's edge goes through a port of the box (ports named after the node inside)"""
    rec = records(tree)
    if not rec:
        return
    # nested boxes: unwire the outer ones first (their wires come back onto the inner boxes' ports), then wire the
    # inner ones first (the outer box then routes the inner box's ports)
    def depth(b):
        d, cur = 0, b
        while d < 32:
            up = next((o for o, r_ in rec.items() if o != cur and cur in r_.get("nodes", {})), None)
            if up is None:
                return d
            d, cur = d + 1, up
        return d
    order = sorted(rec, key=depth)
    for bname in order:
        B = tree.nodes.get(bname)
        if B is not None:
            _undetour(tree, B, rec[bname])
    for bname in reversed(order):
        B = tree.nodes.get(bname)
        r = rec[bname]
        if B is None:
            continue
        inner = {nm for nm in r.get("nodes", {}) if tree.nodes.get(nm) is not None}
        ins, outs = {}, {}
        for lk in list(tree.links):
            a, b = lk.from_node.name, lk.to_node.name
            if a == bname or b == bname:
                continue
            ai, bi = a in inner, b in inner
            if ai == bi:
                continue
            if bi:
                ts = lk.to_socket
                pid = f"i|{b}|{ts.identifier}"
                many = len([s for s in lk.to_node.inputs if s.enabled]) > 1
                ins[pid] = (b, ts.identifier, ts.bl_idname, _label(lk.to_node, ts, many), [lk.from_socket])
                tree.links.remove(lk)
            else:
                fs = lk.from_socket
                pid = f"o|{a}|{fs.identifier}"
                many = len([s for s in lk.from_node.outputs if s.enabled]) > 1
                outs.setdefault(pid, (a, fs.identifier, fs.bl_idname, _label(lk.from_node, fs, many), []))[4].append(
                    lk.to_socket)
                tree.links.remove(lk)

        def order(item):
            n = tree.nodes.get(item[1][0])
            p = r["nodes"].get(item[1][0], {})
            return (-p.get("dy", 0.0), p.get("dx", 0.0), item[1][3]) if n is not None else (0, 0, "")
        _sync_ports(B.inputs, sorted(ins.items(), key=order))
        _sync_ports(B.outputs, sorted(outs.items(), key=order))
        for pid, (nm, sid, _t, _l, srcs) in ins.items():
            so = next(s for s in B.inputs if s.identifier == pid)
            for fs in srcs:
                tree.links.new(fs, so)
        for pid, (nm, sid, _t, _l, dsts) in outs.items():
            so = next(s for s in B.outputs if s.identifier == pid)
            for ts in dsts:
                tree.links.new(so, ts)
        r["in"] = {pid: [v[0], v[1]] for pid, v in ins.items()}
        r["out"] = {pid: [v[0], v[1]] for pid, v in outs.items()}
    _save(tree, rec)


def _sync_ports(socks, want):
    have = [s.identifier for s in socks]
    wid = [pid for pid, _v in want]
    for s in [s for s in socks if s.identifier not in wid]:
        socks.remove(s)
    for pid, v in want:
        s = next((x for x in socks if x.identifier == pid), None)
        if s is None or s.bl_idname != v[2]:
            if s is not None:
                socks.remove(s)
            s = socks.new(v[2], v[3], identifier=pid)
        elif s.name != v[3]:
            s.name = v[3]
    for i, pid in enumerate(wid):                     # (in the order of the nodes inside, top first)
        j = next(k for k, s in enumerate(socks) if s.identifier == pid)
        if j != i:
            socks.move(j, i)
    return have != wid


def tick(tree):
    """keep each box's nodes tucked under it (you moved the box) and never selected; a copied box (Shift+D)
    stands for nothing: it goes"""
    rec = records(tree)
    for n in [n for n in tree.nodes if n.bl_idname == BOX and n.name not in rec]:
        tree.nodes.remove(n)
    if not rec:
        return False
    for bname, r in rec.items():
        B = tree.nodes.get(bname)
        if B is None:
            continue
        sx, sy = stash_spot(B)
        for nm in r.get("nodes", {}):
            n = tree.nodes.get(nm)
            if n is None:
                continue
            if n.select:
                n.select = False
                if tree.nodes.active == n:
                    tree.nodes.active = B
            if n.parent is not None:
                n.parent = None
            x, y = n.location_absolute
            if abs(x - sx) > 0.5 or abs(y - sy) > 0.5:
                n.location_absolute = (sx, sy)
            if not n.hide:
                n.hide = True
    return True


def tucked(tree):
    """names of the nodes tucked in boxes"""
    return {nm for r in records(tree).values() for nm in r.get("nodes", {})}


# ---------------------------------------------------------------- the box node
class BH_FrameBoxNode(bpy.types.Node):
    """a folded Frame: only its wires in and out show, named after the nodes inside"""
    bl_idname = BOX
    bl_label = "Frame"
    bl_icon = 'FILE_FOLDER'
    bl_width_default = 220

    @classmethod
    def poll(cls, ntree):
        return ntree.bl_idname == "BH_RigTree"

    def draw_label(self):
        return f"▸ {self.get('bh_title', 'Frame')}"

    def draw_buttons(self, context, layout):
        r = records(self.id_data).get(self.name, {})
        row = layout.row(align=True)
        row.operator("bh.frame_expand", text=f"Open  ({len(r.get('nodes', {}))} nodes)",
                     icon='DISCLOSURE_TRI_RIGHT').box = self.name


def _tree(context):
    from .nodes import _rig_tree
    return _rig_tree(context)


def _frame_of(t, name=""):
    F = t.nodes.get(name) if name else None
    if F is not None and F.bl_idname == 'NodeFrame':
        return F
    act = t.nodes.active
    if act is not None and act.bl_idname == 'NodeFrame' and act.select:
        return act
    sel = [n for n in t.nodes if n.select and n.bl_idname == 'NodeFrame']
    if sel:
        return sel[0]
    if act is not None and act.select and act.parent is not None and act.parent.bl_idname == 'NodeFrame':
        return act.parent
    return None


def _box_of(t, name=""):
    B = t.nodes.get(name) if name else None
    if B is not None and B.bl_idname == BOX:
        return B
    act = t.nodes.active
    return act if act is not None and act.bl_idname == BOX and act.select else None


class BH_OT_frame_collapse(bpy.types.Operator):
    bl_idname = "bh.frame_collapse"
    bl_label = "Collapse Frame"
    bl_description = ("Fold this frame into one box: only the wires in and out show, named after the nodes inside. "
                      "The view only - the rig doesn't change. H / Tab / double-click: open it again")
    bl_options = {'REGISTER', 'UNDO'}
    frame: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def execute(self, context):
        t = _tree(context)
        F = _frame_of(t, self.frame)
        if F is None:
            self.report({'WARNING'}, "Pick a frame (or a node inside one)")
            return {'CANCELLED'}
        from . import nodes
        nodes._guard["busy"] = True
        try:
            B = collapse(t, F)
            t["bh_link_sig"] = nodes.link_signature(t)
        finally:
            nodes._guard["busy"] = False
        if B is None:
            self.report({'WARNING'}, "The frame is empty")
            return {'CANCELLED'}
        return {'FINISHED'}


class BH_OT_frame_expand(bpy.types.Operator):
    bl_idname = "bh.frame_expand"
    bl_label = "Open Frame"
    bl_description = "Open this box: its frame and nodes back where they were (nothing gets selected)"
    bl_options = {'REGISTER', 'UNDO'}
    box: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def execute(self, context):
        t = _tree(context)
        B = _box_of(t, self.box)
        if B is None:
            return {'CANCELLED'}
        from . import nodes
        nodes._guard["busy"] = True
        try:
            expand(t, B)
            t["bh_link_sig"] = nodes.link_signature(t)
        finally:
            nodes._guard["busy"] = False
        return {'FINISHED'}


class BH_OT_frame_toggle(bpy.types.Operator):
    bl_idname = "bh.frame_toggle"
    bl_label = "Collapse / Open Frame"
    bl_description = "A box: open it. A frame (or a node in one): fold it into a box"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _tree(context) is not None

    def invoke(self, context, event):
        t = _tree(context)
        if _box_of(t) is not None:
            return bpy.ops.bh.frame_expand()
        if event.type == 'LEFTMOUSE':                  # (double-click: only on a box)
            return {'PASS_THROUGH'}
        act = t.nodes.active
        if act is not None and act.select and act.bl_idname == 'NodeFrame':
            return bpy.ops.bh.frame_collapse(frame=act.name)
        if any(n.select and n.bl_idname == 'NodeFrame' for n in t.nodes) and not any(
                n.select and n.bl_idname != 'NodeFrame' for n in t.nodes):
            return bpy.ops.bh.frame_collapse()
        return {'PASS_THROUGH'}                         # (H on nodes: Blender's own hide)

    def execute(self, context):
        return {'CANCELLED'}


classes = (BH_FrameBoxNode, BH_OT_frame_collapse, BH_OT_frame_expand, BH_OT_frame_toggle)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
