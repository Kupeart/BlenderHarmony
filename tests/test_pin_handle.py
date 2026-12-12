import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope"); cd=importlib.import_module(mod+".curvedata")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; sc.bh_character=ob
L=gp.layers.new("nose"); d=L.frames.new(1).drawing
xs=np.linspace(-1,1,21); pts=[(x,0,0.0) for x in xs]+[(0,0,0.5),(0,0,-0.5),(1.6,0,0)]   # a line, 2 points above/below, one outside
d.add_strokes([len(pts)])
for i,p in enumerate(pts): d.attributes["position"].data[i].vector=p
peg=core.create_peg(ctx, ob, L, Vector((0,0,0)))
ctx.view_layer.update()
e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
D=env.layer_of(ob,e)
check("empty deformer: own hidden layer, no mesh, no modifier", D is not None and D.hide and env.is_empty(e) and ob.modifiers.get(env._mod_name(e)) is None)
check("its layer sits right above the part", [x.name for x in gp.layers].index(D.name)==[x.name for x in gp.layers].index("nose")+1)
# draw a mesh in the deformer layer: square outline + 1 inner point (Shape: outline closed + one single point)
f=D.frames.new(1); dd=f.drawing; dd.add_strokes([4,1])
for i,p in enumerate([(-1.2,0,-1),(1.2,0,-1),(1.2,0,1),(-1.2,0,1),(0,0,0)]): dd.attributes["position"].data[i].vector=p
dd.strokes[0].cyclic=True
P,nc,msg=env.read_mesh(dd)
check("read the drawn mesh: 4 outline + 1 inner point", P is not None and nc==[4] and len(P)==5)
T=env.triangulate(P,nc)
print("tris", None if T is None else T.tolist())
check("triangulated (inner point used: 4 triangles)", T is not None and len(T)==4 and (T==4).any())
env.set_mesh(ob,e,P,nc,T)
# ---- 12-05: Puppet pin handles in Animate (turn / scale around a pin)
e["bh_drive"]='PUPPET'; e["bh_handles"]=[4,0]; e["bh_nospin"]=[0,0]
R=env.rest_array(e)
lev=env.pin_lever(e)
check("a pin's handle rests to its right (an eighth of the mesh)", np.allclose(env.pin_handle(e,4), R[4]+lev, atol=1e-6))
env.follow_handles(e); P0=env.live_array(e).copy()
check("untouched handles: nothing moves", np.allclose(P0, R, atol=1e-6))
# turn pin 4's handle by 90 degrees
BL,BR=env.bends(e); BL[4]=np.array([-lev[0],0,lev[0]])            # lever (L,0) -> (0,L)
env.set_bends(e,BL,BR); env.follow_handles(e); P1=env.live_array(e)
def ang(p,c): return np.degrees(np.arctan2(p[2]-c[2], p[0]-c[0]))
near=1                                                             # outline corner (1.2,-1): far-ish from pin 4 (0,0)
print("pin stays", P1[4], "corner 0 (the other pin) stays", P1[0], "corner 2 moved by", np.round(P1[2]-R[2],3))
check("turning the handle: the pin itself stays put", np.allclose(P1[4],R[4],atol=1e-6))
check("..the other pin stays put", np.allclose(P1[0],R[0],atol=1e-6))
check("..the drawing around the pin turns (the far corner moves, turning the same way)", np.linalg.norm(P1[2]-R[2])>0.2 and ang(P1[2],R[4])>ang(R[2],R[4]))
BL[4]=np.array([lev[0],0,0])                                       # handle pulled to twice as long, no turn
env.set_bends(e,BL,BR); env.follow_handles(e); P2=env.live_array(e)
check("pulling the handle longer scales the drawing around the pin", np.linalg.norm(P2[2]-R[4])>np.linalg.norm(R[2]-R[4])+0.05)
print("ALL OK" if ok else "SOME FAILED")
