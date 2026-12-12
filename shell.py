"""The Harmony shell: our own top bar with the rooms (Draw · Rig · 3D) and the harmony | blender switch.

Harmony mode: the top bar shows "Blender Harmony", the room tabs, the file name · frame and the switch
(Blender's menus sit behind one small menu button).
Blender mode: Blender's normal top bar, with only the switch added at the right."""
import math
import bpy
from . import core

_ICONS = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())
ROOMS = (("DRAW", "Draw", "Harmony Draw"), ("RIG", "Rig", "Harmony Rig"), ("3D", "3D", "Harmony 3D"))
_orig = {}          # header class name -> its original draw


def _hook(T, fn):
    """put `fn` in place of T's own draw, keeping what other add-ons appended to it"""
    funcs = getattr(T.draw, "_draw_funcs", None)
    if funcs is not None:
        _orig[T.__name__] = funcs[0]
        funcs[0] = fn
    else:
        _orig[T.__name__] = T.draw
        T.draw = fn


def _unhook(T, fn):
    orig = _orig.pop(T.__name__, None)
    if orig is None:
        return
    funcs = getattr(T.draw, "_draw_funcs", None)
    if funcs is not None and fn in funcs:
        funcs[funcs.index(fn)] = orig
    elif T.draw is fn:
        T.draw = orig


def in_room(context, room):
    return harmony_mode() and current_room(context) == room


def prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a else None


def tips():
    """the how-to lines in the panels (Show Tips; off for animators who know the keys)"""
    p = prefs()
    return p is None or p.show_tips


def harmony_mode():
    p = prefs()
    return p is not None and p.ui_mode == 'HARMONY'


def redraw_topbars():
    wm = bpy.context.window_manager
    for w in wm.windows:
        for a in w.screen.areas:
            if a.type == 'TOPBAR':
                a.tag_redraw()


def apply_docking(harmony=None):
    """harmony mode: side panel and tool bar are docked columns (Region Overlap off, like the design);
    Blender's own setting is kept and comes back in blender mode / when the add-on is turned off"""
    p = prefs()
    if p is None:
        return
    sysp = bpy.context.preferences.system
    if harmony is None:
        harmony = p.ui_mode == 'HARMONY'
    if harmony:
        if p.saved_overlap < 0:
            p.saved_overlap = int(sysp.use_region_overlap)
        if sysp.use_region_overlap:
            sysp.use_region_overlap = False
    elif p.saved_overlap >= 0:
        if sysp.use_region_overlap != bool(p.saved_overlap):
            sysp.use_region_overlap = bool(p.saved_overlap)
        p.saved_overlap = -1
    # the studio colours, and our start screen instead of Blender's splash (harmony mode only)
    from . import theme
    try:
        theme.apply(harmony)
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: theme:", e)
    view = bpy.context.preferences.view
    if harmony:
        if p.saved_splash < 0:
            p.saved_splash = int(view.show_splash)
        if view.show_splash:
            view.show_splash = False
    elif p.saved_splash >= 0:
        view.show_splash = bool(p.saved_splash)
        p.saved_splash = -1


def on_ui_mode():
    apply_docking()
    redraw_topbars()


def current_room(context):
    ws = context.window.workspace if context.window else None
    for key, _label, ws_name in ROOMS:
        if ws is not None and ws.name == ws_name:
            return key
    return None


# ---------------------------------------------------------------- drawing
def draw_switch(layout, context):
    p = prefs()
    if p is None:
        return
    row = layout.row(align=True)
    row.scale_x = 1.1
    row.prop(p, "ui_mode", expand=True)


def file_label(context):
    path = bpy.data.filepath
    name = bpy.path.basename(path) if path else "untitled.blend"
    if bpy.data.is_dirty:
        name += " *"
    sc = context.scene
    return f"{name} · frame {sc.frame_current} / {sc.frame_end}"


def draw_harmony(self, context):
    layout = self.layout
    if context.region.alignment == 'RIGHT':
        if not context.screen.show_statusbar:
            layout.template_reports_banner()
            layout.template_running_jobs()
        layout.label(text=file_label(context))
        draw_switch(layout, context)
        return
    layout.menu("BH_MT_blender_menus", text="", icon='COLLAPSEMENU')
    layout.label(text="Blender Harmony")
    layout.separator(type='LINE')
    room = current_room(context)
    row = layout.row(align=True)
    row.scale_x = 1.4
    for key, label, _ws in ROOMS:
        row.operator("bh.room", text=label, depress=(room == key)).room = key
    if room in ('RIG', 'DRAW'):
        layout.separator()
        anim = context.scene.bh_autokey
        row = layout.row(align=True)
        row.scale_x = 1.3
        row.operator("bh.rig_stage", text="Pegging", icon='TOOL_SETTINGS', depress=not anim).stage = 'BUILD'
        row.operator("bh.rig_stage", text="● REC  Animate" if anim else "Animate", icon='NONE',
                     depress=anim).stage = 'ANIMATE'      # the bars turn red while recording (theme)
    try:                                                # a Smart Action being edited: say so, Confirm / Cancel
        from . import smart
        if smart.editing(context):
            layout.separator()
            smart.draw_edit_bar(layout, context)
    except Exception:                                   # noqa: BLE001
        pass
    if room is not None and room != '3D':               # the pop-up windows, from every 2D room and mode
        layout.separator()
        row = layout.row(align=True)
        try:
            from .nodes import rig_nodes_area
            open_ = rig_nodes_area(context.screen) is not None
        except Exception:                               # noqa: BLE001
            open_ = False
        row.operator("bh.toggle_rig_nodes", text="Rig Nodes", icon='NODETREE', depress=open_)
        row.operator("bh.replacements_window", text="Replacements", icon='WINDOW')
        row.operator("bh.drawings_window", text="Drawings", icon='IMAGE_DATA')
        row.operator("bh.smart_window", text="Smart Actions (Experimental)", icon='EXPERIMENTAL')
    if context.screen.show_fullscreen:
        layout.operator("screen.back_to_previous", icon='SCREEN_BACK', text="Back")


