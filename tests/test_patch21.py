import bpy, addon_utils, importlib, numpy as np
from mathutils import Matrix, Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); ops=importlib.import_module(mod+".ops")
sw=importlib.import_module(mod+".shape_watch")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
sc=bpy.context.scene; ctx=bpy.context
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
gp=bpy.data.grease_pencils.new("Bob"); ob=bpy.data.objects.new("Bob",gp); sc.collection.objects.link(ob)
ctx.view_layer.objects.active=ob; ob.select_set(True); sc.bh_character=ob
def square(name, x0, z0, x1, z1, fill=True):
    L=gp.layers.new(name); d=L.frames.new(1).drawing; d.add_strokes([4])
    for i,p in enumerate(((x0,0,z0),(x1,0,z0),(x1,0,z1),(x0,0,z1))): d.attributes["position"].data[i].vector=p
    d.strokes[0].cyclic=True
    if fill:
        a=d.attributes.get("fill_id") or d.attributes.new("fill_id","INT","CURVE"); a.data[0].value=1
    return L
head=square("head",-1,-1,1,1); eye=square("eye",-0.5,0,0,0.5)
sc.frame_set(1); ctx.view_layer.update()
class R: width=600; height=600
class V: perspective_matrix=Matrix(((1/3,0,0,0),(0,0,1/3,0),(0,-1,0,0),(0,0,0,1)))
def px(x,z): return (300+x*100, 300+z*100)
ph=core.create_peg(ctx, ob, head, Vector((0,0,-1))); pe=core.create_peg(ctx, ob, eye, Vector((-0.25,0,0.25)))
core.set_peg_parent(ctx, pe, ph)
# --- bug 4: eye inside the selected head
ops.select_part(ctx, ob, head); core.forget_pick()
m,w=ops.resolve_click(ctx, ob, R, V, px(-0.1,0.1))
check("head selected, press on the eye -> selects the eye", m=='SELECT' and w[0]==eye)
L=core.pick_cycle(ctx, ob, R, V, px(-0.1,0.1)); ops.select_part(ctx, ob, L)
check("eye's peg is now the selected peg", core.selected_peg(ctx, ob)==pe)
m,w=ops.resolve_click(ctx, ob, R, V, px(-0.1,0.1))
check("press again on the eye -> stays on the eye", m=='ON_SELECTED')
L=core.pick_cycle(ctx, ob, R, V, px(-0.1,0.1)); ops.select_part(ctx, ob, L)   # click w/o drag = step down
check("click again without dragging -> the head underneath", core.selected_peg(ctx, ob)==ph)
m,w=ops.resolve_click(ctx, ob, R, V, px(-0.1,0.1))
check("..and now pressing there keeps the head (not back to the eye)", m=='ON_SELECTED')
m,w=ops.resolve_click(ctx, ob, R, V, px(0.6,-0.6))
check("press on the head where nothing covers it -> keeps the head", m=='ON_SELECTED')
# pivot handle: larger target
p=core.to_screen(R,V,ph.matrix_world.translation)
check("pivot grabbed from 12 px away", ops.hit_handles(ctx, ob, R, V, (p.x+12,p.y))=='PIVOT')
# clicking another peg's pivot selects that peg
q=core.to_screen(R,V,pe.matrix_world.translation)
ops.select_part(ctx, ob, head)
m,w=ops.resolve_click(ctx, ob, R, V, (q.x,q.y))
check("click on another pivot -> selects that peg", m=='SELECT_PEG' and w==pe)
# --- group peg: box covers everything below it
grp=bpy.data.objects.new("Peg-group",None); grp[core.PEG_FLAG]=True; grp["bh_character"]=ob.name
core.peg_collection(ctx).objects.link(grp); core.set_peg_parent(ctx, ph, grp)
ops.select_peg(ctx, ob, grp)
check("group peg can be selected", core.selected_peg(ctx, ob)==grp)
check("group peg box = its children's drawings", set(core.peg_box_layers(ob, grp))=={head,eye})
check("group peg box corners exist", core.peg_box_corners(ctx, ob, grp) is not None)
core.set_peg_parent(ctx, ph, None); bpy.data.objects.remove(grp)
# --- P = hang on (creates pegs when missing)
arm=square("arm",2,0,3,0.3); hand=square("hand",3,0,3.5,0.3)
ops.select_part(ctx, ob, hand)
class Dummy: pass
dmy=Dummy(); dmy.ob=ob; dmy.layer=hand; dmy.action='HANG'; dmy.sel_peg=core.selected_peg(ctx, ob); dmy.report=lambda *a: None
okk=ops.BH_OT_pick_target.do(dmy, ctx, arm)
check("P (hang on) works when neither part has a peg yet", okk and core.layer_peg(hand) and core.layer_peg(hand).parent==core.layer_peg(arm))
# --- new part (Ctrl+N)
ops.select_part(ctx, ob, eye)
npeg0=len(core.all_pegs(ob))
L=ops.new_part(ctx, ob)
names=[x.name for x in gp.layers]
check("new part goes right above the selected part", names.index(L.name)==names.index("eye")+1)
check("new part (Ctrl+N) makes no peg of its own (it joins the picked part's peg, if any)", len(core.all_pegs(ob))==npeg0 and core.layer_peg(L)==core.layer_peg(eye))
check("new part has a frame to draw on", L.current_frame() is not None)
check("new part is the selected part", gp.layers.active==L)
# --- layer order arrows
before=[x.name for x in gp.layers]
bpy.ops.bh.layer_order(layer="eye", direction='UP')
after=[x.name for x in gp.layers]
check("▲ moves a part one step to the front", after.index("eye")==before.index("eye")+1)
# --- composite rows
t=nodes.tree_for(ob); nodes.build_tree(t)
comp=next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode")
check("composite has a row per part, front first", [s.name for s in comp.inputs]==[x.name for x in reversed(list(gp.layers))])
bpy.ops.bh.layer_order(layer="head", direction='UP'); nodes._on_depsgraph(sc); nodes._tree_sync_later()
check("rows follow ▲▼", [s.name for s in comp.inputs]==[x.name for x in reversed(list(gp.layers))])
# --- auto fill
mat=bpy.data.materials.new("Skin"); bpy.data.materials.create_gpencil_data(mat); mat.grease_pencil.show_fill=True; gp.materials.append(mat)
ob.active_material_index=len(gp.materials)-1
d=gp.layers["eye"].current_frame().drawing
n0=len(d.curve_offsets)-1
d.add_strokes([1])
sw.auto_fill(ob, d, range(n0, n0+1))
fid=core.curve_attr_array(d,"fill_id",np.int32); mi=core.curve_attr_array(d,"material_index",np.int32)
check("auto fill: a new Pen shape gets a fill right away", fid[n0]>0 and fid[n0]!=fid[0])
check("auto fill: ..and the current colour", mi[n0]==ob.active_material_index)
mat.grease_pencil.show_stroke=True; mat.grease_pencil.show_fill=False
d.add_strokes([1]); sw.auto_fill(ob, d, range(n0+1, n0+2))
check("auto fill: line-only colour -> no fill", core.curve_attr_array(d,"fill_id",np.int32)[n0+1]==0)
# --- auto weld
W=gp.layers.new("weld"); dw=W.frames.new(1).drawing
def put(drw, curves):
    drw.add_strokes([len(c) for c in curves]); k=0
    for c in curves:
        for p in c: drw.attributes["position"].data[k].vector=p; k+=1
