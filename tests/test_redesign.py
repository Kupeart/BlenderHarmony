import bpy, addon_utils, importlib, os
from mathutils import Vector
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); T = importlib.import_module(mod + ".htimeline")
TH = importlib.import_module(mod + ".theme"); SP = importlib.import_module(mod + ".splash")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
ctx = bpy.context; sc = ctx.scene
P = ctx.preferences.addons[mod].preferences
for k, _t, _s, _c in SP.TEMPLATE_LIST + (("blank", "", "", None),):
    check(f"template {k} exists", os.path.exists(SP.template_path(k)))
check("start-screen banner exists", os.path.exists(SP.BANNER))
# theme on / off
th = ctx.preferences.themes[0]
before = tuple(th.user_interface.wcol_regular.inner)
TH.apply(True)
check("harmony theme: widgets painted studio colours", tuple(round(x, 3) for x in th.user_interface.wcol_regular.inner[:3]) == tuple(round(x, 3) for x in TH.rgb(TH.RAISED)))
TH.recording(True)
check("REC: playhead red", tuple(round(x, 3) for x in th.common.anim.playhead) == tuple(round(x, 3) for x in TH.rgb(TH.RED)))
TH.recording(False)
TH.apply(False)
check("blender mode: your colours come back", tuple(th.user_interface.wcol_regular.inner) == before and P.saved_theme == "")
print("ALL OK" if ok else "SOME FAILED")
