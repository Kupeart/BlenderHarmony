import bpy, addon_utils, importlib, math, numpy as np
from mathutils import Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); env=importlib.import_module(mod+".envelope"); sm=importlib.import_module(mod+".smart")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; sc.bh_character=ob
def part(name, pts):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([len(pts)])
    for i,p in enumerate(pts): d.attributes["position"].data[i].vector=p
    return L
head=part("head", [(x,0,1.5) for x in np.linspace(-1.5,1.5,7)])
mouth=part("mouth", [(x,0,-0.2) for x in np.linspace(-0.4,0.4,9)])
G=gp.layer_groups.new("Face")
for Lx in (head, mouth): gp.layers.move_to_layer_group(Lx, G)
core.create_peg(ctx, ob, head, Vector((0,0,0)))
ctx.view_layer.update()
def deformer(L, outline, inner, targets):
    e=env.new_deformer(ctx, ob, "Envelope", peg=core.layer_peg(L), below=L)
    D=env.layer_of(ob,e); dd=D.frames.new(1).drawing; dd.add_strokes([len(outline)]+[1]*len(inner))
    for i,p in enumerate(outline+inner): dd.attributes["position"].data[i].vector=p
    dd.strokes[0].cyclic=True
    P,nc,msg=env.read_mesh(dd); T=env.triangulate(P,nc)
    env.set_targets(ob,e,targets); env.set_mesh(ob,e,P,nc,T)
    return e
A=deformer(head, [(-2,0,-2),(2,0,-2),(2,0,2),(-2,0,2)], [(0,0,0)], ["head","mouth"])
Bm=deformer(mouth, [(-0.6,0,-0.6),(0.6,0,-0.6),(0.6,0,0.6),(-0.6,0,0.6)], [(0,0,-0.2)], ["mouth"])
ops=importlib.import_module(mod+".ops")
A["bh_soft"]=0.5; A["bh_width"]=0
env.set_ride(ob, Bm, A)
BL,BR=env.bends(A); BR[0]=[0,0,-0.3]; env.set_bends(A,BL,BR)
env.key_current(ctx, ob, A, force=True)
n0=set(e.name for e in env.envelopes(ob))
res=ops.duplicate_folder(ctx, ob, "Face", "Face copy", rename=False)
print("dup result", res[0], res[3])
new=[e for e in env.envelopes(ob) if e.name not in n0]
check("copy: both deformers copied", len(new)==2)
A2=next((e for e in new if len(env.env_layers(e))==2), None)
B2=next((e for e in new if e is not A2), None)
print("A2", A2 and A2.name, env.env_layers(A2) if A2 else None, "B2", B2 and B2.name, env.env_layers(B2) if B2 else None)
check("..settings come along (Soft 0.5, Width Follows off)", A2 is not None and abs(env.softness(A2)-0.5)<1e-6 and not env.width_follows(A2))
check("..the edge bend comes along", A2 is not None and abs(env.bends(A2)[1][0][2]+0.3)<1e-4)
check("..the copied mouth deformer rides on the copied head deformer (not the original)", B2 is not None and env.ride_parent(ob,B2)==A2)
check("..the original still rides on the original", env.ride_parent(ob,Bm)==A)
check("..the copied head deformer leaves the copied mouth to its rider", A2 is not None and not any(L.name in env.env_layers(B2) for L in env.targets(ob,A2)))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
