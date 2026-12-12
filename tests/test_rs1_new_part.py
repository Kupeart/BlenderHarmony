import bpy, addon_utils, importlib
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); ops=importlib.import_module(mod+".ops")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob

check("next_part_name starts at 'Part 1' on an empty file", ops.next_part_name(gp) == "Part 1")
r = bpy.ops.bh.new_part()                 # plain Python call = EXEC context, invoke() is NOT hit
check("bh.new_part (called directly, EXEC) still creates a part normally", r == {'FINISHED'} and gp.layers.get("Part 1") is not None)
check("..auto-named sequentially", ops.next_part_name(gp) == "Part 2")
r2 = bpy.ops.bh.new_part(name="Eyebrow")
check("bh.new_part with an explicit name still honours it", r2 == {'FINISHED'} and gp.layers.get("Eyebrow") is not None)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
