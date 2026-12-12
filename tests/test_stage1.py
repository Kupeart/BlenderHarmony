import bpy, addon_utils, math, numpy as np, traceback
from mathutils import Vector
ok = True
def check(name, cond):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name)
try:
    mod = "bl_ext.user_default.blender_harmony"
    addon_utils.enable(mod, default_set=True)
    import importlib; core = importlib.import_module(mod + ".core")
    check("addon enabled", mod in bpy.context.preferences.addons)
    # character with 3 parts
    gp = bpy.data.grease_pencils.new("Char"); ob = bpy.data.objects.new("Char", gp)
    bpy.context.scene.collection.objects.link(ob); bpy.context.view_layer.objects.active = ob
    def part(name, pts):
        L = gp.layers.new(name); d = L.frames.new(1).drawing; d.add_strokes([len(pts)])
        for i, p in enumerate(pts): d.attributes["position"].data[i].vector = p
        return L
    upper = part("upper_arm", [(0,0,0),(1,0,0)])
    fore  = part("forearm",   [(1,0,0),(2,0,0)])
    head  = part("head",      [(0,0,2),(0.5,0,2.5)])
    bpy.context.scene.frame_set(1); bpy.context.view_layer.update()
    ctx = bpy.context
    w0 = core.points_world(ob, fore, ctx).copy()
    pu = core.create_peg(ctx, ob, upper, Vector((0,0,0)))
    pf = core.create_peg(ctx, ob, fore, Vector((1,0,0)))
    check("forearm did not move when pegged", np.allclose(core.points_world(ob, fore, ctx), w0, atol=1e-5))
    check("set parent forearm->upper", core.set_peg_parent(ctx, pf, pu))
    check("refuse loop", not core.set_peg_parent(ctx, pu, pf))
    # rotate upper arm 90 deg around -Y (drawing plane X-Z): tip of forearm should go up to (0,0,2)
    pu.rotation_euler[1] = -math.pi/2; ctx.view_layer.update()
    tip = core.points_world(ob, fore, ctx)[1]
    check(f"forearm follows upper arm (tip={np.round(tip,3)})", np.allclose(tip, (0,0,2), atol=1e-4))
    # move forearm pivot while rotated: drawing must stay put
    before = core.points_world(ob, fore, ctx).copy()
    core.move_pivot(ctx, ob, pf, Vector((0,0,1.5)))
    check("move pivot keeps drawing", np.allclose(core.points_world(ob, fore, ctx), before, atol=1e-4))
    # rest / reset
    pu.rotation_euler[1] = 0; ctx.view_layer.update(); core.store_rest(pu)
    pu.rotation_euler[1] = 1.0; core.reset_to_rest(pu, key=True); ctx.view_layer.update()
    check("reset to rest", abs(pu.rotation_euler[1]) < 1e-6)
    check("keyframe written", pu.animation_data is not None and pu.animation_data.action is not None)
    check("animated peg detected", core.peg_is_animated(pu) and not core.peg_is_animated(pf))
    # remove peg keeps drawing
    before = core.points_world(ob, head, ctx).copy()
    ph = core.create_peg(ctx, ob, head, Vector((0,0,2))); ph.location.x += 0; ctx.view_layer.update()
    core.remove_peg(ctx, ob, ph)
    check("remove peg keeps drawing", np.allclose(core.points_world(ob, head, ctx), before, atol=1e-5) and head.parent is None)
    check("all_pegs lists 2", len(core.all_pegs(ob)) == 2)
    # UI pieces registered
    check("panel registered", hasattr(bpy.types, "BH_PT_main"))
    check("operators registered", hasattr(bpy.ops.bh, "animate_drag") and hasattr(bpy.ops.bh, "add_peg"))
    addon_utils.disable(mod, default_set=True); check("disables cleanly", mod not in bpy.context.preferences.addons)
except Exception:
    traceback.print_exc(); ok = False
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
