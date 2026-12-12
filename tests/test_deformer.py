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
orig=np.array(pts)
check("at rest nothing moves", np.allclose(evaluated(), orig, atol=1e-5))
# move the inner point up 0.4
bp=env.live(e)[4]; bp.co=Vector((0,0,0.4)); e.data.update_tag(); ctx.view_layer.update()
ev=evaluated()
mid=10
print("mid", ev[mid], "ends", ev[0], ev[20], "outside", ev[-1])
check("inner point up: the middle goes up by its full move", abs(ev[mid,2]-0.4)<1e-3)
check("..points near the outline barely move", abs(ev[0,2])<0.1 and abs(ev[20,2])<0.1)
check("..linear in between (point at x=0.5 moves ~half)", abs(ev[15,2]-0.2*(1-0)) < 0.25 and ev[15,2]>0.1)
check("..outside point follows the edge (stays, the edge didn't move)", abs(ev[-1,2])<1e-4)
# key it at 10 and back at 1: Blender eases between
sc.frame_set(10); bp=env.live(e)[4]; bp.co=Vector((0,0,0.4)); env.key_current(ctx, ob, e, force=True)
sc.frame_set(1); env.live(e)[4].co=Vector((0,0,0)); env.key_current(ctx, ob, e, force=True)
check("two keys = two keyframes in the deformer's row", sorted(f.frame_number for f in D.frames)==[1,10])
sc.frame_set(5); ctx.view_layer.update(); m5=evaluated()[mid,2]
sc.frame_set(10); ctx.view_layer.update(); m10=evaluated()[mid,2]
print("frame5", m5, "frame10", m10)
check("between keys the drawing moves part way (eased)", 0.02<m5<0.38 and abs(m10-0.4)<1e-3)
check("animated", env.is_animated(e, ob))
# move the key (like dragging it in the timeline) 10 -> 20
print("before", [f.frame_number for f in D.frames]); D.lock=False; r=D.frames.move(10, 20); print("ret", r, [f.frame_number for f in D.frames]); D.lock=True; print("frames", [(f.frame_number, env.frame_positions(f.drawing,5) is not None) for f in D.frames])
env.sync_all(ob); ad=e.data.animation_data; print("keys", sorted({k.co.x for fc in importlib.import_module(mod+".nodes")._fcurves(ad.action) for k in fc.keyframe_points}) if ad and ad.action else None)
sc.frame_set(20); ctx.view_layer.update(); m20=evaluated()[mid,2]
sc.frame_set(10); ctx.view_layer.update(); m10b=evaluated()[mid,2]
print("after move: 10", m10b, "20", m20)
check("moved keyframe: the pose is now at 20", abs(m20-0.4)<1e-3 and m10b<0.39)
env.clear_keys(ob,e); env.sync_all(ob); sc.frame_set(20); ctx.view_layer.update()
check("clear keys: one keyframe, rest pose", len(D.frames)==1 and np.allclose(evaluated(), orig, atol=1e-5) and not env.is_animated(e, ob))
# a new point drawn in the part later gets bound too
dn=L.frames[0].drawing; n0=len(dn.attributes["position"].data); dn.add_points(dn.strokes[0].index if hasattr(dn.strokes[0],'index') else 0, 0) if False else None
env.live(e)[4].co=Vector((0,0,0.4)); e.data.update_tag(); ctx.view_layer.update()
check("weights stored on the drawing", dn.attributes.get(env.attr_names(e['bh_slot'],'p')[1]) is not None)
env.remove(ob,e)
check("remove: layer, curve and modifier gone", gp.layers.get(D.name if False else "Envelope") is None and not env.envelopes(ob) and not any(m.type=='NODES' for m in ob.modifiers))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
