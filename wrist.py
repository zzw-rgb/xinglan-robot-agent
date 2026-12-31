"""The last look from camera 02, which sits on the hand. No Qt, no transport, nothing moves.

Cameras 01 and 03 may be off by a centimetre together, and nothing in their own pictures tells. Camera 02 travels with the
fingers and stands 20 cm above the object, so what it says about "how far beside the fingers" is worth more. On the saved
pictures of the real table its height agrees with the touched table within a few mm, 01 and 03 are about 13 mm too low.
"""
import json
import numpy as np
from art import BASE
from scene_plan import TIP

SERIAL='000000000002'
ABOVE=95.        # mm fingertip above the object while looking. The lens is 108 higher, D435 needs about 180
ASIDE=25.       # mm towards the robot while looking, else the cup is at the lower edge of the picture
LEAST=80.        # lower than this the depth picture has holes
RIM=6.           # mm below the top that still counts as the top
NEAR=45.         # mm, an object further from where it should be is another one

def mount():
    """Camera in the controller's EE frame, mm. From 20 hand-eye pictures of 2026-09-16, 2.9 mm left out by turns."""
    T=np.array(json.loads((BASE/'assets/cup/review.json').read_text(encoding='utf8'))['wrist_'+SERIAL]['historical_T_EE_camera'],float)
    T[:3,3]*=1000;return T

def ring(p):
    """Centre and radius of the smallest circle around the points, a few strays left out."""
    c=np.median(p,axis=0);far=max(3,len(p)//40)
    for k in range(300):
        d=np.linalg.norm(p-c,axis=1);c=c+(p[np.argsort(d)[-far]]-c)*(.3/(1+k*.15))
    return c,float(np.percentile(np.linalg.norm(p-c,axis=1),97))

class Wrist:
    def __init__(self,T=None):self.T=mount() if T is None else np.asarray(T,float)
    def base(self,cloud,R,tcp):
        """Camera points to robot_base as the program counts it, where the fingertip is straight below the TCP."""
        R=np.asarray(R,float);p=np.asarray(cloud,float)@self.T[:3,:3].T+self.T[:3,3]
        lean=R[:,2]*(TIP/max(.5,-R[2,2]));lean[2]=0            # a hand that leans has its fingertips beside the TCP
        return p@R.T+np.asarray(tcp,float)-lean
    @staticmethod
    def spot(p,round_=True):
        """x y and top of one object seen from above, or None."""
        p=np.asarray(p,float)
        if len(p)<60:return
        top=float(np.percentile(p[:,2],97));t=p[p[:,2]>top-RIM,:2]
        if not round_:
            lo,hi=np.percentile(p[p[:,2]>top-40,:2],[3,97],axis=0);return np.r_[(lo+hi)/2,top]
        if len(t)<40:return
        c,r=ring(t)
        if not 15<r<34:return
        return np.r_[c,top]
