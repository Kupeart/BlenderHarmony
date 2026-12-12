"""The Harmony theme: Blender's colours become the studio palette in harmony mode only.

Your own theme is saved first (add-on preferences, `saved_theme`) and comes back in blender mode or when the
add-on is turned off. Recording (REC) turns the top bar, the timeline header and the playhead red."""
import json
import bpy

STUDIO, PANEL, RAISED, LINE = "#0F1115", "#171A21", "#1F232C", "#2A2F3A"
TEXT, MUTED = "#ECEEF3", "#A3ABBA"
MINT, MINT_INK, AMBER, VIOLET, BLUE, RED = "#5FE3C0", "#0B1F1A", "#FFB84D", "#B48CFF", "#6FA8FF", "#FF5468"
REC_BAR = "#4A1620"


def rgb(h, a=None):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return c + [a] if a is not None else c


def _widget(name, inner, sel, text, text_sel, outline=LINE, item=None):
    out = {f"user_interface.{name}.inner": rgb(inner, 1.0), f"user_interface.{name}.inner_sel": rgb(sel, 1.0),
           f"user_interface.{name}.text": rgb(text), f"user_interface.{name}.text_sel": rgb(text_sel),
           f"user_interface.{name}.outline": rgb(outline, 1.0), f"user_interface.{name}.outline_sel": rgb(outline, 1.0)}
    if item is not None:
        out[f"user_interface.{name}.item"] = rgb(item, 1.0)
    return out


def palette():
    p = {}
    for w in ("wcol_regular", "wcol_tool", "wcol_toolbar_item", "wcol_toggle", "wcol_radio", "wcol_pie_menu"):
        p.update(_widget(w, RAISED, MINT, TEXT, MINT_INK))
    p.update(_widget("wcol_option", RAISED, MINT, TEXT, TEXT, item=MINT_INK))
    p.update(_widget("wcol_num", RAISED, LINE, TEXT, TEXT, item=MUTED))
    p.update(_widget("wcol_numslider", RAISED, LINE, TEXT, TEXT, item="#2F8A74"))
    p.update(_widget("wcol_text", STUDIO, "#0B0D11", TEXT, TEXT))
    p.update(_widget("wcol_box", PANEL, RAISED, TEXT, TEXT))
    p.update(_widget("wcol_menu", RAISED, MINT, TEXT, MINT_INK))
    p.update(_widget("wcol_pulldown", PANEL, MINT, TEXT, MINT_INK))
    p.update(_widget("wcol_menu_back", PANEL, MINT, "#C9CFDA", MINT_INK, outline="#2A2F3A"))
    p.update(_widget("wcol_menu_item", PANEL, MINT, TEXT, MINT_INK))
    p.update(_widget("wcol_list_item", PANEL, "#243A35", TEXT, TEXT))
    p.update(_widget("wcol_tab", "#13161C", PANEL, MUTED, TEXT, outline="#13161C"))
    p.update({
        "user_interface.panel_header": rgb(PANEL, 1.0), "user_interface.panel_back": rgb(PANEL, 1.0),
        "user_interface.panel_title": rgb(TEXT), "user_interface.panel_text": rgb(TEXT),
        "user_interface.panel_sub_back": [0, 0, 0, 0.18], "user_interface.panel_outline": [1, 1, 1, 0.04],
        "user_interface.panel_active": rgb(MINT, 1.0),
        "user_interface.icon_saturation": 1.0,          # (the user's toolbar icons in their real colours)
        "user_interface.icon_alpha": 1.0,
        "topbar.space.back": rgb(STUDIO), "topbar.space.header": rgb(STUDIO, 1.0),
        "statusbar.space.back": rgb(STUDIO), "statusbar.space.header": rgb(STUDIO, 1.0),
        "view_3d.space.gradients.high_gradient": rgb("#2A2F3A"), "view_3d.space.gradients.gradient": rgb("#22262E"),
        "view_3d.space.header": rgb("#13161C", 1.0), "view_3d.space.button": rgb(PANEL, 1.0),
        "view_3d.space.navigation_bar": rgb("#13161C", 1.0),
        "properties.space.back": rgb(PANEL), "properties.space.header": rgb("#13161C", 1.0),
        "outliner.space.back": rgb(PANEL), "outliner.space.header": rgb("#13161C", 1.0),
        "node_editor.space.back": rgb("#1C2028"), "node_editor.space.header": rgb("#13161C", 1.0),
        "dopesheet_editor.space.back": rgb("#13161C"), "dopesheet_editor.space.header": rgb("#13161C", 1.0),
        "dopesheet_editor.grid": rgb("#0F1115"), "dopesheet_editor.summary": rgb(MINT, 0.18),
        "regions.channels.back": rgb("#161920"), "regions.channels.text": rgb("#C9CFDA"),
        "regions.channels.text_selected": rgb(MINT),
        "common.anim.playhead": rgb(MINT),
        "common.anim.keyframe": rgb(AMBER), "common.anim.keyframe_selected": rgb("#FFFFFF"),
        "common.anim.keyframe_breakdown": rgb(BLUE), "common.anim.keyframe_breakdown_selected": rgb("#DDEBFF"),
        "common.anim.keyframe_extreme": rgb(VIOLET), "common.anim.keyframe_extreme_selected": rgb("#EBDDFF"),
        "common.anim.keyframe_jitter": rgb(MINT), "common.anim.keyframe_jitter_selected": rgb("#DFFBF3"),
        "common.anim.channels": rgb("#1F232C", 1.0), "common.anim.channels_sub": rgb("#191C23", 1.0),
        "common.anim.channel_group": rgb(MINT, 0.10), "common.anim.channel_group_active": rgb(MINT, 0.22),
        "common.anim.channel": rgb("#161920", 1.0), "common.anim.channel_selected": rgb(MINT, 0.18),
        "common.anim.long_key": rgb(AMBER, 0.18), "common.anim.long_key_selected": rgb(AMBER, 0.5),
    })
    return p


