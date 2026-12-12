import bpy, addon_utils, importlib
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ops=importlib.import_module(mod+".ops"); nodes=importlib.import_module(mod+".nodes")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)

check("rename_tokens: 'Feye'->'Beye' gives ('F','B')", ops.rename_tokens("Feye", "Beye") == ("F", "B"))
check("rename_tokens: 'Feye group'->'Beye' strips the suffix", ops.rename_tokens("Feye group", "Beye") == ("F", "B"))

check("r1: 'R'->'L' is recognized as a mirror pair", nodes._looks_like_mirror("R", "L"))
check("..case-insensitive", nodes._looks_like_mirror("r", "l"))
check("..'Left'->'Right' too", nodes._looks_like_mirror("Left", "Right"))
check("..'F'->'B' is NOT a mirror pair (front/back isn't left/right)", not nodes._looks_like_mirror("F", "B"))
check("..same token both sides is not a mirror", not nodes._looks_like_mirror("L", "L"))
check("..empty strings don't crash and aren't a mirror", not nodes._looks_like_mirror("", ""))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
