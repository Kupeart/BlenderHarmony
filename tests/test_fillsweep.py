import bpy, addon_utils, numpy as np
addon_utils.enable("bl_ext.user_default.blender_harmony", default_set=False)
from bl_ext.user_default.blender_harmony import tools2d as T
gp=bpy.data.grease_pencils.new("g"); ob=bpy.data.objects.new("o",gp); bpy.context.scene.collection.objects.link(ob)
L=gp.layers.new("L"); fr=L.frames.new(1); d=fr.drawing
d.add_strokes([20, 20])
pos=d.attributes["position"]; rad=d.attributes.get("radius") or d.attributes.new("radius","FLOAT","POINT")
xs=np.linspace(0,1,20)
P1=np.c_[xs, np.zeros(20), np.zeros(20)]                       # open line
th=np.linspace(0,2*np.pi,20); P2=np.c_[0.3*np.cos(th)+3, np.zeros(20), 0.3*np.sin(th)]   # closed loop
pos.data.foreach_set("vector", np.vstack([P1,P2]).astype(np.float32).ravel())
rad.data.foreach_set("value", np.full(40,0.05,np.float32))
T.brush_to_shapes(ob, d, [0,1], 'FILL', 0.35)
from bl_ext.user_default.blender_harmony import curvedata as cd
D=cd.read(d); p=D.p("position")
a,b=D.curve_range(0); Q=p[a:b]
print("line: pts",b-a,"z-span %.3f"%(Q[:,2].max()-Q[:,2].min()),"x-span %.3f"%(Q[:,0].max()-Q[:,0].min()))
a,b=D.curve_range(1); Q=p[a:b]
print("loop: pts",b-a,"z-span %.3f"%(Q[:,2].max()-Q[:,2].min()))
cyc=D.c("cyclic",False,'BOOLEAN'); hide=D.c("hide_stroke",False,'BOOLEAN'); fid=D.c("fill_id",0,'INT')
print("cyclic",list(cyc),"hidden",list(hide),"fill",list(fid))
ok = abs(np.ptp(p[D.curve_range(0)[0]:D.curve_range(0)[1]][:,2])-0.1)<0.02
print("RESULT", "PASS" if ok else "FAIL")
n0=len(d.curve_offsets)-1
fid_before=list(cd.read(d).c("fill_id",0,'INT'))
T.send_to_back(d,[1])
D2=cd.read(d); print("after back: fill ids", list(D2.c("fill_id",0,'INT')), "was", fid_before)
print("RESULT2", "PASS" if list(D2.c("fill_id",0,'INT'))==fid_before[::-1] else "FAIL")
