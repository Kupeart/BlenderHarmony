"""Materials (the material overhaul, 2026-11-29).

A material is the whole look of what you draw, like a Moho style: its colours, line, fill, Type (Stroke / Fill /
Stroke + Fill), Size, Strength and brush Tip. Pick a material and draw.

The side panel, top to bottom:
  Materials list   every material of the FILE (shared by all characters), in folders; New, Duplicate, Delete,
                   Delete Unused, Delete All (leaves one "Default": black line, white fill)
  Editor           name, Type, Size, Strength, Tip (a small row + every tip in a popup), line + fill colours,
                   opacity, width, Solid / Gradient / Texture, folder, Make Unique

Unique materials:
  * a whole material can be made unique (a one-off): it keeps working but is hidden from the list
  * one setting (line width, line colour, line opacity, fill colour, fill opacity) can be made unique for a part:
    that part gets a hidden copy of the material that owns that setting and follows the shared material in all
    the others
"""
import json
import os
import uuid

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from . import core

ESSENTIALS = "brushes/essentials_brushes-gp_draw.blend/Brush/"
ESSENTIAL_BRUSHES = ("Pencil", "Pencil Soft", "Pen", "Ink Pen", "Ink Pen Rough", "Marker Bold", "Marker Chisel",
                     "Airbrush", "Tint")
_HERE = os.path.dirname(__file__)
BRUSH_DIRS = (os.path.join(_HERE, "resources", "brushes", "online"),
              os.path.expanduser("~/Projects/blender_harmony_assets/brushes"))
THUMB_DIRS = (os.path.join(_HERE, "resources", "brushes", "thumbs"),
              os.path.expanduser("~/Projects/blender_harmony_assets/brushes"))
# the stamp look a material takes from its tip's own material (everything else is the material's)
LOOK_PROPS = ("mode", "stroke_style", "stroke_image", "alignment_mode", "alignment_rotation", "pixel_size", "flip",
              "placement_mode", "placement_count", "placement_density", "placement_radius_spacing",
              "use_randomization", "random_size_factor", "random_rotation_factor", "random_strength_factor",
              "random_hue_factor", "random_saturation_factor", "random_value_factor", "random_noise_scale",
              "use_overlap_strokes")
TEX_DIRS = (os.path.join(os.path.dirname(__file__), "resources", "textures"),
            os.path.expanduser("~/Projects/blender_harmony_assets/textures"))
TEX_EXT = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".exr")
WIDTH_TAG = "Line Width · "                     # name prefix of the per-material line width modifiers

# custom properties on a material
ID_KEY = "bh_colour_id"         # its id (a unique copy points at it)
OF_KEY = "bh_variant_of"        # a unique copy: the id of the shared material it follows
TEX_KEY = "bh_variant_tex"      # (old files: a hidden brush variant)
LIB_KEY = "bh_lib"              # in the file's material list
UNIQUE_KEY = "bh_unique"        # a one-off: hidden from the list
OWN_KEY = "bh_own"              # a unique copy: the settings it owns (comma separated)
FOLDER_KEY = "bh_folder"
TIP_KEY = "bh_tip"
KIND_KEY = "bh_kind"
SIZE_KEY = "bh_size"
FILL_ICON = 'SHADING_SOLID'     # (12-12: SNAP_FACE looked like an unticked "Fill" checkbox)
SIZE_SCENE_KEY = "bh_size_scene"     # the size in metres, for a brush in Scene size units (12-11: pixels jumped)
STRENGTH_KEY = "bh_strength"
WIDTH_KEY = "bh_width"
DEFAULT_NAME = "Default"
DEFAULT_TIP = "Pen"

OWNABLE = (("line_width", "Line width"), ("line_colour", "Line colour"), ("line_opacity", "Line opacity"),
           ("fill_colour", "Fill colour"), ("fill_opacity", "Fill opacity"))
KINDS = (('STROKE', "Stroke", "Lines only"),
         ('FILL', "Fill", "Each brush stroke becomes a filled shape (no line)"),
         ('BOTH', "Stroke + Fill", "Each brush stroke becomes a filled shape with its line"))

_previews = {"col": None}
_guard = {"sync": False}

# what a unique copy takes from its shared material (colours are done one channel at a time, see sync_child)
COPY_PROPS = ("show_stroke", "show_fill", "fill_style", "fill_image", "gradient_type",
              "mix_color", "mix_factor", "texture_angle", "texture_scale", "texture_offset",
              "texture_clamp", "use_stroke_holdout", "use_fill_holdout", "mix_stroke_factor",
              "hide", "lock")



# ---------------------------------------------------------------- textures
def texture_files():
    out = []
    for d in TEX_DIRS:
        if os.path.isdir(d):
            out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(TEX_EXT)]
    return out


def texture_name(path):
    return os.path.splitext(os.path.basename(path))[0].replace("_", " ").title() if path else "None"


def texture_icon(path):
    col = _previews["col"]
    if col is None:
        return 0
    if path not in col:
        try:
            col.load(path, path, 'IMAGE')
        except Exception:                       # noqa: BLE001 - an unreadable file: no thumbnail
            return 0
    return col[path].icon_id


def _image(path):
    if path and os.path.exists(path):
        return bpy.data.images.load(path, check_existing=True)
    return None


def _same_file(img, path):
    return img is not None and path and os.path.normpath(bpy.path.abspath(img.filepath)) == os.path.normpath(path)


# ---------------------------------------------------------------- brushes: catalogue, thumbnails, look
_catalogue = {"list": None}


def brush_catalogue():
    """[(name, source)] source = 'ESSENTIALS' or the path of a .blend holding that brush"""
    if _catalogue["list"] is None:
        out = [(n, "ESSENTIALS") for n in ESSENTIAL_BRUSHES]
        seen = set(ESSENTIAL_BRUSHES)
        for d in BRUSH_DIRS:
            if not os.path.isdir(d):
                continue
            for root, _dirs, files in os.walk(d):
                for f in sorted(files):
                    if f.lower().endswith(".blend"):
                        n = os.path.splitext(f)[0].replace("_", " ")
                        if n not in seen:
                            seen.add(n)
                            out.append((n, os.path.join(root, f)))
        _catalogue["list"] = out
    return _catalogue["list"]


def brush_icon(name):
    col = _previews["col"]
    if col is None:
        return 0
    key = "brush:" + name
    if key not in col:
        stem = name.replace(" ", "_")
        path = next((os.path.join(d, stem + e) for d in THUMB_DIRS for e in (".png", ".jpg", ".webp")
                     if os.path.exists(os.path.join(d, stem + e))), None)
        if path is None:
            return 0
        try:
            col.load(key, path, 'IMAGE')
        except Exception:                       # noqa: BLE001 - an unreadable thumbnail
            return 0
    return col[key].icon_id


def _look_map(scene):
    try:
        return json.loads(scene.get("bh_brush_look", "{}"))
    except ValueError:
        return {}


def brush_look(context):
    """the material that holds the active brush's stamp look (None for a plain brush).
    The first time a brush is seen its pinned material is remembered and un-pinned, so the brush draws with the
    character's colour slots (= the swatch, or its variant) and takes the colour from the material."""
    try:
        b = context.tool_settings.gpencil_paint.brush
    except AttributeError:
        return None
    return _look_of_brush(context.scene, b)


def _look_of_brush(sc, b):
    if b is None or b.gpencil_settings is None:
        return None
    g = b.gpencil_settings
    m = _look_map(sc)
    if g.use_material_pin and g.material is not None and g.material.grease_pencil is not None:
        m[b.name] = g.material.name
        sc["bh_brush_look"] = json.dumps(m)
        try:
            g.use_material_pin = False
            g.brush_draw_mode = 'MATERIAL'
        except (AttributeError, TypeError, ValueError):
            pass
    name = m.get(b.name)
    look = bpy.data.materials.get(name) if name else None
    if look is None and g.material is not None and name and g.material.name == name:
        look = g.material
    if look is None or look.grease_pencil is None:
        return None
    gl = look.grease_pencil
    if gl.mode == 'LINE' and gl.stroke_style == 'SOLID':
        return None                             # nothing special about its lines
    return look


def contour_brush(scene):
    """the brush of the shapes' outlines in Shape mode ('' = a plain line)"""
    return scene.get("bh_contour_brush", "")


def _essentials_file():
    return os.path.join(bpy.utils.system_resource('DATAFILES'), "assets", "brushes",
                        "essentials_brushes-gp_draw.blend")


def look_by_name(context, name):
    """the stamp-look material of a catalogue brush, without making it the drawing brush"""
    src = dict(brush_catalogue()).get(name) if name else None
    if src is None:
        return None
    b = next((x for x in bpy.data.brushes if x.get("bh_source") == name or
              (src == "ESSENTIALS" and x.name == name)), None)
    if b is None:
        b = _local_brush(name, _essentials_file() if src == "ESSENTIALS" else src)
    return _look_of_brush(context.scene, b)


def active_brush_name(context):
    try:
        b = context.tool_settings.gpencil_paint.brush
        return b.name if b else ""
    except AttributeError:
        return ""



def activate_brush(context, name):
    """switch the drawing brush to `name` (Essentials, or appended from its .blend). Blender then picks its own
    brush tool (our Pencil): on the Brush (B) you stay on the Brush (round 2, user)"""
    try:
        from .tools2d import _active_tool, PLAIN
        was = _active_tool(context, 'PAINT_GREASE_PENCIL')
    except Exception:                                   # noqa: BLE001
        was, PLAIN = None, None
    try:
        _activate_brush(context, name)
    finally:
        if was is not None and was == PLAIN and _active_tool(context, 'PAINT_GREASE_PENCIL') != PLAIN:
            try:
                bpy.ops.wm.tool_set_by_id(name=PLAIN)
            except Exception as e:                      # noqa: BLE001
                print("Blender Harmony: back to the Brush:", e)


def _activate_brush(context, name):
    src = dict(brush_catalogue()).get(name)
    if src is None:
        raise RuntimeError(f"no brush named '{name}'")
    if src == "ESSENTIALS":
        bpy.ops.brush.asset_activate(asset_library_type='ESSENTIALS', asset_library_identifier="",
                                     relative_asset_identifier=ESSENTIALS + name)
        return
    local = _local_brush(name, src)
    bpy.ops.brush.asset_activate(asset_library_type='LOCAL', asset_library_identifier="",
                                 relative_asset_identifier="Brush/" + local.name)


def _local_brush(name, src):
    """the brush `name` appended into this file from `src` (once)"""
    local = next((b for b in bpy.data.brushes if b.library is None and b.get("bh_source") == name), None)
    if local is None:
        with bpy.data.libraries.load(src) as (f, t):
            t.brushes = [n for n in f.brushes if n == name] or f.brushes[:1]
        if not t.brushes or t.brushes[0] is None:
            raise RuntimeError(f"'{os.path.basename(src)}' has no brush")
        local = t.brushes[0]
        local["bh_source"] = name
        if local.asset_data is None:
            local.asset_mark()
        try:
            bpy.ops.asset.library_refresh()     # the in-file asset list is cached: make it see the new brush
        except (RuntimeError, AttributeError):
            pass
    return local


def brush_label(context):
    """the catalogue name of the active brush"""
    try:
        b = context.tool_settings.gpencil_paint.brush
    except AttributeError:
        return ""
    return (b.get("bh_source") or b.name) if b else ""


# ---------------------------------------------------------------- what is a material of the list
def is_internal(m):
    """the add-on's own looks (mask areas, the deformer...): never in the list"""
    return m is None or m.grease_pencil is None or m.name.startswith("BH ")


def is_child(m):
    """a unique copy of a shared material (owns some settings, follows the rest)"""
    return m is not None and bool(m.get(OF_KEY)) and not m.get(TEX_KEY)


def is_variant(m):
    """(old files) a hidden brush variant, converted on load"""
    return m is not None and bool(m.get(OF_KEY)) and bool(m.get(TEX_KEY))


def is_unique(m):
    """a unique copy: hidden, never in the list (it is found with the Eyedropper / by its shapes)"""
    return is_child(m)