def _topbar_draw(self, context):
    if harmony_mode():
        draw_harmony(self, context)
        return
    _orig["TOPBAR_HT_upper_bar"](self, context)
    if context.region.alignment == 'RIGHT':
        self.layout.separator()
        draw_switch(self.layout, context)


# ---------------------------------------------------------------- the Draw room's timeline header
def draw_timeline_controls(layout, context):
    """Play · frame · fps | Onion · Tween · Key All · Light Table, as one group"""
    sc = context.scene
    playing = context.screen.is_animation_playing
    r = layout.row(align=True)
    r.operator("screen.frame_jump", text="", icon='REW').end = False
    r.operator("screen.keyframe_jump", text="", icon='PREV_KEYFRAME').next = False
    if playing:
        r.operator("screen.animation_cancel", text="", icon='PAUSE').restore_frame = False
    else:
        r.operator("screen.animation_play", text="", icon='PLAY')
    r.operator("screen.keyframe_jump", text="", icon='NEXT_KEYFRAME').next = True
    r.operator("screen.frame_jump", text="", icon='FF').end = True
    r = layout.row(align=True)
    r.scale_x = 0.8
    r.prop(sc, "frame_current", text="")
    r = layout.row(align=True)
    r.scale_x = 0.7
    r.prop(sc.render, "fps", text="fps")
    layout.separator(type='LINE')
    r = layout.row(align=True)
    r.prop(sc, "bh_autokey", text="RECORDING" if sc.bh_autokey else "Rec", icon='REC', toggle=True)
    r = layout.row(align=True)
    r.operator("bh.toggle_onion", text="Onion", icon='ONIONSKIN_ON' if sc.bh_onion else 'ONIONSKIN_OFF',
               depress=sc.bh_onion)
    r.popover(panel="BH_PT_onion", text="")
    r.operator("bh.tween", text="Tween", icon='IPO_EASE_IN_OUT')
    r.operator("bh.key_all", text="Key All", icon='DECORATE_KEYFRAME')
    r.menu("BH_MT_reset", text="Reset", icon='LOOP_BACK')
    cur = context.preferences.edit.keyframe_new_interpolation_type
    r.menu("BH_MT_tl_interp", text={"CONSTANT": "Stepped", "LINEAR": "Linear"}.get(cur, "Ease"),
           icon='IPO_CONSTANT' if cur == 'CONSTANT' else ('IPO_LINEAR' if cur == 'LINEAR' else 'IPO_EASE_IN_OUT'))
    r = layout.row(align=True)
    r.prop(sc, "bh_lighttable", text="Light Table", icon='OUTLINER_OB_LIGHT' if sc.bh_lighttable else 'LIGHT')
    r.popover(panel="BH_PT_light_table", text="")


def _dope_draw(self, context):
    if not (in_room(context, 'DRAW') or in_room(context, 'RIG') or in_room(context, '3D')):
        _orig["DOPESHEET_HT_header"](self, context)
        return
    layout = self.layout
    sc = context.scene
    layout.template_header()
    layout.menu("BH_MT_timeline_menus", text="", icon='COLLAPSEMENU')
    ob = core.get_character(context)
    if (in_room(context, 'DRAW') or in_room(context, 'RIG')) and ob is not None:
        r = layout.row(align=True)
        r.operator("bh.new_part", text="Layer", icon='ADD')
        r.operator("bh.new_folder", text="Folder", icon='NEWFOLDER')
        r.menu("BH_MT_reference_add", text="Reference", icon='IMAGE_REFERENCE')
        if core.layer_peg(core.active_layer(ob)) is not None:        # it has a peg: move its pivot instead
            r.operator("bh.pivot_edit", text="Move Pivot", icon='PIVOT_CURSOR', depress=sc.bh_pivot_edit)
        else:
            r.operator("bh.add_peg", text="Peg", icon='PIVOT_CURSOR')
        r = layout.row(align=True)
        r.prop(sc, "bh_autolock", text="Auto Lock", icon='LOCKED' if sc.bh_autolock else 'UNLOCKED')
        hidden = getattr(sc, "bh_hide_points", False)
        r.operator("bh.toggle_points", text="Points", icon='HIDE_ON' if hidden else 'HIDE_OFF',
                   depress=not hidden)                  # (Ctrl+Shift+C)
    layout.separator_spacer()
    draw_timeline_controls(layout, context)
    layout.separator_spacer()
    r = layout.row(align=True)
    r.scale_x = 0.8
    r.prop(sc, "frame_start", text="Start")
    r.prop(sc, "frame_end", text="End")


