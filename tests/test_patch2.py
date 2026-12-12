import bpy, addon_utils, importlib, numpy as np
from mathutils import Matrix, Vector
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
core=importlib.import_module(mod+".core"); nodes=importlib.import_module(mod+".nodes"); ops=importlib.import_module(mod+".ops")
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
body=square("body",-1,-1,1,1); arm=square("arm",0,0,2,0.4); hand=square("hand",1.5,-0.2,2.5,0.6)
sc.frame_set(1); ctx.view_layer.update()
# --- fake ortho view looking along +Y: world x,z -> pixels (100 px per unit, origin at 300,300)
class R: width=600; height=600
class V: perspective_matrix=Matrix(((1/3,0,0,0),(0,0,1/3,0),(0,-1,0,0),(0,0,0,1)))
def px(x,z): return (300+x*100, 300+z*100)
hits=core.pick_layers(ctx, ob, R, V, px(0,-0.5))
check("click inside a fill (far from any line) picks the part", [h.name for h in hits]==["body"])
hits=core.pick_layers(ctx, ob, R, V, px(1.7,0.2))
check("overlap: all parts under the mouse, top first", [h.name for h in hits]==["hand","arm"])
a=core.pick_cycle(ctx, ob, R, V, px(1.7,0.2)); b=core.pick_cycle(ctx, ob, R, V, px(1.7,0.2)); c=core.pick_cycle(ctx, ob, R, V, px(1.7,0.2))
check("clicking again steps to the part underneath, then wraps", (a.name,b.name,c.name)==("hand","arm","hand"))
line_only=square("wire",-3,-3,-2,-2, fill=False)
check("unfilled shape: picked on its line between points", core.pick_layer(ctx, ob, R, V, px(-2.5,-3.0))==line_only)
check("unfilled shape: not picked in its empty middle", core.pick_layer(ctx, ob, R, V, px(-2.5,-2.5)) is None)
gp.layers.remove(line_only)
# --- pegs, hierarchy, share
pb=core.create_peg(ctx, ob, body, Vector((0,0,0))); pa=core.create_peg(ctx, ob, arm, Vector((0,0,0.2))); ph=core.create_peg(ctx, ob, hand, Vector((1.5,0,0.2)))
core.set_peg_parent(ctx, pa, pb); core.set_peg_parent(ctx, ph, pa)
tree=[(L.name,d) for L,d in core.layer_tree(ob)]
check("tree order + depth", tree==[("body",0),("arm",1),("hand",2)])
check("parent / children helpers", core.layer_parent_layer(ob,hand)==arm and core.layer_children(ob,body)==[arm])
eye=square("eye",-0.5,0.5,-0.2,0.8); pupil=square("pupil",-0.4,0.6,-0.3,0.7)
core.create_peg(ctx, ob, eye, Vector((-0.35,0,0.65)))
w_before=np.array(core.points_world(ob,pupil,ctx))
core.attach_layer_to_peg(ctx, ob, pupil, core.layer_peg(eye))
ctx.view_layer.update()
check("share peg: pupil now on eye's peg", core.layer_peg(pupil)==core.layer_peg(eye))
check("share peg: pupil did not move", np.allclose(np.array(core.points_world(ob,pupil,ctx)), w_before, atol=1e-5))
pe=core.layer_peg(eye); pe.location.x += 0.5; ctx.view_layer.update()
check("shared peg moves both", np.allclose(np.array(core.points_world(ob,pupil,ctx))[:,0], w_before[:,0]+0.5, atol=1e-4))
pe.location.x -= 0.5; ctx.view_layer.update()
# --- navigate
ops.select_part(ctx, ob, hand)
bpy.ops.bh.navigate(direction='PARENT'); check("B goes to parent", gp.layers.active==arm)
bpy.ops.bh.navigate(direction='CHILD'); check("Shift+B goes to child", gp.layers.active==hand)
# --- pivot fields
ops.select_part(ctx, ob, arm)
w_arm=np.array(core.points_world(ob,arm,ctx))
sc.bh_pivot=(0.3,0.25); ctx.view_layer.update()
loc=ob.matrix_world.inverted() @ pa.matrix_world.translation
check("Pivot X/Y fields move the pivot", abs(loc.x-0.3)<1e-5 and abs(loc.z-0.25)<1e-5)
check("...without moving the drawing", np.allclose(np.array(core.points_world(ob,arm,ctx)), w_arm, atol=1e-5))
# --- nodes
t=nodes.tree_for(ob)
kinds=sorted(n.bl_idname for n in t.nodes)
check("nodes: one per part + one per peg + composite", kinds.count("BH_DrawingNode")==5 and kinds.count("BH_PegNode")==4 and kinds.count("BH_CompositeNode")==1)
dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}; pn={n.peg.name:n for n in t.nodes if n.bl_idname=="BH_PegNode"}
check("nodes: hand drawing linked from its peg", dn["hand"].inputs[0].links and dn["hand"].inputs[0].links[0].from_node.peg==ph)
check("nodes: arm peg linked from body peg", pn[pa.name].inputs[0].links[0].from_node.peg==pb)
# user re-links: hand peg now hangs on body peg directly
for lk in list(pn[ph.name].inputs[0].links): t.links.remove(lk)
t.links.new(pn[pb.name].outputs[0], pn[ph.name].inputs[0])
w_hand=np.array(core.points_world(ob,hand,ctx))
nodes.apply_tree(t); ctx.view_layer.update()
check("node link -> hierarchy changes in the scene", ph.parent==pb)
check("...and the drawing did not jump", np.allclose(np.array(core.points_world(ob,hand,ctx)), w_hand, atol=1e-5))
# cycle refused
pn={n.peg.name:n for n in t.nodes if n.bl_idname=="BH_PegNode"}
for lk in list(pn[pb.name].inputs[0].links): t.links.remove(lk)
t.links.new(pn[ph.name].outputs[0], pn[pb.name].inputs[0])
nodes.apply_tree(t)
check("a loop is refused (body stays top level)", pb.parent is None)
pn={n.peg.name:n for n in t.nodes if n.bl_idname=="BH_PegNode"}
check("...and the tree shows the scene again", not pn[pb.name].inputs[0].links)
# cut drawing link -> detached, peg kept
dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
for lk in list(dn["arm"].inputs[0].links): t.links.remove(lk)
nodes.apply_tree(t)
check("cut link: arm off its peg, peg kept (it may be animated)", core.layer_peg(arm) is None and bpy.data.objects.get(pa.name) is not None)
# composite order
comp=next(n for n in t.nodes if n.bl_idname=="BH_CompositeNode")
def rows(): return [ (s.links[0].from_node.layer_name if s.links else None) for s in comp.inputs]
check("composite: one row per part, front first", rows()==[L.name for L in reversed(list(gp.layers))] and [s.name for s in comp.inputs]==rows())
before=[L.name for L in reversed(list(gp.layers))]
dn={n.layer_name:n for n in t.nodes if n.bl_idname=="BH_DrawingNode"}
# drag the last part's output onto row 0 -> they swap
t.links.new(dn[before[-1]].outputs[0], comp.inputs[0])
nodes.apply_tree(t)
want=[before[-1]]+before[1:-1]+[before[0]]
check("composite: dropping a part on another row swaps them", [L.name for L in reversed(list(gp.layers))]==want)
check("composite rows follow the new order", rows()==want)
# scene -> tree
gp.layers.new("tail"); nodes._on_depsgraph(sc); nodes._tree_sync_later()
check("new layer appears as a node", any(n.bl_idname=="BH_DrawingNode" and n.layer_name=="tail" for n in t.nodes))
gp.layers["tail"].name="tail2"; nodes._on_depsgraph(sc); nodes._tree_sync_later()
check("renamed layer keeps its node", any(n.bl_idname=="BH_DrawingNode" and n.layer_name=="tail2" for n in t.nodes) and not any(getattr(n,"layer_name","")=="tail" for n in t.nodes))
nodes.auto_layout(t)
check("auto layout runs", True)
# keymaps
kc=bpy.context.window_manager.keyconfigs.addon
pen=kc.keymaps.get("3D View Tool: Edit Grease Pencil, Pen")
check("W is in the Pen tool keymap", pen and any(k.idname=="bh.width_drag" for k in pen.keymap_items))
las=kc.keymaps.get("3D View Tool: Select Lasso")
check("point drag in the lasso tool keymap", las and any(k.idname=="bh.point_drag" for k in las.keymap_items))
print("RESULT:", "ALL PASS" if ok else "SOME FAILED")
