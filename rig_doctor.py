"""Rig Doctor (alpha, 12-05, user: "the rigger must not be afraid to click things"): a quick check of the rig's
links after every change (a part deleted / renamed, a folder moved, a copy made, an undo...). What is safe to fix
is fixed at once; what needs a decision is shown as a warning in the panel (and Check Rig lists it all).

Checked:
* masks that point to a part that is gone (or to the part itself)
* Lines twins / Mask Areas / matte-only marks / folder masks that point to parts or folders that are gone
* deformers: parts they bend that are gone, a missing or left-over modifier, a deformer that rides on one
  that is gone, a deformer whose timeline row is gone
* Switch Pegs whose switch folder is gone
* empty pegs (nothing hangs on them) - only a note: a peg may be made before its parts
"""
import json
import bpy
from . import core

_last = {}          # character name -> signature at the last check
_report = {}        # character name -> [(level, text)]


def signature(ob):
    gp = ob.data
    from . import envelope as env
    return (tuple((L.name, L.parent.name if L.parent else "", L.parent_group.name if L.parent_group else "",
                   tuple(m.name for m in L.mask_layers)) for L in gp.layers),
            tuple(g.name for g in gp.layer_groups),
            tuple(sorted((e.name, e.get("bh_layers", ""), e.get("bh_layer", ""), e.get("bh_ride", ""))
                         for e in env.envelopes(ob))),
            tuple(m.name for m in ob.modifiers),
            gp.get("bh_split", ""), gp.get("bh_holes", ""), gp.get("bh_folder_masks", ""),
            gp.get("bh_matte_only", ""))


def check(ob, fix=True):
    """-> [(level, text)]: level 'FIXED' (done), 'WARN' (needs you), 'NOTE'"""
    from . import masks, envelope as env, switch
    out = []
    gp = ob.data
    names = {L.name for L in gp.layers}
    groups = {g.name for g in gp.layer_groups}
    # ---- masks
    for L in gp.layers:
        bad = [m.name for m in L.mask_layers if m.name not in names or m.name == L.name]
        if bad:
            if fix:
                masks.set_masks(ob, L, [e for e in masks.masks_of(L) if e[0] not in bad])
            out.append(('FIXED' if fix else 'WARN', f"'{L.name}': mask by missing part {', '.join(bad)} removed"))
    # ---- split rows (lines twins), Mask Areas, matte only, folder masks
    rows = [r for r in gp.get("bh_split", "").split("\n") if r and "\t" in r]
    good = [r for r in rows if r.split("\t", 1)[0] in names and r.split("\t", 1)[1] in names]
    if len(good) != len(rows):
        if fix:
            gp["bh_split"] = "\n".join(good)
        out.append(('FIXED' if fix else 'WARN', f"{len(rows) - len(good)} Lines / Colour link(s) to missing parts"))
    holes = [r for r in gp.get("bh_holes", "").split("\n") if r and "\t" in r]
    for r in holes:
        x, h = r.split("\t", 1)
        if x in names and h not in names:
            if fix:
                X = gp.layers.get(x)
                X.lock = False
                gp.layers.remove(X)
                gp["bh_holes"] = "\n".join(q for q in gp.get("bh_holes", "").split("\n") if q != r)
            out.append(('FIXED' if fix else 'WARN', f"Mask Area '{x}' of a missing part removed"))
    mo = [x for x in gp.get("bh_matte_only", "").split("\n") if x] if isinstance(gp.get("bh_matte_only", ""), str) else []
    if any(x not in names for x in mo):
        if fix:
            gp["bh_matte_only"] = "\n".join(x for x in mo if x in names)
        out.append(('FIXED' if fix else 'WARN', "matte-only mark of a missing part"))
    try:
        fm = json.loads(gp.get("bh_folder_masks", "") or "{}")
    except ValueError:
        fm = {}
    fm2 = {f: [e for e in v if e[0] in names] for f, v in fm.items() if f in groups}
    fm2 = {f: v for f, v in fm2.items() if v}
    if fm2 != fm:
        if fix:
            gp["bh_folder_masks"] = json.dumps(fm2)
        out.append(('FIXED' if fix else 'WARN', "folder mask of a missing folder or part"))
    # ---- deformers
    envs = env.envelopes(ob)
    en = {e.name for e in envs}
    for e in envs:
        tl = env.env_layers(e)
        gone = [x for x in tl if x not in names]
        if gone:
            if fix:
                env.set_targets(ob, e, [x for x in tl if x in names])
            out.append(('FIXED' if fix else 'WARN', f"deformer '{e.name}': bent part(s) {', '.join(gone)} gone"))
        if env.layer_of(ob, e) is None:
            out.append(('WARN', f"deformer '{e.name}' has no timeline row (its row was deleted): "
                                "delete the deformer or Undo"))
        nm = e.get("bh_ride", "")
        if nm and nm not in en:
            if fix:
                del e["bh_ride"]
            out.append(('FIXED' if fix else 'WARN', f"deformer '{e.name}' rode on '{nm}', which is gone: on its own now"))
        if env.n_points(e) >= 3 and env.targets(ob, e) and ob.modifiers.get(env._mod_name(e)) is None:
            if fix:
                env.ensure_modifier(ob, e)
            out.append(('FIXED' if fix else 'WARN', f"deformer '{e.name}' had lost its modifier"))
    for mname in [m.name for m in ob.modifiers]:
        md = ob.modifiers.get(mname)
        if md is None:
            continue
        if mname.startswith("BH Envelope · ") and mname[len("BH Envelope · "):] not in en:
            if fix:
                ng = md.node_group if md.type == 'NODES' else None
                ob.modifiers.remove(md)
                if ng is not None and ng.users == 0:
                    bpy.data.node_groups.remove(ng)
            out.append(('FIXED' if fix else 'WARN', f"left-over modifier '{mname}' removed"))
    # ---- pegs
    for P in switch.switch_pegs(ob):
        if switch.switch_folder(ob, P) is None:
            out.append(('WARN', f"Switch Peg '{core.peg_short_name(P) if hasattr(core, 'peg_short_name') else P.name}'"
                                " lost its switch folder"))
    for P in core.all_pegs(ob):
        if not core.peg_layers(ob, P) and not any(c for c in P.children if core.is_peg(c)) \
                and not any(e.parent == P for e in envs):
            out.append(('NOTE', f"peg '{P.name}' is empty (nothing hangs on it)"))
    return out


def tick(ob, busy=False):
    """cheap: only when something changed since the last look"""
    if ob is None or busy:
        return
    s = signature(ob)
    if _last.get(ob.name) == s:
        return
    found = check(ob, fix=True)
    _last[ob.name] = signature(ob)
    _report[ob.name] = found
    for lv, txt in found:
        if lv != 'NOTE':
            print("Blender Harmony · Rig Doctor:", txt)


def warnings(ob):
    return [t for lv, t in _report.get(ob.name, []) if lv == 'WARN'] if ob is not None else []


class BH_OT_check_rig(bpy.types.Operator):
    bl_idname = "bh.check_rig"
    bl_label = "Check Rig"
    bl_description = "Look over the whole rig for broken links (masks, deformers, pegs, folders) and fix what is safe"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        found = check(ob, fix=True)
        _report[ob.name] = found
        _last[ob.name] = signature(ob)
        if not [f for f in found if f[0] != 'NOTE']:
            self.report({'INFO'}, "Rig is healthy" + (f" ({len(found)} note(s))" if found else ""))
        else:
            for lv, t in found:
                self.report({'WARNING'} if lv == 'WARN' else {'INFO'}, t)
        return {'FINISHED'}


classes = (BH_OT_check_rig,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
