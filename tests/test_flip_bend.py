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
head=part("head", [(x,0,0.8*np.sin(3*x)) for x in np.linspace(-1.5,1.5,31)])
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
def ev(name):
    dg=ctx.evaluated_depsgraph_get(); x=ob.evaluated_get(dg).data.layers[name].current_frame().drawing
    a=np.zeros(len(x.attributes["position"].data)*3,np.float32); x.attributes["position"].data.foreach_get("vector",a)
    Lx=ob.data.layers[name]; M=np.array(core.layer_world_matrix(ob,Lx)); a=a.reshape(-1,3)
    return a@M[:3,:3].T+M[:3,3]
BL,BR=env.bends(A); BR[0]=[0.4,0,-0.5]; BL[2]=[0.3,0,0.4]; env.set_bends(A,BL,BR)
env.live(A)[4].co=Vector((0.3,0,0.2))
env.key_current(ctx, ob, A, force=True)
A.data.update_tag(); ob.data.update_tag(); ctx.view_layer.update()
h0=ev("head")
n0=set(e.name for e in env.envelopes(ob))
res=ops.duplicate_folder(ctx, ob, "Face", "Face flip", rename=False, flip=True)
new=[e for e in env.envelopes(ob) if e.name not in n0]
A2=next((e for e in new if len(env.env_layers(e))==2), None)
env.sync_all(ob); ctx.view_layer.update()
hn=[L.name for L in gp.layers if L.name.startswith("head") and L.name!="head"][0]
h1=ev(hn)
sx=h0[:,0]+h1[:,0]
print("x sums", np.round(sx[:5],4), "spread", np.ptp(sx), "z diff", np.abs(h0[:,2]-h1[:,2]).max())
check("flip: the bent + posed head copy is the exact mirror of the original", np.ptp(sx)<2e-3 and np.abs(h0[:,2]-h1[:,2]).max()<2e-3)
b2=env.bends(A2)
check("..its edge bend mirrored (x flips, z stays)", np.allclose(b2[1][0],[-0.4,0,-0.5],atol=1e-4))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
