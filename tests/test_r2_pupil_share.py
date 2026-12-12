"""r2 (overnight findings, 2026-12-12): verify Rpupil/Lpupil don't share drawing data after a folder
Duplicate (R->L). The user flagged this as the most dangerous bug IF true, but hadn't checked it themselves."""
import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); ops=importlib.import_module(mod+".ops")
cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob

def square_layer(name, x):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x,0),(x+1,0),(x+1,1),(x,1))): d.attributes["position"].data[i].vector=(p[0],0,p[1])
    d.strokes[0].cyclic=True; return L

eye = square_layer("Leye", 0.0)
pupil = square_layer("Lpupil", 0.2)
G = gp.layer_groups.new("Leye group")
gp.layers.move_to_layer_group(eye, G); gp.layers.move_to_layer_group(pupil, G)

new_f, lmap, pmap, skipped, gmap = ops.duplicate_folder(ctx, ob, "Leye group", "Reye group",
                                                         rename=True, find="L", replace="R")
check("the folder duplicated and the pupil was renamed Lpupil -> Rpupil", lmap.get("Lpupil") == "Rpupil")

Lp, Rp = gp.layers["Lpupil"], gp.layers["Rpupil"]
pos_before = np.array(cd.read(Lp.frames[0].drawing).p("position")).copy()

# edit the COPY's drawing directly
Rd = Rp.frames[0].drawing
Rpos = Rd.attributes["position"].data
for i in range(len(Rpos)):
    Rpos[i].vector = (Rpos[i].vector[0] + 5.0, Rpos[i].vector[1], Rpos[i].vector[2])

pos_after = np.array(cd.read(Lp.frames[0].drawing).p("position"))
check("r2: editing the DUPLICATE (Rpupil) leaves the ORIGINAL (Lpupil) untouched - no shared drawing data",
      np.allclose(pos_before, pos_after))
check("..and the duplicate itself really changed", not np.allclose(
      np.array(cd.read(Rd).p("position")), pos_before))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
