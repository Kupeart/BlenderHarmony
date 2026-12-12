import bpy, addon_utils, importlib, numpy as np
mod="bl_ext.user_default.blender_harmony"; addon_utils.enable(mod, default_set=True)
env=importlib.import_module(mod+".envelope")
ok=True
def check(n,c):
    global ok; ok&=bool(c); print(("PASS " if c else "FAIL ")+n)
# a tail: two bones along x; outline points above / below the bones
J=[np.array([0.0,0.0]),np.array([1.0,0.0]),np.array([2.0,0.0])]; par=[-1,0,1]
xs=np.linspace(0,2,201); P=np.r_[np.c_[xs,np.full_like(xs,0.15)], np.c_[xs,np.full_like(xs,-0.15)]]
ang=[0.0,0.0,np.radians(60)]
def kink(B):
    top=B[:201]; d=np.diff(top,axis=0); a=np.unwrap(np.arctan2(d[:,1],d[:,0])); return float(np.abs(np.diff(a)).max())
old=env.bones_deform(P,J,par,ang,[1,1,1],np.zeros(2),blend=1e-3)
new=env.bones_deform(P,J,par,ang,[1,1,1],np.zeros(2),blend=0.3)
print("sharpest turn per step (rad): blend 0", round(kink(old),3), "blend 0.3", round(kink(new),3))
check("Joint Blend: the bent tail turns round, not in a kink", kink(new) < kink(old)*0.5)
check("..far from the joint each bone still carries it (start stays, tip turned 60deg)", np.allclose(new[0],[0,0.15],atol=1e-3) and abs(np.degrees(np.arctan2(*(new[200]-new[150])[::-1]))-60)<3)
W=env.bone_weights(P,J,[(0,1),(1,2)],0.3)
check("..weights sum to 1", np.allclose(W.sum(1),1))
check("..at the joint the two bones share half and half", abs(W[100,0]-0.5)<0.05)
# (12-05) per joint: joint 1 sharp, the rest soft
Wl=env.bone_weights(P,J,[(0,1),(1,2)],[0.3,0.02,0.3])
Ws=env.bone_weights(P,J,[(0,1),(1,2)],[0.3,0.6,0.3])
zone=lambda W: int(((W[:201,0]>0.05)&(W[:201,0]<0.95)).sum())
print("blend zone width (samples): joint sharp", zone(Wl), "joint soft", zone(Ws))
check("Joint Blend per joint: a joint of its own can be sharp or soft", zone(Wl) < zone(Ws)//3)
sh=env.bones_deform(P,J,par,ang,[1,1,1],np.zeros(2),blend=[0.3,0.6,0.3])
check("..bones_deform takes the per-joint list", kink(sh) < kink(old)*0.5)
print("ALL OK" if ok else "SOME FAILED")