class BH_OT_new_folder(bpy.types.Operator):
    bl_idname = "bh.new_folder"
    bl_label = "New Folder"
    bl_description = ("A folder for layers (it folds to one row in the timeline). "
                      "The layers / folders picked in the timeline go into it (else the active layer)")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None:
            return {'CANCELLED'}
        r = make_folder(ob)
        if r is None:
            return {'CANCELLED'}
        grp, k = r
        self.report({'INFO'}, f"{grp.name}: {k} item{'s' if k != 1 else ''} in it" if k
                    else f"{grp.name}: drag layers into it in the timeline")
        return {'FINISHED'}


def make_folder(ob, items=None):
    """a new folder holding `items` (default: the timeline's pick / the active layer), where the topmost of them
    was, their order kept. Returns (folder, how many went in)."""
    from . import htimeline as ht
    gp = ob.data
    items = ht.picked_nodes(ob) if items is None else list(items)
    is_g = ht._is_group
    parent = items[0].parent_group if items else None
    items = [x for x in items if x.parent_group == parent]   # (one level: the topmost one's)
    sib0 = ht._siblings(gp, parent)                          # bottom first
    picked = {(is_g(x), x.name) for x in items}
    anchor = None                                            # the first unpicked node above the topmost pick
    if items:
        idx = [i for i, s in enumerate(sib0) if (is_g(s), s.name) in picked]
        above = [s for s in sib0[max(idx) + 1:] if (is_g(s), s.name) not in picked] if idx else []
        anchor = (is_g(above[0]), above[0].name) if above else None
    n = 1
    while any(g.name == f"Folder {n}" for g in gp.layer_groups):
        n += 1
    try:
        grp = gp.layer_groups.new(f"Folder {n}", parent_group=parent) if parent else gp.layer_groups.new(f"Folder {n}")
    except TypeError:
        grp = gp.layer_groups.new(f"Folder {n}")
    try:
        grp.is_expanded = True
    except Exception:                                   # noqa: BLE001
        pass
    k = 0
    for x in reversed(items):                           # bottom first: each one lands on top = order kept
        try:
            if is_g(x):
                gp.layer_groups.move_to_layer_group(x, grp)
            else:
                gp.layers.move_to_layer_group(x, grp)
            k += 1
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: folder:", x.name, e)
    for _ in range(len(sib0) + 2):                      # the folder sits where the topmost pick was
        sib = ht._siblings(gp, parent)
        i = next((j for j, s in enumerate(sib) if is_g(s) and s.name == grp.name), None)
        if i is None or anchor is None or i == 0:
            break
        if i + 1 < len(sib) and (is_g(sib[i + 1]), sib[i + 1].name) == anchor:
            break
        gp.layer_groups.move(grp, 'DOWN')                # (it starts on top; the anchor is above the picks)
    ht._st["lsel"] = set()                             # (the old pick is inside it now)
    return grp, k


def _draw_recording(force=False):
    """REC in a room: a red frame round the timeline and RECORDING at the playhead"""
    ctx = bpy.context
    sc = ctx.scene
    if not force:
        from .htimeline import active
        if active(ctx):
            return                              # the Harmony timeline draws it on top of its rows
    if not getattr(sc, "bh_autokey", False) or current_room(ctx) is None or not harmony_mode():
        return
    import gpu
    import blf
    from gpu_extras.batch import batch_for_shader
    region = ctx.region
    w, h = region.width, region.height
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    red = (1.0, 0.33, 0.41, 1.0)
    for x, y, ww, hh in ((0, 0, w, 3), (0, h - 3, w, 3), (0, 0, 3, h), (w - 3, 0, 3, h)):
        b = batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + ww, y), (x + ww, y + hh), (x, y + hh)]})
        sh.uniform_float("color", red)
        b.draw(sh)
    try:
        px = region.view2d.view_to_region(sc.frame_current, 0, clip=False)[0]
    except Exception:                               # noqa: BLE001
        px = 40
    ui = ctx.preferences.system.ui_scale
    blf.size(0, 11 * ui)
    tw = blf.dimensions(0, "RECORDING")[0]
    x0, y0 = px + 22 * ui, h - 22 * ui
    b = batch_for_shader(sh, 'TRI_FAN', {"pos": [(x0 - 5 * ui, y0 - 4 * ui), (x0 + tw + 5 * ui, y0 - 4 * ui),
                                                (x0 + tw + 5 * ui, y0 + 12 * ui), (x0 - 5 * ui, y0 + 12 * ui)]})
    sh.uniform_float("color", red)
    b.draw(sh)
    blf.color(0, 0.16, 0.01, 0.04, 1.0)
    blf.position(0, x0, y0, 0)
    blf.draw(0, "RECORDING")
    gpu.state.blend_set('NONE')


