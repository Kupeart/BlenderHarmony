import bpy, addon_utils, importlib, math
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); ops = importlib.import_module(mod + ".ops")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene
gp = bpy.data.grease_pencils.new("Char"); ob = bpy.data.objects.new("Char", gp); sc.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob; sc.bh_character = ob
for name, pts in (("upper", [(0,0,0),(1,0,0)]), ("fore", [(1,0,0),(2,0,0)])):
    L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([2])
    for i,p in enumerate(pts): d.attributes["position"].data[i].vector = p
sc.frame_set(1)
check("peg_all", bpy.ops.bh.peg_all() == {'FINISHED'} and all(core.layer_peg(L) for L in gp.layers))
gp.layers.active = gp.layers["fore"]
target = core.layer_peg(gp.layers["upper"]).name
check("set_parent op", bpy.ops.bh.set_parent(target=target) == {'FINISHED'} and core.layer_peg(gp.layers["fore"]).parent == core.layer_peg(gp.layers["upper"]))
check("set_rest op", bpy.ops.bh.set_rest() == {'FINISHED'})
pu = core.layer_peg(gp.layers["upper"]); pu.rotation_euler[1] = 1.0
check("reset all op", bpy.ops.bh.reset_pose(all=True) == {'FINISHED'} and abs(pu.rotation_euler[1]) < 1e-6)
sc.bh_layer_index = 0; check("list selection selects part", gp.layers.active.name == "upper" and sc.bh_part_selected)
ops.select_part(bpy.context, ob, None); check("click on empty space deselects", not sc.bh_part_selected)
check("remove_peg op", (gp.layers.active.name and bpy.ops.bh.remove_peg() == {'FINISHED'}) and core.layer_peg(gp.layers["upper"]) is None)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