def colour_id(m):
    if not m.get(ID_KEY):
        m[ID_KEY] = uuid.uuid4().hex[:12]
    return m[ID_KEY]


def gp_objects():
    return [o for o in bpy.data.objects if o.type == 'GREASEPENCIL']


def _in_slots():
    return {s.material for o in gp_objects() for s in o.material_slots if s.material is not None}


def file_materials(show_unique=False, current=None):
    """the materials of the list: every material of the file (shared by all characters)"""
    used = _in_slots()
    out = []
    for m in bpy.data.materials:
        if is_internal(m) or is_variant(m):
            continue
        if not (m.get(LIB_KEY) or m in used):
            continue                            # (e.g. a brush's own look material)
        if is_child(m):
            continue                            # (unique copies never show as materials of their own)
        if m.get("bh_none"):
            continue                            # (None's tip looks: None shows once)
        out.append(m)
    out.sort(key=lambda m: (m.get("bh_order", 10 ** 6), m.session_uid))   # (your order; a rename never moves it)
    return out


def fix_invisible_colours(ob):
    """materials made with Blender's default (no line, no fill) show nothing: give them their line"""
    if ob is None or ob.type != 'GREASEPENCIL':
        return
    for m in ob.data.materials:
        g = m.grease_pencil if m is not None else None
        if g is not None and not g.show_stroke and not g.show_fill and not is_internal(m):
            g.show_stroke = True


def colours(ob):
    """[(slot index, material)] the character's own materials (no add-on internals)"""
    return [(i, s.material) for i, s in enumerate(ob.material_slots)
            if s.material is not None and not is_internal(s.material) and not is_variant(s.material)]


def current_colour(ob):
    """the material drawn with"""
    return ob.active_material if ob is not None else None


def parent_of(m):
    if not is_child(m):
        return None
    cid = m.get(OF_KEY)
    return next((x for x in bpy.data.materials if x.get(ID_KEY) == cid and x != m), None)


def children_of(m):
    cid = m.get(ID_KEY)
    if not cid:
        return []
    return [x for x in bpy.data.materials if x.get(OF_KEY) == cid and not x.get(TEX_KEY)]


def owned(m):
    return {s for s in (m.get(OWN_KEY, "") or "").split(",") if s}


def kind_of(m):
    if m is None or m.grease_pencil is None:
        return 'STROKE'
    k = m.get(KIND_KEY)
    fill = m.grease_pencil.show_fill
    if k in ('FILL', 'BOTH') and not fill:              # (12-11) the Fill checkbox was turned off: the tab follows it
        return 'STROKE'
    if k == 'STROKE' and fill:                          # ..or on
        return 'BOTH'
    if k in ('STROKE', 'FILL', 'BOTH'):
        return k
    return 'BOTH' if fill else 'STROKE'


def slot_of(ob, m, add=True):
    """the character's slot of material m (added if needed)"""
    for i, s in enumerate(ob.material_slots):
        if s.material == m:
            return i
    if not add:
        return -1
    ob.data.materials.append(m)
    apply_width(m)
    return len(ob.data.materials) - 1


def set_current(ob, m):
    i = slot_of(ob, m)
    if ob.active_material_index != i:
        ob.active_material_index = i
    return i


# ---------------------------------------------------------------- folders (kept on the scene, materials hold a name)
def _json(sc, key, default):
    try:
        return json.loads(sc.get(key, "") or default)
    except ValueError:
        return json.loads(default)


def folders(sc):
    names = set(_json(sc, "bh_mat_folders", "[]"))
    names |= {m.get(FOLDER_KEY) for m in bpy.data.materials if m.get(FOLDER_KEY)}
    return sorted(n for n in names if n)


def folder_closed(sc, name):
    return name in _json(sc, "bh_mat_folds", "[]")


# ---------------------------------------------------------------- a unique copy follows its shared material
def _mix(own_rgb, own_a, mine, theirs):
    rgb = mine[:3] if own_rgb else theirs[:3]
    a = mine[3] if own_a else theirs[3]
    return (rgb[0], rgb[1], rgb[2], a)


def sync_child(parent, child):
    gp, gc = parent.grease_pencil, child.grease_pencil
    if gp is None or gc is None:
        return
    own = owned(child)
    for p in COPY_PROPS + LOOK_PROPS:
        try:
            v = getattr(gp, p)
            if getattr(gc, p) != v:
                setattr(gc, p, v)
        except (AttributeError, TypeError, ValueError):
            pass
    c = _mix("line_colour" in own, "line_opacity" in own, tuple(gc.color), tuple(gp.color))
    if tuple(gc.color) != c:
        gc.color = c
    c = _mix("fill_colour" in own, "fill_opacity" in own, tuple(gc.fill_color), tuple(gp.fill_color))
    if tuple(gc.fill_color) != c:
        gc.fill_color = c
    for k in (KIND_KEY, TIP_KEY, SIZE_KEY, SIZE_SCENE_KEY, STRENGTH_KEY):
        if k in parent and child.get(k) != parent[k]:
            child[k] = parent[k]
    if "line_width" not in own:
        if child.pass_index != parent.pass_index:
            child.pass_index = parent.pass_index
        if gc.pass_index != gp.pass_index:
            gc.pass_index = gp.pass_index


def sync_children(m):
    for c in children_of(m):
        sync_child(m, c)


# ---------------------------------------------------------------- the line width (a Thickness modifier per pass)
def width_owner(m):
    """the material whose width m uses (a unique copy that doesn't own the width uses its shared material's)"""
    p = parent_of(m)
    if p is not None and "line_width" not in owned(m):
        return p
    return m


def _sharers(owner):
    return [owner] + [c for c in children_of(owner) if "line_width" not in owned(c)]


def _pass_of(owner):
    """a pass number of its own for the material (its non-owning unique copies share it)"""
    share = set(_sharers(owner))
    taken = {x.pass_index for x in bpy.data.materials if x not in share and x.grease_pencil is not None}
    if owner.pass_index == 0 or owner.pass_index in taken:
        owner.pass_index = next(k for k in range(1, 100000) if k not in taken)
    for x in share:                     # (the Thickness modifier filters on the GREASE PENCIL pass number)
        if x.pass_index != owner.pass_index:
            x.pass_index = owner.pass_index
        if x.grease_pencil is not None and x.grease_pencil.pass_index != owner.pass_index:
            x.grease_pencil.pass_index = owner.pass_index
    return owner.pass_index


def width_modifier(ob, mat, create=False):
    """the character's line-width modifier for this material"""
    if ob is None or mat is None:
        return None
    owner = width_owner(mat)
    for md in ob.modifiers:                     # (modifiers can't hold custom tags: known by their name)
        if md.type == 'GREASE_PENCIL_THICKNESS' and md.name.startswith(WIDTH_TAG) and \
                md.use_material_pass_filter and owner.pass_index and md.material_pass_filter == owner.pass_index:
            return md
    if not create:
        return None
    md = ob.modifiers.new(f"{WIDTH_TAG}{owner.name}", 'GREASE_PENCIL_THICKNESS')
    md.use_material_pass_filter = True
    md.material_pass_filter = _pass_of(owner)
    md.thickness_factor = 1.0
    md.show_expanded = False
    return md


def width_of(m):
    owner = width_owner(m)
    if WIDTH_KEY in owner:
        return float(owner[WIDTH_KEY])
    for o in gp_objects():                      # (older files: only the modifier knows)
        if any(s.material in _sharers(owner) for s in o.material_slots):
            md = width_modifier(o, owner)
            if md is not None:
                return md.thickness_factor
    return 1.0


def apply_width(m):
    """every character drawing with the material gets its width (a modifier; none at 1)"""
    if m is None or m.grease_pencil is None or is_internal(m):
        return
    owner = width_owner(m)
    v = float(owner.get(WIDTH_KEY, 1.0))
    group = set(_sharers(owner))
    if abs(v - 1.0) > 1e-4:
        _pass_of(owner)
    for o in gp_objects():
        has = any(s.material in group for s in o.material_slots)
        md = width_modifier(o, owner)
        if has and abs(v - 1.0) > 1e-4:
            md = md or width_modifier(o, owner, create=True)
            if abs(md.thickness_factor - v) > 1e-6:
                md.thickness_factor = v
        elif md is not None:
            o.modifiers.remove(md)


# ---------------------------------------------------------------- the tip (the stamp look of the lines)
_plain = {"look": None}


def _plain_look():
    """the look of a plain line: Blender's defaults for a new material"""
    if _plain["look"] is None:
        tmp = bpy.data.materials.new("BH tmp look")
        bpy.data.materials.create_gpencil_data(tmp)
        g = tmp.grease_pencil
        out = {}
        for p in LOOK_PROPS:
            try:
                out[p] = getattr(g, p)
            except AttributeError:
                pass
        out["stroke_image"] = None
        bpy.data.materials.remove(tmp)
        _plain["look"] = out
    return _plain["look"]


def tip_of(m):
    return (m.get(TIP_KEY) or "") if m is not None else ""


def apply_tip(context, m, name):
    """material m draws its lines with the stamp look of tip `name` (a plain tip = plain lines)"""
    g = m.grease_pencil
    look = look_by_name(context, name) if name else None
    if look is not None:
        gl = look.grease_pencil
        for p in LOOK_PROPS:
            try:
                setattr(g, p, getattr(gl, p))
            except (AttributeError, TypeError, ValueError):
                pass
        g.mix_stroke_factor = 1.0               # the material's colour always shows through the stamp
    else:
        for p, v in _plain_look().items():
            try:
                setattr(g, p, v)
            except (AttributeError, TypeError, ValueError):
                pass
    m[TIP_KEY] = name
    sync_children(m)


def recent_tips(sc):
    return [n for n in _json(sc, "bh_recent_tips", "[]") if n in dict(brush_catalogue())]


def _remember_tip(sc, name):
    r = [n for n in recent_tips(sc) if n != name]
    sc["bh_recent_tips"] = json.dumps(([name] + r)[:6])


# ---------------------------------------------------------------- the brush follows the material
_follow = {"mat": None, "size": None, "strength": None}


def _size_owner(context):
    try:
        ts = context.tool_settings
        br = ts.gpencil_paint.brush
    except AttributeError:
        return None, None
    if br is None:
        return None, None
    ups = getattr(ts.gpencil_paint, "unified_paint_settings", None) or getattr(ts, "unified_paint_settings", None)
    sz = ups if (ups is not None and getattr(ups, "use_unified_size", False)) else br
    st = ups if (ups is not None and getattr(ups, "use_unified_strength", False)) else br
    return sz, st


def _scene_units(sz):
    return getattr(sz, "use_locked_size", "VIEW") == 'SCENE'


def _brush_values(context):
    """(size, strength); the size is pixels (int) for a View-unit brush, metres (float) for a Scene-unit one"""
    sz, st = _size_owner(context)
    if sz is None:
        return None, None
    if _scene_units(sz):
        return round(float(sz.unprojected_size), 6), float(st.strength)
    return int(sz.size), float(st.strength)


def _store_size(m, size):
    if isinstance(size, float):
        m[SIZE_SCENE_KEY] = size
    else:
        m[SIZE_KEY] = int(size)


def _has_size(m):
    return SIZE_KEY in m or SIZE_SCENE_KEY in m


def _push_size(sz, m):
    """the brush takes the material's size in the brush's own units (never a pixel size read as metres)"""
    if _scene_units(sz):
        if SIZE_SCENE_KEY in m and abs(sz.unprojected_size - float(m[SIZE_SCENE_KEY])) > 1e-7:
            sz.unprojected_size = float(m[SIZE_SCENE_KEY])
    elif SIZE_KEY in m and int(sz.size) != int(m[SIZE_KEY]):
        sz.size = int(m[SIZE_KEY])