_rec_handle = {"h": None}
_item_polls = {}                            # Blender's Item-tab panel class -> its own poll (or None)


def _all_panels(base=None):
    base = base or bpy.types.Panel
    for c in base.__subclasses__():
        yield c
        yield from _all_panels(c)


def _hide_blender_item_panels(on):
    """in the rooms the Item tab shows only the Harmony panel (Blender's Transform / Curve Data step aside);
    blender mode and every other workspace keep them"""
    if on:
        for c in set(_all_panels()):
            if (getattr(c, "bl_space_type", "") == 'VIEW_3D' and getattr(c, "bl_region_type", "") == 'UI'
                    and getattr(c, "bl_category", "") == "Item" and not c.__name__.startswith("BH_")
                    and c not in _item_polls):
                orig = c.__dict__.get("poll")
                inherited = getattr(c, "poll", None) if orig is None else None   # a parent class's poll
                _item_polls[c] = orig

                def poll(cls, context, _orig=orig, _inh=inherited):
                    try:
                        if harmony_mode() and current_room(context) is not None:
                            return False
                    except Exception:               # noqa: BLE001
                        pass
                    if _orig is not None:
                        return _orig.__func__(cls, context)
                    return _inh(context) if _inh is not None else True
                try:
                    c.poll = classmethod(poll)
                except Exception:                   # noqa: BLE001
                    _item_polls.pop(c, None)
    else:
        for c, orig in list(_item_polls.items()):
            try:
                if orig is None:
                    del c.poll
                else:
                    c.poll = orig
            except Exception:                       # noqa: BLE001
                pass
        _item_polls.clear()


class BH_OT_rig_stage(bpy.types.Operator):
    bl_idname = "bh.rig_stage"
    bl_label = "Rig Stage"
    bl_options = {'REGISTER', 'UNDO'}
    stage: bpy.props.EnumProperty(items=[('BUILD', "Pegging", ""), ('ANIMATE', "Animate", "")])

    @classmethod
    def description(cls, context, props):
        if props.stage == 'BUILD':
            return ("Pegging: build the rig - pegs, pivots, deformers, what hangs on what. "
                    "Moving parts sets their rest pose (no keys)")
        return "Animate: every pose you set is keyed on the current frame"

    def execute(self, context):
        context.scene.bh_autokey = self.stage == 'ANIMATE'
        win = context.window
        area = next((a for a in win.screen.areas if a.type == 'VIEW_3D'), None) if win else None
        if area is not None and core.get_character(context) is not None:
            region = next(r for r in area.regions if r.type == 'WINDOW')
            try:
                with context.temp_override(window=win, screen=win.screen, area=area, region=region):
                    if in_room(context, 'DRAW') and self.stage == 'BUILD':
                        if context.mode == 'OBJECT':
                            bpy.ops.bh.mode_draw()          # Draw room, Build: back to drawing
                    else:
                        bpy.ops.bh.mode_animate()
            except Exception as e:              # noqa: BLE001 - the stage still changes
                print("Blender Harmony: rig stage:", e)
        for w in context.window_manager.windows:
            for a in w.screen.areas:
                a.tag_redraw()
        return {'FINISHED'}


class BH_MT_timeline_menus(bpy.types.Menu):
    bl_idname = "BH_MT_timeline_menus"
    bl_label = "Timeline"

    def draw(self, context):
        p = prefs()
        if p is not None:
            self.layout.prop(p, "harmony_timeline", text="Harmony Timeline (pegs above drawings)")
            self.layout.separator()
        for m in ("DOPESHEET_MT_view", "DOPESHEET_MT_select", "DOPESHEET_MT_marker", "DOPESHEET_MT_channel",
                  "DOPESHEET_MT_key"):
            if getattr(bpy.types, m, None) is not None:
                self.layout.menu(m)


def _show_channels(a):
    """the names column of a Dope Sheet area, the safe way (setting show_region_channels from a timer crashes
    Blender 5.2)"""
    sp = a.spaces.active
    if getattr(sp, "show_region_channels", True):
        return True
    win = _window()
    if win is None:
        return False
    try:
        with bpy.context.temp_override(window=win, screen=win.screen, area=a):
            bpy.ops.screen.region_toggle(region_type='CHANNELS')
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: channels:", e)
        return False
    return bool(getattr(sp, "show_region_channels", True))


def setup_draw_bottom(screen, _tries=0):
    """the Draw room's bottom editor: the Grease Pencil sheet, layers in its left column"""
    later = False
    for a in screen.areas:
        if a.type != 'DOPESHEET_EDITOR':
            continue
        switched = False
        if a.ui_type != 'DOPESHEET':
            a.ui_type = 'DOPESHEET'
            switched = True
        sp = a.spaces.active
        if sp.mode != 'DOPESHEET':              # the layers AND the pegs' keys (pegs can be added in Draw too)
            sp.mode = 'DOPESHEET'
        sp.dopesheet.show_only_selected = False
        try:
            if not sp.show_region_channels:
                # (12-05: toggling a region the area hasn't built yet - right after the room was made / the
                # editor switched, on the same tick - crashed Blender: only once the area has been drawn)
                if switched or not any(r.type == 'CHANNELS' for r in a.regions) or not _show_channels(a):
                    later = True
            if not sp.show_sliders:
                sp.show_sliders = True          # the layer opacity sliders
        except AttributeError:
            pass
        sp.dopesheet.filter_collection = None
        sp.dopesheet.show_summary = False
        a.tag_redraw()
    if later and _tries < 10:
        name = screen.name

        def again():
            win = _window()
            scr = win.screen if win is not None else None
            if scr is not None and scr.name == name:
                setup_draw_bottom(scr, _tries + 1)
            return None
        bpy.app.timers.register(again, first_interval=0.3)


