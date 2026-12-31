"""Observed tabletop -> purely virtual FR3 route. No hardware transport.
All workspace coordinates in mm. Collision checks are sampled approximations.
"""
from dataclasses import dataclass
import math
import numpy as np
from twin import LIMITS,chain,mat

@dataclass
class Scene:
    centers:np.ndarray
    top:np.ndarray
    plates:np.ndarray
    boxes:np.ndarray
    points:np.ndarray
    fit:np.ndarray=None
    size:np.ndarray=None   # per camera, radius at the cup top and its growth per mm below
    @property
    def gap(self):return float(np.linalg.norm(self.centers[0]-self.centers[1]))

@dataclass
class Route:
    scene:Scene
    joints:np.ndarray
    tcp:np.ndarray
    times:np.ndarray
    goal:np.ndarray
    path:str
    clearance:float
    radius:float
    widths:np.ndarray=None
    approach:int=0
    attached:int=0
    tip:float=0.
    def width_at(self,t,initial):
        return float(np.interp(t,self.times,self.widths)) if self.widths is not None else initial
    def check(self,scene,initial,start):
        return all(clearance(self.joints[k],self.widths[k] if self.widths is not None else initial,scene,
                             bool(self.approach and k>=self.approach),self.tip)>=8 for k in range(start,len(self.joints)))
    @property
    def duration(self):return float(self.times[-1])
    def at(self,elapsed):
        i=int(np.clip(np.searchsorted(self.times,elapsed),1,len(self.times)-1))
        w=np.clip((elapsed-self.times[i-1])/(self.times[i]-self.times[i-1]),0.,1.)
        return self.joints[i-1]*(1-w)+self.joints[i]*w,i

# Installed fingertips reach below the controller TCP. Project notes give a 55 mm tool
# offset, both fixed cameras measured 60 to 64 mm on 2026-12-27.
TIP=60.
# How far the fingertips reach below the cup top. Recorded successful grasps of these
# cups closed with the TCP at Z 210 to 241 mm.
BITE=26.
# Closed this much narrower than the measured cup. These cups gave way by 20 to 45 mm at
# 0.5 N in 40 recorded grasps, so 9 mm is a light hold.
SQUEEZE=9.

def axis(points,plane,near):
    """Centre x y, top radius and taper of a cup from one camera. The visible side alone is off by a radius."""
    p=np.asarray(points,float);c=np.asarray(near,float)
    h=p[:,2]-np.column_stack([p[:,:2],np.ones(len(p))])@plane
    keep=(np.linalg.norm(p[:,:2]-c[:2],axis=1)<75)&(h>8)&(h<130)
    p,h=p[keep],h[keep]
    if len(p)<60:return None
    top=np.percentile(h,98);side=h<top-6
    q,g=p[side,:2],top-h[side]
    if len(q)<45:return None
    prior=np.array([0,0,23.,.15]);stiff=np.diag([1e-6,1e-6,len(q)/9,len(q)/.0049])
    x=np.array([*p[:,:2].mean(0),23.,.15])
    for _ in range(40):
        d=q-x[:2];r=np.linalg.norm(d,axis=1)+1e-9;e=r-x[2]-x[3]*g
        w=1/np.maximum(1,np.abs(e)/2.5)
        J=np.column_stack([-d/r[:,None],-np.ones(len(q)),-g]);A=J*w[:,None]
        step=np.linalg.solve(A.T@J+stiff,A.T@e+stiff@np.r_[0,0,x[2:]-prior[2:]])
        x=x-step
        if np.abs(step).max()<.01:break
    if not np.isfinite(x).all() or np.median(np.abs(e))>3.5 or not 16<x[2]<32 or np.linalg.norm(x[:2]-c[:2])>45:return None
    return x

def cup_centre(frames,centers):
    """Both camera estimates from axis(), or None when either fit is poor or they disagree."""
    rows=[axis(frames[i].points,frames[i].plane,c) for i,c in zip((0,2),centers)]
    if any(r is None for r in rows) or np.linalg.norm(rows[0][:2]-rows[1][:2])>28:return None
    return np.array(rows)

def cup_width(scene,below):
    """Cup diameter this far below its top. Depth noise only widens a cup, camera 01 by about
    6 mm, so the narrower camera is used. It matched the colour outline within 3 mm."""
    return float(2*min(r+k*below for r,k in scene.size))

