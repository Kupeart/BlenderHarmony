"""12-03: Puppet shows the shape's own curve handles (drag = shape the curve, it keeps following the pins);
Smart Transform works on a whole picked folder"""
import bpy, addon_utils, importlib, functools, types, numpy as np
mod = "bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core = importlib.import_module(mod + ".core"); H = importlib.import_module(mod + ".harmony_tools")
cd = importlib.import_module(mod + ".curvedata"); HT = importlib.import_module(mod + ".htimeline")
ok = True
def check(n, c):
    global ok; ok &= bool(c); print(("PASS " if c else "FAIL ") + n)
sc = bpy.context.scene; ctx = bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp = bpy.data.grease_pencils.new("Bob"); ob = bpy.data.objects.new("Bob", gp); sc.collection.objects.link(ob); sc.bh_character = ob
ctx.view_layer.objects.active = ob
m = bpy.data.materials.new("Ink"); bpy.data.materials.create_gpencil_data(m); gp.materials.append(m)

def bez_layer(name, x0):
    L = gp.layers.new(name); d = L.frames.new(1).drawing
    d.add_strokes([4])
    d.set_types(type='BEZIER')
    P = np.array([[x0, 0, 0], [x0 + 1, 0, 0], [x0 + 1, 0, 1], [x0, 0, 1]], np.float32)
    d.attributes["position"].data.foreach_set("vector", P.ravel())
    for nm, off in (("handle_left", -0.2), ("handle_right", 0.2)):
        a = d.attributes.get(nm) or d.attributes.new(nm, 'FLOAT_VECTOR', 'POINT')
        a.data.foreach_set("vector", (P + [off, 0, 0]).astype(np.float32).ravel())
    d.strokes[0].cyclic = True
    return L

head = bez_layer("head", 0.0)
sc.frame_set(1)
gp.layers.active = head
bpy.ops.object.mode_set(mode='EDIT')
for dd in [head.current_frame().drawing]:
    a = dd.attributes.get(".selection")
    if a is not None:
        a.data.foreach_set("value", [False] * len(a.data))
sc.bh_st_mode = 'PUPPET'; sc.bh_st_handles = True
s = H._Session(ctx, ob); H._st["ses"] = s
H_ = s.curve_handles()
check("Puppet: every Bezier point shows its 2 curve handles (4 points -> 8)", len(H_) == 8)
s.pins = [[np.array(p, float), np.array(p, float)] for p in ((0.0, 0.0), (1.0, 1.0))]
s.pins[1][1] = s.pins[1][1] + [0.4, 0.3]               # a bend
s.update(ctx)
X = s.solve([[0.3, 0.6]], [[0.5, 0.5]])
check("solve: the bend takes the found rest spot exactly to the wanted spot", np.allclose(s.f(X), [[0.3, 0.6]], atol=1e-5))

# drag the right handle of point 1 (a fake press: the operator's own drag code)
pi, j, side = 0, 1, 'R'
t, idx, puv, dep, hl, hr = s.parts[pi]
fake = types.SimpleNamespace(s=s, kind='HANDLE', h=(pi, j, side), start=np.zeros(2))
fake._handle_types = functools.partial(H.BH_OT_st_press._handle_types, fake)
fake.h_rest = (hl[0][j].copy(), hr[0][j].copy())
now_r = s.f(hr[0][j][None])[0]; now_l = s.f(hl[0][j][None])[0]; A = s.f(puv[j][None])[0]
fake.h_grab = np.zeros(2); fake.h_len = float(np.linalg.norm(now_l - A)); fake.h_types0 = (1, 1)   # AUTO
ev = types.SimpleNamespace(alt=False, shift=False, ctrl=False)
want = now_r + [0.1, 0.35]
H.BH_OT_st_press.drag(fake, want, ev); s.update(ctx)
d = t.drawing()
def uv_of(name, k):
    W = cd.to_world(t.M, np.array([v.vector for v in d.attributes[name].data]))[k]
    return H.to_uv(ob, W[None])[0][0]