class BH_MT_blender_menus(bpy.types.Menu):
    bl_idname = "BH_MT_blender_menus"
    bl_label = "Blender"

    def draw(self, context):
        layout = self.layout
        room = current_room(context)
        if room:
            op = layout.operator("bh.room", text="Reset This Room's Layout", icon='FILE_REFRESH')
            op.room = room
            op.reset = True
            layout.separator()
        layout.operator("bh.start_screen", text="Start Screen", icon='SPLASH_SCREEN' if 'SPLASH_SCREEN' in _ICONS else 'HOME')
        layout.operator("bh.tutorial", text="Tutorial", icon='HELP')
        layout.operator("bh.tutorial", text="Reference", icon='DOCUMENTS').page = "reference"
        p = prefs()
        if p is not None:
            layout.prop(p, "show_tips", text="Show Tips", icon='INFO')
            if room in ('DRAW', 'RIG'):
                layout.prop(p, "frame_dim", text="Outside the Frame (dim)", slider=True)
                layout.prop(p, "paper_color", text="Paper")
                layout.operator("bh.nav_home", text="Fit Camera Frame  (Home)", icon='VIEW_CAMERA')
            layout.separator()
        for m in ("TOPBAR_MT_file", "TOPBAR_MT_edit", "TOPBAR_MT_render", "TOPBAR_MT_window", "TOPBAR_MT_help"):
            cls = getattr(bpy.types, m, None)
            if cls is not None:
                layout.menu(m)


# ---------------------------------------------------------------- rooms
class BH_OT_room(bpy.types.Operator):
    bl_idname = "bh.room"
    bl_label = "Room"
    bl_description = "Go to this room (its own screen layout)"
    room: bpy.props.EnumProperty(items=[(k, l, "") for k, l, _w in ROOMS])
    reset: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'},
                                  description="Throw away the room's layout and build it again")

    @classmethod
    def description(cls, context, props):
        if props.reset:
            return "Build this room's screen layout again (as it was at the start)"
        return {"DRAW": "Draw room: canvas, brush and colours, timeline with the layers",
                "RIG": "Rig room: pegs, deformers and the rig nodes",
                "3D": "3D room: place the character and backgrounds in depth"}.get(props.room, "")

    def execute(self, context):
        from . import view2d
        view2d.left_room(current_room(context))
        ws_name = next(w for k, _l, w in ROOMS if k == self.room)
        ws = bpy.data.workspaces.get(ws_name)
        room = self.room
        if ws is not None and self.reset:
            base = _base_workspace(exclude=ws)
            if context.window.workspace != base:
                context.window.workspace = base
            gen = _gen["n"]
            bpy.app.timers.register(lambda: None if _gen["n"] != gen else _drop_workspace(ws_name),
                                    first_interval=0.05)
            ws = None
        if ws is not None:
            if context.window.workspace != ws:
                context.window.workspace = ws
            gen = _gen["n"]
            bpy.app.timers.register(lambda: None if _gen["n"] != gen else _enter_room(room, False),
                                    first_interval=0.05)
            return {'FINISHED'}
        # a new room always starts from Blender's plain Layout screen (not from whatever room you are in)
        base = _base_workspace()
        if context.window.workspace != base:            # (re-setting the same one left a half switch: crash)
            context.window.workspace = base
        gen = _gen["n"]
        bpy.app.timers.register(lambda: None if _gen["n"] != gen else _duplicate_then(room, ws_name),
                                first_interval=0.1)
        return {'FINISHED'}


def _base_workspace(exclude=None):
    ws = bpy.data.workspaces.get("Layout")
    if ws is None or ws == exclude:
        ws = next((w for w in bpy.data.workspaces if w != exclude and not w.name.startswith("Harmony ")),
                  bpy.data.workspaces[0])
    return ws


def _drop_workspace(name):
    ws = bpy.data.workspaces.get(name)
    if ws is not None:
        try:
            bpy.data.batch_remove(ids=(ws,))
        except Exception:                       # noqa: BLE001 - can't remove: keep it out of the way
            ws.name = name + " (old)"
    return None


_gen = {"n": 0}                    # bumped when a file starts loading: room steps still waiting are dropped


@bpy.app.handlers.persistent
def _on_load_pre(*_a):
    """a file is being opened: the room being built for the old one must not touch the new one (it crashed:
    'Couldn't find layout in this workspace')"""
    _gen["n"] += 1


