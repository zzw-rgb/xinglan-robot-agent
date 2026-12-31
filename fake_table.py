"""Cups on a table, two cameras and an arm, all invented. For the tests and for 仿真预演. Nothing here reaches a robot."""
import math,random
import numpy as np
from tools import TIP
from live_drive import bend
from camera_pose import rot
from wrist import Wrist

LOW,HIGH=np.array([240.,-250.,160.]),np.array([720.,240.,510.])
TABLE=95.;TALL=80.;R0,K=23.,.16;NESTED=12.
SPEED=110.       # mm/s in invented time
DOWN=np.diag([1.,-1.,-1.]);LENS=(610.,609.,321.,244.);WRIST=Wrist()

class Table:
    """Truth. cups: name -> [x, y, height of the lower edge]."""
    def __init__(self,cups,seed=0,slip=0.):
        self.rng=random.Random(seed);self.np=np.random.default_rng(seed)
        self.cups={k:np.array([*v[:2],v[2] if len(v)>2 else TABLE],float) for k,v in cups.items()}
        self.tip=np.array([450.,0.,400.]);self.width=80.;self.held=None;self.off=np.zeros(3);self.slip=slip;self.slips=0
        self.hits=[];self.falls=[];self.crushed=[];self.path=0.;self.now=0.;self.lag={0:np.array([2.,-1.5,0]),2:np.array([-2.,1.5,0])};self.bent=np.eye(4)
    def errors(self,shared=8.):
        """Cameras as wrong as measured on saved photos of the real table: 01 and 03 disagree by 6 to 14 mm sideways and
        13 to 21 mm in height. How far both are off together is not known, shared is the assumed size."""
        g=self.np;h=g.uniform(0,2*math.pi);both=np.array([shared*math.cos(h),shared*math.sin(h),g.choice([-1,1])*shared*.8])
        half=np.array([g.uniform(1,5),g.uniform(-4,4),-g.uniform(6.5,10)]);self.lag={0:both+half,2:both-half}
        # Camera 02 on the hand: half a degree and 3 mm beside where the calibration says.
        self.bent=np.eye(4);self.bent[:3,:3]=rot(np.radians(g.normal(0,.4,3)));self.bent[:3,3]=g.normal(0,2.,3);return self
    def top(self,n):return self.cups[n][2]+TALL
    def on(self,n):
        c=self.cups[n];b=[m for m,o in self.cups.items() if m!=n and m!=self.held and math.dist(o[:2],c[:2])<25 and o[2]<c[2]-3]
        return max(b,key=self.top) if b else '桌面'
    def radius(self,n,z):return R0+K*(self.top(n)-z)
    def touch(self):
        x,y,z=self.tip
        for n,c in self.cups.items():
            if n==self.held:continue
            d=math.dist(c[:2],(x,y))
            if self.held:
                h=self.cups[self.held];low=h[2];d=math.dist(c[:2],h[:2])
                if low<self.top(n)-3 and d<2*(R0+K*40) and not (d<8 and low>=c[2]+NESTED-2):self.hits.append(f'{self.held}碰{n}')
            elif z<self.top(n)-1 and not (d<15 and self.width<2*self.radius(n,z)):     # closed on a cup that slipped
                for s in (-1,1):
                    f=np.array([x,y+s*(self.width/2+8)])
                    if abs(f[0]-c[0])<32 and abs(f[1]-c[1])<self.radius(n,z)+6 and math.hypot((f[0]-c[0])*.7,f[1]-c[1])<self.radius(n,z)+6:
                        self.hits.append(f'手指碰{n}')
        if z<TABLE-1:self.hits.append('手指碰桌面')
    def move(self,p):
        """Straight line, in 4 mm pieces. Returns the invented seconds it took."""
        a=self.tip.copy();d=p-a;n=max(1,int(np.linalg.norm(d)/4))
        for i in range(1,n+1):
            self.tip=a+d*i/n
            if self.held:self.cups[self.held]=self.tip+self.off
            before=len(self.hits);self.touch()
            if self.hits and not before:self.where=(self.tip.round().tolist(),p.round().tolist(),{k:v.round().tolist() for k,v in self.cups.items()})
        self.path+=float(np.linalg.norm(d));return float(np.linalg.norm(d))/SPEED
    def fingers(self,w):
        x,y,z=self.tip
        if self.held:
            if w>self.width+3:
                n,self.held=self.held,None;c=self.cups[n];u=self.on(n)
                rest=TABLE if u=='桌面' else self.top(u)
                if c[2]-rest>16:self.falls.append(n)
                c[2]=rest if u=='桌面' else self.cups[u][2]+NESTED
            self.width=w;return
        n=next((n for n,c in self.cups.items() if math.dist(c[:2],(x,y))<20 and c[2]+4<z<self.top(n)-4 and not any(self.on(m)==n for m in self.cups)),None)
        if n and w<2*self.radius(n,z)-2:
            if self.rng.random()<self.slip:self.slips+=1
            else:
                # Closing pushes the cup to the middle between the fingers. Along the other axis it stays where it stood.
                dy=y-self.cups[n][1]
                for m,c in self.cups.items():
                    if m!=n and math.dist(c[:2],self.cups[n][:2])<8:c[1]+=dy      # nested cups are pushed along
                self.held=n;self.off=np.array([self.cups[n][0]-x,0.,self.cups[n][2]-z]);self.cups[n]=self.tip+self.off
                if w<2*self.radius(n,z)-22:self.crushed.append(n)
        self.width=w
    def run(self,s):
        """One arm step. Seconds taken."""
        if s[0]=='to':
            if np.any(np.array(s[1:4])<LOW-.01) or np.any(np.array(s[1:4])>HIGH+.01):raise ValueError('超出工作范围')
            return self.move(np.array(s[1:4])-[0,0,TIP])
        w=80. if s[0]=='open' else float(s[1]);t=abs(w-self.width)/30+.2;self.fingers(w);return t
    def report(self):return dict(xyz=[*(self.tip+[0,0,TIP]).tolist()],width_mm=self.width,grasped=False)
    def clouds(self,camera):
        """What one camera's masks look like: colour and points of the visible side."""
        out=[]
        for n,c in self.cups.items():
            hat=next((o for m,o in self.cups.items() if m!=n and self.on(m)==n),None)
            hi=self.top(n) if hat is None else min(self.top(n),hat[2])
            if hi-c[2]<9:continue
            side=self.np.uniform(-1.25,1.25,190)+(math.pi if camera==0 else 0.)
            z=self.np.uniform(c[2]+2,hi,190);r=R0+K*(self.top(n)-z)
            p=np.column_stack([c[0]+r*np.cos(side),c[1]+r*np.sin(side),z])
            if hat is None:
                a=self.np.uniform(0,2*math.pi,50);q=R0*np.sqrt(self.np.uniform(0,1,50))
                p=np.vstack([p,np.column_stack([c[0]+q*np.cos(a),c[1]+q*np.sin(a),np.full(50,hi)])])
            if self.held!=n and math.dist(c[:2],self.tip[:2])<70 and self.tip[2]<self.top(n)+30:p=p[p[:,1]<c[1]+10]
            out.append((n[0],p+self.lag[camera]+self.np.normal(0,1.2,p.shape)))
        return out

