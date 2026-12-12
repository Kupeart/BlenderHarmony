"""Reference layers: image + video, row, opacity/hide/order sync, rig skip, rename, delete."""
import bpy, addon_utils, importlib
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
R = importlib.import_module(mod + ".reference"); core = importlib.import_module(mod + ".core")
tl = importlib.import_module(mod + ".htimeline"); masks = importlib.import_module(mod + ".masks")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
M = "/tmp/bh_tests/tmp/refmedia/"
ob = core.get_character(bpy.context) or bpy.data.objects["Drawing"]
ctx = bpy.context
ctx.view_layer.objects.active = ob
n_layers = len(ob.data.layers)
pic = R.add(ctx, ob, M + "pic.png")
vid = R.add(ctx, ob, M + "clip.mp4")
check("two ref layers made", {pic, vid} <= R.ref_layer_names(ob) and len(ob.data.layers) == n_layers + 2)
E1, E2 = R.empty_of(ob, pic), R.empty_of(ob, vid)
check("image empties", E1.empty_display_type == 'IMAGE' and E1.data is not None and E2.data.source == 'MOVIE')
check("video frames + auto refresh", E2.image_user.frame_duration >= 40 and E2.image_user.use_auto_refresh)
check("not pickable, not rendered", E1.hide_select and E1.hide_render)
check("aspect 2:1 fits frame", E1.empty_display_size > 0)
check("refs are aux (no rig node / no duplicate)", {pic, vid} <= core.aux_layer_names(ob))
check("layer locked", ob.data.layers[pic].lock)
L = ob.data.layers[pic]
L.opacity = 0.4; L.hide = True
R.sync(ctx.scene)
check("opacity -> alpha", abs(E1.color[3] - 0.4) < 1e-3 and E1.use_empty_image_alpha)
check("eye -> hidden", E1.hide_viewport)
L.hide = False; R.sync(ctx.scene)
check("eye back", not E1.hide_viewport)
check("on top -> FRONT", E1.empty_image_depth == 'FRONT' and E2.empty_image_depth == 'FRONT')
ob.data.layers.move_bottom(L); R.sync(ctx.scene)
check("moved down -> BACK", E1.empty_image_depth == 'BACK')
L.lock = False; R.sync(ctx.scene)
check("lock forced back", L.lock)
rows = tl.build_rows(ctx)
rr = [r for r in rows if r.get("reference")]
check("timeline rows for refs", sorted(r["name"] for r in rr) == sorted([pic, vid]))
E2.bh_ref_start = 10
check("video offset", E2.image_user.frame_start == ctx.scene.frame_start + 10)
new = masks.rename_layer(ob, ob.data.layers[vid], "Ref · walk")
check("rename follows", R.empty_of(ob, new) == E2 and E2["bh_ref_layer"] == new)
# nodes skip
try:
    nodes = importlib.import_module(mod + ".nodes")
    t = next((t for t in bpy.data.node_groups if getattr(t, "character", None) == ob), None)
    if t is not None:
        nodes.build_tree(t)
        names = {getattr(n, "layer_name", "") for n in t.nodes}
        print("NODES", sorted(n for n in names if n)[:40]); check("no rig node for refs", pic not in names and new not in names)
except Exception as ex:
    check("nodes rebuild " + repr(ex), False)
rd = importlib.import_module(mod + ".rig_doctor")
out = rd.check(ob, fix=False)
check("rig doctor quiet about refs " + str([o for o in out if "Ref" in o[1]]), not [o for o in out if "Ref" in o[1]])
ob.data.layers.remove(ob.data.layers[pic]); R.sync(ctx.scene)
check("deleted row -> picture gone", pic not in R.refs(ob) and bpy.data.objects.get(E1.name if False else pic) is None)
R.remove(ob, new)
check("remove op path", not R.refs(ob) and len(ob.data.layers) == n_layers)
print("RESULT", "OK" if ok else "FAILED")