def _switched(win):
    """the window really shows its workspace (a workspace switch is only done on Blender's next event cycle:
    duplicating before it crashed Blender - 'Couldn't find layout in this workspace')"""
    try:
        ws, scr = win.workspace, win.screen
        return scr is not None and any(s == scr for s in ws.screens)
    except (AttributeError, ReferenceError):
        return False


def _duplicate_then(room, ws_name, tries=0):
    win = _window()
    if win is None:
        return None
    if not _switched(win):
        if tries < 40:                                      # not yet: look again in a moment (up to 4 s)
            gen = _gen["n"]
            bpy.app.timers.register(lambda: None if _gen["n"] != gen else _duplicate_then(room, ws_name, tries + 1),
                                    first_interval=0.1)
        else:
            print("Blender Harmony: the room could not be built (the window did not switch)")
        return None
    if bpy.data.workspaces.get(ws_name) is not None:        # (a reset: the old one is still going away)
        _drop_workspace(ws_name)
    with bpy.context.temp_override(window=win, workspace=win.workspace, screen=win.screen):
        bpy.ops.workspace.duplicate()
    gen = _gen["n"]
    bpy.app.timers.register(lambda: None if _gen["n"] != gen else _enter_room(room, True, ws_name),
                            first_interval=0.1)
    return None


def _window():
    ctx = bpy.context
    return ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)


def _enter_room(room, new, ws_name=None):
    win = _window()
    if win is None:
        return None
    if new and ws_name:
        win.workspace.name = ws_name
        if room == 'RIG':
            bpy.context.scene.bh_autokey = False        # a rig is built before it is animated: Build first
        _build_room(win, room)
        # then (each on its own tick) close the side editors, size the timeline
        bpy.app.timers.register(_close_side_editors, first_interval=0.15)
    screen = win.screen
    if room == 'DRAW':
        setup_draw_bottom(screen)
    elif room == '3D':
        setup_3d_bottom(screen)
    show_pegs(room != '3D')
    ob = core.get_character(bpy.context)
    area = next((a for a in screen.areas if a.type == 'VIEW_3D'), None)
    if area is not None:                        # Draw / Rig: the flat sheet; 3D: a real 3D view
        from . import view2d
        reg = next(r for r in area.regions if r.type == 'WINDOW')
        try:
            with bpy.context.temp_override(window=win, screen=screen, area=area, region=reg):
                if room in ('DRAW', 'RIG'):
                    view2d.enter_flat(bpy.context, area, reg, room, new)
                else:
                    view2d.leave_flat(area)
                    if new or area.spaces.active.region_3d.view_distance > 200:
                        from . import room3d                # (a new 3D room looks at the shot)
                        room3d.frame_shot(bpy.context, area)
        except Exception as e:                  # noqa: BLE001
            print("Blender Harmony: room view:", e)
    if ob is not None and area is not None:
        region = next(r for r in area.regions if r.type == 'WINDOW')
        try:
            with bpy.context.temp_override(window=win, screen=screen, area=area, region=region):
                if room == 'DRAW':
                    bpy.ops.bh.mode_draw()
                elif room == 'RIG':
                    bpy.ops.bh.mode_animate()
                else:
                    if bpy.context.mode != 'OBJECT':
                        bpy.ops.object.mode_set(mode='OBJECT')
                    if new:
                        _shot_view(area, region)
        except Exception as e:      # the room still opens; the mode is just not switched
            print("Blender Harmony: room mode:", e)
    if area is not None and room in ('DRAW', 'RIG'):
        if not area.spaces.active.show_region_ui:           # the Harmony panel, open (the safe way)
            try:
                with bpy.context.temp_override(window=win, screen=screen, area=area):
                    bpy.ops.screen.region_toggle(region_type='UI')
            except Exception as e:                          # noqa: BLE001
                print("Blender Harmony: panel:", e)
        try:
            from . import nodes
            nodes.show_harmony_tab(area)
        except Exception:                                   # noqa: BLE001
            pass
    try:
        from .materials import fix_invisible_colours
        fix_invisible_colours(core.get_character(bpy.context))
    except Exception:                                       # noqa: BLE001
        pass
    if room in ('DRAW', 'RIG'):
        bpy.app.timers.register(_expand_layers, first_interval=0.2)
    else:
        bpy.app.timers.register(_collapse_objects, first_interval=0.2)
    redraw_topbars()
    return None


def _shot_view(area, region):
    """the 3D room: a three-quarter view of the whole shot (the camera and the planes in depth)"""
    from mathutils import Euler
    r3 = area.spaces.active.region_3d
    r3.view_perspective = 'PERSP'
    r3.view_rotation = Euler((math.radians(68), 0, math.radians(-32))).to_quaternion()
    bpy.ops.view3d.view_all()


def setup_3d_bottom(screen):
    """the 3D room's bottom editor: one row per thing in the shot (camera, character…) with its keys"""
    for a in screen.areas:
        if a.type != 'DOPESHEET_EDITOR':
            continue
        if a.ui_type != 'DOPESHEET':
            a.ui_type = 'DOPESHEET'
        sp = a.spaces.active
        if sp.mode != 'DOPESHEET':
            sp.mode = 'DOPESHEET'
        _show_channels(a)
        ds = sp.dopesheet
        ds.show_only_selected = False
        ds.show_hidden = False                  # the pegs are hidden in this room: only the shot shows
        ds.show_summary = False
        a.tag_redraw()


