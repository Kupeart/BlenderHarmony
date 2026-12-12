"""the material overhaul (2026-11-29): file-wide materials, Type/Size/Strength/Tip in the material, unique copies,
folders, delete unused / all"""
import bpy, addon_utils, importlib, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); M = importlib.import_module(mod + ".materials")
T2 = importlib.import_module(mod + ".tools2d")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
for m in list(bpy.data.materials): bpy.data.materials.remove(m)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def colour(name, rgb, g=gp):
    m = bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m); m.grease_pencil.color = (*rgb, 1)
    m.grease_pencil.show_fill = True; g.materials.append(m); return m
Skin, Shirt, Hair = colour("Skin", (1, .8, .6)), colour("Shirt", (.2, .3, .9)), colour("Hair", (.3, .2, .1))
L = gp.layers.new("Body"); d = L.frames.new(1).drawing; d.add_strokes([3, 3, 3, 3])
L2 = gp.layers.new("Hand"); d2 = L2.frames.new(1).drawing; d2.add_strokes([3, 3])
mi = d.attributes.new("material_index", 'INT', 'CURVE'); mi.data.foreach_set("value", np.array([0, 1, 2, 1], np.int32))
mi2 = d2.attributes.new("material_index", 'INT', 'CURVE'); mi2.data.foreach_set("value", np.array([0, 0], np.int32))
def mats_of(dr, o=ob):
    a = np.zeros(len(dr.strokes), np.int32); dr.attributes["material_index"].data.foreach_get("value", a)
    return [o.data.materials[i].name for i in a]

# --- an old file: a hidden brush variant becomes a material of its own
var = Skin.copy(); var.name = "Skin · Charcoal"; var[M.OF_KEY] = M.colour_id(Skin); var[M.TEX_KEY] = "look:Charcoal"
gp.materials.append(var)
n = M.migrate()
check("old variant 'Skin · Charcoal' -> material 'Skin Charcoal' (tip Charcoal)", n == 1 and var.name == "Skin Charcoal" and M.tip_of(var) == "Charcoal" and not M.is_variant(var))
check("every material is in the file's list", {m.name for m in M.file_materials()} == {"Skin", "Shirt", "Hair", "Skin Charcoal"})
check("..their Type comes from the fill (Stroke + Fill)", M.kind_of(Skin) == 'BOTH')

# --- pick + tip + size: the brush follows the material
bpy.ops.object.mode_set(mode='PAINT_GREASE_PENCIL')
r = bpy.ops.bh.pick_material(name="Shirt")
check("pick Shirt -> it is drawn with", r == {'FINISHED'} and ob.active_material == Shirt)
r = bpy.ops.bh.brush(name="Charcoal")
g = Shirt.grease_pencil
check("tip Charcoal -> Shirt's own lines get Charcoal's stamp look", r == {'FINISHED'} and M.tip_of(Shirt) == "Charcoal" and g.stroke_style == 'TEXTURE' and g.mode in ('DOTS', 'BOX') and abs(g.mix_stroke_factor - 1) < 1e-6)
check("..and the drawing brush is Charcoal (no hidden copies made)", M.brush_label(ctx) == "Charcoal" and not any(M.is_variant(m) for m in bpy.data.materials))
br = ctx.tool_settings.gpencil_paint.brush
check("..the brush draws with the material, not its own", not br.gpencil_settings.use_material_pin)
Shirt.bh_size = 77; Shirt.bh_strength = 0.5
sz, st = M._size_owner(ctx)
check("Size / Strength of the material go to the brush", sz.size == 77 and abs(st.strength - 0.5) < 1e-6)
bpy.ops.bh.pick_material(name="Hair"); Hair.bh_size = 12
bpy.ops.bh.pick_material(name="Shirt")
sz, st = M._size_owner(ctx)
check("switching back to Shirt brings its size back", sz.size == 77)
r = bpy.ops.bh.brush(name="Pen")
check("a plain tip (Pen) -> plain lines again", M.tip_of(Shirt) == "Pen" and g.stroke_style == 'SOLID' and g.mode == 'LINE')
check("recent tips remembered", M.recent_tips(sc)[:2] == ["Pen", "Charcoal"])

