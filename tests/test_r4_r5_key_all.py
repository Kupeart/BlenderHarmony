import bpy, addon_utils, importlib
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
L=gp.layers.new("Part1"); d=L.frames.new(1).drawing; d.add_strokes([4])
for i,p in enumerate(((0,0),(1,0),(1,1),(0,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
d.strokes[0].cyclic=True

# r4: a file with no pegs at all -- Key All should key the drawing, not say "Keyed 0 pegs"
check("no pegs exist yet", not core.all_pegs(ob))
sc.frame_current = 1
r = bpy.ops.bh.key_all()
check("r4: Key All with no pegs still FINISHES", r == {'FINISHED'})

# r5: frame before Start -- should warn, not block, and still key
sc.frame_start = 1
sc.frame_current = 0
peg = core.create_peg(ctx, ob, L, ob.matrix_world.translation.copy())
peg.location.x = 0.3                                   # "changed" from rest
r2 = bpy.ops.bh.key_all()
check("r5: Key All below Start frame still completes (warns, doesn't block)", r2 == {'FINISHED'})
check("..and the peg actually got keyed there", core.pose_is_animation(peg, 0))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