def show_pegs(on):
    """the pegs are the rig's insides: out of sight in the 3D room (their keys too), back in Draw / Rig"""
    col = bpy.data.collections.get(core.PEG_COLLECTION)
    if col is None:
        return
    for vl in bpy.context.scene.view_layers:
        stack = [vl.layer_collection]
        while stack:
            lc = stack.pop()
            if lc.collection == col:
                if lc.hide_viewport == on:
                    lc.hide_viewport = not on
            stack += list(lc.children)


def _collapse_objects():
    win = _window()
    if win is None:
        return None
    for a in win.screen.areas:
        if a.type == 'DOPESHEET_EDITOR':
            r = next((r for r in a.regions if r.type == 'WINDOW'), None)
            try:
                with bpy.context.temp_override(window=win, screen=win.screen, area=a, region=r):
                    bpy.ops.anim.channels_collapse(all=True)
            except Exception as e:              # noqa: BLE001
                print("Blender Harmony: collapse rows:", e)
    return None


def _close_side_editors():
    """the Draw room is canvas + side panel + timeline only (the user's design): close one editor per tick
    (an area is freed when it closes: never touch it again in the same step)"""
    win = _window()
    if win is None:
        return None
    a = next((a for a in win.screen.areas if a.type in {'OUTLINER', 'PROPERTIES'}), None)
    if a is None:
        bpy.app.timers.register(lambda: _size_bottom(_bottom_frac()), first_interval=0.15)
        return None
    try:
        with bpy.context.temp_override(window=win, screen=win.screen, area=a):
            bpy.ops.screen.area_close()
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: close area:", e)
        bpy.app.timers.register(lambda: _size_bottom(_bottom_frac()), first_interval=0.15)
        return None
    return 0.15                                 # again, for the next one


def _bottom_frac():
    """Draw / Rig: room for the layers / pegs; 3D: a short sheet (camera, character…)"""
    win = _window()
    return 0.2 if win is not None and win.workspace.name == "Harmony 3D" else 0.3