def lens(t,noise=1.5):
    """What camera 02 on the hand sees: [(colour, points in its own frame, box)] for every cup that is wholly in the picture."""
    out=[];tcp=t.tip+[0,0,TIP];T=WRIST.T@t.bent
    for n,c in t.cups.items():
        if n==t.held or any(t.on(m)==n for m in t.cups):continue
        g=t.np;z=g.uniform(c[2]+2,t.top(n),260);r=R0+K*(t.top(n)-z);a=g.uniform(0,2*math.pi,260);b=g.uniform(0,2*math.pi,260);q=R0*np.sqrt(g.uniform(0,1,260))
        p=np.vstack([np.c_[c[0]+r*np.cos(a),c[1]+r*np.sin(a),z],np.c_[c[0]+q*np.cos(b),c[1]+q*np.sin(b),np.full(260,t.top(n))]])
        v=((p-tcp)@DOWN-T[:3,3])@T[:3,:3];u=v[:,:2]/v[:,2:]*LENS[:2]+LENS[2:]
        if v[:,2].min()<170 or u[:,0].min()<2 or u[:,0].max()>637 or u[:,1].min()<2 or u[:,1].max()>477:continue
        v=v[g.random(len(v))<.6];v=v*(1+g.normal(0,noise,(len(v),1))/v[:,2:])
        lo,hi=u.min(0),u.max(0);out.append((n[0],v,[*map(int,lo),*map(int,hi-lo)]))
    return out