def obstacles(points,plates):
    # Cluster dense 30 mm cells connected to the table. Suspended points
    # (including the physical arm) remain visible but are not modelled as solids.
    x,y,z=points.T
    above=z-np.max(np.column_stack([x,y,np.ones(len(x))])@plates.T,axis=1)
    keep=(x>=120)&(x<=990)&(abs(y)<470)&(above>23)&(above<550)
    if not keep.any():return np.empty((0,2,3))
    vox=np.floor(np.column_stack([x[keep],y[keep],above[keep]])/30).astype(int)
    keys,inv,count=np.unique(vox,axis=0,return_inverse=True,return_counts=True)
    # Grow upwards per column before joining lateral neighbours. This keeps a
    # suspended arm from becoming one large solid box via its wrist.
    pending={}
    for j,(a,b,c) in enumerate(keys):
        if count[j]>=3 and (c<=2 or (a,b,c-1) in pending):
            pending[a,b,c]=j
    rows=[]
    while pending:
        k,idx=pending.popitem()
        stack=[k];ids=[idx]
        while stack:
            a,b,c=stack.pop()
            for d in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)):
                n=(a+d[0],b+d[1],c+d[2])
                if n in pending:
                    ids.append(pending.pop(n));stack.append(n)
        if min(keys[ids,2])>2 or sum(count[ids])<14:continue
        cloud=points[keep][np.isin(inv.ravel(),ids)]
        lo,hi=cloud.min(0),cloud.max(0)
        lo[2]=min(plates@np.r_[lo[:2],1])
        rows.append([lo-[8,8,0],hi+[8,8,8]])
    return np.array(rows,float).reshape(-1,2,3)

def observe(frames,centers,clouds,cup=False):
    centers=np.array(centers,float)
    if centers.shape!=(2,3) or not np.isfinite(centers).all() or np.linalg.norm(centers[0]-centers[1])>75:
        raise ValueError('两路表面位置相差过大，无法确定悬停位置')
    plates=np.array([frames[i].plane for i in (0,2)])
    top=centers.mean(0)
    heights=[np.percentile(clouds[i][:,2],95) for i in (0,2)]
    if abs(heights[0]-heights[1])>55:raise ValueError('两个视角的目标高度不一致')
    top[2]=max(heights)
    fit=cup_centre(frames,centers) if cup else None
    size=None
    if fit is not None:fit,size=fit[:,:2],fit[:,2:];top[:2]=fit.mean(0);top[2]=np.mean(heights)
    h=plates@np.r_[top[:2],1.]
    if (not np.isfinite(top).all() or abs(h[0]-h[1])>35 or not 12<top[2]-max(h)<400
        or not 160<top[0]<960 or abs(top[1])>450):
        raise ValueError('目标超出可复核的桌面区域')
    pts=np.vstack([frames[i].points for i in (0,2)])
    boxes=obstacles(pts,plates)
    # The selected target is always included, even if not grounded in the samples.
    sample=np.vstack(list(clouds.values()))
    lo,hi=np.percentile(sample,[3,97],axis=0)
    lo[2]=min(h);hi[2]=max(top[2],hi[2])
    boxes=np.concatenate((boxes,[[lo,hi]]))
    return Scene(centers,top,plates,boxes,pts,fit,size)

def pose(q):return chain(q)[8]@mat(z=.1034)
def position(q):return pose(q)[:3,3]*1000

def inverse(q,goal,R):
    """Warm-started damped least squares using the FR3 revolute joint axes."""
    q=q.copy()
    lo,hi=np.array(LIMITS).T
    for _ in range(38):
        ms=chain(q)
        tip=ms[8]@mat(z=.1034)
        dr=R@tip[:3,:3].T
        err=np.r_[goal/1000-tip[:3,3],.16*np.array([dr[2,1]-dr[1,2],dr[0,2]-dr[2,0],dr[1,0]-dr[0,1]])]
        if np.linalg.norm(err)<.00012 and np.trace(dr)>2.99999:return q
        axes=np.array([m[:3,2] for m in ms[1:8]])
        origins=np.array([m[:3,3] for m in ms[1:8]])
        J=np.hstack([np.cross(axes,tip[:3,3]-origins),.32*axes]).T
        step=J.T@np.linalg.solve(J@J.T+.00016*np.eye(6),err)
        q=np.clip(q+np.clip(step,-.075,.075),lo+.002,hi-.002)
    raise ValueError('当前姿态无法到达，请调整高度、半径或起点')

