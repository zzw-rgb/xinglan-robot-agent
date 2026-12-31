"""Keeps the places of cameras 01 and 03 right while the program runs. Read-only: it looks and calculates, nothing moves.

As soon as the cameras are on and the arm stands still, the picture is laid over the arm (camera_pose.py). If a camera was
moved since last time, its place is worked out again from what it sees, in the background, and remembered for next time.
"""
import base64,copy,json,threading,time
from collections import deque
import numpy as np
import camera_pose as cp
from art import BASE
from dual_view import SERIALS

FILE=BASE/'camera_pose.json'
STILL=.0035          # rad, joints during one still picture
PICTURES=4           # per camera, their median is used
AGAIN=3.             # s between two looks while everything is fine
RETRY=4.             # s before the next try after a failed one
SHIFTED=14.          # mm at the worst place on the table, a camera that is off by more has been moved
NAMES={0:'01',2:'03'}

def pose(meta):
    T=np.array(meta['T_base_color_approx'],float);T[:3,3]*=1000;return T
def intrinsics(meta):
    k=np.asarray(meta['camera_K'],float);return np.array([k[0,0],k[1,1],k[0,2],k[1,2]])
def unpack(p):
    raw=base64.b64decode(p['pixels'],validate=True);n=cp.X.size
    if len(raw)!=n*5:raise ValueError()
    return np.frombuffer(raw,'<u2',n).reshape(cp.X.shape).astype(float),np.frombuffer(raw,'u1',offset=2*n).reshape(*cp.X.shape,3)

def judge(shots,T,before=None):
    """{camera: 'ok' | 'moved' | 'unsure'} for poses that are believed so far."""
    out={}
    if cp.SHAPE is None:cp.SHAPE=cp.Shape()
    for s in shots:
        t=T[s.camera]
        try:n,h=cp.find_table(cp.cloud(s.z,s.K))
        except cp.Unknown:out[s.camera]='unsure';continue
        up=t[:3,:3]@n;foot=t[:3,3]-h*up;xy=np.array([[350,-150],[350,150],[650,0.]])
        z=(up@foot-xy@up[:2])/up[2];off=abs(z-xy@cp.TABLE[:2]-cp.TABLE[2]).max()
        if off>28:out[s.camera]='moved';continue
        out[s.camera]='unsure'
        if s.q is None:continue
        if s.model is None:s.model=cp.SHAPE.at(s.q,s.width)
        share,on,through=cp.fits(s,t)
        if on+through>=300:out[s.camera]='ok' if share>.36 else 'moved'
    # Too little of the arm in the picture: do both cameras still see the same cups in the same places?
    if len(shots)==2 and 'moved' not in out.values() and 'unsure' in out.values():
        a,b=(cp.things(s,T[s.camera],cp.TABLE) for s in shots);gap=[np.linalg.norm(a[c]-b[c]) for c in a if c in b]
        sure=[i for i,v in out.items() if v=='ok']
        if gap and (sure or len(gap)>1):
            for i,v in out.items():
                if v=='unsure':out[i]='ok' if max(gap)<28 else 'moved'
    for s in shots:
        if out[s.camera]=='unsure' and before and s.camera in before:
            r=before[s.camera];both=(r>0)&(s.z>0)&(r<1400)
            if both.sum()>4000:out[s.camera]='ok' if (abs(r-s.z)[both]>20).mean()<.3 else 'moved'
    return out