pt = int(idx[j])
got_r, got_l, got_p = uv_of("handle_right", pt), uv_of("handle_left", pt), uv_of("position", pt)
check("drag a handle: it lands under the mouse", np.allclose(got_r, want, atol=1e-4))
v1, v2 = got_r - got_p, got_p - got_l
check("..smooth: the other handle turns with it (in line, its own length kept)",
      abs(v1[0] * v2[1] - v1[1] * v2[0]) < 1e-4 * np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-7
      and abs(np.linalg.norm(v2) - fake.h_len) < 1e-4)
tr = d.attributes["handle_type_right"].data[pt].value; tl = d.attributes["handle_type_left"].data[pt].value
check("..the point's handles become Aligned (Blender won't recalculate them)", tr == 3 and tl == 3)
rel0 = got_r - got_p
s.pins[1][1] = s.pins[1][1] + [-0.3, 0.2]                # bend more
s.update(ctx)
rel1 = uv_of("handle_right", pt) - uv_of("position", pt)
check("..bend more: the edited handle follows the pins (keeps its edit, not reset)",
      not np.allclose(rel1, rel0, atol=1e-3) and np.linalg.norm(rel1) > 0.5 * np.linalg.norm(rel0))
# Alt: a sharp corner, the other handle stays
fake.h_rest = (hl[0][j].copy(), hr[0][j].copy()); fake.h_types0 = (3, 3)
before_l = uv_of("handle_left", pt)
ev.alt = True
want2 = s.f(hr[0][j][None])[0] + [0.2, -0.2]
H.BH_OT_st_press.drag(fake, want2, ev); s.update(ctx)
check("Alt + drag: only this handle moves (sharp corner), types Free",
      np.allclose(uv_of("handle_right", pt), want2, atol=1e-4) and np.allclose(uv_of("handle_left", pt), before_l, atol=1e-4)
      and d.attributes["handle_type_right"].data[pt].value == 0)
# Esc puts it back
hl[0][j], hr[0][j] = fake.h_rest; fake._handle_types(fake.h_types0); s.update(ctx)
check("Esc: the handle goes back", np.allclose(uv_of("handle_right", pt), s.f(fake.h_rest[1][None])[0], atol=1e-4))
sc.bh_st_handles = True
H._st_end(ctx, apply=False)
bpy.ops.object.mode_set(mode='OBJECT')

# ---- a picked folder: Smart Transform works on all its parts
arm, leg = bez_layer("arm", 3.0), bez_layer("leg", 6.0)
grp = gp.layer_groups.new("Body")
gp.layers.move_to_layer_group(arm, grp); gp.layers.move_to_layer_group(leg, grp)
gp.layers.active = head
HT._st["lsel"] = {("folder", "Body")}; HT._st["lsel_act"] = "head"
check("picked folder found", H.picked_folders(ob) == ["Body"])
pts = H._st_points(ctx, ob)
check("Smart Transform on a picked folder: its parts (arm, leg), not the active part",
      sorted(L.name for L, _i in pts) == ["arm", "leg"])
bpy.ops.object.mode_set(mode='EDIT')
sc.bh_st_mode = 'TRANSFORM'
def P(L):
    d = L.current_frame().drawing; return np.array([v.vector for v in d.attributes["position"].data])
a0, l0, h0 = P(arm), P(leg), P(head)
s = H._st_session(ctx)
s.A = np.array([[1, 0, 0.5], [0, 1, 0.0], [0, 0, 1.0]]); s.update(ctx)
moved = lambda X, X0: not np.allclose(X, X0, atol=1e-4)
check("..moving it moves arm AND leg, the head stays", moved(P(arm), a0) and moved(P(leg), l0) and not moved(P(head), h0))
H._st_end(ctx, apply=True)
gp.layers.active = arm                                    # a part picked later: the folder pick is old
check("a part picked after the folder: back to just that part", H.picked_folders(ob) == []
      and [L.name for L, _i in H._st_points(ctx, ob)] == ["arm"])
bpy.ops.object.mode_set(mode='OBJECT')
print("ALL OK" if ok else "SOME FAILED")
