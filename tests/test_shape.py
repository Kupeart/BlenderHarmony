import bpy, addon_utils
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene
gp=bpy.data.grease_pencils.new("C"); ob=bpy.data.objects.new("C",gp); sc.collection.objects.link(ob)
bpy.context.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
L=gp.layers.new("body"); d=L.frames.new(1).drawing; d.add_strokes([4])
for i,p in enumerate(((0,0,0),(1,0,0),(1,0,1),(0,0,1))): d.attributes["position"].data[i].vector=p
check("new color op (a new colour starts as lines only)", bpy.ops.bh.new_material()=={'FINISHED'} and ob.active_material and ob.active_material.grease_pencil.show_stroke and not ob.active_material.grease_pencil.show_fill)
bpy.ops.bh.new_material(); check("second color is active", ob.active_material_index == 1)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.grease_pencil.select_all(action='SELECT')
check("apply color op", bpy.ops.bh.apply_color()=={'FINISHED'})
check("close shape op", bpy.ops.bh.close_shape()=={'FINISHED'})
bpy.ops.object.mode_set(mode='OBJECT')
cyc = gp.layers["body"].current_frame().drawing.attributes.get("cyclic")
check("stroke is now closed (cyclic)", cyc is not None and cyc.data[0].value)
mi = gp.layers["body"].current_frame().drawing.attributes.get("material_index")
check("stroke uses the chosen (2nd) color", mi is not None and mi.data[0].value == 1)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.grease_pencil.select_all(action='SELECT')
bpy.ops.grease_pencil.set_curve_type(type='BEZIER')
sc.bh_shape_width = 0.08
sc.bh_shape_smooth = 40
bpy.ops.object.mode_set(mode='OBJECT')
dr = gp.layers["body"].current_frame().drawing
check("width slider sets line width", abs(dr.attributes["radius"].data[0].value - 0.04) < 1e-5)
check("smoothness slider sets resolution", dr.attributes["resolution"].data[0].value == 40)
fid = gp.layers["body"].current_frame().drawing.attributes.get("fill_id")
check("Apply/Close with a lines-only colour: no fill", fid is None or fid.data[0].value == 0)
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.grease_pencil.select_all(action='SELECT')
ob.active_material.grease_pencil.show_fill = False
bpy.ops.bh.apply_color(); bpy.ops.object.mode_set(mode='OBJECT')
fid = gp.layers["body"].current_frame().drawing.attributes.get("fill_id")
check("Fill unticked -> line only", fid is None or fid.data[0].value == 0)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