class Eyes:
    def __init__(self,sight,file=FILE,thread=True):
        self.s=sight;self.m=sight.m;self.u=sight.u;self.file=file;self.thread=thread
        self.cal=sight.review.cal;self.first=copy.deepcopy(self.cal);self.custom=False
        self.server={};self.reference={};self.error={};self.on_change=lambda moved:None
        self.begin();self.load()
    def begin(self):
        """Cameras were switched on: whatever was true before has to be seen again."""
        self.state={};self.why='';self.rows={i:deque(maxlen=PICTURES) for i in cp.VIEWS};self.joints=deque(maxlen=90)
        self.job=None;self.next=0.;self.asked=0.;self.on=False;self.forced=False;self.tries=0;self.told=False;self.old=[];self.polished=False;self.doubt=False
    # Remembered between runs
    def load(self):
        try:
            d=json.loads(self.file.read_text(encoding='utf8'));T={}
            for i,sn in SERIALS.items():
                t=np.array(d['cameras'][sn]['T'],float)
                if t.shape!=(4,4) or not np.isfinite(t).all() or abs(t[:3,:3]@t[:3,:3].T-np.eye(3)).max()>1e-3:return
                T[i]=t;self.reference[i]=np.frombuffer(base64.b64decode(d['cameras'][sn]['depth']),'<u2').reshape(cp.X.shape).astype(float)
                self.error[i]=float(d['cameras'][sn]['error_mm'])
            self.put(T)
        except (OSError,ValueError,KeyError,TypeError):self.reference={};self.error={}
    def save(self):
        try:
            rows={SERIALS[i]:dict(T=self.believed()[i].tolist(),error_mm=round(self.error[i],1),depth=base64.b64encode(np.rint(self.reference[i]).astype('<u2').tobytes()).decode()) for i in cp.VIEWS}
            tmp=self.file.with_suffix('.tmp');tmp.write_text(json.dumps(dict(units='mm in robot_base',time=time.strftime('%Y-%m-%d %H:%M:%S'),cameras=rows)),encoding='utf8');tmp.replace(self.file)
        except (OSError,KeyError) as exc:self.u.log('相机位置没有存下来：'+type(exc).__name__)
    def believed(self):return {i:pose(self.cal[SERIALS[i]]) for i in cp.VIEWS}
    def put(self,T):
        for i,t in T.items():
            t=t.copy();t[:3,3]/=1000;self.cal[SERIALS[i]]['T_base_color_approx']=t.tolist()
        self.custom=True
    @property
    def working(self):
        """A task that has already used positions. While it still looks around they may be exchanged."""
        f=getattr(self.u,'field',None);c=getattr(f,'crew',None)
        return bool(getattr(f,'active',False)) and not (c and c.active and c.agent.phase=='看现场')
    # What the rest of the program asks
    @property
    def ready(self):return all(self.state.get(i)=='ok' for i in cp.VIEWS)
    @property
    def lost(self):return bool(self.why) and not self.ready
    def word(self,i,text):
        """Replaces the station check of the camera worker, which only knows where the cameras stood on the first day."""
        if i not in cp.VIEWS:return text
        self.server[i]=text;v=self.state.get(i)
        if not self.custom and not self.connected:return text          # nothing to measure against, the first day's places still count
        if v=='ok':return f'参考差 {self.error.get(i,8.):.0f} mm'
        if self.why:return '场景变化'
        return '正在对位'
    @property
    def connected(self):u=self.u;return bool(u.proc and u.raw and u.fresh('J'))
    def tell(self):
        for i,t in list(self.server.items()):self.m.checks[i]=self.word(i,t)
    def force(self):
        self.forced=True;self.tries=0;self.next=0.;self.why='';self.told=True;self.state={};self.tell()
    # Pictures and joints in
    def packet(self,i,p):
        if i not in cp.VIEWS or p.get('serial')!=SERIALS[i]:return
        try:z,rgb=unpack(p)
        except (ValueError,KeyError,TypeError):return
        self.rows[i].append((time.monotonic(),z,rgb,np.asarray(p['K'],float)))
    def still(self,now):
        """The joints when nothing moved for as long as the pictures took, else None. () when no arm is connected."""
        if not self.connected:return ()
        q=np.asarray(self.u.q,float)
        if now-self.u.ts.get('J',0.)>.6:return             # the executor reads slowly between two moves
        self.joints.append((now,q));old=[v for t,v in self.joints if t>now-1.9]
        if now-self.joints[0][0]<1.7 or np.ptp(old,axis=0).max()>STILL:return
        return q
    def tick(self,now):
        m=self.m
        if not m.proc or m.stopping or m.shared:
            if self.on:self.begin()
            return
        if not self.on:self.begin();self.on=True
        need=not self.ready or getattr(getattr(self.u,'field',None),'opened',False)
        fresh=[len(r)==PICTURES and now-r[0][0]<2.4 for r in self.rows.values()]
        if need and not any(r and now-r[-1][0]<2 for r in self.rows.values()) and now-self.asked>3:self.asked=now;m.proc.write(b'P')
        elif not need and self.asked and not self.s.space.enabled:self.asked=0.;m.proc.write(b'p')
        q=self.still(now)
        if self.job:
            job=self.job
            if job['moved'] and not job['seen']:
                # Say so at once, working it out takes a few seconds and until then every position is wrong.
                job['seen']=True;self.state=dict(job['verdict']);self.tell();self.on_change(True)
            if job['done']:self.job=None;self.finish(job,now)
            return
        if not all(fresh) or q is None or now<self.next:return
        if len(q)==0 and (self.ready or not self.custom):return
        width=float((self.u.real.sensor.hand or {}).get('width_mm') or (getattr(self.u.fr3,'last',None) or {}).get('width_mm') or 80.)
        shots=[cp.Shot(i,np.median([v[1] for v in r],axis=0),r[-1][3],q if len(q) else None,r[-1][2],min(80.,width)) for i,r in self.rows.items()]
        self.job=dict(shots=shots,done=False,seen=False,forced=self.forced,polish=not self.polished and not self.custom and not self.working,moved=(),since=now);self.forced=False
        if self.thread:threading.Thread(target=self.work,args=(self.job,),daemon=True).start()
        else:self.work(self.job)
    def work(self,job):
        """Off the drawing thread. Only reads what it was given."""
        try:
            shots=job['shots'];T=self.believed();why=''
            for s in shots:
                if not np.allclose(s.K,intrinsics(self.cal[SERIALS[s.camera]]),atol=.05):raise cp.Unknown('相机镜头参数和存档不一样')
            v=judge(shots,T,self.reference);job['verdict']=v;job['moved']=[i for i in v if v[i]!='ok']
            if not job['moved'] and not job['forced'] and shots[0].q is not None:
                # A nudge of a few centimetres still looks right at a glance. Measure it, and believe it when seen twice.
                try:
                    r=cp.solve(shots,T,near=True);off=[i for i in r.T if cp.shift(T[i],r.T[i]).max()>SHIFTED] if max(r.error.values())<=cp.ENOUGH else []
                    if off and self.custom and not self.doubt:job['doubt']=True
                    elif off and self.custom:job['verdict']={i:'moved' if i in off else 'ok' for i in v};job['result']=r;job['moved']=off
                    elif job['polish'] and max(r.error.values())<=cp.ENOUGH:job['result']=r
                except cp.Unknown:pass
                return
            if job['moved'] or job['forced']:
                if shots[0].q is None:raise cp.Unknown('要先连接 FR3，才能照着机械臂对相机')
                r=cp.solve(shots+[s for s in self.old if not job['moved']],T)
                worst=max(r.error.values());gap=max(r.cups.values(),default=0.)
                if worst>cp.ENOUGH+3 or gap>30:raise cp.Unknown('画面里能对照的东西太少，算出来的误差有 %.0f 毫米'%max(worst,gap))
                job['result']=r
        except cp.Unknown as exc:why=str(exc)
        except Exception as exc:why='对相机时出错（'+type(exc).__name__+'）'
        finally:
            if why:job['why']=why
            job['done']=True
    def finish(self,job,now):
        if job.get('why'):
            self.tries+=1;self.next=now+RETRY;self.state={i:v for i,v in job.get('verdict',{}).items()}
            for i in job['moved'] or cp.VIEWS:self.state[i]='lost'
            self.why=job['why'];self.tell()
            if self.tries==2 or self.told and self.tries==1:
                self.s.say('相机位置对不上：'+self.why+'。请让 01 和 03 都照到桌面，至少有一个照到机械臂，桌上再放两三个颜色不同的杯子。我会一直重试。')
            return
        r=job.get('result');self.next=now+AGAIN;self.polished=self.polished or job['polish'];self.doubt=bool(job.get('doubt'));by={}
        if r:by={i:cp.shift(a,r.T[i]).max() for i,a in self.believed().items()}
        shift=max(by.values(),default=0.)
        # Small differences are measuring noise. And nothing is exchanged under a running task without need.
        if self.doubt:self.next=now+.3
        if r and not job['forced'] and (shift<12 or not job['moved'] and self.working):r=None
        if r:
            self.put(r.T);self.error=dict(r.error);self.reference={s.camera:s.z.copy() for s in job['shots']};self.save()
            self.s.review.views.clear();self.s.space.world.reset();self.s.space.memory.reset()
            who='、'.join(NAMES[i] for i in cp.VIEWS if job['moved'] and by[i]>max(SHIFTED,shift/3));text=f'误差大约 {max(4,max(r.error.values())):.0f} 毫米。'
            if who:self.s.say(f'机位 {who} 挪过位置，我照着机械臂重新对好了，'+text)
            elif job['forced']:self.s.say('相机重新对好了，'+text)
            self.u.log(f'相机位姿更新，最多改了 {shift:.0f} mm，用时 {now-job["since"]:.1f} 秒');self.old=[]
        elif not any(np.abs(s.q-job['shots'][0].q).max()<.15 for s in self.old if s.q is not None) and job['shots'][0].q is not None:self.old=(self.old+job['shots'])[-6:]
        self.state={i:'ok' for i in cp.VIEWS};self.why='';self.tries=0;self.told=False;self.tell()
        if r:self.on_change(False)