# --- Type
Shirt.bh_kind = 'STROKE'
check("Type Stroke -> no fill, brush makes lines", not g.show_fill and T2.brush_kind(ob) == 'STROKE')
Shirt.bh_kind = 'FILL'
check("Type Fill -> fill on (line kept while drawing), brush makes fills", g.show_fill and g.show_stroke and T2.brush_kind(ob) == 'FILL')
# a brush stroke with a Fill material: shape with a fill id + no line
fr = L.current_frame(); dd = fr.drawing; nc0 = len(dd.strokes)
dd.add_strokes([12]); pos = dd.attributes["position"]; P = np.zeros((len(pos.data), 3), np.float32); pos.data.foreach_get("vector", P.ravel())
t = np.linspace(0, 2 * np.pi, 12, endpoint=False); P[-12:, 0] = np.cos(t); P[-12:, 2] = np.sin(t); pos.data.foreach_set("vector", P.ravel())
arr = np.zeros(len(dd.strokes), np.int32); dd.attributes["material_index"].data.foreach_get("value", arr); arr[-1] = list(gp.materials).index(Shirt)
dd.attributes["material_index"].data.foreach_set("value", arr)
T2.brush_to_shapes(ob, dd, [nc0], 'FILL')
fid = np.zeros(len(dd.strokes), np.int32); dd.attributes["fill_id"].data.foreach_get("value", fid)
check("..a Fill brush stroke becomes a filled shape", fid[-1] > 0 and g.show_fill)
dd.remove_strokes(indices=[nc0])

# --- materials are shared by every character
gp2 = bpy.data.grease_pencils.new("Mira"); ob2 = bpy.data.objects.new("Mira", gp2); sc.collection.objects.link(ob2)
i2 = M.slot_of(ob2, Skin)
check("Mira picks Skin from the same list -> the same material (shared)", gp2.materials[i2] == Skin and Skin.users >= 2)
Skin.bh_line_width = 2.0
md1, md2 = M.width_modifier(ob, Skin), M.width_modifier(ob2, Skin)
check("Line Width works on every character drawing with it", md1 is not None and md2 is not None and abs(md1.thickness_factor - 2) < 1e-6 and md2.material_pass_filter == Skin.pass_index)
check("..other materials keep their own pass", Hair.pass_index != Skin.pass_index)

# --- unique: only the SELECTED shapes (or what you draw next) get a hidden copy; nothing else changes
bpy.ops.object.mode_set(mode='OBJECT')
for st in d.strokes: st.select = False
for st in d2.strokes: st.select = True            # the Hand's two Skin shapes are selected
gp.layers.active = L2
ob.active_material_index = list(gp.materials).index(Skin)
bpy.ops.object.mode_set(mode='EDIT')
r = bpy.ops.bh.material_own(setting="line_width")
c = ob.active_material
check("unique width with the Hand's shapes selected -> a hidden copy owning the width", r == {'FINISHED'} and M.is_child(c) and c.name == "Skin · unique" and M.owned(c) == {"line_width"})
check("..only the selected shapes use it, the Body keeps Skin", mats_of(d2) == ["Skin · unique"] * 2 and mats_of(d)[0] == "Skin")
check("..it never shows in the list (not even as its own row)", c not in M.file_materials())
c.bh_line_width = 4.0
check("..its own width (own pass + modifier), Skin keeps 2", abs(M.width_of(c) - 4) < 1e-6 and abs(M.width_of(Skin) - 2) < 1e-6 and c.pass_index != Skin.pass_index and M.width_modifier(ob, c).thickness_factor == 4.0)
Skin.grease_pencil.color = (0.9, 0.1, 0.1, 1); Skin.grease_pencil.fill_color = (0.1, 0.9, 0.1, 1)
M.sync_children(Skin)
check("..Skin's colours change -> the copy follows", tuple(round(x, 3) for x in c.grease_pencil.color) == (0.9, 0.1, 0.1, 1) and tuple(round(x, 3) for x in c.grease_pencil.fill_color) == (0.1, 0.9, 0.1, 1))
bpy.ops.bh.material_own(setting="line_colour")
c.grease_pencil.color = (0, 0, 1, 1)
Skin.grease_pencil.color = (0.5, 0.5, 0.5, 0.5); M.sync_children(Skin)
check("unique line colour too: the copy keeps blue, takes Skin's line opacity", tuple(round(x, 3) for x in c.grease_pencil.color) == (0, 0, 1, 0.5))
bpy.ops.bh.material_own(setting="line_colour")
bpy.ops.bh.material_own(setting="line_width")
check("both back to shared -> the copy is gone, the Hand is Skin again", "Skin · unique" not in bpy.data.materials and mats_of(d2) == ["Skin"] * 2 and ob.active_material == Skin)
Skin.grease_pencil.color = (0.9, 0.1, 0.1, 1)
bpy.ops.object.mode_set(mode='OBJECT')

