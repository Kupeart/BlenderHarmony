"""alpha stage 1: Rig Doctor on a copy of the USER's eye rig. A healthy rig: nothing to fix (no false alarms).
Then 7 kinds of breakage made on purpose: each is found, the safe ones fixed, a second look finds nothing new."""
import bpy, addon_utils, importlib, json
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
rd = importlib.import_module(mod + ".rig_doctor"); env = importlib.import_module(mod + ".envelope")
masks = importlib.import_module(mod + ".masks")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context
if ctx.mode != 'OBJECT':
    bpy.ops.object.mode_set(mode='OBJECT')
ob = bpy.data.objects["Drawing"]; gp = ob.data; ctx.scene.bh_character = ob
f0 = rd.check(ob, fix=False)
print("healthy:", f0)
check("healthy user rig: no fixes, no warnings (only notes)", all(lv == 'NOTE' for lv, _ in f0))
E = {e.name: e for e in env.envelopes(ob)}
# breakage
gp.layers.remove(gp.layers["Feye"])                                  # a matte + deformer target + split colour
bpy.data.objects.remove(E["Deformer · Envelope 3"])                    # deformer object deleted -> modifier left
E["Deformer · Envelope 2"]["bh_ride"] = "Ghost"                      # rides on a missing deformer
m4 = ob.modifiers.get(env._mod_name(E["Deformer · Envelope 4"])); ob.modifiers.remove(m4)   # lost modifier
fm = json.loads(gp.get("bh_folder_masks", "{}")); fm["Nope"] = [["HeadShape", False]]; gp["bh_folder_masks"] = json.dumps(fm)
gp.layers.remove(gp.layers["Envelope"])                              # a deformer's own row deleted
found = rd.check(ob, fix=True)
for f in found: print("  ", f)
txt = " | ".join(t for _l, t in found)
check("deformer lost its part: found + fixed", "'Deformer · Envelope': bent part(s) Feye gone" in txt)
check("left-over modifier of a deleted deformer removed", ob.modifiers.get("BH Envelope · Deformer · Envelope 3") is None)
check("ride on a missing deformer dropped", "bh_ride" not in E["Deformer · Envelope 2"])
check("lost modifier made again", ob.modifiers.get(env._mod_name(E["Deformer · Envelope 4"])) is not None)
check("folder mask of a missing folder dropped", "Nope" not in json.loads(gp.get("bh_folder_masks", "{}")))
check("Lines / Colour link to the deleted colour dropped", "Feye" not in masks.split_map(ob))
check("deformer with no timeline row: a warning for you", any(lv == 'WARN' and "no timeline row" in t for lv, t in found))
again = rd.check(ob, fix=True)
check("a second look: nothing more to fix", not [f for f in again if f[0] == 'FIXED'])
# the tick: only when something changed
rd._last.clear(); rd.tick(ob); s = rd._last.get(ob.name)
check("tick remembers the rig's signature", s is not None and s == rd.signature(ob))
print("ALL OK" if ok else "SOME FAILED")