gp.layers.active=W
bpy.ops.object.mode_set(mode='EDIT')
view=(None,None,R,V)
# close: last point dropped near its own start
put(dw, [[(-2,0,-2),(-1,0,-2),(-1,0,-1),(-2.03,0,-2.02)]])
sw._select_points(dw,[3]); dw=W.current_frame().drawing
sw.auto_weld(ctx, ob, W, dw, view); dw=W.current_frame().drawing
check("auto weld: end on its own start closes the shape", len(dw.curve_offsets)-1==1 and core.curve_attr_array(dw,"cyclic",bool)[0] and len(dw.attributes["position"].data)==3)
# join two open shapes end to start
W2=gp.layers.new("weld2"); d2=W2.frames.new(1).drawing; gp.layers.active=W2
put(d2, [[(0,0,-3),(1,0,-3)],[(1.02,0,-3.01),(2,0,-3),(2,0,-2)]])
d2=W2.current_frame().drawing; sw._select_points(d2,[1])
sw.auto_weld(ctx, ob, W2, d2, view); d2=W2.current_frame().drawing
pos=np.array([v.vector[:] for v in d2.attributes["position"].data])
check("auto weld: end on another open shape's end -> one shape", len(d2.curve_offsets)-1==1 and len(pos)==4)
# reversed case: start of new curve onto start of the other
W3=gp.layers.new("weld3"); d3=W3.frames.new(1).drawing; gp.layers.active=W3
put(d3, [[(0,0,-4),(1,0,-4),(2,0,-4)],[(3,0,-4),(0.01,0,-4.01)]])
d3=W3.current_frame().drawing; sw._select_points(d3,[4])
sw.auto_weld(ctx, ob, W3, d3, view); d3=W3.current_frame().drawing
pos=np.array([v.vector[:] for v in d3.attributes["position"].data])
check("auto weld: works in the other direction too", len(d3.curve_offsets)-1==1 and len(pos)==4 and np.allclose(sorted(pos[:,0]),[0,1,2,3],atol=1e-4))
# snap onto a point in the middle of another shape
W4=gp.layers.new("weld4"); d4=W4.frames.new(1).drawing; gp.layers.active=W4
put(d4, [[(0,0,-5),(1,0,-5),(2,0,-5)],[(1.03,0,-4),(1.02,0,-4.97)]])
d4=W4.current_frame().drawing; sw._select_points(d4,[4])
sw.auto_weld(ctx, ob, W4, d4, view); d4=W4.current_frame().drawing
check("auto weld: end on a middle point snaps exactly onto it", np.allclose(d4.attributes["position"].data[4].vector[:],(1,0,-5),atol=1e-5) and len(d4.curve_offsets)-1==2)
# --- auto lock
ops.select_part(ctx, ob, head)
check("auto lock: other parts locked while editing shapes", (not head.lock) and eye.lock and arm.lock)
sc.bh_autolock=False
check("auto lock off: everything unlocked", not any(x.lock for x in gp.layers))
sc.bh_autolock=True
bpy.ops.object.mode_set(mode='OBJECT')
# --- keymaps
kc=bpy.context.window_manager.keyconfigs.addon
pm=kc.keymaps.get("Grease Pencil Draw Mode")
check("Ctrl+N in Draw = new part", pm and any(k.idname=="bh.new_part" and k.type=='N' and k.ctrl for k in pm.keymap_items))
pen=kc.keymaps.get("3D View Tool: Edit Grease Pencil, Pen")
check("Ctrl+Shift+click in Pen = new shape", pen and any(k.idname=="bh.pen_new_shape" and k.ctrl and k.shift for k in pen.keymap_items))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
