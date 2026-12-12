"""The Blender Harmony start screen (harmony mode): your 1_splash design, drawn over the canvas as a card.

New · Open · Revert · Recover, the recent files, four templates (each opens in its room) and Show tips.
Esc or a click outside closes it. ☰ → Start Screen opens it again."""
import os
import time
import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader

HERE = os.path.dirname(__file__)
BANNER = os.path.join(HERE, "resources", "splash_banner.png")
TEMPLATES = os.path.join(HERE, "resources", "templates")
TEMPLATE_LIST = (("cutout", "Cut-out character", "pegs + nodes", (0.37, 0.89, 0.75)),
                 ("turn360", "360 character", "8 angles + swaps", (0.44, 0.66, 1.0)),
                 ("classic", "Classic drawing", "frame by frame", (1.0, 0.72, 0.30)),
                 ("shot3d", "2D in 3D scene", "camera + planes", (0.71, 0.55, 1.0)))
START_KEY = "bh_start_room"

_state = {"open": False, "handle": None, "area": None, "tex": None, "hover": None, "hits": []}


def _prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a else None


def recent_files(n=6):
    try:
        path = os.path.join(bpy.utils.user_resource('CONFIG'), "recent-files.txt")
        with open(path, encoding="utf-8") as f:
            files = [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []
    tmp = os.path.normpath(bpy.app.tempdir or "") if bpy.app.tempdir else None

    def real_work(p):
        """not Blender's own session-recovery / autosave files (they have the Recover button)"""
        b = os.path.basename(p)
        if b == "quit.blend" or b.endswith("_autosave.blend") or ("autosave" in b and b.endswith(".blend")):
            return False
        return not (tmp and os.path.normpath(os.path.dirname(p)).startswith(tmp))
    return [p for p in files if os.path.exists(p) and real_work(p)][:n]


def template_path(key):
    return os.path.join(TEMPLATES, key + ".blend")


def _age(path):
    import time
    try:
        d = (time.time() - os.path.getmtime(path)) / 86400
    except OSError:
        return ""
    return "today" if d < 1 else ("yesterday" if d < 2 else f"{int(d)} days ago")


def _thumb(path):
    """the thumbnail Blender saved inside the .blend, as a texture (cached)"""
    cache = _state.setdefault("thumbs", {})
    if path in cache:
        return cache[path]
    tex = None
    try:
        from bpy.utils import previews as _pv
        pc = _state.get("pcoll")
        if pc is None:
            pc = _state["pcoll"] = _pv.new()
        pv = pc.get(path) or pc.load(path, path, 'BLEND')
        w, h = pv.image_size
        if w and h:
            px = gpu.types.Buffer('FLOAT', w * h * 4, list(pv.image_pixels_float))
            tex = gpu.types.GPUTexture((w, h), format='RGBA32F', data=px)
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: thumbnail:", e)
    cache[path] = tex
    return tex


# ---------------------------------------------------------------- drawing helpers
def _hex(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def _rect(x, y, w, h, col, r=0.0):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    if r <= 0:
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        b = batch_for_shader(sh, 'TRI_FAN', {"pos": pts})
    else:
        import math
        r = min(r, w / 2, h / 2)
        pts = [(x + w / 2, y + h / 2)]
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for k in range(7):
                a = math.radians(a0 + k * 15)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        pts.append(pts[1])
        b = batch_for_shader(sh, 'TRI_FAN', {"pos": pts})
    sh.uniform_float("color", col)
    b.draw(sh)


def _text(x, y, s, size, col, bold=False):
    fid = 0
    blf.size(fid, size)
    blf.color(fid, *col)
    blf.position(fid, x, y, 0)
    blf.draw(fid, s)
    if bold:                                    # a touch heavier: draw twice, half a pixel apart
        blf.position(fid, x + 0.6, y, 0)
        blf.draw(fid, s)


def _texture():
    if _state["tex"] is None and os.path.exists(BANNER):
        img = bpy.data.images.load(BANNER, check_existing=False)
        try:
            img.colorspace_settings.name = 'Non-Color'      # drawn as-is (no double colour conversion)
            _state["tex"] = gpu.texture.from_image(img)
        finally:
            bpy.data.images.remove(img)
    return _state["tex"]


def _layout(region):
    s = bpy.context.preferences.system.ui_scale
    w = min(region.width - 60, int(980 * s))
    try:
        tex = _texture()                                # (the banner keeps its own proportions: the user's logo)
    except Exception:                                   # noqa: BLE001 - no GPU here
        tex = None
    bh = int(w * tex.height / tex.width) if tex is not None and tex.width else int(w * 600 / 1920)
    lh = int(300 * s)
    x = (region.width - w) // 2
    y = max(10, (region.height - bh - lh) // 2)
    return s, x, y, w, bh, lh


def _draw():
    if not _state["open"]:
        return
    ctx = bpy.context
    if ctx.area is None or ctx.area.as_pointer() != _state["area"]:
        return
    region = ctx.region
    s, x, y, w, bh, lh = _layout(region)
    gpu.state.blend_set('ALPHA')
    _rect(0, 0, region.width, region.height, (0, 0, 0, 0.55))
    _rect(x - 1, y - 1, w + 2, bh + lh + 2, _hex("#2A2F3A"), 14 * s)
    _rect(x, y, w, bh + lh, _hex("#202329"), 14 * s)
    tex = _texture()
    if tex is not None:
        from gpu_extras.presets import draw_texture_2d
        draw_texture_2d(tex, (x, y + lh), w, bh)
    hits = []
    hov = _state["hover"]
    pad = 22 * s
    # left: the file actions
    lx, colw = x + pad, int(230 * s)
    items = (("new", "New", "Ctrl N"), ("open", "Open…", "Ctrl O"), ("revert", "Revert", ""),
             ("recover", "Recover", ""))
    ty = y + lh - pad - 34 * s
    for key, label, short in items:
        enabled = not (key == "revert" and not bpy.data.filepath)
        if hov == key and enabled:
            _rect(lx - 10 * s, ty - 10 * s, colw - 10 * s, 36 * s, _hex("#3A3F4A"), 8 * s)
        _text(lx, ty, label, 17 * s, (0.93, 0.93, 0.95, 1) if enabled else (0.45, 0.47, 0.52, 1))
        if short:
            _text(lx + colw - 90 * s, ty, short, 14 * s, (0.6, 0.62, 0.68, 1))
        hits.append((key, (lx - 10 * s, ty - 10 * s, colw - 10 * s, 36 * s)))
        ty -= 48 * s
    _rect(x + pad + colw, y + pad, 1, lh - 2 * pad, _hex("#33373F"))
    # right: the files you worked on, as cards with their thumbnail
    rx = x + pad + colw + 24 * s
    rw = x + w - pad - rx
    _text(rx, y + lh - pad - 16 * s, "Continue working", 14 * s, (0.63, 0.66, 0.72, 1))
    files = recent_files(6)
    cols = 3
    gap = 12 * s
    cw = (rw - gap * (cols - 1)) / cols
    ch = (lh - 2 * pad - 44 * s - gap) / 2
    for i, path in enumerate(files):
        cx = rx + (i % cols) * (cw + gap)
        cy = y + lh - pad - 34 * s - (i // cols + 1) * ch - (i // cols) * gap
        key = "recent:" + path
        on = hov == key
        _rect(cx - 1, cy - 1, cw + 2, ch + 2, _hex("#5FE3C0") if on else _hex("#3A3F4A"), 10 * s)
        _rect(cx, cy, cw, ch, _hex("#2A2E36") if on else _hex("#262A31"), 10 * s)
        th = ch - 44 * s
        tex = _thumb(path)
        if tex is not None:
            from gpu_extras.presets import draw_texture_2d
            tw = min(cw - 16 * s, th * 1.0)
            draw_texture_2d(tex, (cx + (cw - tw) / 2, cy + 38 * s), tw, th - 6 * s)
        else:
            _rect(cx + 8 * s, cy + 38 * s, cw - 16 * s, th - 6 * s, _hex("#1D2026"), 6 * s)
        name = bpy.path.basename(path)
        blf.size(0, 14 * s)
        while len(name) > 4 and blf.dimensions(0, name)[0] > cw - 20 * s:
            name = name[:-4] + "…"
        _text(cx + 10 * s, cy + 20 * s, name, 14 * s, (0.93, 0.93, 0.95, 1), bold=True)
        _text(cx + 10 * s, cy + 6 * s, _age(path), 12 * s, (0.6, 0.62, 0.68, 1))
        hits.append((key, (cx, cy, cw, ch)))
    if not files:
        _text(rx, y + lh / 2, "Nothing yet: your saved files will show here", 14 * s, (0.6, 0.62, 0.68, 1))
    mx2 = rx
    if hov == "more":
        _rect(mx2 - 8 * s, y + pad - 12 * s, 120 * s, 28 * s, _hex("#3A3F4A"), 8 * s)
    _text(x + w - pad - 200 * s, y + pad - 2 * s, "More files…", 14 * s, (0.37, 0.89, 0.75, 1))
    hits.append(("more", (x + w - pad - 210 * s, y + pad - 12 * s, 110 * s, 28 * s)))
    # footer: Show tips
    p = _prefs()
    tips = bool(p and p.show_tips)
    fx, fy = lx, y + pad - 4 * s
    _rect(fx, fy, 16 * s, 16 * s, _hex("#5FE3C0") if tips else _hex("#3A3F4A"), 4 * s)
    if tips:
        _rect(fx + 4 * s, fy + 4 * s, 8 * s, 8 * s, _hex("#0B1F1A"), 2 * s)
    _text(fx + 26 * s, fy + 2 * s, "Show tips", 14 * s, (0.8, 0.82, 0.86, 1))
    hits.append(("tips", (fx - 4 * s, fy - 6 * s, 120 * s, 28 * s)))
    _text(x + w - pad - 80 * s, fy + 2 * s, "Esc", 13 * s, (0.5, 0.52, 0.58, 1))
    _state["hits"] = hits
    _state["card"] = (x, y, w, bh + lh)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------- the modal
def _hit(mx, my):
    for key, (x, y, w, h) in _state["hits"]:
        if x <= mx <= x + w and y <= my <= y + h:
            return key
    return None


def _close():
    _state["open"] = False
    _state["hover"] = None
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            a.tag_redraw()


def _window():
    ctx = bpy.context
    return ctx.window or (ctx.window_manager.windows[0] if ctx.window_manager.windows else None)


def _do(action):
    """run a start-screen choice (after the card has closed)"""
    win = _window()
    if win is None:
        return None
    try:
        with bpy.context.temp_override(window=win):
            if action == "new":
                _open_template("blank")
            elif action == "open" or action == "more":
                bpy.ops.wm.open_mainfile('INVOKE_DEFAULT')
            elif action == "revert" and bpy.data.filepath:
                bpy.ops.wm.revert_mainfile()
            elif action == "recover":
                bpy.ops.wm.recover_last_session()
            elif action.startswith("recent:"):
                bpy.ops.wm.open_mainfile(filepath=action[7:])
            elif action.startswith("tpl:"):
                _open_template(action[4:])
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: start screen:", e)
    return None


def _open_template(key):
    try:
        from . import materials
        materials._new_file["pending"] = True           # (12-12) the new file gets the default materials
    except Exception:                                   # noqa: BLE001
        pass
    path = template_path(key)
    if os.path.exists(path):
        bpy.ops.wm.read_homefile(filepath=path, load_ui=False)     # a new untitled file from the template
    else:
        bpy.ops.wm.read_homefile(load_ui=False)


class BH_OT_start_screen(bpy.types.Operator):
    bl_idname = "bh.start_screen"
    bl_label = "Start Screen"
    bl_description = "The Blender Harmony start screen: new file, recent files, templates"

    def invoke(self, context, event):
        win = context.window
        area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height,
                   default=None) if win else None
        if area is None:
            self.report({'WARNING'}, "The start screen needs a 3D view in this window")
            return {'CANCELLED'}
        self._region = next(r for r in area.regions if r.type == 'WINDOW')
        _state.update(open=True, area=area.as_pointer(), hover=None, hits=[])
        self._area = area
        context.window_manager.modal_handler_add(self)
        area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if not _state["open"]:
            return {'CANCELLED'}
        r = self._region
        mx, my = event.mouse_x - r.x, event.mouse_y - r.y
        if event.type == 'MOUSEMOVE':
            h = _hit(mx, my)
            if h != _state["hover"]:
                _state["hover"] = h
                self._area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            _close()
            return {'FINISHED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            key = _hit(mx, my)
            if key == "tips":
                p = _prefs()
                if p is not None:
                    p.show_tips = not p.show_tips
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if key == "revert" and not bpy.data.filepath:
                return {'RUNNING_MODAL'}
            cx, cy, cw, chh = _state.get("card", (0, 0, 0, 0))
            inside = cx <= mx <= cx + cw and cy <= my <= cy + chh
            if key is None and inside:
                return {'RUNNING_MODAL'}
            _close()
            if key is not None:
                bpy.app.timers.register(lambda: _do(key), first_interval=0.05)
            return {'FINISHED'}
        if event.type in {'TIMER', 'TIMER_REPORT', 'TIMERREGION', 'WINDOW_DEACTIVATE', 'INBETWEEN_MOUSEMOVE'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}                 # the card is modal: nothing behind it reacts


def show():
    """open the start screen in the first window (from a timer)"""
    win = _window()
    if win is None or _state["open"]:
        return None
    area = max((a for a in win.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
    if area is None:
        return None
    region = next(r for r in area.regions if r.type == 'WINDOW')
    try:
        with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
            bpy.ops.bh.start_screen('INVOKE_DEFAULT')
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: start screen:", e)
    return None


def current_room_of(win):
    n = win.workspace.name if win and win.workspace else ""
    return {"Harmony Draw": 'DRAW', "Harmony Rig": 'RIG', "Harmony 3D": '3D'}.get(n)


_ready = {"draws": 0, "t": None, "h": None, "polls": 0}


def _count_draw():
    """(a 3D view was drawn) Blender's window is really up"""
    _ready["draws"] += 1
    if _ready["t"] is None:
        _ready["t"] = time.monotonic()


def _startup():
    """wait until the window has been drawn a few times (building the room right at startup sometimes crashed
    Blender inside workspace.duplicate), then open the Draw room"""
    if not bpy.app.background:
        ok = _ready["draws"] >= 3 and _ready["t"] is not None and time.monotonic() - _ready["t"] > 0.8
        if not ok and _ready["polls"] < 60:
            _ready["polls"] += 1
            return 0.25                                  # look again in a moment
        if _ready["h"] is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(_ready["h"], 'WINDOW')
            except (ValueError, RuntimeError):
                pass
            _ready["h"] = None
    return _startup_now()


def _startup_now():
    p = _prefs()
    from .shell import harmony_mode as _hm
    win0 = _window()
    if _hm() and not bpy.app.background and win0 is not None and current_room_of(win0) is None:
        try:
            with bpy.context.temp_override(window=win0):
                bpy.ops.bh.room(room='DRAW')            # harmony mode starts in the Draw room
        except Exception as e:                          # noqa: BLE001
            print("Blender Harmony: start room:", e)
        bpy.app.timers.register(_startup_screen, first_interval=1.2)
        return None
    return _startup_screen()


def _startup_screen():
    p = _prefs()
    from .shell import harmony_mode
    if (p is not None and p.show_start and harmony_mode() and not bpy.app.background
            and not bpy.data.filepath and not _state.get("shown")):
        _state["shown"] = True
        show()
    return None


@bpy.app.handlers.persistent
def _on_load(*_args):
    """a template remembers its room: open it once the file is in"""
    sc = bpy.context.scene
    room = sc.get(START_KEY) if sc else None
    try:
        from . import theme
        theme.recording(bool(getattr(sc, "bh_autokey", False)))
    except Exception:                           # noqa: BLE001
        pass
    from .shell import harmony_mode, current_room
    win0 = _window()
    if not room and harmony_mode() and win0 is not None and current_room_of(win0) is None:
        room = 'DRAW'                                   # harmony mode starts in the Draw room
    if room:
        if START_KEY in sc:
            del sc[START_KEY]

        def go():
            win = _window()
            if win is None:
                return None
            from .shell import harmony_mode
            if harmony_mode():
                with bpy.context.temp_override(window=win):
                    bpy.ops.bh.room(room=room)
            return None
        bpy.app.timers.register(go, first_interval=0.3)
    if not bpy.data.filepath:                           # a NEW file: the canvas starts straight (12-11: it was
        bpy.app.timers.register(_straighten_new, first_interval=0.9)   # turned, the startup view's roll)


def _straighten_new():
    try:
        from . import view2d
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type != 'VIEW_3D':
                    continue
                rv = area.spaces.active.region_3d
                if rv is None or rv.view_perspective != 'ORTHO':
                    continue                            # (the 3D room keeps its 3D view)
                reg = next((r for r in area.regions if r.type == 'WINDOW'), None)
                with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=reg):
                    view2d.fit_view(bpy.context, area, reg)
                area.tag_redraw()
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: straight new file:", e)
    return None


class BH_OT_tutorial(bpy.types.Operator):
    bl_idname = "bh.tutorial"
    bl_label = "Tutorial"
    bl_description = "Open the Blender Harmony tutorial (in your web browser, works offline)"

    page: bpy.props.StringProperty(default="tutorial", options={'SKIP_SAVE'})

    def execute(self, context):
        path = os.path.join(HERE, "docs", self.page, "index.html")
        if not os.path.exists(path):
            bpy.ops.wm.url_open(url=f"https://kupeart.github.io/BlenderHarmony/{self.page}/")
            return {'FINISHED'}
        import pathlib
        bpy.ops.wm.url_open(url=pathlib.Path(path).as_uri())
        return {'FINISHED'}


classes = (BH_OT_start_screen, BH_OT_tutorial)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
    bpy.app.handlers.load_post.append(_on_load)
    if not bpy.app.background and _ready["h"] is None:
        _ready["h"] = bpy.types.SpaceView3D.draw_handler_add(_count_draw, (), 'WINDOW', 'POST_PIXEL')
    bpy.app.timers.register(_startup, first_interval=1.0)


def unregister():
    _state["open"] = False
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        _state["handle"] = None
    _state["tex"] = None
    _state["thumbs"] = {}
    if _state.get("pcoll") is not None:
        from bpy.utils import previews as _pv
        _pv.remove(_state["pcoll"])
        _state["pcoll"] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
