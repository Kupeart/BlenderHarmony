# 12-12: playing an animated peg re-baked the deformer weights every tick (float noise in the cache key)
import bpy, sys, time
E = sys.modules["bl_ext.user_default.blender_harmony.envelope"]
sc = bpy.context.scene
ob = next(o for o in bpy.data.objects if o.type == 'GREASEPENCIL')
n = {"c": 0}
orig = E._bake_drawing
def counted(*a, **k):
    n["c"] += 1; return orig(*a, **k)
E._bake_drawing = counted
sc.frame_set(1); E.sync_all(ob)
n["c"] = 0
t = time.perf_counter()
for f in range(1, 61):
    sc.frame_set(f); E.sync_all(ob)
dt = (time.perf_counter() - t) / 60 * 1000
ok = n["c"] == 0
print(("PASS" if ok else "FAIL") + " playing 60 frames re-baked %d times (want 0), %.1f ms/frame" % (n["c"], dt))
print("ALL PASS" if ok else "SOME FAIL")