# Blender's own corrections of a drawn line, besides Active Smooth: off - the add-on's Smooth is the only one, so
# Smooth 0 draws EXACTLY the line you drew (user 12-05: "without smoothing it still smooths a bit")
_NO_CORRECTION = (("use_settings_postprocess", False), ("pen_smooth_factor", 0.0), ("pen_smooth_steps", 0),
                  ("pen_subdivision_steps", 0), ("simplify_factor", 0.0), ("simplify_pixel_threshold", 0.0),
                  ("use_settings_stabilizer", False))


_smooth_pushed = {}                                    # brush name -> the Active Smooth we last set


def push_smooth(context):
    """the drawing brush's Active Smooth = the add-on's Smooth (0 when switched off); Blender's other line
    corrections stay off. (Called on every watcher tick: a brush picked later gets it too.)"""
    sc = context.scene
    try:
        br = context.tool_settings.gpencil_paint.brush
    except AttributeError:
        return
    if br is None or getattr(br, "gpencil_settings", None) is None:
        return
    g = br.gpencil_settings
    try:
        cur = float(g.active_smooth_factor)
    except (AttributeError, TypeError):
        cur = None
    last = _smooth_pushed.get(br.name)
    if cur is not None and last is not None and abs(cur - last) > 1e-6:
        # changed on Blender's own slider (Advanced popover): the add-on's Smooth follows (two-way, user 12-11)
        _smooth_pushed[br.name] = cur
        if cur <= 1e-6:
            if sc.bh_smooth_on:
                sc.bh_smooth_on = False
        else:
            if abs(sc.bh_smooth - cur) > 1e-6:
                sc.bh_smooth = cur
            if not sc.bh_smooth_on:
                sc.bh_smooth_on = True
    want = float(sc.bh_smooth) if sc.bh_smooth_on else 0.0
    try:
        if abs(g.active_smooth_factor - want) > 1e-6:
            g.active_smooth_factor = want
        _smooth_pushed[br.name] = float(g.active_smooth_factor)
    except (AttributeError, TypeError):
        pass
    for name, v in _NO_CORRECTION:
        try:
            if hasattr(g, name) and getattr(g, name) != v:
                setattr(g, name, v)
        except (AttributeError, TypeError, ValueError):
            pass
    try:
        if getattr(br, "use_smooth_stroke", False):
            br.use_smooth_stroke = False
    except (AttributeError, TypeError):
        pass


def _smooth_update(self, context):
    push_smooth(context)


def push_to_brush(context, m):
    """the drawing brush takes the material's size and strength"""
    sz, st = _size_owner(context)
    if sz is None or m is None:
        return
    _push_size(sz, m)
    if STRENGTH_KEY in m and abs(st.strength - float(m[STRENGTH_KEY])) > 1e-6:
        st.strength = float(m[STRENGTH_KEY])
    push_smooth(context)
    v, _st = _brush_values(context)
    _follow.update(mat=m.name, size=v, strength=float(st.strength))


def load_brush(context, m):
    """Draw mode: the brush becomes the material's tip with its size and strength"""
    if m is None or context.mode != 'PAINT_GREASE_PENCIL':
        return
    try:
        from . import localcol
        ob = _char(context)
        if ob is not None:
            localcol.sync_brush(context, ob)            # (None: the brush draws in its colour right away)
    except Exception as e:                              # noqa: BLE001
        print("Blender Harmony: None brush:", e)
    tip = tip_of(m)
    if tip and brush_label(context) != tip:
        try:
            activate_brush(context, tip)
            brush_look(context)                 # (un-pins the brush's own material: it draws with ours)
        except Exception as e:                  # noqa: BLE001 - a missing brush file: keep the brush
            print("Blender Harmony: tip:", e)
    push_to_brush(context, m)


def ensure_tip(context, ob):
    """the drawing brush is the current material's tip (a brush picked elsewhere made strokes lose their look);
    a material without a tip yet keeps the brush in use as its tip"""
    m = ob.active_material
    if m is None or is_internal(m):
        return
    from . import localcol
    if localcol.is_none(m) and not m.get(localcol.NONE_KEY):
        return                                          # (plain None: no tip of its own, any brush draws)
    try:
        from .tools2d import _active_tool
        if _active_tool(context, 'PAINT_GREASE_PENCIL') not in ("builtin.brush", "bh.plain_brush"):
            return
    except Exception:                                   # noqa: BLE001
        return
    base = parent_of(m) or m
    tip = tip_of(base)
    cur = brush_label(context)
    if not tip:
        if cur and not localcol.is_none(base):
            apply_tip(context, base, cur)               # (name AND look: the label never lies about the line)
        return
    if cur != tip:
        load_brush(context, m)


def follow_brush(context, win=None):
    """(timer) the material remembers size / strength changed on the brush (F key...) and a material picked
    any other way (eyedropper, another part) gives the brush its size"""
    if context.mode != 'PAINT_GREASE_PENCIL':
        _follow["mat"] = None
        return
    ob = context.active_object
    m = ob.active_material if ob is not None and ob.type == 'GREASEPENCIL' else None
    if m is None or is_internal(m):
        return
    try:
        from .tools2d import _active_tool
        if _active_tool(context, 'PAINT_GREASE_PENCIL', win) not in ("builtin.brush", "bh.plain_brush"):
            _follow["mat"] = None
            return
    except Exception:                           # noqa: BLE001
        return
    size, strength = _brush_values(context)
    if size is None:
        return
    scene = isinstance(size, float)
    if _follow["mat"] != m.name:
        if (SIZE_SCENE_KEY if scene else SIZE_KEY) in m:
            push_to_brush(context, m)
        else:                                   # a new material (or new units): it keeps the CURRENT size
            _store_size(m, size)
            if STRENGTH_KEY not in m:
                m[STRENGTH_KEY] = strength
            _follow.update(mat=m.name, size=size, strength=strength)
        return
    if size != _follow["size"] or abs(strength - (_follow["strength"] or 0)) > 1e-6:
        _store_size(m, size)
        m[STRENGTH_KEY] = strength
        _follow.update(size=size, strength=strength)
        sync_children(m)


def update_drawing_colour(context):
    """(mode switches) the brush follows the current material"""
    ob = core.get_character(context)
    m = current_colour(ob)
    if m is None:
        return
    load_brush(context, m)


# ---------------------------------------------------------------- material settings shown as plain sliders
def _line_opacity_get(self):
    return self.grease_pencil.color[3] if self.grease_pencil else 1.0


def _line_opacity_set(self, v):
    if self.grease_pencil:
        c = list(self.grease_pencil.color); c[3] = v; self.grease_pencil.color = c


def _fill_opacity_get(self):
    return self.grease_pencil.fill_color[3] if self.grease_pencil else 1.0


def _fill_opacity_set(self, v):
    if self.grease_pencil:
        c = list(self.grease_pencil.fill_color); c[3] = v; self.grease_pencil.fill_color = c


def _width_get(self):
    return width_of(self)


def _width_set(self, v):
    width_owner(self)[WIDTH_KEY] = float(v)
    apply_width(self)


def _kind_get(self):
    return ('STROKE', 'FILL', 'BOTH').index(kind_of(self))


def _kind_set(self, v):
    k = ('STROKE', 'FILL', 'BOTH')[v]
    from . import localcol
    group = [self]
    if localcol.is_none(self):                  # None: every tip's look follows (they share None's settings)
        group = [m for m in bpy.data.materials if localcol.is_none(m)]
    for m in group:
        m[KIND_KEY] = k
        g = m.grease_pencil
        if g is not None:
            g.show_stroke = True                # (Fill: the line shows while drawing, the shape hides it)
            g.show_fill = k != 'STROKE'
    sync_children(self)


def _size_get(self):
    if SIZE_KEY in self:
        return int(self[SIZE_KEY])
    sz, _st = _size_owner(bpy.context)
    return int(sz.size) if sz is not None else 20


def _size_set(self, v):
    self[SIZE_KEY] = int(v)
    sync_children(self)
    ctx = bpy.context
    ob = core.get_character(ctx)
    if ctx.mode == 'PAINT_GREASE_PENCIL' and ob is not None and ob.active_material == self:
        push_to_brush(ctx, self)


def _strength_get(self):
    if STRENGTH_KEY in self:
        return float(self[STRENGTH_KEY])
    _v, s = _brush_values(bpy.context)
    return 1.0 if s is None else s


def _strength_set(self, v):
    self[STRENGTH_KEY] = float(v)
    sync_children(self)
    ctx = bpy.context
    ob = core.get_character(ctx)
    if ctx.mode == 'PAINT_GREASE_PENCIL' and ob is not None and ob.active_material == self:
        push_to_brush(ctx, self)


def _unique_get(self):
    return is_unique(self)


ALL_OWN = "fill_colour,fill_opacity,line_colour,line_opacity,line_width"


def _unique_set(self, v):
    """(read only: un-ticking removed the material from inside its own checkbox and Blender then read the
    deleted material - crash. The panel uses bh.material_unique instead)"""
    return


class BH_OT_material_unique(bpy.types.Operator):
    bl_idname = "bh.material_unique"
    bl_label = "Make Unique"
    bl_description = ("On: the selected shapes (or what you draw next) get a hidden copy of this material, "
                      "every colour setting its own. Off: back to the shared material")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = core.get_character(context)
        m = current_colour(ob) if ob is not None else None
        if m is None or is_internal(m):
            return {'CANCELLED'}
        if is_child(m):
            if context.mode == 'EDIT_GREASE_PENCIL':
                p = unmake_unique_selected(context, ob, m)    # only the selected shapes (others stay unique)
            else:
                p = parent_of(m)                               # nothing selected: just draw with the shared
                if p is not None:                              # one again (unique shapes stay unique)
                    if not used_anywhere(m):                   # (a copy nothing uses: it goes)
                        replace_everywhere(m, p)
                        bpy.data.materials.remove(m)
                    set_current(ob, p)
            if p is not None:
                load_brush(context, p)
                self.report({'INFO'}, f"Back to '{p.name}'")
        else:
            make_child(context, ob, m, ALL_OWN)
        for a in context.screen.areas if context.screen else ():
            a.tag_redraw()
        return {'FINISHED'}


_fold_items = {"items": []}


def _folder_items(self, context):
    sc = context.scene if context else bpy.context.scene
    _fold_items["items"] = [("__none__", "No folder", "Not in a folder", 'BLANK1', 0)] + \
        [(n, n, f"In the folder '{n}'", 'FILE_FOLDER', i + 1) for i, n in enumerate(folders(sc))]
    return _fold_items["items"]


def _folder_get(self):
    name = self.get(FOLDER_KEY, "")
    items = _fold_items["items"] or _folder_items(self, bpy.context)
    return next((it[4] for it in items if it[0] == name), 0)


def _folder_set(self, v):
    items = _fold_items["items"] or _folder_items(self, bpy.context)
    name = next((it[0] for it in items if it[4] == v), "__none__")
    if name == "__none__":
        if FOLDER_KEY in self:
            del self[FOLDER_KEY]
    else:
        self[FOLDER_KEY] = name


# ---------------------------------------------------------------- fill texture
def set_texture(mat, path, target='FILL'):
    """a texture (path) or a plain colour ('NONE' / '') on the fills (or, for tests, the lines) of a material"""
    g = mat.grease_pencil
    img = _image(path) if path and path != 'NONE' else None
    if target == 'LINE':
        g.stroke_style = 'TEXTURE' if img else 'SOLID'
        if img:
            g.stroke_image = img
            g.show_stroke = True
    else:
        if img:
            g.fill_style = 'TEXTURE'
            g.fill_image = img
            g.show_fill = True
        elif g.fill_style == 'TEXTURE':
            g.fill_style = 'SOLID'


# ---------------------------------------------------------------- strokes and slots
def _material_index_arrays(ob):
    """(drawing, material_index array) for every drawing of the character"""
    import numpy as np
    out = []
    for L in ob.data.layers:
        for f in L.frames:
            d = f.drawing
            n = len(d.strokes)
            if n == 0:
                continue
            a = d.attributes.get("material_index")
            arr = np.zeros(n, np.int32)
            if a is not None:
                a.data.foreach_get("value", arr)
            out.append((d, arr))
    return out


