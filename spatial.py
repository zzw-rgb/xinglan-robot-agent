"""Session-local spatial observations. Read-only, millimetres, no planner interface."""
import base64
from collections import deque
from dataclasses import dataclass
import time
import numpy as np
from dual_view import SERIALS

VIEWS=(0,2)
Y,X=np.mgrid[2:480:4,2:640:4]
PROBE=np.array([500.,0.,1.])

@dataclass
class Frame:
    arrived:float
    stamp:int
    points:np.ndarray
    colors:np.ndarray
    plane:np.ndarray
    noise:float

def tabletop(points):
    # Local station prior, z = ax + by + c. Seed at the mode, reject off-plane
    # points, then require broad support near the common inspection region.
    region=points[(points[:,2]>-50)&(points[:,2]<220)&(points[:,0]>150)&(points[:,0]<950)&(abs(points[:,1])<520)]
    if len(region)<180:raise ValueError('桌面深度不足')
    xy=np.column_stack((region[:,:2],np.ones(len(region))))
    z=region[:,2]
    mode=np.argmax(np.bincount(np.rint(z/10).astype(int)+5))*10-50
    error=z-mode
    for limit in (38,21,13):
        good=abs(error)<=limit
        if good.sum()<max(150,.28*len(region)) or np.ptp(xy[good,:2],axis=0).min()<180:
            raise ValueError('桌面覆盖不足')
        model,_,rank,_=np.linalg.lstsq(xy[good],z[good],rcond=None)
        if rank<3 or np.linalg.norm(model[:2])>.20:raise ValueError('平面倾斜异常')
        error=z-xy@model
    noise=float(np.median(abs(error[good])))
    if noise>8:raise ValueError('平面波动大')
    return model,noise

def decode(i,data,cal,now):
    if i not in VIEWS or data['serial']!=SERIALS[i]:raise ValueError('序列号不符')
    meta=cal[SERIALS[i]]
    k=np.asarray(meta['camera_K'],float)
    T=np.asarray(meta['T_base_color_approx'],float)
    intrinsic=np.array([k[0,0],k[1,1],k[0,2],k[1,2]])
    if np.shape(data['K'])!=(4,) or not np.allclose(intrinsic,data['K'],atol=.05,rtol=0):
        raise ValueError('内参不符')
    R=T[:3,:3]
    if (T.shape!=(4,4) or not np.isfinite(T).all() or not np.allclose(R.T@R,np.eye(3),atol=.001)
            or np.linalg.det(R)<.999 or not np.allclose(T[3],[0,0,0,1])):
        raise ValueError('外参异常')
    raw=base64.b64decode(data['pixels'],validate=True)
    if len(raw)!=X.size*5:raise ValueError('深度包不完整')
    z=np.frombuffer(raw,'<u2',X.size).reshape(X.shape).astype(float)
    rgb=np.frombuffer(raw,'u1',offset=X.size*2).reshape(-1,3)
    fx,fy,cx,cy=intrinsic
    coords=np.stack(((X-cx)*z/fx,(Y-cy)*z/fy,z),axis=-1).reshape(-1,3)
    points=coords@R.T+T[:3,3]*1000
    x,y,h=points.T
    mask=(coords[:,2]>150)&(coords[:,2]<1800)&(x>-100)&(x<1100)&(abs(y)<680)&(h>-90)&(h<980)
    points=points[mask]
    plane,noise=tabletop(points)
    return Frame(now,int(data['stamp']),points,rgb[mask],plane,noise)

class Map:
    def __init__(self,cal):
        self.cal=cal
        self.frames={}
        self.errors={}
        self.revision=0
    def reset(self):
        self.frames.clear()
        self.errors.clear()
        self.revision+=1
    def put(self,i,packet):
        self.revision+=1
        try:
            f=decode(i,packet,self.cal,time.monotonic())
            if i in self.frames and self.frames[i].stamp>=f.stamp:raise ValueError('帧顺序异常')
            self.frames[i]=f
            self.errors.pop(i,None)
        except (KeyError,IndexError,TypeError,ValueError,OverflowError,np.linalg.LinAlgError) as e:
            self.frames.pop(i,None)
            self.errors[i]=str(e) if type(e)==ValueError and len(str(e))<12 else '参数或帧异常'
    def check(self,i,checks):
        if i in self.errors:return self.errors[i]
        if i not in self.frames:return '等待深度'
        if time.monotonic()-self.frames[i].arrived>1.45:return '画面过期'
        if not checks.get(i,'').startswith('参考差'):return checks.get(i) or '复核中'
        return ''
    def quality(self,checks):
        for i in VIEWS:
            reason=self.check(i,checks)
            if reason:return f'0{i+1} {reason}',None
        a,b=(self.frames[i] for i in VIEWS)
        if abs(a.stamp-b.stamp)>620:return '帧时间差过大',None
        diff=a.plane-b.plane
        gap=float(abs(PROBE@diff))
        if gap>35 or np.linalg.norm(diff[:2])>.15:return '桌面不一致',gap
        return '',gap

class Memory:
    """One explicit baseline per named query, never a fused position."""
    def __init__(self):
        self.refs={}
        self.reset()
    def reset(self):
        self.samples=deque(maxlen=5)
        self.current=None
        self.why='等待目标'
    def push(self,key,stamps,centers):
        pair=np.array([centers[i] for i in VIEWS])
        if pair.shape!=(2,3) or not np.isfinite(pair).all() or np.linalg.norm(pair[0]-pair[1])>110:
            self.reset();self.why='两路目标不一致';return
        if self.samples:
            old,prev,_=self.samples[-1]
            if old!=key or any(b-a>900 or b<a for a,b in zip(prev,stamps)):self.reset()
            elif any(b==a for a,b in zip(prev,stamps)):return
        self.samples.append((key,stamps,pair))
        self.current=None
        self.why=f'稳定采样 {len(self.samples)}/5'
        if len(self.samples)<5:return
        arr=np.stack([p for _,_,p in self.samples])
        med=np.median(arr,axis=0)
        if np.linalg.norm(arr-med,axis=2).max()>18:
            self.why='目标仍在波动';return
        self.current=med
        self.why=''
    def save(self,key,name):
        if self.current is None or self.samples[-1][0]!=key:return False
        self.refs.pop(key,None)
        self.refs[key]=(name,time.strftime('%m-%d %H:%M:%S'),self.current.copy())
        return True
    def compare(self,key):
        if key not in self.refs:return '还没有位置参考',None
        if self.current is None or self.samples[-1][0]!=key:return self.why or '等待同一目标',None
        delta=self.current-self.refs[key][2]
        lengths=np.linalg.norm(delta,axis=1)
        if lengths.max()<20:result='未见明显位移'
        elif lengths.min()>=35 and np.linalg.norm(delta[0]-delta[1])<=25:result='两路均观察到位移'
        else:result='变化不确定'
        return result,lengths
