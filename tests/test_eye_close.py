"""12-05: Puppet closes an eye all the way - the lid line never crosses itself or the lower lid (automatic check)"""
import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
env=importlib.import_module(mod+".envelope"); HT=importlib.import_module(mod+".harmony_tools")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
def crosses(P, Q=None):
    """any two segments cross (P with itself, or P with Q)"""
    A=P[:-1]; B=P[1:]
    C,D=(A,B) if Q is None else (Q[:-1],Q[1:])
    def orient(a,b,c): return np.sign((b[...,0]-a[...,0])*(c[...,1]-a[...,1])-(b[...,1]-a[...,1])*(c[...,0]-a[...,0]))
    a,b=A[:,None],B[:,None]; c,d=C[None],D[None]
    hit=(orient(a,b,c)*orient(a,b,d)<0)&(orient(c,d,a)*orient(c,d,b)<0)
    if Q is None:
        i,j=np.indices(hit.shape); hit&=np.abs(i-j)>1
    return bool(hit.any())
t=np.linspace(0,1,120)
up=np.c_[2*t-1, 0.5*np.sin(np.pi*t)]; lo=np.c_[2*t-1, -0.4*np.sin(np.pi*t)]
# the Puppet's mesh: outline + grid, like Make Deformer
a=np.linspace(0,2*np.pi,48,endpoint=False); O=np.c_[1.3*np.cos(a),0.9*np.sin(a)]
g=np.linspace(-1.2,1.2,13); G=np.array([[x,y] for x in g for y in np.linspace(-0.8,0.8,9) if (x/1.3)**2+(y/0.9)**2<0.9])
R2=np.vstack([O,G]); T=env.triangulate(np.c_[R2[:,0],np.zeros(len(R2)),R2[:,1]],48)
Wu=env.smooth_weights(R2,up,1.0,T); Wl=env.smooth_weights(R2,lo,1.0,T)
def dense(iw,m):
    idx,W=iw
    if idx is None: return W.astype(float)
    D=np.zeros((m,len(R2))); np.add.at(D,(np.repeat(np.arange(m),W.shape[1]),idx.ravel()),W.ravel()); return D
Wu,Wl=dense(Wu,len(up)),dense(Wl,len(lo))
pins_rest=[(-1,0),(1,0),(0,0.5),(0,-0.4)]
for nospin,label in (((2,),"No Spin on the upper lid pin"),((),"plain pins")):
    bad_self=bad_cross=False
    for s in np.linspace(0,1,21):
        pins=[(np.array(p,float),np.array(p,float)) for p in pins_rest]
        pins[2]=(pins[2][0], np.array([0, 0.5-0.88*s]))           # upper lid down to just above the lower lid
        Rn=HT._mls_rigid(R2.copy(),pins,1.0,nospin)
        U=up+Wu@(Rn-R2); Lw=lo+Wl@(Rn-R2)
        bad_self|=crosses(U); bad_cross|=crosses(U[5:-5],Lw[5:-5])
    print(label, "self-crossing:",bad_self,"crosses lower lid:",bad_cross)
    if nospin:
        check(f"{label}: closing all the way, the upper lid never loops", not bad_self)
        check(f"{label}: ..and never goes through the lower lid", not bad_cross)
print("ALL OK" if ok else "SOME FAILED")