def _write_index(d, arr):
    import numpy as np
    a = d.attributes.get("material_index") or d.attributes.new("material_index", 'INT', 'CURVE')
    a.data.foreach_set("value", np.ascontiguousarray(arr, np.int32))


def material_in_use(ob, index):
    """(one character) does any drawing use this slot?"""
    return any((arr == index).any() for _d, arr in _material_index_arrays(ob))


def used_anywhere(m):
    for o in gp_objects():
        i = slot_of(o, m, add=False)
        if i >= 0 and material_in_use(o, i):
            return True
    return False


def _remove_slot(ob, index, replace=-1):
    """remove one slot; drawings using it get slot `replace` (an index before the removal).
    Blender itself shifts the higher material numbers down."""
    for d, arr in _material_index_arrays(ob):
        new = arr.copy()
        if replace >= 0:
            new[arr == index] = replace
        if (new != arr).any():
            _write_index(d, new)
    ob.data.materials.pop(index=index)


def replace_everywhere(m, rep):
    """every character: strokes drawn with m get rep (added where needed), m leaves the slots"""
    for o in gp_objects():
        i = slot_of(o, m, add=False)
        if i < 0:
            continue
        r = -1
        if rep is not None and material_in_use(o, i):
            r = slot_of(o, rep)
        md = width_modifier(o, m) if width_owner(m) == m else None
        _remove_slot(o, i, r)
        if md is not None and not any(s.material in _sharers(m) for s in o.material_slots):
            o.modifiers.remove(md)
        o.active_material_index = max(0, min(o.active_material_index, len(o.data.materials) - 1))
        o.data.update_tag()


def delete_material(m, rep=None):
    """remove a material from the file; its strokes get `rep`. Its unique copies become materials of their own."""
    for c in children_of(m):
        for k in (OF_KEY, OWN_KEY, UNIQUE_KEY):
            if k in c:
                del c[k]
        c[LIB_KEY] = True
    replace_everywhere(m, rep)
    bpy.data.materials.remove(m)


def ensure_default():
    m = next((x for x in bpy.data.materials if x.get(LIB_KEY) and x.name == DEFAULT_NAME
              and x.grease_pencil is not None), None)
    if m is None:
        m = new_material(DEFAULT_NAME)
    return m


def _next_order():
    return max([int(x.get("bh_order", -1)) for x in bpy.data.materials] + [-1]) + 1


def ensure_order():
    """every list material has its place (a new one goes last); the place stays when it is renamed"""
    missing = [m for m in file_materials() if "bh_order" not in m]
    if not missing:
        return False
    n = _next_order()
    for k, m in enumerate(sorted(missing, key=lambda m: m.session_uid)):
        m["bh_order"] = n + k
    return True


def new_material(name="Material", line=(0.02, 0.02, 0.02, 1.0), fill=(1.0, 1.0, 1.0, 1.0), kind='BOTH'):
    m = bpy.data.materials.new(name)
    bpy.data.materials.create_gpencil_data(m)
    g = m.grease_pencil
    g.show_stroke = True
    g.show_fill = kind != 'STROKE'
    g.color = line
    g.fill_color = fill
    m[LIB_KEY] = True
    m[KIND_KEY] = kind
    m[TIP_KEY] = ""
    m["bh_order"] = _next_order()
    colour_id(m)
    return m


def copy_material(src, name=None):
    m = src.copy()
    for k in (ID_KEY, OF_KEY, TEX_KEY, OWN_KEY, UNIQUE_KEY):
        if k in m:
            del m[k]
    m[LIB_KEY] = True
    m.name = name or f"{src.name} copy"
    m[WIDTH_KEY] = width_of(src)
    m.pass_index = 0
    m["bh_order"] = float(src.get("bh_order", _next_order())) + 0.5    # (right under its original)
    colour_id(m)
    return m


# ---------------------------------------------------------------- old files: brush variants -> materials
def migrate():
    """hidden 'Skin · Charcoal' brush variants become materials of their own ('Skin Charcoal', tip Charcoal);
    every material a character draws with joins the file's list; widths are kept"""
    n = 0
    for o in gp_objects():
        for s in o.material_slots:
            m = s.material
            if m is None or is_internal(m):
                continue
            if is_variant(m):
                base_name, _sep, tip = m.name.partition(" · ")
                w = None
                for o2 in gp_objects():                       # (its width came from its colour's modifier)
                    md = width_modifier(o2, m)
                    if md is not None:
                        w = md.thickness_factor
                        break
                for k in (OF_KEY, TEX_KEY, ID_KEY):
                    if k in m:
                        del m[k]
                if tip:
                    m[TIP_KEY] = tip
                    m.name = f"{base_name} {tip}"
                if w is not None:
                    m[WIDTH_KEY] = w
                m.pass_index = 0
                if m.grease_pencil is not None:
                    m.grease_pencil.pass_index = 0
                n += 1
            if not m.get(LIB_KEY):
                m[LIB_KEY] = True
            if KIND_KEY not in m and m.grease_pencil is not None:
                m[KIND_KEY] = 'BOTH' if m.grease_pencil.show_fill else 'STROKE'
            if WIDTH_KEY not in m:
                m[WIDTH_KEY] = width_of(m)
    if n:
        for m in file_materials(show_unique=True):
            apply_width(m)
    return n


@bpy.app.handlers.persistent
def _on_load(*_a):
    try:
        migrate()
        ensure_order()
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: materials:", e)
    try:
        apply_defaults()                        # (12-12) a new file starts with the user's own materials
    except Exception as e:                      # noqa: BLE001
        print("Blender Harmony: default materials:", e)


# ---------------------------------------------------------------- keep unique copies in step
@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if _guard["sync"]:
        return
    changed = [u.id for u in depsgraph.updates if isinstance(u.id, bpy.types.Material)]
    if not changed:
        return
    _guard["sync"] = True
    try:
        for m in changed:
            orig = bpy.data.materials.get(m.name)
            if orig is not None and orig.get(ID_KEY) and not is_child(orig):
                sync_children(orig)
    finally:
        _guard["sync"] = False


# ---------------------------------------------------------------- operators
def _char(context):
    return core.get_character(context)


class BH_OT_pick_material(bpy.types.Operator):
    bl_idname = "bh.pick_material"
    bl_label = "Pick Material"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return f"{props.name}: draw with this material (and edit it below)"

    def execute(self, context):
        ob = _char(context)
        m = bpy.data.materials.get(self.name)
        if ob is None or m is None:
            return {'CANCELLED'}
        from . import localcol
        if localcol.is_none(m):                     # None: with the tip you used last for it
            localcol.seed_from(context, ob.active_material)
            m = localcol.look(context, context.scene.get("bh_loc_tip", ""))
        set_current(ob, m)
        load_brush(context, m)
        return {'FINISHED'}


class BH_OT_assign_material(bpy.types.Operator):
    bl_idname = "bh.assign_material"
    bl_label = "Give the Selected Shapes This Material"
    bl_description = "Give the selected shapes this material (lit: they already use it)"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_GREASE_PENCIL'

    def execute(self, context):
        ob = _char(context)
        m = bpy.data.materials.get(self.name)
        if ob is None or m is None:
            return {'CANCELLED'}
        if not selected_shape_materials(ob)[0]:
            self.report({'INFO'}, "Select shapes first")
            return {'CANCELLED'}
        from . import localcol
        if localcol.is_none(m):                     # to None: they get the current None look (own colours)
            m = localcol.look(context, context.scene.get("bh_loc_tip", ""))
        set_current(ob, m)
        from .ops import paint_selected
        paint_selected(context)
        _follow_sel.pop("sig", None)
        for a in context.screen.areas if context.screen else ():
            a.tag_redraw()
        return {'FINISHED'}


class BH_OT_pick_color(bpy.types.Operator):
    """(slot number) kept for scripts and older buttons"""
    bl_idname = "bh.pick_color"
    bl_label = "Pick Material"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()

    def execute(self, context):
        ob = _char(context)
        if ob is None or self.index >= len(ob.data.materials):
            return {'CANCELLED'}
        ob.active_material_index = self.index
        load_brush(context, ob.active_material)
        return {'FINISHED'}


class BH_OT_new_material(bpy.types.Operator):
    bl_idname = "bh.new_material"
    bl_label = "New Material"
    bl_description = "A new material (black line, white fill) for the whole file"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = _char(context)
        if ob is None:
            return {'CANCELLED'}
        cur = current_colour(ob)
        m = new_material("Material", kind='STROKE')      # (a new material starts as lines only)
        if cur is not None and not is_internal(cur):
            m[TIP_KEY] = tip_of(cur)
            if TIP_KEY in cur and tip_of(cur):
                apply_tip(context, m, tip_of(cur))
            for k in (SIZE_KEY, SIZE_SCENE_KEY, STRENGTH_KEY, FOLDER_KEY):
                if k in cur:
                    m[k] = cur[k]
        set_current(ob, m)
        load_brush(context, m)
        self.report({'INFO'}, f"'{m.name}' created: type its name at the top of the editor")
        return {'FINISHED'}


class BH_OT_duplicate_material(bpy.types.Operator):
    bl_idname = "bh.duplicate_material"
    bl_label = "Duplicate Material"
    bl_description = "Copy the selected material (every setting) into a new material"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = _char(context)
        return ob is not None and current_colour(ob) is not None and not is_internal(current_colour(ob))

    def execute(self, context):
        ob = _char(context)
        m = copy_material(current_colour(ob))
        set_current(ob, m)
        apply_width(m)
        load_brush(context, m)
        self.report({'INFO'}, f"'{m.name}' created")
        return {'FINISHED'}


def _replace_items(self, context):
    ob = _char(context)
    cur = current_colour(ob) if ob is not None else None
    items = [m for m in file_materials(show_unique=False) if m != cur]
    out = [(m.name, m.name, f"Repaint with '{m.name}'", 'MATERIAL', i + 1) for i, m in enumerate(items)]
    out.append(("__default__", "Default (black line, white fill)", "Repaint with the Default material", 'X', 0))
    return core.keep_items("replace_mat", out)


class BH_OT_delete_material(bpy.types.Operator):
    bl_idname = "bh.delete_color"
    bl_label = "Delete Material"
    bl_description = "Delete the selected material. If drawings use it, you choose which material they get instead"
    bl_options = {'REGISTER', 'UNDO'}

    replace: EnumProperty(name="Repaint with", items=_replace_items)

    @classmethod
    def poll(cls, context):
        ob = _char(context)
        m = current_colour(ob) if ob is not None else None
        return m is not None and not is_internal(m)

    def invoke(self, context, event):
        m = current_colour(_char(context))
        if is_child(m):                         # a unique copy: delete = back to its shared material
            p = merge_child(_char(context), m)
            if p is not None:
                load_brush(context, p)
                self.report({'INFO'}, f"Unique copy removed: back to '{p.name}'")
            return {'FINISHED'}
        self.used = used_anywhere(m)
        if not self.used:
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        col = self.layout.column()
        col.label(text=f"Drawings use '{current_colour(_char(context)).name}'.", icon='INFO')
        col.prop(self, "replace")

    def execute(self, context):
        ob = _char(context)
        m = current_colour(ob)
        name = m.name
        others = [x for x in file_materials() if x != m]
        if not others and m.name == DEFAULT_NAME and m.get(LIB_KEY):
            m[KIND_KEY] = 'BOTH'                # the list is never empty: Default stays (reset to its look)
            g = m.grease_pencil
            g.color, g.fill_color, g.show_stroke, g.show_fill = (0.02, 0.02, 0.02, 1), (1, 1, 1, 1), True, True
            self.report({'INFO'}, "Default stays: the list is never empty")
            return {'FINISHED'}
        rep = None
        if getattr(self, "used", None) is None:
            self.used = used_anywhere(m)
        if self.used:
            rep = ensure_default() if self.replace in ("", "__default__") else bpy.data.materials.get(self.replace)
            if rep is None or rep == m:
                rep = ensure_default()
        delete_material(m, rep)
        left = file_materials()
        if not left:
            left = [ensure_default()]
        nxt = rep or left[0]
        set_current(ob, nxt)
        load_brush(context, nxt)
        self.report({'INFO'}, f"'{name}' deleted")
        return {'FINISHED'}


