import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
ht=importlib.import_module(mod+".harmony_tools")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
# an upper eyelid: points along an arc; 3 pins on the lid (left corner, middle, right corner)
t=np.linspace(0,np.pi,41); V=np.c_[np.cos(t)[::-1]*1.0, np.sin(t)*0.6]      # left -> right, arched
corners=[np.array([-1.0,0.0]), np.array([1.0,0.0])]; mid=np.array([0.0,0.6])
# close the eye: the middle pin goes down to the corners' line and a bit below, corners stay
pins=[[corners[0],corners[0]],[mid,np.array([0.0,-0.25])],[corners[1],corners[1]]]
R=ht._mls_rigid(V,pins,1.0)
N=ht._mls_rigid(V,pins,1.0,nospin={0,1,2})
def crossings(P):
    """how often the line folds back on itself in x (a loop / twist)"""
    dx=np.diff(P[:,0]); return int((dx< -1e-6).sum())
print("rigid folds", crossings(R), "no-spin folds", crossings(N))
check("No Spin: the closed lid keeps going left -> right (no loop)", crossings(N)==0)
# (12-05) No Spin = affine MLS (move + squash, never turn on its own): a squash of all pins squashes exactly
Sq=np.diag([1.0,0.3])
Np=ht._mls_rigid(V,[[a,Sq@a+np.array([0.1,0.2])] for a,_ in pins],1.0,nospin={0,1,2})
print("squash error", float(np.abs(Np-(V@Sq.T+np.array([0.1,0.2]))).max()))
check("..No Spin pins squashed flat: the drawing squashes exactly with them (the closing lid lies flat)", float(np.abs(Np-(V@Sq.T+np.array([0.1,0.2]))).max())<0.01)
check("..the pins land where they were put", np.allclose(N[20],[0,-0.25],atol=0.02) and np.allclose(N[0],corners[0],atol=1e-3))
M=ht._mls_rigid(V,pins,1.0,nospin={1})
check("one No Spin pin: blends (near it like the shift, at the corners like before)", np.allclose(M[0],R[0],atol=0.02) and np.linalg.norm(M[20]-N[20])<np.linalg.norm(R[20]-N[20])+1e-9)
check("_remap_gone keeps the right pins after a delete", ht._remap_gone({0,2,3},{1})=={0,1,2})
print("ALL OK" if ok else "SOME FAILED")
