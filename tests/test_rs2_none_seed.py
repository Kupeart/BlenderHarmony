import bpy, addon_utils, importlib
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes")
mk=importlib.import_module(mod+".masks"); localcol=importlib.import_module(mod+".localcol")
materials=importlib.import_module(mod+".materials")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob

# a normal (non-None) pink material, already active
pink = bpy.data.materials.new("Skin")
bpy.data.materials.create_gpencil_data(pink)
pink.grease_pencil.color = (0.0, 0.0, 0.0, 1.0)         # black line
pink.grease_pencil.fill_color = (1.0, 0.4, 0.6, 1.0)     # pink fill
gp.materials.append(pink)
ob.active_material_index = materials.slot_of(ob, pink)

# simulate "leftover" stale None settings from an earlier, unrelated part (e.g. black eyebrows)
sc.bh_loc_fill = (0.0, 0.0, 0.0, 1.0)
sc.bh_loc_line = (0.0, 0.0, 0.0, 1.0)

# new empty part, still "active" as current layer
L = gp.layers.new("NewPart", set_active=True)
fr = L.frames.new(1)

# switch to None (as if the user clicked "None (each shape its own)" in the materials list)
none_mat = localcol.ensure_base()
gp.materials.append(none_mat)
bpy.ops.bh.pick_material(name=none_mat.name)

check("seed_from copied the previously-active material's fill colour (pink), not the stale black",
      tuple(round(x, 3) for x in sc.bh_loc_fill[:3]) == (1.0, 0.4, 0.6))
check("..and its line colour (black, same as the material here -- just checking it didn't stay garbage)",
      tuple(round(x, 3) for x in sc.bh_loc_line[:3]) == (0.0, 0.0, 0.0))

# now actually draw the first shape in the new part with the None material active
d = fr.drawing
d.add_strokes([4])
for i, p in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
    d.attributes["position"].data[i].vector = (p[0], 0, p[1])
d.strokes[0].cyclic = True
mi = d.attributes.get("material_index")
if mi is None:
    mi = d.attributes.new("material_index", 'INT', 'CURVE')
mi.data[0].value = materials.slot_of(ob, none_mat)
localcol.stamp(ob)
fc = d.attributes["fill_color"].data[0].color
print("first shape fill_color", tuple(fc))
check("rs2: the first shape in the new part takes the current material's colour (pink), not black",
      tuple(round(x, 3) for x in fc[:3]) == (1.0, 0.4, 0.6))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
