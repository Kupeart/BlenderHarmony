import bpy, addon_utils, importlib, numpy as np, math
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); mk=importlib.import_module(mod+".masks")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("C"); ob=bpy.data.objects.new("C",gp); sc.collection.objects.link(ob); sc.bh_character=ob
ctx.view_layer.objects.active=ob
def mat(name, col):
    m=bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m); g=m.grease_pencil
    g.show_fill=True; g.fill_color=col; g.show_stroke=False; gp.materials.append(m); return len(gp.materials)-1
red=mat("red",(1,0,0,1)); grn=mat("green",(0,1,0,1)); blu=mat("blue",(0,0,1,1))
def sq(name,x0,z0,x1,z1,mi):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate([(x0,0,z0),(x1,0,z0),(x1,0,z1),(x0,0,z1)]): d.attributes["position"].data[i].vector=p
    d.strokes[0].cyclic=True; d.strokes[0].material_index=mi
    a=d.attributes.get("fill_id") or d.attributes.new("fill_id","INT","CURVE"); a.data[0].value=1
    return L
head=sq("Head",-2,-2,0,2,red)          # left half
paint=sq("FacePaint",-2,-2,2,0,grn)    # bottom half (raw, spills right of the head)
shade=sq("Shade",-2,-2,2,2,blu)        # full square, top
t=nodes.tree_for(ob); nodes.build_tree(t)
dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
comp=next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode")
def mask_node(target):
    m=t.nodes.new("BH_MaskNode")
    for l in list(dn[target].outputs[0].links): t.links.remove(l)
    t.links.new(dn[target].outputs[0], m.inputs[0]); return m
m1=mask_node("FacePaint"); t.links.new(dn["Head"].outputs[0], m1.inputs[1])
m2=mask_node("Shade"); t.links.new(m1.outputs[0], m2.inputs[1])      # the MASK's output as the matte
row={s.name:s for s in comp.inputs}
t.links.new(m1.outputs[0], row["FacePaint"]); t.links.new(m2.outputs[0], row["Shade"])
nodes.apply_tree(t)
print("masks", {L.name: mk.masks_of(L) for L in gp.layers}, "chains", mk.chains(ob), "holes", mk.holes_map(ob))
check("chain recorded: Shade uses FacePaint's masked result", mk.chains(ob).get("Shade")==["FacePaint"])
hole=next(iter(mk.holes_map(ob)), None)
check("..a hidden mask-area layer for Head, used inverted on Shade", hole is not None and (hole, True) in mk.masks_of(gp.layers["Shade"]) and ("FacePaint", False) in mk.masks_of(gp.layers["Shade"]))
check("..the helper is not a part (no node, no Composite row)", hole not in [n.layer_name for n in t.nodes if n.bl_idname=="BH_DrawingNode"] and hole not in [s.name for s in comp.inputs])
nodes.build_tree(t)
m2b=next(n for n in t.nodes if n.bl_idname=="BH_MaskNode" and n.get("bh_target")=="Shade")
check("..rebuilt tree shows the chain link (Mask Out -> Matte)", any(l.from_node.bl_idname=="BH_MaskNode" for l in m2b.inputs[1].links))
# render: Shade (blue, top) only where FacePaint shows (= bottom-left)
for L in gp.layers:
    if L.name in ("Head","FacePaint"): L.opacity=0.0
cam_d=bpy.data.cameras.new("cam"); cam_d.type='ORTHO'; cam_d.ortho_scale=6
cam=bpy.data.objects.new("cam",cam_d); sc.collection.objects.link(cam); sc.camera=cam
cam.location=(0,-10,0); cam.rotation_euler=(math.pi/2,0,0)
sc.render.resolution_x=sc.render.resolution_y=60; sc.render.engine='BLENDER_EEVEE'; sc.render.film_transparent=True
sc.render.filepath="/tmp/bh_tests/def/chain.png"; bpy.ops.render.render(write_still=True)
img=bpy.data.images.load(sc.render.filepath); px=np.array(img.pixels[:]).reshape(60,60,4)
q=lambda r,c: round(float(px[r,c,3]),1)
print("TL",q(40,20),"TR",q(40,40),"BL",q(20,20),"BR",q(20,40))
X=gp.layers["Head · Mask Area"]
dX=X.frames[0].drawing
print("helper curves", len(dX.curve_offsets)-1, "fill", [a.value for a in dX.attributes["fill_id"].data], "hide", [a.value for a in dX.attributes["hide_stroke"].data] if dX.attributes.get("hide_stroke") else None, "mat", [a.value for a in dX.attributes["material_index"].data])
for L in gp.layers: L.hide = L.name!="Head · Mask Area"
X.opacity=1.0; X.use_masks=False
bpy.ops.render.render(write_still=True); img2=bpy.data.images.load(sc.render.filepath, check_existing=False); px2=np.array(img2.pixels[:]).reshape(60,60,4)
print("HELPER alone: TL",round(float(px2[40,20,3]),1),"TR",round(float(px2[40,40,3]),1),"BL",round(float(px2[20,20,3]),1),"BR",round(float(px2[20,40,3]),1))
for L in gp.layers: L.hide=False
X.opacity=0.0
check("render: the shade shows only inside FacePaint AND the head (bottom-left)", q(20,20)>0.5 and q(20,40)<0.1 and q(40,20)<0.1 and q(40,40)<0.1)
# unchain: link Head directly -> helper goes away
for l in list(m2b.inputs[1].links): t.links.remove(l)
t.links.new(next(n for n in t.nodes if n.bl_idname=="BH_DrawingNode" and n.layer_name=="Head").outputs[0], m2b.inputs[1])
nodes.apply_tree(t)
check("plain matte again: no chain, helper removed", not mk.chains(ob) and not mk.holes_map(ob) and gp.layers.get("Head"+mk.HOLE_SUFFIX) is None)
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
