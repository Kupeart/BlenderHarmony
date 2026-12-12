import bpy, addon_utils
addon_utils.enable("bl_ext.user_default.blender_harmony", default_set=False)
from bl_ext.user_default.blender_harmony import materials as M, envelope as E, canvas_extra as C, htimeline as H, core
ok=fail=0
def chk(n,c):
    global ok,fail
    print(("OK  " if c else "FAIL"),n); ok+=bool(c); fail+=(not c)
ob=bpy.data.objects["Drawing"]; bpy.context.view_layer.objects.active=ob
ctx=bpy.context; sc=ctx.scene
# smoothing two-way
br=bpy.data.brushes.new("tb",mode='PAINT_GREASE_PENCIL')
class TS: pass
try:
    ctx.tool_settings.gpencil_paint.brush=br
except Exception as ex: print("brush set",ex)
b=ctx.tool_settings.gpencil_paint.brush
if b is not None and b.gpencil_settings is not None:
    sc.bh_smooth_on=True; sc.bh_smooth=0.1; M.push_smooth(ctx)
    chk("push 0.1", abs(b.gpencil_settings.active_smooth_factor-0.1)<1e-6)
    b.gpencil_settings.active_smooth_factor=0.4; M.push_smooth(ctx)
    chk("blender slider -> panel", abs(sc.bh_smooth-0.4)<1e-6 and abs(b.gpencil_settings.active_smooth_factor-0.4)<1e-6)
    b.gpencil_settings.active_smooth_factor=0.0; M.push_smooth(ctx)
    chk("slider 0 -> off", sc.bh_smooth_on is False)
    sc.bh_smooth_on=True; M.push_smooth(ctx)
    chk("on again keeps 0.4", abs(b.gpencil_settings.active_smooth_factor-0.4)<1e-6)
    # size units
    b, _st = M._size_owner(ctx); b.use_locked_size="SCENE"; b.unprojected_size=0.05
    v,_=M._brush_values(ctx); chk("scene size float", isinstance(v,float) and abs(v-0.05)<1e-6)
    m=bpy.data.materials.new("tmat"); M._store_size(m,v); chk("stored scene key", abs(m[M.SIZE_SCENE_KEY]-0.05)<1e-6 and M.SIZE_KEY not in m)
    b.unprojected_size=0.3; M._push_size(b,m); chk("push scene size", abs(b.unprojected_size-0.05)<1e-6)
    m2=bpy.data.materials.new("tmat2"); m2[M.SIZE_KEY]=1; b.unprojected_size=0.2; M._push_size(b,m2)
    chk("pixel key never read as metres", abs(b.unprojected_size-0.2)<1e-6)
else:
    chk("brush available",False)
# label
es=E.envelopes(ob)
if es:
    lab=E.label(es[0]); print("label:",lab); chk("label Pony Puppet", lab=="Pony Puppet")
# key drawings
L=ob.data.layers.get("Head"); f=7
for Lx in ob.data.layers: pass
nums=[fr.frame_number for fr in L.frames]
fr_free=next(x for x in range(2,200) if x not in nums and any(n<x for n in nums))
n=C._key_drawings(ob, fr_free); print("N", n, [ (Lx.name, Lx.hide, sorted(x.frame_number for x in Lx.frames)) for Lx in ob.data.layers])
chk("key drawings on free frame", n>=1 and fr_free in [fr.frame_number for fr in L.frames])
print("RESULT ok=%d fail=%d"%(ok,fail))
print("HEAD", L.hide, L.lock, "aux", "Head" in core.aux_layer_names(ob), nums, fr_free)
try:
    L.frames.copy(nums[0], 150); print("copy ok")
except Exception as ex: print("copy err", ex)