class BH_OT_delete_unused(bpy.types.Operator):
    bl_idname = "bh.delete_unused_materials"
    bl_label = "Delete Unused"
    bl_description = "Delete every material no drawing uses (in every character)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = _char(context)
        doomed = [m for m in file_materials() + [c for c in bpy.data.materials if is_child(c)]
                  if not used_anywhere(m)]
        keep_cur = current_colour(ob) if ob is not None else None
        names = [m.name for m in doomed]
        for m in doomed:
            if m.name in bpy.data.materials:
                delete_material(m, None)
        left = file_materials()
        if not left:
            left = [ensure_default()]
        if ob is not None:
            cur = keep_cur if keep_cur is not None and keep_cur.name not in names else None
            nxt = cur or left[0]
            set_current(ob, nxt)
            load_brush(context, nxt)
        self.report({'INFO'}, f"{len(names)} unused material(s) deleted" if names else "Every material is in use")
        return {'FINISHED'}


class BH_OT_delete_all(bpy.types.Operator):
    bl_idname = "bh.delete_all_materials"
    bl_label = "Delete All Materials"
    bl_description = "Delete every material: all drawings get one Default material (black line, white fill)"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, title="Delete all materials?",
                                                     message="Every drawing gets the Default material "
                                                             "(black line, white fill).",
                                                     confirm_text="Delete All")

    def execute(self, context):
        default = ensure_default()
        for k in (UNIQUE_KEY, OF_KEY, OWN_KEY, FOLDER_KEY):
            if k in default:
                del default[k]
        for m in [c for c in bpy.data.materials if is_child(c)] + list(file_materials()) + \
                [x for x in bpy.data.materials if is_variant(x)]:
            if m != default and m.name in bpy.data.materials:
                delete_material(m, default)
        default[WIDTH_KEY] = 1.0
        apply_width(default)
        ob = _char(context)
        if ob is not None:
            set_current(ob, default)
            load_brush(context, default)
        self.report({'INFO'}, "Every material deleted: drawings use Default")
        return {'FINISHED'}


def _scope_strokes(context, ob, m):
    """where a unique copy applies: the selected shapes (Shape mode) - else nothing yet: what you draw next"""
    import numpy as np
    i = slot_of(ob, m, add=False)
    out = []
    if i < 0 or context.mode != 'EDIT_GREASE_PENCIL':
        return out, "the next strokes"
    for L in ob.data.layers:
        fr = L.current_frame()
        if L.lock or core.hidden(L) or fr is None:
            continue
        d = fr.drawing
        n = len(d.strokes)
        if not n:
            continue
        sel = np.array([st.select for st in d.strokes], bool)
        arr = np.zeros(n, np.int32)
        a = d.attributes.get("material_index")
        if a is not None:
            a.data.foreach_get("value", arr)
        pick = sel & (arr == i)
        if pick.any():
            out.append((d, pick))
    return out, ("the selected shapes" if out else "the next strokes")


def make_child(context, ob, m, setting):
    """a unique copy of shared material m owning `setting`, given to the scope's strokes -> the copy"""
    import numpy as np
    strokes, where = _scope_strokes(context, ob, m)
    c = m.copy()
    for k in (ID_KEY, LIB_KEY, FOLDER_KEY, TEX_KEY):
        if k in c:
            del c[k]
    c[OF_KEY] = colour_id(m)
    c[OWN_KEY] = setting
    c.name = f"{m.name} · unique"
    if "line_width" in setting.split(","):
        c[WIDTH_KEY] = width_of(m)
        c.pass_index = 0
    ci = slot_of(ob, c)
    for d, pick in strokes:
        a = d.attributes.get("material_index")
        arr = np.zeros(len(d.strokes), np.int32)
        if a is not None:
            a.data.foreach_get("value", arr)
        arr[pick] = ci
        _write_index(d, arr)
    ob.active_material_index = ci
    sync_child(m, c)
    apply_width(c)
    ob.data.update_tag()
    return c, where


def selected_shape_materials(ob):
    """(the material indices of the selected shapes in Shape mode, {drawing: (bool pick per stroke, indices)})"""
    import numpy as np
    mats = set()
    per = []
    for L in ob.data.layers:
        fr = L.current_frame()
        if L.lock or core.hidden(L) or fr is None or fr.drawing is None:
            continue
        d = fr.drawing
        n = len(d.strokes)
        if not n:
            continue
        sel = np.zeros(n, bool)
        a = d.attributes.get(".selection")
        if a is not None and a.domain == 'CURVE' and len(a.data) == n:
            a.data.foreach_get("value", sel)
        elif a is not None and a.domain == 'POINT':
            pts = np.zeros(len(a.data), bool)
            a.data.foreach_get("value", pts)
            offs = np.zeros(n + 1, np.int32)
            d.curve_offsets.foreach_get("value", offs)
            sel = np.logical_or.reduceat(pts, offs[:-1]) if len(pts) else sel
        if not sel.any():
            continue
        arr = np.zeros(n, np.int32)
        mi = d.attributes.get("material_index")
        if mi is not None:
            mi.data.foreach_get("value", arr)
        mats |= set(int(x) for x in arr[sel])
        per.append((d, sel, arr))
    return mats, per


_follow_sel = {}


def follow_selection(context, ob):
    """Shape mode: the material shown / drawn with = the selected shapes' one (when they share one), so
    Make Unique and Edit Material speak about THOSE shapes"""
    if context.mode != 'EDIT_GREASE_PENCIL' or ob is None:
        return
    mats, per = selected_shape_materials(ob)
    sig = (ob.name, tuple(sorted(mats)), tuple(int(sel.sum()) for _d, sel, _a in per))
    if _follow_sel.get("sig") == sig:
        return                                       # (only when the selection changes: picking a material
    _follow_sel["sig"] = sig                             # in the list is never undone)
    if len(mats) == 1:
        i = next(iter(mats))
        if 0 <= i < len(ob.data.materials) and ob.active_material_index != i:
            ob.active_material_index = i
    from . import localcol
    if localcol.is_none(ob.active_material):
        localcol.follow(context, ob)


def unmake_unique_selected(context, ob, c):
    """Make Unique off for the SELECTED shapes only: they go back to the shared material; the copy goes
    when nothing uses it any more -> the shared material"""
    p = parent_of(c)
    if p is None:
        return None
    ci = slot_of(ob, c, add=False)
    pi = slot_of(ob, p)
    _mats, per = selected_shape_materials(ob)
    for d, sel, arr in per:
        new = arr.copy()
        new[sel & (arr == ci)] = pi
        if (new != arr).any():
            _write_index(d, new)
    if not used_anywhere(c):
        replace_everywhere(c, p)
        bpy.data.materials.remove(c)
    set_current(ob, p)
    ob.data.update_tag()
    return p


def merge_child(ob, c):
    """a unique copy that owns nothing any more goes back into its shared material"""
    p = parent_of(c)
    if p is None:
        return None
    replace_everywhere(c, p)
    bpy.data.materials.remove(c)
    set_current(ob, p)
    return p


class BH_OT_material_own(bpy.types.Operator):
    bl_idname = "bh.material_own"
    bl_label = "Unique Setting"
    bl_options = {'REGISTER', 'UNDO'}

    setting: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        what = dict(OWNABLE).get(props.setting, props.setting).lower()
        ob = _char(context)
        m = current_colour(ob) if ob else None
        if m is not None and is_child(m) and props.setting in owned(m):
            return f"Unique {what}: click to follow the shared material again"
        return (f"Make the {what} unique for this part (or the selected shapes); "
                f"the other settings keep following the shared material")

    def execute(self, context):
        ob = _char(context)
        m = current_colour(ob) if ob else None
        if m is None or is_internal(m) or self.setting not in dict(OWNABLE):
            return {'CANCELLED'}
        what = dict(OWNABLE)[self.setting].lower()
        if is_child(m):
            own = owned(m)
            if self.setting in own:
                own.discard(self.setting)
                if not own:
                    p = merge_child(ob, m)
                    self.report({'INFO'}, f"Back to '{p.name}'" if p else "Shared again")
                    return {'FINISHED'}
                m[OWN_KEY] = ",".join(sorted(own))
                p = parent_of(m)
                if p is not None:
                    sync_child(p, m)
                if self.setting == "line_width":
                    apply_width(m)
                self.report({'INFO'}, f"The {what} follows '{p.name if p else 'the shared material'}' again")
                return {'FINISHED'}
            own.add(self.setting)
            m[OWN_KEY] = ",".join(sorted(own))
            if self.setting == "line_width":
                p = parent_of(m)
                m[WIDTH_KEY] = width_of(p) if p else 1.0
                m.pass_index = 0
                apply_width(m)
            self.report({'INFO'}, f"The {what} is now unique for '{m.name}'")
            return {'FINISHED'}
        c, where = make_child(context, ob, m, self.setting)
        self.report({'INFO'}, f"Unique {what} for {where}: '{c.name}' (still follows '{m.name}')")
        return {'FINISHED'}


class BH_OT_material_shared(bpy.types.Operator):
    bl_idname = "bh.material_shared"
    bl_label = "Back to Shared"
    bl_description = "Drop this unique copy: its strokes take the shared material again"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        ob = _char(context)
        m = current_colour(ob) if ob else None
        if m is None or not is_child(m):
            return {'CANCELLED'}
        p = merge_child(ob, m)
        if p is not None:
            load_brush(context, p)
            self.report({'INFO'}, f"Back to '{p.name}'")
        return {'FINISHED'}


class BH_OT_set_texture(bpy.types.Operator):
    bl_idname = "bh.set_texture"
    bl_label = "Fill Texture"
    bl_options = {'REGISTER', 'UNDO'}

    path: StringProperty()

    @classmethod
    def description(cls, context, props):
        return f"Fill with: {texture_name(props.path) if props.path != 'NONE' else 'a plain colour'}"

    def execute(self, context):
        ob = _char(context)
        mat = current_colour(ob)
        if mat is None or mat.grease_pencil is None:
            return {'CANCELLED'}
        set_texture(mat, self.path, 'FILL')
        sync_children(mat)
        return {'FINISHED'}


class BH_OT_brush(bpy.types.Operator):
    bl_idname = "bh.brush"
    bl_label = "Brush Tip"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty()

    @classmethod
    def description(cls, context, props):
        return f"{props.name}: the material's lines get this tip (every drawing using the material)"

    def execute(self, context):
        ob = _char(context)
        m = current_colour(ob) if ob else None
        if m is None or is_internal(m):
            return {'CANCELLED'}
        from . import localcol
        if localcol.is_none(m):                     # None: the selected shapes' own tip (or the next strokes')
            localcol.set_tip(context, ob, self.name)
            _remember_tip(context.scene, self.name)
            return {'FINISHED'}
        target = parent_of(m) or m              # (the tip is shared: a unique copy follows its material's)
        try:
            apply_tip(context, target, self.name)
        except (RuntimeError, OSError) as e:
            self.report({'WARNING'}, f"Couldn't load '{self.name}': {e}")
            return {'CANCELLED'}
        _remember_tip(context.scene, self.name)
        load_brush(context, m)
        ob.data.update_tag()
        return {'FINISHED'}


class BH_OT_material_folder_new(bpy.types.Operator):
    bl_idname = "bh.material_folder_new"
    bl_label = "New Folder"
    bl_description = "A folder to organise materials (e.g. one per character)"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", default="Folder", options={'SKIP_SAVE'})
    move_current: BoolProperty(name="Move the selected material into it", default=True, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300, title="New Folder")

    def draw(self, context):
        col = self.layout.column()
        col.label(text="Folder name")
        col.prop(self, "name", text="")
        col.prop(self, "move_current")

    def execute(self, context):
        sc = context.scene
        name = self.name.strip() or "Folder"
        base, k = name, 2
        while name in folders(sc):
            name = f"{base} {k}"
            k += 1
        lst = _json(sc, "bh_mat_folders", "[]")
        lst.append(name)
        sc["bh_mat_folders"] = json.dumps(lst)
        ob = _char(context)
        m = current_colour(ob) if ob else None
        if self.move_current and m is not None and not is_internal(m):
            m[FOLDER_KEY] = name
        return {'FINISHED'}


