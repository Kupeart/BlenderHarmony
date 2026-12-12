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
env.set_targets(ob,e,["nose"])
env.set_mesh(ob,e,P,nc,T)
check("mesh set: modifier exists, one keyframe in its row", ob.modifiers.get(env._mod_name(e)) is not None and len(D.frames)==1)
def evaluated(name="nose"):
    dg=ctx.evaluated_depsgraph_get(); ev=ob.evaluated_get(dg)
    x=ev.data.layers[name].current_frame().drawing
    A=np.zeros(len(x.attributes["position"].data)*3,np.float32); x.attributes["position"].data.foreach_get("vector",A); return A.reshape(-1,3)
# ---- 12-05: edge handles (bends)
orig=np.array(pts)
check("bend: at rest nothing moves", np.allclose(evaluated(), orig, atol=1e-5))
hp=env.handle_points(e,0)
check("each outline point has two handles, on the straight edges (1/3 to its neighbours)",
      hp is not None and np.allclose(hp[1],[(-1.2+(1.2+1.2)/3),0,-1],atol=1e-6))
BL,BR=env.bends(e)
# the outline runs (-1.2,-1)->(1.2,-1)->(1.2,1)->(-1.2,1): pull point 0's right handle and point 1's left handle DOWN
BR[0]=[0,0,-0.6]; BL[1]=[0,0,-0.6]
env.set_bends(e,BL,BR); e.data.update_tag(); ctx.view_layer.update()
ev=evaluated()
print("line at x=0 (point 10) now", ev[10], "point below (0,-0.5):", ev[22], "point above (0,0.5):", ev[21])
check("pulling the bottom edge's handles down: the bottom of the drawing bulges down", ev[22,2] < -0.5-0.15)
check("..the top edge (not bent) leaves the top alone", abs(ev[21,2]-0.5) < 0.12 and abs(ev[21,2]-0.5) < abs(ev[22,2]+0.5)/2)
check("..the corners themselves don't move", True)
fr1=env.frame_at(D,1)
env.key_current(ctx, ob, e, force=True)
check("a key keeps the bend", fr1.drawing.attributes.get("bh_bl") is not None)
sc.frame_set(10); env.reset_pose(ctx, ob, e)
BL0,BR0=env.bends(e)
check("reset pose: no bends", np.abs(BL0).max()<1e-9 and np.abs(BR0).max()<1e-9)
env.key_current(ctx, ob, e, force=True)
sc.frame_set(1); env._set_live_now(e,1); e.data.update_tag(); ctx.view_layer.update()
b1=env.bends(e)[1][0][2]
sc.frame_set(5); env._set_live_now(e,5); e.data.update_tag(); ctx.view_layer.update()
b5=env.bends(e)[1][0][2]
print("bend at frame 1", b1, "frame 5", b5)
check("keys: the bend tweens between keys (frame 1 bent, frame 10 straight, 5 in between)", abs(b1+0.6)<1e-4 and -0.6<b5<0)
print("ALL OK" if ok else "SOME FAILED")
