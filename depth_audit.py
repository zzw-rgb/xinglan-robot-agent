"""Read-only comparison of downsampled aligned depth. Never modifies a reference or authorizes motion."""
import base64,copy
from collections import deque
import time
import numpy as np
from spatial import X,Y,VIEWS,PROBE,decode
from dual_view import SERIALS
from twin import BASE

WINDOW=13
def model_delta(raw,fresh):
    """Controller EE vs nominal twin, never a physical fingertip measurement."""
    if not fresh or not isinstance(raw,dict) or raw.get('error')!=0 or raw.get('mode')!='Idle':return None
    from scene_plan import position
    try:
        transform=np.asarray(raw['O_T_EE'],dtype=float)
        q=np.asarray(raw['q'],dtype=float)
        if transform.shape!=(16,) or q.shape!=(7,) or not np.isfinite(q).all() or not np.isfinite(transform).all():return None
        if not np.allclose(transform[3::4],[0,0,0,1],atol=1e-6):return None
        delta=position(q)-transform[12:15]*1000
        return round(float(np.linalg.norm(delta)),3) if np.isfinite(delta).all() else None
    except (KeyError,ValueError,TypeError,OverflowError):return None

def areas(i,r):
    if i==0:return ((Y<220)&(X<230)&(r>430)&(r<780),(X>325)&(X<505)&(Y>242)&(Y<430))
    if i==2:return ((Y<150)&(X>245)&(X<435)&(r>600)&(r<980),(Y>248)&(Y<425)&(X>355)&(X<541))
    raise ValueError('仅限固定机位')

def compare_zone(ref,now,mask):
    valid=mask&(ref>0)
    use=valid&(now>0)
    n=int(use.sum())
    if n<150 or n<.60*valid.sum():return None
    delta=np.abs(now[use].astype(float)-ref[use])
    return dict(valid=n,median_mm=round(float(np.median(delta)),1),
                over20_pct=round(float((delta>20).mean()*100),1))

def depth_packet(i,k,z):
    return dict(serial=SERIALS[i],K=k,stamp=0,pixels=base64.b64encode(
        np.rint(z).astype('<u2').tobytes()+bytes(X.size*3)))

class DepthAudit:
    def __init__(self,cal):
        self.cal=cal;self.first=copy.deepcopy(cal)       # the stored pictures belong to the places of the first day
        self.ref={}
        self.reset()
    def reset(self):
        self.windows={i:deque(maxlen=WINDOW) for i in VIEWS}
        self.results={};self.errors={};self.last={}
    def drop(self,i,msg):
        self.windows[i].clear()
        self.results.pop(i,None)
        self.errors[i]=msg
    def reference(self,i):
        if i not in self.ref:
            with np.load(BASE/'assets/cup'/f'train{i}.npz',allow_pickle=False) as data:
                z=np.rint(data['depth'][Y,X].astype(float)*float(np.asarray(data['sc']).item())*1000)
                k=data['K'].tolist()
            frame=decode(i,depth_packet(i,k,z),self.first,0.)
            self.ref[i]=(z,float(frame.plane@PROBE))
        return self.ref[i]
    def put(self,i,packet,world):
        if i not in VIEWS:return
        if i in world.errors or i not in world.frames:
            self.drop(i,world.errors.get(i,'等待深度'));return
        f=world.frames[i]
        if packet.get('serial')!=SERIALS[i] or packet.get('stamp')!=f.stamp:
            self.drop(i,'帧来源不一致');return
        old=self.last.get(i)
        # Several distinct frames can arrive within a single Windows clock tick.
        if old and (f.stamp<=old[0] or f.arrived<old[1]):
            self.drop(i,'帧顺序异常');return
        if old and (f.stamp-old[0]>1450 or f.arrived-old[1]>1.45):
            self.drop(i,'采集中断')
        self.last[i]=(f.stamp,f.arrived)
        try:
            ref,reference_height=self.reference(i)
            buf=base64.b64decode(packet['pixels'],validate=True)
            if len(buf)!=X.size*5:raise ValueError()
            z=np.frombuffer(buf,'<u2',X.size).reshape(X.shape).copy()
            rows=self.windows[i]
            rows.append(z)
            self.errors.pop(i,None)
            if len(rows)<WINDOW:return
            med=np.median(np.stack(rows),axis=0)
            frame=decode(i,depth_packet(i,packet['K'],med),self.cal,f.arrived)
            upper,table=[compare_zone(ref,med,r) for r in areas(i,ref)]
            h=float(frame.plane@PROBE)
            self.results[i]=dict(upper=upper,table=table,plane_mm=round(h,2),
                plane_delta_mm=round(h-reference_height,2),noise_mm=round(frame.noise,2))
        except (OSError,KeyError,ValueError,IndexError,TypeError,OverflowError,np.linalg.LinAlgError):
            self.drop(i,'基准或平面不可用')
    def snapshot(self,now=None):
        now=time.monotonic() if now is None else now
        cameras={}
        for i in VIEWS:
            status=self.errors.get(i,'')
            if i in self.last and not 0<=now-self.last[i][1]<1.45:status='读数已过期'
            data=self.results.get(i) if not status else None
            cameras[i]=dict(status=status or ('' if data else f'已采集 {len(self.windows[i])}/{WINDOW} 帧'),metrics=data)
        gap=None
        if all(cameras[i]['metrics'] for i in VIEWS) and abs(self.last[0][0]-self.last[2][0])<=620:
            gap=round(abs(self.results[0]['plane_mm']-self.results[2]['plane_mm']),2)
        return dict(cameras=cameras,gap_mm=gap,valid_for_motion=False)
    def describe(self):
        snap=self.snapshot()
        parts=[]
        for i,c in snap['cameras'].items():
            data=c['metrics']
            def fmt(k):return f"{data[k]['median_mm']:g} 毫米" if data[k] else '深度不足'
            parts.append(f'0{i+1} '+(f'上区差 {fmt("upper")}，桌面区差 {fmt("table")}' if data else c['status']))
        gap=snap['gap_mm']
        parts.append(f'双视角桌面估计相差 {gap:.1f} 毫米' if gap is not None else '暂无同步平面结果')
        return '。'.join(parts)+'。仅诊断，外参与指尖 TCP 未验收。'