REC_KEYS = {"topbar.space.back": REC_BAR, "topbar.space.header": REC_BAR,
            "dopesheet_editor.space.header": REC_BAR, "common.anim.playhead": RED}


def _theme():
    return bpy.context.preferences.themes[0]


def _resolve(path):
    *parts, last = path.split(".")
    s = _theme()
    for p in parts:
        s = getattr(s, p)
    return s, last


def _get(path):
    s, k = _resolve(path)
    v = getattr(s, k)
    return v if isinstance(v, (int, float)) else list(v)


def _set(path, value):
    s, k = _resolve(path)
    cur = getattr(s, k)
    if isinstance(cur, (int, float)):                   # (a plain number: icon saturation, alpha)
        setattr(s, k, value)
    else:
        setattr(s, k, value[:len(cur)])


def _prefs():
    a = bpy.context.preferences.addons.get(__package__)
    return a.preferences if a else None


def is_applied():
    p = _prefs()
    return bool(p and p.saved_theme)


def apply(on):
    """on: save the user's colours (once) and paint the studio palette; off: give the user's colours back"""
    p = _prefs()
    if p is None:
        return
    if on:
        pal = palette()
        try:
            snap = json.loads(p.saved_theme) if p.saved_theme else {}
        except ValueError:
            snap = {}
        missing = [path for path in pal if path not in snap]
        if missing:                                     # (also settings added to the palette later)
            for path in missing:
                try:
                    snap[path] = _get(path)
                except Exception:                       # noqa: BLE001 - a path this Blender doesn't have
                    pass
            p.saved_theme = json.dumps(snap)
        for path, val in pal.items():
            try:
                _set(path, val)
            except Exception:                           # noqa: BLE001
                pass
        recording(bool(getattr(bpy.context.scene, "bh_autokey", False)))
    elif p.saved_theme:
        try:
            snap = json.loads(p.saved_theme)
        except ValueError:
            snap = {}
        for path, val in snap.items():
            try:
                _set(path, val)
            except Exception:                           # noqa: BLE001
                pass
        p.saved_theme = ""
    _redraw()


def recording(on):
    """REC: the top bar, the timeline header and the playhead turn red (harmony mode only)"""
    if not is_applied():
        return
    pal = palette()
    for path, hx in REC_KEYS.items():
        try:
            _set(path, rgb(hx, 1.0) if on else pal[path])
        except Exception:                               # noqa: BLE001
            pass
    _redraw()


def _redraw():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                a.tag_redraw()
    except Exception:                                   # noqa: BLE001
        pass