# Along-link spheres, from upper arm through wrist, hand and TCP.
INDEX=np.array([1,3,4,5,7,8,9])
U=np.linspace(0.,1.,8)[None,:,None]
def envelope(q,width,tip=0.):
    ms=chain(q)
    pts=np.vstack([*[m[:3,3]*1000 for m in ms[:9]],(ms[8]@[0,0,.1034+tip/1000,1])[:3]*1000])[INDEX]
    xyz=pts[:-1,None]*(1-U)+pts[1:,None]*U
    radii=np.repeat([61,62,59,58,58,max(49,width/2+14)],8).astype(float)
    return xyz.reshape(-1,3),radii

def clearance(q,width,scene,contact=False,tip=0.):
    xyz,r=envelope(q,width,tip);flat=r.copy()
    if tip:flat[-4:]=10   # long thin fingers, wide sideways but not downwards
    height=xyz[:,2]-np.max(np.column_stack([xyz[:,:2],np.ones(len(xyz))])@scene.plates.T,axis=1)
    d=float(np.min(height-flat))
    if len(scene.boxes):
        low,high=scene.boxes[:,0],scene.boxes[:,1]
        diff=np.maximum(0,np.maximum(low-xyz[:,None],xyz[:,None]-high))
        gaps=np.linalg.norm(diff,axis=2)-r[:,None]
        if tip:gaps[-4:]=np.maximum(np.linalg.norm(diff[-4:,:,:2],axis=2)-r[-4:,None],diff[-4:,:,2]-10)
        if contact:
            # Only distal finger samples may contact the selected cup. Include
            # duplicate, bounded table clusters of that cup, never nearby solids.
            top=scene.top
            target=(np.linalg.norm((low[:,:2]+high[:,:2])/2-top[:2],axis=1)<40)
            target &= ((high[:,:2]-low[:,:2])<=125).all(axis=1)&(abs(high[:,2]-top[2])<32)
            target &= ((low[:,:2]<=top[:2])&(high[:,:2]>=top[:2])).all(axis=1)
            gaps[-6:,target]=np.inf
        d=min(d,float(gaps.min()))
    # Check non-neighbouring distal/proximal link groups.
    a,b=xyz[:16],xyz[32:]
    return min(d,float((np.linalg.norm(a[:,None]-b,axis=2)-r[:16,None]-r[None,32:]).min()))

def candidates(start,goal,radius,clockwise):
    suffix=[]
    if radius:
        angles=np.linspace(0,math.tau,41)*(-1 if clockwise else 1)
        suffix=[goal+np.array([radius*math.cos(a),radius*math.sin(a),0]) for a in angles]+[goal]
    # Prefer a horizontal approach then a vertical descent. Try a direct
    # approach, an elevated bridge and lateral offsets on either side.
    for label,path in [('水平接近',[np.r_[goal[:2],start[2]]]),('斜线接近',[])]:
        yield label,[*path,goal,*suffix]
    for rise in (80,155):
        z=max(start[2],goal[2])+rise
        yield '抬升绕行',[np.r_[start[:2],z],np.r_[goal[:2],z],goal,*suffix]
    for off in (160,-160,265,-265):
        via=(start+goal)/2
        side=(goal-start)[:2][::-1]*[-1,1]
        via[:2]+=side*off/max(1,np.linalg.norm(side))
        via[2]=max(start[2],goal[2])
        yield '侧向绕行',[via,goal,*suffix]