# --- Make Unique with nothing selected: only what you draw next; no stroke changes
before = (mats_of(d), mats_of(d2))
ob.active_material_index = list(gp.materials).index(Hair)
bpy.ops.bh.material_unique()
u = ob.active_material
check("Make Unique, nothing selected: a hidden copy for the next strokes, no drawing changes", M.is_child(u) and M.parent_of(u) == Hair and (mats_of(d), mats_of(d2)) == before and u not in M.file_materials())
check("..it owns every colour setting", M.owned(u) == {"line_colour", "line_opacity", "line_width", "fill_colour", "fill_opacity"})
bpy.ops.bh.material_unique()
check("Make Unique off again: back to the shared material, the copy is gone (no crash reading it)", ob.active_material == Hair and not any(M.is_child(x) and M.parent_of(x) == Hair for x in bpy.data.materials) and Hair.bh_is_unique is False)

# --- folders
ob.active_material_index = list(gp.materials).index(Shirt)
bpy.ops.bh.material_folder_new(name="Bob", move_current=True)
check("New Folder (moves the selected material in)", "Bob" in M.folders(sc) and Shirt.get(M.FOLDER_KEY) == "Bob")
Hair.bh_folder = "Bob"
check("..the editor's Folder menu puts a material in", Hair.get(M.FOLDER_KEY) == "Bob")
bpy.ops.bh.material_folder_rename(old="Bob", name="Bob's colours")
check("..rename the folder", Shirt.get(M.FOLDER_KEY) == "Bob's colours" and "Bob" not in M.folders(sc))
bpy.ops.bh.material_folder_fold(name="Bob's colours")
check("..fold it", M.folder_closed(sc, "Bob's colours"))
bpy.ops.bh.material_folder_delete(name="Bob's colours")
check("..remove it: the materials stay, outside", not M.folders(sc) and "Shirt" in bpy.data.materials and not Shirt.get(M.FOLDER_KEY))

# --- new / duplicate
bpy.ops.bh.new_material()
new = ob.active_material
check("New -> a list material, lines only (no fill), drawn with", new.get(M.LIB_KEY) and new in M.file_materials() and M.kind_of(new) == 'STROKE' and not new.grease_pencil.show_fill and ob.active_material == new)
bpy.ops.bh.duplicate_material()
dup = ob.active_material
check("Duplicate -> a copy with every setting, its own id", dup.name == f"{new.name} copy" and dup.get(M.ID_KEY) != new.get(M.ID_KEY))

# --- delete (used -> repaint), delete unused, delete all
ob.active_material_index = list(gp.materials).index(Hair)
r = bpy.ops.bh.delete_color(replace="Shirt")
check("Delete a used material: its strokes get the chosen one", r == {'FINISHED'} and "Hair" not in bpy.data.materials and mats_of(d)[2] == "Shirt")
r = bpy.ops.bh.delete_unused_materials()
left = {m.name for m in M.file_materials(show_unique=True)}
check("Delete Unused: only materials drawings use stay", r == {'FINISHED'} and left == {"Skin", "Shirt"})
r = bpy.ops.bh.delete_all_materials()
left = [m.name for m in M.file_materials(show_unique=True)]
check("Delete All: one Default material, no error", r == {'FINISHED'} and left == ["Default"])
D = bpy.data.materials["Default"]
check("..black line, white fill", tuple(round(x, 2) for x in D.grease_pencil.color) == (0.02, 0.02, 0.02, 1) and tuple(D.grease_pencil.fill_color) == (1, 1, 1, 1) and D.grease_pencil.show_fill)
check("..every drawing of every character uses it", set(mats_of(d)) == {"Default"} and set(mats_of(d2)) == {"Default"} and ob.active_material == D)
check("..no width modifiers left over", not [m for m in ob.modifiers if m.name.startswith(M.WIDTH_TAG)] and not [m for m in ob2.modifiers if m.name.startswith(M.WIDTH_TAG)])
r = bpy.ops.bh.delete_color()
check("deleting the last material keeps a Default (never empty)", [m.name for m in M.file_materials()] == ["Default"])

print("ALL OK" if ok else "SOME FAILED")
