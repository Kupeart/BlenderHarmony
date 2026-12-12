import bpy, addon_utils, importlib
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); masks=importlib.import_module(mod+".masks")
nodes=importlib.import_module(mod+".nodes")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob

def part(name, x):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x,0),(x+1,0),(x+1,1),(x,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    d.strokes[0].cyclic=True; return L

mouth = part("Mouth", 0); teeth = part("Teeth", 1)
masks.split(ctx, ob, mouth)                     # Mouth now has a lines twin too
peg = core.create_peg(ctx, ob, mouth, ob.matrix_world.translation.copy())
teeth.parent = peg
ctx.view_layer.update()

full = core.peg_label(ob, peg)
short = core.peg_short_label(ob, peg)
print("full:", full)
print("short:", short)
check("r7: the lines twin is folded into its own part, not double-counted", full.count("Mouth") == 1)
check("..full list still mentions both real parts", "Mouth" in full and "Teeth" in full)
check("r7: the short label is just the main part + a compact '+N more'", short == "Mouth  (+1 more)")

# a single-part peg: no '(+N more)' noise
mono_peg = core.create_peg(ctx, ob, teeth, ob.matrix_world.translation.copy())
# (teeth is already parented above; re-home it to its own peg for this check)
teeth.parent = mono_peg
ctx.view_layer.update()
check("a peg with only one user: short label is just its name, no '(+0 more)'",
      core.peg_short_label(ob, mono_peg) == "Teeth")
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
