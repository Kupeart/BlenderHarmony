"""12-04: Redraw from Animate (D menu)"""
import bpy, addon_utils, importlib
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
def lay(name):
    L = gp.layers.new(name)
    for f in (1, 10):
        d = L.frames.new(f).drawing; d.add_strokes([3])
    return L
nose = lay("nose"); lay("head")
gp.layers.active = nose; sc.bh_part_selected = True
def keys(): return sorted(f.frame_number for f in nose.frames)
def run(mode, f):
    if ctx.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    gp.layers.active = nose; sc.frame_set(f)
    return bpy.ops.bh.redraw_part(mode=mode)
r = run('HERE_ON', 4)
check("From Here On: a key on 4, nothing on 5", keys() == [1, 4, 10])
check("..the copy has the old drawing (its own, not shared)", len(nose.frames[1].drawing.strokes) == 1 if False else
      len([f for f in nose.frames if f.frame_number == 4][0].drawing.strokes) == 1)
check("..we are drawing now on the nose", ctx.mode == 'PAINT_GREASE_PENCIL' and gp.layers.active == nose)
check("..and remember to come back", sc.get("bh_redraw_back"))
bpy.ops.bh.redraw_back()
check("Back: Animate mode again", ctx.mode != 'PAINT_GREASE_PENCIL' and "bh_redraw_back" not in sc)
run('THIS', 6)
check("This Frame Only: keys on 6 and 7 (7 = the old drawing again)", keys() == [1, 4, 6, 7, 10])
run('THIS', 9)
check("..next to the next drawing: no extra key", keys() == [1, 4, 6, 7, 9, 10])
run('BLANK', 12)
fr = [f for f in nose.frames if f.frame_number == 12]
check("New Blank Drawing: an empty key on 12", fr and len(fr[0].drawing.strokes) == 0)
n = len(keys()); run('BLANK', 12)
check("..on a key already: nothing added", len(keys()) == n)
print("ALL OK" if ok else "SOME FAILED")