def _size_bottom(frac):
    """the Draw room's timeline gets `frac` of the window height (room for the layers)"""
    win = _window()
    if win is None:
        return None
    low = next((a for a in win.screen.areas if a.type == 'DOPESHEET_EDITOR'), None)
    if low is None:
        return None
    want = int(win.height * frac)
    delta = want - low.height
    if abs(delta) > 4:
        try:
            with bpy.context.temp_override(window=win, screen=win.screen, area=low):
                bpy.ops.screen.area_move(x=low.x + low.width // 2, y=low.y + low.height, delta=delta)
        except Exception as e:                  # noqa: BLE001 - only the size
            print("Blender Harmony: timeline size:", e)
    return None


def _expand_layers():
    """open the character in the layer sheet, so its layers show (not just 'Summary')"""
    win = _window()
    if win is None:
        return None
    for a in win.screen.areas:
        if a.type == 'VIEW_3D' and getattr(a.spaces.active, "show_region_asset_shelf", False):
            # Blender's brush shelf (our Brush section replaces it). Setting the property from a timer
            # crashes Blender 5.2: toggle the region the way its own menu does
            try:
                with bpy.context.temp_override(window=win, screen=win.screen, area=a):
                    bpy.ops.screen.region_toggle(region_type='ASSET_SHELF')
            except Exception as e:              # noqa: BLE001
                print("Blender Harmony: asset shelf:", e)
    for a in win.screen.areas:
        if a.type == 'DOPESHEET_EDITOR' and a.ui_type == 'DOPESHEET':
            sp = a.spaces.active
            if not sp.show_region_channels:     # the names column (layers / pegs): toggled the safe way
                try:                            # (setting the property from a timer crashes Blender 5.2)
                    with bpy.context.temp_override(window=win, screen=win.screen, area=a):
                        bpy.ops.screen.region_toggle(region_type='CHANNELS')
                except Exception as e:          # noqa: BLE001
                    print("Blender Harmony: channels:", e)
            r = next((r for r in a.regions if r.type == 'WINDOW'), None)
            try:
                with bpy.context.temp_override(window=win, screen=win.screen, area=a, region=r):
                    bpy.ops.anim.channels_expand(all=True)
                    _fold_pegs(bpy.context)
            except Exception as e:              # noqa: BLE001
                print("Blender Harmony: expand layers:", e)
    return None


def _fold_pegs(ctx):
    """one row per peg (its keys), the character's layers open: fold the peg rows (they fold by selection)"""
    vl = ctx.view_layer
    pegs = [o for o in ctx.scene.objects if core.is_peg(o) and o.animation_data is not None]
    if not pegs:
        return
    was = [o for o in ctx.scene.objects if o.select_get()]
    act = vl.objects.active
    try:
        for o in was:
            o.select_set(False)
        for o in pegs:
            if o.visible_get():
                o.select_set(True)
        bpy.ops.anim.channels_collapse(all=False)
        for o in pegs:                          # then open the character again (its layer rows)
            o.select_set(False)
        ch = core.get_character(ctx)
        if ch is not None:
            ch.select_set(True)
            bpy.ops.anim.channels_expand(all=False)
            bpy.ops.anim.channels_expand(all=False)
    finally:
        for o in pegs:
            o.select_set(False)
        for o in was:
            o.select_set(True)
        vl.objects.active = act


def _build_room(win, room):
    """first visit: shape the copied Layout screen into the room"""
    from . import nodes
    screen = win.screen
    with bpy.context.temp_override(window=win, screen=screen):
        c = bpy.context
        big = max((a for a in screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
        if big is not None and not any(a.type == 'DOPESHEET_EDITOR' for a in screen.areas):
            before = set(screen.areas[:])
            with c.temp_override(area=big, region=next(r for r in big.regions if r.type == 'WINDOW')):
                bpy.ops.screen.area_split(direction='HORIZONTAL', factor=0.28)
            new = [a for a in screen.areas if a not in before]
            if new:
                low = new[0] if new[0].y < big.y else big
                low.type = 'DOPESHEET_EDITOR'
                low.ui_type = 'TIMELINE'
        ob = core.get_character(c)
        if room == 'RIG' and ob is not None:
            nodes.open_rig_nodes(c, ob)
        for a in screen.areas:
            if a.type == 'VIEW_3D':
                sp = a.spaces.active
                sp.show_region_ui = True
                try:
                    sp.show_region_tool_header = True   # (the new tools' settings sit above the canvas)
                except AttributeError:
                    pass
                try:
                    sp.show_region_toolbar = True
                except AttributeError:
                    pass
                nodes.show_harmony_tab(a)


classes = (BH_MT_blender_menus, BH_MT_timeline_menus, BH_OT_room, BH_OT_rig_stage, BH_OT_new_folder)


_undo_room = {"room": None}


def _room_of(win):
    try:
        ws = win.workspace
    except (AttributeError, ReferenceError):
        return None
    return next((k for k, _l, w in ROOMS if ws is not None and ws.name == w), None)


@bpy.app.handlers.persistent
def _on_undo_pre(*_a):
    win = _window()
    _undo_room["room"] = _room_of(win) if win is not None else None


def repaper():
    """(after undo / redo) the white page is scene data (world colour, Standard view): an undo past the step
    that set it brought Blender's grey back (user 2026-12-02) -> set it again in the flat rooms' views"""
    from . import view2d
    try:
        view2d.white_world(bpy.context.scene)
        for name in ("Harmony Draw", "Harmony Rig"):
            a = view2d.room_area(name)
            if a is not None:
                view2d.apply_paper(a, True)
                a.tag_redraw()
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: paper after undo:", e)


@bpy.app.handlers.persistent
def _on_undo_post(*_a):
    """Ctrl+Z many times went back past the step that built the room: the window fell to Blender's plain
    Layout. Stay in the room you were in (build it again if the undo took it away)."""
    room = _undo_room["room"]
    if room is None:
        return
    gen = _gen["n"]

    def back():
        if _gen["n"] != gen:
            return None
        win = _window()
        if win is None:
            return None
        if _room_of(win) != room:
            try:
                with bpy.context.temp_override(window=win, screen=win.screen):
                    bpy.ops.bh.room(room=room)
            except Exception as e:                      # noqa: BLE001
                print("Blender Harmony: back to the room after undo:", e)
        if room in ('DRAW', 'RIG'):
            repaper()
        return None
    bpy.app.timers.register(back, first_interval=0.05)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    for hl, fn in ((bpy.app.handlers.undo_pre, _on_undo_pre), (bpy.app.handlers.redo_pre, _on_undo_pre),
                   (bpy.app.handlers.undo_post, _on_undo_post), (bpy.app.handlers.redo_post, _on_undo_post)):
        if fn not in hl:
            hl.append(fn)
    _hook(bpy.types.TOPBAR_HT_upper_bar, _topbar_draw)
    _hook(bpy.types.DOPESHEET_HT_header, _dope_draw)
    _rec_handle["h"] = bpy.types.SpaceDopeSheetEditor.draw_handler_add(_draw_recording, (), 'WINDOW', 'POST_PIXEL')
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)
    redraw_topbars()
    bpy.app.timers.register(lambda: (apply_docking(), None)[1], first_interval=0.2)


def unregister():
    for hl, fn in ((bpy.app.handlers.undo_pre, _on_undo_pre), (bpy.app.handlers.redo_pre, _on_undo_pre),
                   (bpy.app.handlers.undo_post, _on_undo_post), (bpy.app.handlers.redo_post, _on_undo_post)):
        if fn in hl:
            hl.remove(fn)
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    try:
        apply_docking(harmony=False)            # give Blender its own Region Overlap back
    except Exception:                           # noqa: BLE001
        pass
    _hide_blender_item_panels(False)
    if _rec_handle["h"] is not None:
        bpy.types.SpaceDopeSheetEditor.draw_handler_remove(_rec_handle["h"], 'WINDOW')
        _rec_handle["h"] = None
    _unhook(bpy.types.DOPESHEET_HT_header, _dope_draw)
    _unhook(bpy.types.TOPBAR_HT_upper_bar, _topbar_draw)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