def plan(scene,seed,width,height,radius=0,clockwise=True,cancelled=lambda:False,grasp=False,box=None,tip=0.):
    q0=np.asarray(seed,float)
    lo,hi=np.array(LIMITS).T
    if q0.shape!=(7,) or not np.isfinite(q0).all() or np.any(q0<lo) or np.any(q0>hi) or not 0<=width<=80:
        raise ValueError('起点超出关节或夹爪范围')
    if not 85<=height<=400 or not (radius==0 or 25<=radius<=180):
        raise ValueError('悬停高度可选 85 到 400 毫米，环绕半径可选 25 到 180 毫米')
    R=pose(q0)[:3,:3]
    if R[2,2]>-.70:raise ValueError('请先将夹爪调整到朝下姿态')
    start=position(q0);goal=scene.top+[0,0,height]
    initial=clearance(q0,width,scene,tip=tip)
    if initial<8:raise ValueError('起点离桌面或障碍物太近，请先抬高')
    reasons=[]
    routes=list(candidates(start,goal,radius,clockwise))
    if tip:routes[0],routes[1]=routes[1],routes[0]   # the straight line is the shortest on the real arm
    for label,waypoints in routes:
        qs=[q0];coords=[start];times=[0.];margin=initial
        try:
            if box is not None and any(np.any(v<box[0]) or np.any(v>box[1]) for v in waypoints):
                raise ValueError('路径超出真机工作范围')
            for end in waypoints:
                begin=coords[-1]
                length=np.linalg.norm(end-begin)
                if length<.25:continue
                n=max(2,math.ceil(length/10))
                for pt in np.linspace(begin,end,n+1)[1:]:
                    if cancelled():raise InterruptedError()
                    q=inverse(qs[-1],pt,R)
                    diff=abs(q-qs[-1]).max()
                    if diff>.15:raise ValueError('关节变化不连续')
                    for v in ((q+qs[-1])/2,q):
                        margin=min(margin,clearance(v,width,scene,tip=tip))
                        if margin<8:raise ValueError('路径与桌面或障碍包围盒过近')
                    times.append(times[-1]+max(length/n/85,diff/.65))
                    qs.append(q);coords.append(position(q))
            if len(qs)==1:
                times.append(.5);qs.append(q0);coords.append(start)
            if np.linalg.norm(coords[-1]-goal)>.5:raise ValueError('终点偏差过大')
            path=Route(scene,np.array(qs),np.array(coords),np.array(times),goal,label,margin,radius,tip=tip)
            if not grasp:return path
            break
        except ValueError as ex:reasons.append(str(ex))
    else:raise ValueError('候选路线均未通过。'+reasons[0])
    return grasp_preview(path,width,cancelled)

def grasp_preview(path,width,cancelled):
    """Kinematic proxy only. No force estimate or hardware grasp command."""
    sc=path.scene
    if path.radius or not len(sc.boxes) or pose(path.joints[-1])[2,2]>-.97:
        raise ValueError('抓取需要朝下的夹爪和独立的杯子目标。')
    lo,hi=sc.boxes[-1]
    depth=sc.top[2]-max(sc.plates@np.r_[sc.top[:2],1])
    if depth<45:raise ValueError(f'杯子只比桌面高 {depth:.0f} mm，太矮，夹不住。')
    if path.tip and sc.fit is None:raise ValueError('杯子轮廓没看清，算不准中心。请移开旁边的遮挡物后再说一次。')
    if max((hi-lo)[:2])>125:raise ValueError(f'目标看起来有 {max((hi-lo)[:2]):.0f} mm 宽，可能和旁边的物体连在一起，请把它们分开。')
    # Estimate the upper cross section along the hand closing axis.
    R=pose(path.joints[-1])[:3,:3]
    cloud=sc.points
    near=cloud[(np.linalg.norm(cloud[:,:2]-sc.top[:2],axis=1)<49)&(abs(cloud[:,2]-sc.top[2])<23)]
    if len(near)<6:raise ValueError('杯沿采样太少，无法估计开度。')
    size=float(np.ptp(np.percentile(near@R[:,1],[4,96])))
    if path.tip:size=float(np.clip(size,18,60))
    if not 18<=size<=77:raise ValueError('估计夹持宽度超出仿真模型范围。')
    qs=list(path.joints);coords=list(path.tcp);times=list(path.times);widths=[width]*len(qs)
    def append(q,w,seconds):
        if cancelled():raise InterruptedError()
        if abs(q-qs[-1]).max()>.15:raise ValueError('下探关节变化不连续。')
        for v in ((q+qs[-1])/2,q):
            d=clearance(v,max(w,widths[-1]),sc,True,path.tip)
            if d<8:raise ValueError('下探时与桌面、腕部或邻近物体间隙不足。')
            path.clearance=min(path.clearance,d)
        qs.append(q);times.append(times[-1]+seconds);coords.append(position(q));widths.append(w)
    path.approach=len(qs)
    append(qs[-1],80,.4)
    target=sc.top-[0,0,BITE-path.tip if path.tip else 8]
    for pt in np.linspace(path.goal,target,22)[1:]:
        q=inverse(qs[-1],pt,R)
        append(q,80,max(.115,abs(q-qs[-1]).max()/.65))
    append(qs[-1],size,.58)
    path.attached=len(qs)-1
    for q in qs[path.approach:-2][::-1]:append(q,size,max(.10,abs(q-qs[-1]).max()/.65))
    path.joints=np.array(qs);path.times=np.array(times);path.tcp=np.array(coords)
    path.widths=np.array(widths);path.path='接近 · 下探 · 合爪 · 提起'
    return path