class BH_OT_material_folder_fold(bpy.types.Operator):
    bl_idname = "bh.material_folder_fold"
    bl_label = "Open / Close Folder"
    bl_description = "Show or hide the materials of this folder"

    name: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        sc = context.scene
        closed = _json(sc, "bh_mat_folds", "[]")
        if self.name in closed:
            closed.remove(self.name)
        else:
            closed.append(self.name)
        sc["bh_mat_folds"] = json.dumps(closed)
        return {'FINISHED'}


class BH_OT_material_folder_rename(bpy.types.Operator):
    bl_idname = "bh.material_folder_rename"
    bl_label = "Rename Folder"
    bl_options = {'REGISTER', 'UNDO'}

    old: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    name: StringProperty(name="Name", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.name = self.old
        return context.window_manager.invoke_props_dialog(self, width=300, title="Rename Folder")

    def draw(self, context):
        col = self.layout.column()
        col.label(text="Folder name")
        col.prop(self, "name", text="")

    def execute(self, context):
        sc = context.scene
        new = self.name.strip()
        if not new or new == self.old:
            return {'CANCELLED'}
        lst = [new if n == self.old else n for n in _json(sc, "bh_mat_folders", "[]")]
        if new not in lst:
            lst.append(new)
        sc["bh_mat_folders"] = json.dumps(sorted(set(lst)))
        for m in bpy.data.materials:
            if m.get(FOLDER_KEY) == self.old:
                m[FOLDER_KEY] = new
        return {'FINISHED'}


class BH_OT_material_folder_delete(bpy.types.Operator):
    bl_idname = "bh.material_folder_delete"
    bl_label = "Remove Folder"
    bl_description = "Remove the folder (its materials stay, outside any folder)"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        sc = context.scene
        sc["bh_mat_folders"] = json.dumps([n for n in _json(sc, "bh_mat_folders", "[]") if n != self.name])
        for m in bpy.data.materials:
            if m.get(FOLDER_KEY) == self.name:
                del m[FOLDER_KEY]
        return {'FINISHED'}


class BH_PT_brushes(bpy.types.Panel):
    """every tip as a small picture"""
    bl_idname = "BH_PT_brushes"
    bl_label = "Brush Tips"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 22

    def draw(self, context):
        ob = _char(context)
        m = current_colour(ob) if ob else None
        cur = tip_of(parent_of(m) or m) if m is not None else ""
        grid = self.layout.grid_flow(row_major=True, columns=6, even_columns=True, align=True)
        for n, _src in brush_catalogue():
            cell = grid.column(align=True)
            ic = brush_icon(n)
            if ic:
                cell.template_icon(icon_value=ic, scale=2.2)
            r = cell.row(align=True)
            r.scale_y = 0.8
            r.operator("bh.brush", text=_short(n, 10), depress=(n == cur)).name = n


# ---------------------------------------------------------------- the panel
def _texture_strip(layout, op_name, current, columns=8):
    grid = layout.grid_flow(row_major=True, columns=columns, even_columns=True, align=True)
    grid.scale_y = 1.3
    grid.operator(op_name, text="", icon='X', depress=not current).path = "NONE"
    for p in texture_files():
        grid.operator(op_name, text="", icon_value=texture_icon(p), depress=(p == current)).path = p


def section(layout, key, title, icon='NONE', default_open=True, extra=None):
    """a section that folds (Blender's layout panels); returns its body or None when folded"""
    if hasattr(layout, "panel"):
        head, body = layout.panel("bh_" + key, default_closed=not default_open)
        r = head.row(align=True)
        r.label(text=title, icon=icon)
        if extra is not None:
            extra(r)
        return body
    box = layout.box()
    r = box.row(align=True)
    r.label(text=title, icon=icon)
    if extra is not None:
        extra(r)
    return box.column()


def _short(n, k=9):
    return n if len(n) <= k else n[:k - 1] + "…"


def _material_row(layout, m, cur, indent=False):
    r = layout.row(align=True)
    if indent:
        r.separator(factor=1.5)
    try:
        ic = layout.icon(m)
    except Exception:                           # noqa: BLE001
        ic = 0
    from . import localcol
    listed = localcol.base() if localcol.is_none(cur) else (parent_of(cur) or cur)
    if m == listed and localcol.is_none(m):          # (None: not renamed, the shapes' own look)
        r.operator("bh.pick_material", text="None  (each shape its own)", icon_value=ic, depress=True).name = m.name
        _assign_button(r, m)
        return
    if m == listed:                             # the picked one: its name is a field (click again = rename)
        r.prop(m, "name", text="", icon_value=ic)
        if is_child(cur):
            r.label(text="", icon='UNLINKED')   # (drawing with a unique copy of it)
        tip = tip_of(m)
        if tip and brush_icon(tip):
            r.label(text="", icon_value=brush_icon(tip))
        _assign_button(r, m)
        return
    r.operator("bh.pick_material", text=m.name, icon_value=ic).name = m.name
    tip = tip_of(m)
    if tip and brush_icon(tip):
        r.label(text="", icon_value=brush_icon(tip))    # (its tip, small)
    _assign_button(r, m)


def _assign_button(r, m):
    """Shape mode: give the selected shapes this material, right on its row; lit when they already use it"""
    ctx = bpy.context
    if ctx.mode != 'EDIT_GREASE_PENCIL':
        return
    used = _sel_use.get("names", set())
    on = m.name in used
    r.operator("bh.assign_material", text="", icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT',
               depress=on, emboss=True).name = m.name


_sel_use = {"names": set()}


def _selected_names(ob):
    """names of the (shared) materials the selected shapes use (a unique copy counts as its shared one)"""
    mats, _per = selected_shape_materials(ob)
    out = set()
    for i in mats:
        if 0 <= i < len(ob.data.materials) and ob.data.materials[i] is not None:
            m = ob.data.materials[i]
            if "bh_none" in m:
                from . import localcol
                out.add(localcol.base().name)
                continue
            out.add((parent_of(m) or m).name)
    return out


def draw_list(layout, context, ob):
    sc = context.scene
    cur = current_colour(ob)
    try:
        _sel_use["names"] = _selected_names(ob) if (ob is not None and context.mode == 'EDIT_GREASE_PENCIL') else set()
    except Exception:                           # noqa: BLE001
        _sel_use["names"] = set()

    def head(r):
        r.operator("bh.new_material", text="", icon='ADD', emboss=False)
        r.operator("bh.duplicate_material", text="", icon='DUPLICATE', emboss=False)
        r.operator("bh.delete_color", text="", icon='TRASH', emboss=False)
        r.operator("bh.material_folder_new", text="", icon='NEWFOLDER', emboss=False)

    body = section(layout, "materials", "Materials", 'MATERIAL', extra=head)
    if body is None:
        return
    mats = file_materials()
    box = body.box().column(align=True)
    if not mats:
        box.label(text="No materials: press +", icon='INFO')
    for m in [x for x in mats if not x.get(FOLDER_KEY)]:
        _material_row(box, m, cur)
    for fname in folders(sc):
        inside = [x for x in mats if x.get(FOLDER_KEY) == fname]
        closed = folder_closed(sc, fname)
        r = box.row(align=True)
        r.operator("bh.material_folder_fold", text="", emboss=False,
                   icon='DISCLOSURE_TRI_RIGHT' if closed else 'DISCLOSURE_TRI_DOWN').name = fname
        r.label(text=f"{fname}  ({len(inside)})", icon='FILE_FOLDER')
        r.operator("bh.material_folder_rename", text="", icon='GREASEPENCIL', emboss=False).old = fname
        r.operator("bh.material_folder_delete", text="", icon='X', emboss=False).name = fname
        if not closed:
            for m in inside:
                _material_row(box, m, cur, indent=True)
    r = body.row(align=True)
    r.operator("bh.delete_unused_materials", text="Delete Unused", icon='BRUSH_DATA')
    r.operator("bh.delete_all_materials", text="Delete All", icon='TRASH')
    r.menu("BH_MT_palette", text="", icon='DOWNARROW_HLT')
    a = r.row(align=True)                                # move the material you are on up / down
    a.operator("bh.material_move", text="", icon='TRIA_UP').step = -1
    a.operator("bh.material_move", text="", icon='TRIA_DOWN').step = 1


def _own_button(row, m, setting):
    return                                      # (per-setting unique copies: replaced by the None material)


def draw_none_editor(layout, context, ob, m):
    """None: the selected shapes' own look (or the next strokes')"""
    sc = context.scene
    body = section(layout, "material_edit", "None · each shape its own look", 'SHADING_TEXTURE')
    if body is None:
        return
    col = body.column()
    if context.mode == 'EDIT_GREASE_PENCIL':
        col.label(text="Changes the selected shapes only", icon='RESTRICT_SELECT_OFF')
    else:
        col.label(text="For what you draw next (select shapes in Shape to change theirs)", icon='INFO')
    from . import localcol
    b = localcol.base()
    r = col.row(align=True)
    r.scale_y = 1.2
    r.prop(b, "bh_kind", expand=True)
    sub = col.column(align=True)
    sub.prop(b, "bh_size", text="Size", slider=True)
    sub.prop(b, "bh_strength", text="Strength", slider=True)
    sr = sub.row(align=True)
    sr.prop(sc, "bh_smooth_on", text="")
    s2 = sr.row(align=True)
    s2.active = sc.bh_smooth_on
    s2.prop(sc, "bh_smooth", text="Smooth", slider=True)
    sub.prop(sc, "bh_paint_behind", text="Behind Lines", icon='SELECT_SUBTRACT')
    tip = m.get("bh_none", "") or ""
    r = col.row(align=True)
    r.label(text=f"Tip · {tip or 'Plain'}  (this shape's own)", icon='BRUSH_DATA')
    r.template_icon_view(sc, "bh_tip_pick", show_labels=True, scale=1.2, scale_popup=3.6)
    strip = col.grid_flow(row_major=True, columns=6, even_columns=True, align=True)
    strip.scale_y = 1.5
    shown = ([tip] if tip else []) + [n for n in recent_tips(sc) if n != tip]
    for n in (shown + [n for n in (DEFAULT_TIP, "Pencil", "Ink Pen", "Marker Bold", "Charcoal", "Bristle Dry")
                       if n not in shown])[:6]:
        strip.operator("bh.brush", text="", icon_value=brush_icon(n) or 0, depress=(n == tip)).name = n
    kind = kind_of(b)

    def line_block():
        c = col.column(align=True)
        c.active = kind != 'FILL'                       # (12-12: with Fill, the Line colour isn't what you paint)
        r = c.row(align=True)
        r.label(text="Line" if kind != 'FILL' else "Line (not used by Fill)", icon='GREASEPENCIL')
        r.prop(sc, "bh_loc_line", text="")
        c.prop(sc, "bh_loc_lop", text="Opacity", slider=True)
        c.prop(sc, "bh_loc_lw", text="Width")

    def fill_block():
        c = col.column(align=True)
        c.active = kind != 'STROKE'
        r = c.row(align=True)
        r.label(text="Fill" if kind != 'STROKE' else "Fill (not used by Stroke)", icon=FILL_ICON)
        r.prop(sc, "bh_loc_fill", text="")
        c.prop(sc, "bh_loc_fop", text="Opacity", slider=True)
    blocks = (fill_block, line_block) if kind == 'FILL' else (line_block, fill_block)
    for blk in blocks:                                  # (the colour you paint with comes first)
        col.separator()
        blk()


def draw_editor(layout, context, ob):
    m = current_colour(ob)
    if m is None or m.grease_pencil is None or is_internal(m):
        return
    from . import localcol
    if localcol.is_none(m):
        draw_none_editor(layout, context, ob, m)
        return
    g = m.grease_pencil
    body = section(layout, "material_edit", "Edit Material", 'SHADING_TEXTURE')
    if body is None:
        return
    col = body.column()
    col.prop(m, "name", text="", icon='MATERIAL')
    p = parent_of(m)
    if p is not None:
        r = col.row(align=True)
        r.label(text=f"Unique copy of '{p.name}'", icon='UNLINKED')
        r.operator("bh.material_shared", text="Back to Shared")
    # Type, size, strength
    r = col.row(align=True)
    r.scale_y = 1.2
    r.prop(m, "bh_kind", expand=True)
    sub = col.column(align=True)
    sub.prop(m, "bh_size", text="Size", slider=True)
    sub.prop(m, "bh_strength", text="Strength", slider=True)
    sr = sub.row(align=True)
    sr.prop(context.scene, "bh_smooth_on", text="")
    s2 = sr.row(align=True)
    s2.active = context.scene.bh_smooth_on
    s2.prop(context.scene, "bh_smooth", text="Smooth", slider=True)
    sub.prop(context.scene, "bh_paint_behind", text="Behind Lines", icon='SELECT_SUBTRACT')
    # the tip: a small row (the current one + the recent ones) + every tip in a popup
    tip = tip_of(p or m)
    r = col.row(align=True)
    r.label(text=f"Tip · {tip or 'Plain'}", icon='BRUSH_DATA')
    r.template_icon_view(context.scene, "bh_tip_pick", show_labels=True, scale=1.2, scale_popup=3.6)
    strip = col.grid_flow(row_major=True, columns=6, even_columns=True, align=True)
    strip.scale_y = 1.5
    shown = ([tip] if tip else []) + [n for n in recent_tips(context.scene) if n != tip]
    for n in (shown + [n for n in (DEFAULT_TIP, "Pencil", "Ink Pen", "Marker Bold", "Charcoal", "Bristle Dry")
                       if n not in shown])[:6]:
        strip.operator("bh.brush", text="", icon_value=brush_icon(n) or 0, depress=(n == tip)).name = n
    # colours (12-12: the colour you paint with comes first; with Fill the Line rows are dimmed)
    kind = kind_of(m)
    outer = col
    if kind == 'FILL':
        col.separator()
        fill_col = col.column()
        line_col = col.column()
    else:
        line_col = col.column()
        fill_col = col.column()
    col = line_col
    col.active = kind != 'FILL'
    col.separator()
    r = col.row(align=True)
    r.label(text="Line" if kind != 'FILL' else "Line (not used by Fill)", icon='GREASEPENCIL')
    r.prop(g, "color", text="")
    _own_button(r, m, "line_colour")
    r = col.row(align=True)
    r.prop(m, "bh_line_opacity", text="Opacity", slider=True)
    _own_button(r, m, "line_opacity")
    r = col.row(align=True)
    r.prop(m, "bh_line_width", text="Width")
    _own_button(r, m, "line_width")
    col = fill_col
    if kind != 'STROKE':
        col.separator()
        r = col.row(align=True)
        r.label(text="Fill", icon=FILL_ICON)
        r.prop(g, "fill_color", text="")
        _own_button(r, m, "fill_colour")
        r = col.row(align=True)
        r.prop(m, "bh_fill_opacity", text="Opacity", slider=True)
        _own_button(r, m, "fill_opacity")
        col.row(align=True).prop(g, "fill_style", expand=True)
        if g.fill_style == 'GRADIENT':
            col.row(align=True).prop(g, "gradient_type", expand=True)
            r = col.row(align=True)
            r.label(text="Second colour")
            r.prop(g, "mix_color", text="")
            col.prop(g, "mix_factor", text="Blend", slider=True)
            col.prop(g, "texture_angle", text="Angle")
            r = col.row(align=True); r.label(text="Scale"); r.prop(g, "texture_scale", text="")
            r = col.row(align=True); r.label(text="Offset"); r.prop(g, "texture_offset", text="")
        elif g.fill_style == 'TEXTURE':
            cur_tex = bpy.path.abspath(g.fill_image.filepath) if g.fill_image else ""
            _texture_strip(col, "bh.set_texture", os.path.normpath(cur_tex) if cur_tex else "")
            col.prop(g, "mix_factor", text="Tint with the colour", slider=True)
            r = col.row(align=True); r.label(text="Scale"); r.prop(g, "texture_scale", text="")
    col = outer
    col.separator()
    r = col.row(align=True)
    r.prop(m, "bh_folder", text="Folder")
    # (Make Unique is gone: the None material gives a shape its own look)
    # (giving the selected shapes a material: the box on each row of the Materials list)


def draw_panel(layout, ob, context, brushes=True):
    """Materials list + Edit Material (drawn inside the Harmony panel)"""
    draw_list(layout, context, ob)
    draw_editor(layout, context, ob)


def _row_material(context):
    """the material of the list row under the mouse (right-click menu)"""
    op = getattr(context, "button_operator", None)
    if op is not None and getattr(op, "name", None) and op.bl_rna.identifier in ("BH_OT_pick_material",):
        return bpy.data.materials.get(op.name)
    ptr = getattr(context, "button_pointer", None)
    if isinstance(ptr, bpy.types.Material) and not is_internal(ptr):
        return ptr
    return None


class BH_OT_material_move(bpy.types.Operator):
    bl_idname = "bh.material_move"
    bl_label = "Move Material"
    bl_description = "Move the material up or down in the list"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(options={'SKIP_SAVE'})
    step: IntProperty(default=-1, options={'SKIP_SAVE'})

    def execute(self, context):
        if not self.name:                                # (the arrows: the material you are on)
            cur = current_colour(_char(context))
            self.name = (parent_of(cur) or cur).name if cur is not None else ""
        m = bpy.data.materials.get(self.name)
        if m is None:
            return {'CANCELLED'}
        ensure_order()
        allm = file_materials()
        for k, x in enumerate(allm):                    # (whole numbers again, the order kept)
            x["bh_order"] = k
        group = [x for x in allm if x.get(FOLDER_KEY, "") == m.get(FOLDER_KEY, "")]
        i = group.index(m)
        j = max(0, min(len(group) - 1, i + self.step))
        if i != j:
            a, b = group[i], group[j]
            a["bh_order"], b["bh_order"] = b["bh_order"], a["bh_order"]
        return {'FINISHED'}


def _folder_enum(self, context):
    sc = context.scene if context else bpy.context.scene
    return core.keep_items("mat_folder", [("__none__", "No Folder", "Out of any folder")] +
                           [(n, n, f"Into '{n}'") for n in folders(sc)])


class BH_OT_material_to_folder(bpy.types.Operator):
    bl_idname = "bh.material_to_folder"
    bl_label = "Move to Folder"
    bl_description = "Put the material into a folder"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(options={'SKIP_SAVE'})
    folder: EnumProperty(items=_folder_enum)

    def execute(self, context):
        m = bpy.data.materials.get(self.name)
        if m is None:
            return {'CANCELLED'}
        if self.folder == "__none__":
            if FOLDER_KEY in m:
                del m[FOLDER_KEY]
        else:
            m[FOLDER_KEY] = self.folder
        return {'FINISHED'}


class BH_MT_material_folders(bpy.types.Menu):
    bl_idname = "BH_MT_material_folders"
    bl_label = "Move to Folder"

    def draw(self, context):
        m = _row_material(context) or current_colour(_char(context))
        if m is None:
            return
        lay = self.layout
        for ident, label, _d in _folder_enum(self, context):
            op = lay.operator("bh.material_to_folder", text=label, icon='FILE_FOLDER' if ident != "__none__" else 'X')
            op.name, op.folder = m.name, ident


def _row_menu(self, context):
    """right-click a material row: move it, into a folder, duplicate, delete"""
    m = _row_material(context)
    if m is None:
        return
    lay = self.layout
    lay.separator()
    lay.label(text=m.name, icon='MATERIAL')
    lay.context_pointer_set("button_pointer", m)
    lay.menu("BH_MT_material_folders", icon='FILE_FOLDER')
    op = lay.operator("bh.material_move", text="Move Up", icon='TRIA_UP')
    op.name, op.step = m.name, -1
    op = lay.operator("bh.material_move", text="Move Down", icon='TRIA_DOWN')
    op.name, op.step = m.name, 1
    lay.operator("bh.pick_material", text="Pick (then Duplicate / Delete)", icon='EYEDROPPER').name = m.name


PALETTE_PROPS = ("color", "fill_color", "show_stroke", "show_fill", "fill_style", "gradient_type", "mix_color",
                 "mix_factor", "texture_angle", "texture_scale", "texture_offset", "mix_stroke_factor") + LOOK_PROPS


class BH_OT_palette_export(bpy.types.Operator):
    bl_idname = "bh.palette_export"
    bl_label = "Export Palette"
    bl_description = "Save every material of the list to a palette file (to use them in another project)"

    filepath: StringProperty(subtype='FILE_PATH', default="palette.json")
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        out = []
        for m in file_materials():
            g = m.grease_pencil
            rec = {"name": m.name, "keys": {k: m[k] for k in (KIND_KEY, TIP_KEY, SIZE_KEY, SIZE_SCENE_KEY, STRENGTH_KEY, WIDTH_KEY,
                                                               FOLDER_KEY, "bh_order") if k in m}}
            for p_ in PALETTE_PROPS:
                try:
                    v = getattr(g, p_)
                except AttributeError:
                    continue
                if isinstance(v, (bool, int, float, str)):
                    rec[p_] = v
                elif hasattr(v, "__len__") and not hasattr(v, "filepath"):
                    try:
                        rec[p_] = [float(x) for x in v]
                    except (TypeError, ValueError):
                        pass
                elif hasattr(v, "filepath"):            # an image: its file
                    rec[p_] = {"image": bpy.path.abspath(v.filepath)}
            if g.fill_image is not None:
                rec["fill_image"] = {"image": bpy.path.abspath(g.fill_image.filepath)}
            out.append(rec)
        path = bpy.path.ensure_ext(self.filepath, ".json")
        with open(path, "w") as fh:
            json.dump({"blender_harmony_palette": 1, "materials": out}, fh, indent=1)
        self.report({'INFO'}, f"{len(out)} materials saved to {os.path.basename(path)}")
        return {'FINISHED'}


class BH_OT_palette_import(bpy.types.Operator):
    bl_idname = "bh.palette_import"
    bl_label = "Import Palette"
    bl_description = "Add the materials of a palette file (a material with the same name is updated)"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            with open(self.filepath) as fh:
                data = json.load(fh)
        except (OSError, ValueError) as e:
            self.report({'WARNING'}, f"Couldn't read the palette: {e}")
            return {'CANCELLED'}
        n = 0
        for rec in data.get("materials", []):
            m = bpy.data.materials.get(rec.get("name", ""))
            if m is None or m.grease_pencil is None or is_internal(m):
                m = new_material(rec.get("name", "Material"))
            g = m.grease_pencil
            for p_, v in rec.items():
                if p_ in ("name", "keys"):
                    continue
                try:
                    if isinstance(v, dict) and "image" in v:
                        img = _image(v["image"])
                        if img is not None:
                            setattr(g, p_, img)
                    else:
                        setattr(g, p_, v)
                except (AttributeError, TypeError, ValueError):
                    pass
            for k, v in rec.get("keys", {}).items():
                m[k] = v
            m[LIB_KEY] = True
            colour_id(m)
            apply_width(m)
            n += 1
        sc = context.scene
        fl = _json(sc, "bh_mat_folders", "[]")
        for m in file_materials():
            f = m.get(FOLDER_KEY)
            if f and f not in fl:
                fl.append(f)
        sc["bh_mat_folders"] = json.dumps(fl)
        self.report({'INFO'}, f"{n} materials imported")
        return {'FINISHED'}


# ---------------------------------------------------------------- the default materials of a new file (12-12)
DEFAULTS_DONE = "bh_defaults_done"      # scene key: this file already got (or chose not to get) the defaults
_new_file = {"pending": False}          # the start screen / a template is opening a new file


def defaults_paths():
    """(.blend with the materials + their textures + tip brushes, .json with folders etc.)"""
    try:
        d = bpy.utils.extension_path_user(__package__, path="defaults", create=True)
    except (ValueError, TypeError, AttributeError):
        d = os.path.join(os.path.expanduser("~/.config"), "blender_harmony", "defaults")
        os.makedirs(d, exist_ok=True)
    return os.path.join(d, "default_materials.blend"), os.path.join(d, "default_materials.json")


def has_defaults():
    return all(os.path.exists(p) for p in defaults_paths())


def save_defaults(context):
    """this file's list (materials, folders, tips) becomes what every new file starts with"""
    sc = context.scene
    mats = [m for m in file_materials() if "bh_none" not in m]     # (None is each file's own)
    tips = {m.get(TIP_KEY) for m in mats if m.get(TIP_KEY)}
    brushes = [b for b in bpy.data.brushes if b.library is None and b.get("bh_source") in tips]
    blend, js = defaults_paths()
    bpy.data.libraries.write(blend, set(mats) | set(brushes), fake_user=True, path_remap='ABSOLUTE')
    data = {"materials": [m.name for m in mats], "brushes": [b.name for b in brushes],
            "folders": _json(sc, "bh_mat_folders", "[]"), "folds": _json(sc, "bh_mat_folds", "[]"),
            "brush_look": _look_map(sc), "recent_tips": _json(sc, "bh_recent_tips", "[]")}
    with open(js, "w") as fh:
        json.dump(data, fh, indent=1)
    sc[DEFAULTS_DONE] = True
    return len(mats)


def _has_strokes():
    return any(len(f.drawing.strokes) for o in gp_objects() for L in o.data.layers for f in L.frames)


def apply_defaults(context=None, force=False):
    """a NEW file (untitled, not yet given the defaults): its unused list materials make way for the saved
    defaults. A recovered / opened file never changes (it has a path, the stamp, or drawings)."""
    context = context or bpy.context
    sc = context.scene
    pending, _new_file["pending"] = _new_file["pending"], False
    if sc is None or not has_defaults():
        return False
    if not force:
        if bpy.data.filepath or sc.get(DEFAULTS_DONE) or bpy.app.background:
            return False
        if not pending and _has_strokes():
            return False                        # (an untitled file with work in it: leave it alone)
    sc[DEFAULTS_DONE] = True
    blend, js = defaults_paths()
    try:
        with open(js) as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        print("Blender Harmony: default materials:", e)
        return False
    for m in list(file_materials()):            # the template's colours nobody draws with
        if "bh_none" not in m and not used_anywhere(m):
            delete_material(m, None)
    kept = [m for m in file_materials() if "bh_none" not in m]
    with bpy.data.libraries.load(blend, link=False) as (src, dst):
        dst.materials = [n for n in data.get("materials", []) if n in src.materials]
        dst.brushes = [n for n in data.get("brushes", []) if n in src.brushes and n not in bpy.data.brushes]
    for want, m in zip([n for n in data.get("materials", [])], dst.materials):
        if m is None:
            continue
        m.use_fake_user = False
        old = bpy.data.materials.get(want)
        if old is not None and old != m:        # a template colour in use with the same name: becomes ours
            old.user_remap(m)
            bpy.data.materials.remove(old)
            m.name = want
    for b in dst.brushes:
        if b is not None and b.asset_data is None:
            b.asset_mark()
    folders_ = list(dict.fromkeys(_json(sc, "bh_mat_folders", "[]") + data.get("folders", [])))
    sc["bh_mat_folders"] = json.dumps(folders_)
    sc["bh_mat_folds"] = json.dumps(data.get("folds", []))
    look = _look_map(sc)
    look.update(data.get("brush_look", {}))
    sc["bh_brush_look"] = json.dumps(look)
    sc["bh_recent_tips"] = json.dumps(data.get("recent_tips", []))
    for k, m in enumerate(kept):                # (a template colour in use goes after the defaults)
        if m.name in bpy.data.materials and m.name not in data.get("materials", []):
            m["bh_order"] = 1000 + k
    ensure_order()
    first = next((m for m in file_materials() if "bh_none" not in m), None)
    for o in gp_objects():
        if first is not None and (o.active_material is None or o.active_material.name not in bpy.data.materials
                                  or not used_anywhere(o.active_material)):
            try:
                set_current(o, first)
            except Exception:                   # noqa: BLE001
                pass
    try:
        bpy.ops.asset.library_refresh()
    except (RuntimeError, AttributeError):
        pass
    return True


class BH_OT_palette_set_default(bpy.types.Operator):
    bl_idname = "bh.palette_set_default"
    bl_label = "Use as Default for New Files"
    bl_description = ("Every new file starts with this file's materials, folders and brushes "
                      "(colours, textures, tips, sizes)")

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Default materials for new files?",
            message=f"New files will start with these {len(file_materials())} materials and their folders.",
            confirm_text="Use as Default")

    def execute(self, context):
        try:
            n = save_defaults(context)
        except Exception as e:                  # noqa: BLE001
            self.report({'ERROR'}, f"Couldn't save the defaults: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"New files will start with these {n} materials")
        return {'FINISHED'}


class BH_OT_palette_clear_default(bpy.types.Operator):
    bl_idname = "bh.palette_clear_default"
    bl_label = "Back to the Built-in Materials"
    bl_description = "New files start with the template's own materials again"

    @classmethod
    def poll(cls, context):
        return has_defaults()

    def execute(self, context):
        for p in defaults_paths():
            try:
                os.remove(p)
            except OSError:
                pass
        self.report({'INFO'}, "New files start with the built-in materials")
        return {'FINISHED'}


class BH_OT_palette_load_default(bpy.types.Operator):
    bl_idname = "bh.palette_load_default"
    bl_label = "Add the Default Materials Here"
    bl_description = "Bring the default materials into this file (unused materials of the list make way)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return has_defaults()

    def execute(self, context):
        apply_defaults(context, force=True)
        return {'FINISHED'}


class BH_MT_palette(bpy.types.Menu):
    bl_idname = "BH_MT_palette"
    bl_label = "Palette"

    def draw(self, context):
        lay = self.layout
        lay.operator("bh.palette_export", icon='EXPORT')
        lay.operator("bh.palette_import", icon='IMPORT')
        lay.separator()
        lay.operator("bh.palette_set_default", icon='FILE_NEW')
        lay.operator("bh.palette_load_default", icon='APPEND_BLEND')
        lay.operator("bh.palette_clear_default", icon='LOOP_BACK')


classes = (BH_OT_assign_material, BH_OT_material_unique, BH_OT_material_move, BH_OT_material_to_folder, BH_MT_material_folders, BH_OT_palette_export,
           BH_OT_palette_import, BH_OT_palette_set_default, BH_OT_palette_clear_default, BH_OT_palette_load_default,
           BH_MT_palette, BH_OT_pick_material, BH_OT_pick_color, BH_OT_new_material, BH_OT_duplicate_material,
           BH_OT_delete_material, BH_OT_delete_unused, BH_OT_delete_all, BH_OT_material_own, BH_OT_material_shared,
           BH_OT_set_texture, BH_OT_brush, BH_OT_material_folder_new, BH_OT_material_folder_fold,
           BH_OT_material_folder_rename, BH_OT_material_folder_delete, BH_PT_brushes)

_tip_enum = {"items": []}


def _tip_items(self, context):
    _tip_enum["items"] = [(n, n, f"{n}: the material's lines get this tip", brush_icon(n) or 0, i)
                          for i, (n, _src) in enumerate(brush_catalogue())]
    return _tip_enum["items"]


def _tip_get(self):
    ob = core.get_character(bpy.context)
    m = current_colour(ob) if ob else None
    tip = tip_of(parent_of(m) or m) if m is not None else ""
    for it in _tip_enum["items"] or _tip_items(self, bpy.context):
        if it[0] == tip:
            return it[4]
    return 0


def _tip_set(self, value):
    name = next((it[0] for it in _tip_enum["items"] if it[4] == value), None)
    if name is None:
        return

    def go():
        try:
            bpy.ops.bh.brush(name=name)
        except Exception as e:                  # noqa: BLE001
            print("Blender Harmony: tip:", e)
        return None
    bpy.app.timers.register(go, first_interval=0.01)


_MAT_PROPS = ("bh_line_opacity", "bh_fill_opacity", "bh_line_width", "bh_kind", "bh_size", "bh_strength",
              "bh_is_unique", "bh_folder")


def register():
    import bpy.utils.previews
    _previews["col"] = bpy.utils.previews.new()
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.bh_smooth = bpy.props.FloatProperty(
        name="Smooth", default=0.1, min=0.0, max=1.0, update=_smooth_update,
        description="How much a new brush line is smoothed while you draw (Blender's Active Smooth)")
    bpy.types.Scene.bh_smooth_on = BoolProperty(
        name="Smooth", default=True, update=_smooth_update,
        description="Switch smoothing off in one click (the value is kept for when it's back on)")
    bpy.types.Scene.bh_paint_behind = BoolProperty(
        name="Behind Lines", default=False,
        description="New brush strokes go behind the lines of the part (paint colour under the line art on "
                    "the same layer)")
    bpy.types.Scene.bh_show_unique = BoolProperty(
        name="Show Unique", default=False, description="Show the unique (one-off) materials in the list too")
    bpy.types.Scene.bh_tip_pick = EnumProperty(name="Tip", items=_tip_items, get=_tip_get, set=_tip_set,
                                               description="The tip (stamp look) of the material's lines")
    M = bpy.types.Material
    M.bh_line_opacity = FloatProperty(name="Line Opacity", min=0, max=1, subtype='FACTOR',
                                      get=_line_opacity_get, set=_line_opacity_set)
    M.bh_fill_opacity = FloatProperty(name="Fill Opacity", min=0, max=1, subtype='FACTOR',
                                      get=_fill_opacity_get, set=_fill_opacity_set)
    M.bh_line_width = FloatProperty(name="Line Width", min=0.05, soft_max=10, default=1.0,
                                    description="Makes every line of this material thicker / thinner (1 = as drawn)",
                                    get=_width_get, set=_width_set)
    M.bh_kind = EnumProperty(name="Type", items=KINDS, get=_kind_get, set=_kind_set,
                             description="What the brush makes with this material")
    M.bh_size = IntProperty(name="Size", min=1, soft_max=500, max=10000, subtype='PIXEL',
                            get=_size_get, set=_size_set, description="The brush size of this material")
    M.bh_strength = FloatProperty(name="Strength", min=0, max=1, subtype='FACTOR',
                                  get=_strength_get, set=_strength_set,
                                  description="The brush strength (opacity of each stroke) of this material")
    M.bh_is_unique = BoolProperty(name="Make Unique", get=_unique_get, set=_unique_set,
                                  description="The selected shapes (or what you draw next) get a hidden copy of "
                                              "this material with colours of their own. Nothing else changes")
    M.bh_folder = EnumProperty(name="Folder", items=_folder_items, get=_folder_get, set=_folder_set,
                               description="The list folder this material sits in")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    try:
        bpy.types.UI_MT_button_context_menu.append(_row_menu)
    except AttributeError:
        pass
    bpy.app.timers.register(lambda: (_on_load(), None)[1], first_interval=0.5)


def unregister():
    try:
        bpy.types.UI_MT_button_context_menu.remove(_row_menu)
    except (AttributeError, ValueError):
        pass
    for h, f in ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph), (bpy.app.handlers.load_post, _on_load)):
        if f in h:
            h.remove(f)
    for n in ("bh_show_unique", "bh_tip_pick", "bh_smooth", "bh_smooth_on", "bh_paint_behind"):
        if hasattr(bpy.types.Scene, n):
            delattr(bpy.types.Scene, n)
    for p in _MAT_PROPS:
        if hasattr(bpy.types.Material, p):
            delattr(bpy.types.Material, p)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    if _previews["col"] is not None:
        bpy.utils.previews.remove(_previews["col"])
        _previews["col"] = None