def close_view(t):
    """[(colour, x y top)] through the same arithmetic as the real one."""
    return [(c,WRIST.spot(WRIST.base(v,DOWN,t.tip+[0,0,TIP]))) for c,v,_ in lens(t)]

def rounded(tip,steps):
    """Steps with the same rounded corners the real arm takes. [(step, index of the original)]"""
    out=[];i=0;at=np.asarray(tip,float)+[0,0,TIP]
    while i<len(steps):
        j=i
        while j<len(steps) and steps[j][0]=='to':j+=1
        if j==i:out.append((list(steps[i]),i));i+=1;continue
        p,v,who=bend(at,[s[1:4] for s in steps[i:j]],[s[4] if len(s)>4 else 0. for s in steps[i:j]])
        out+=[(['to',*map(float,a)]+([c] if c else []),i+k) for a,c,k in zip(p,v,who)];at=np.array(steps[j-1][1:4],float);i=j
    return out

class Arm:
    """Same calls as the real arm adapter, moving a little on every tick."""
    def __init__(self,table):self.t=table;self.work=[];self.cb=None;self.until=0.;self.last=0.
    def do(self,steps,cb):assert self.cb is None;self.work=[s for s,_ in rounded(self.t.tip,steps)];self.cb=cb;self.until=self.t.now
    def tick(self):
        t=self.t;dt,self.last=t.now-self.last,t.now
        if self.cb is None or t.now<self.until:return
        if self.work:
            s=self.work[0]
            if s[0]=='to':
                goal=np.array(s[1:4]);d=goal-t.tip-[0,0,TIP];n=np.linalg.norm(d);far=dt*SPEED*1.5
                if n>far:t.move(t.tip+d*far/n);return
            self.work.pop(0)
            try:took=t.run(s);self.until=t.now+(0 if s[0]=='to' else took)
            except ValueError as exc:self.work=[];cb,self.cb=self.cb,None;cb(False,dict(t.report(),reason=str(exc)))
            return
        cb,self.cb=self.cb,None;cb(True,t.report())
    def stop(self,then):self.work=[];self.cb=None;then()
    def end(self):pass

class Eyes:
    """Both cameras, half a second late."""
    def __init__(self,table,tools,hidden=(),lag=.5):self.t=table;self.o=tools;self.q=[];self.last=0.;self.hidden=set(hidden);self.lag=lag;self.close=0.;self.near=[];self.wrist=True
    def tick(self):
        t=self.t
        if t.now-self.last>.15:self.last=t.now;self.q.append((t.now+self.lag,[(i,[c for c in t.clouds(i) if c[0] not in self.hidden]) for i in (0,2)]))
        if self.o.peek and t.now-self.close>.3:self.close=t.now;self.near.append((t.now+self.lag,t.now,close_view(t) if self.wrist else []))
        while self.near and self.near[0][0]<=t.now:_,at,found=self.near.pop(0);self.o.closer(at,[f for f in found if f[0] not in self.hidden])
        while self.q and self.q[0][0]<=t.now:
            for i,found in self.q.pop(0)[1]:self.o.see(i,t.now,'杯子',found)
