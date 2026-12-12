"""12-05: the deformer calculation - smooth thin-plate field (few points) / smooth local field (dense meshes)"""
import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
env=importlib.import_module(mod+".envelope")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
rng=np.random.default_rng(3)
def kink(P):                                   # biggest turn between neighbour segments (degrees)
    v=np.diff(P,axis=0); a=np.arctan2(v[:,1],v[:,0]); da=np.abs((np.diff(a)+np.pi)%(2*np.pi)-np.pi); return float(np.degrees(da.max()))
for label, R2 in (("Envelope (8 outline + 2 inner)", np.array([[-1,-1],[0,-1.1],[1,-1],[1.1,0],[1,1],[0,1.1],[-1,1],[-1.1,0],[-0.3,0.1],[0.4,-0.2]],float)),
                  ("Puppet-size grid (~150 points)", None)):
    nc=8
    if R2 is None:
        a=np.linspace(0,2*np.pi,48,endpoint=False); O=np.c_[1.15*np.cos(a),1.15*np.sin(a)]
        g=np.linspace(-1,1,12); G=np.array([[x,y] for x in g for y in g if x*x+y*y<0.95])+rng.normal(0,0.01,(0,2)).sum()
        R2=np.vstack([O,G]); nc=48
    T=env.triangulate(np.c_[R2[:,0],np.zeros(len(R2)),R2[:,1]], nc)
    t=np.linspace(0,2*np.pi,400); Q=np.c_[0.7*np.cos(t),0.45*np.sin(t)]          # an eye outline (dense line)
    idx,W=env.smooth_weights(R2,Q,1.0,T)
    Wd=W if idx is None else np.zeros((len(Q),len(R2)))
    if idx is not None: np.add.at(Wd,(np.repeat(np.arange(len(Q)),W.shape[1]),idx.ravel()),W.ravel())
    check(f"{label}: weights sum to 1", np.allclose(Wd.sum(1),1,atol=1e-4))
    A=np.array([[np.cos(0.5),-np.sin(0.5)],[np.sin(0.5),np.cos(0.5)]])*1.3
    Rm=R2@A.T+[0.2,-0.1]
    check(f"{label}: turn + scale + move of the whole mesh = exactly the same on the drawing",
          np.allclose(Q+Wd@(Rm-R2), Q@A.T+[0.2,-0.1], atol=2e-3))
    # bend: one side's points go up, a smooth wave
    Dv=np.zeros_like(R2); Dv[:,1]=0.35*np.sin(2.2*R2[:,0])*np.exp(-R2[:,1]**2)
    Qs=Q+Wd@Dv
    i3,W3=env.weights(R2,T,Q); Wt=np.zeros_like(Wd); np.add.at(Wt,(np.repeat(np.arange(len(Q)),3),i3.ravel()),W3.ravel())
    Qt=Q+Wt@Dv
    ks,kt=kink(Qs),kink(Qt)
    print(label,"biggest corner along the line: smooth",round(ks,2),"deg  triangles",round(kt,2),"deg")
    check(f"{label}: bending gives no corners (smoother than triangles, < 2.5 deg between 400 samples)", ks<2.5 and ks<kt)
    if label.startswith("Envelope"):
        Pk=env.smooth_weights(R2,R2,1.0,T)[1]
        check(f"{label}: exact at the deformer points", np.allclose(Pk,np.eye(len(R2)),atol=1e-4))
        dead=(np.abs(Wd).max(0)<1e-3).sum()
        check(f"{label}: no dead deformer points (each one moves the drawing)", dead==0)
print("ALL OK" if ok else "SOME FAILED")
