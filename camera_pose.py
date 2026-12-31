"""Where cameras 01 and 03 stand, worked out from what they see. No marker, no Qt, no transport, nothing moves.

The arm knows its own joints, so its shape is the ruler: the depth picture of a camera is laid over the FR3 model.
The table gives height and tilt. A camera that sees too little of the arm is tied to the other one through the coloured
things both of them see on the table. Millimetres in robot_base, depth pictures are the 160 x 120 samples of camstream.
"""
from dataclasses import dataclass,field
import numpy as np
from twin import BASE,chain

VIEWS=(0,2)
Y,X=np.mgrid[2:480:4,2:640:4]
# The table as both cameras saw it when they were first measured, z = ax + by + c. It is bolted down, cameras are not.
TABLE=np.array([.0452,.0225,72.9])
SPOTS=np.array([[x,y,z] for x in (350.,500.,650.) for y in (-180.,0.,180.) for z in (95.,175.)])   # where accuracy counts
EDGE=(25.,865.)      # mm, the table reaches from here to here along X
ENOUGH=9.            # mm, expected error at the worst of SPOTS a camera may have to be used
GRID=.0035           # m between model points
PARTS=['link'+str(i) for i in range(8)]+['hand']

class Unknown(Exception):
    """Not enough to go by. The text says what the person can do about it."""

def rot(w):
    a=np.linalg.norm(w)
    if a<1e-12:return np.eye(3)
    k=w/a;S=np.array([[0,-k[2],k[1]],[k[2],0,-k[0]],[-k[1],k[0],0]])
    return np.eye(3)+np.sin(a)*S+(1-np.cos(a))*S@S
def shift(A,B,p=SPOTS):
    """How far apart two camera poses put the same picture, at the places that matter."""
    c=(p-A[:3,3])@A[:3,:3];return np.linalg.norm(c@B[:3,:3].T+B[:3,3]-p,axis=1)

class Shape:
    """Points and normals on the outside of the arm."""
    def __init__(self):
        rng=np.random.default_rng(1);self.parts=[]
        with np.load(BASE/'assets/fr3.npz') as raw:
            for name in PARTS:
                t=raw[name][:,:3].astype(float).reshape(-1,3,3);n=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);a=np.linalg.norm(n,axis=1)
                k=int(a.sum()/2/GRID**2);f=rng.choice(len(t),k,p=a/a.sum());u=np.sqrt(rng.random(k))[:,None];v=rng.random(k)[:,None]
                self.parts.append(((1-u)*t[f,0]+u*(1-v)*t[f,1]+u*v*t[f,2],n[f]/a[f,None]))
        # What is bolted to this hand and not in the model: wrist camera with its cover, long fingertips.
        with np.load(BASE/'assets/kit.npz') as raw:self.kit={k:raw[k].astype(float) for k in ('hand','left','right')};self.open=float(raw['width'])
    def at(self,q,width=80.):
        T=chain(q);H=T[8];parts=list(zip(self.parts,T))
        for k,side in (('hand',0),('left',1),('right',-1)):
            v=self.kit[k];parts.append(((v[:,:3]/1000+[0,side*(width-self.open)/2000,0],v[:,3:]),H))
        p=np.vstack([x@M[:3,:3].T+M[:3,3] for (x,_),M in parts])*1000;n=np.vstack([x@M[:3,:3].T for (_,x),M in parts])
        keep=p[:,2]>TABLE@np.r_[300.,0.,1.]+5                       # the foot stands behind the table edge
        return p[keep].astype('f4'),n[keep].astype('f4')

def cloud(z,K):
    fx,fy,cx,cy=K;return np.stack(((X-cx)*z/fx,(Y-cy)*z/fy,z),-1)

def find_table(c,rng=None):
    """Largest flat thing below an upright camera. Returns (unit normal towards the camera, height of the camera above it)."""
    rng=rng or np.random.default_rng(0);p=c.reshape(-1,3);p=p[(p[:,2]>200)&(p[:,2]<1500)]
    if len(p)<1500:raise Unknown('看到的深度太少')
    s=p[rng.choice(len(p),min(2500,len(p)),False)];w=s[:,2]**2;best=(0,None)       # a far pixel stands for more surface
    t=s[rng.integers(0,len(s),(500,3))];n=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);l=np.linalg.norm(n,axis=1);ok=l>2500;n=n[ok]/l[ok,None];t=t[ok]
    n*=np.where(n[:,1]>0,-1,1)[:,None];ok=(-n[:,1]>.25);n=n[ok];h=-(n*t[ok][:,0]).sum(1)
    for a,b in zip(n,h):
        if not 150<b<1500:continue
        score=w[abs(s@a+b)<8].sum()
        if score>best[0]:best=(score,(a,b))
    if best[1] is None or best[0]<.18*w.sum():raise Unknown('画面里没有认出桌面')
    n,h=best[1]
    for tol in (10,7,5,5):
        q=p[abs(p@n+h)<tol];m=q.mean(0);n=np.linalg.svd(q-m,full_matrices=False)[2][-1];n=n*np.sign(-n[1]);h=-m@n
    return n,h

def level(n,h,table):
    """Camera pose over the given table with yaw and place left open: standing at x=y=0, looking along +X."""
    m=np.array([-table[0],-table[1],1.]);m/=np.linalg.norm(m)
    f=np.array([0,0,1.])-n[2]*n;f/=np.linalg.norm(f);g=np.array([1.,0,0])-m[0]*m;g/=np.linalg.norm(g)
    R=np.stack([g,np.cross(m,g),m],1)@np.stack([f,np.cross(n,f),n]);T=np.eye(4);T[:3,:3]=R;T[2,3]=table[2]+h/m[2];return T
def turned(T,a,x,y,table):
    """T turned by a about the table normal, then moved so that it stands above x, y."""
    m=np.array([-table[0],-table[1],1.]);m/=np.linalg.norm(m);R=rot(m*a);out=np.eye(4);out[:3,:3]=R@T[:3,:3]
    foot=np.array([0,0,table[2]]);t=R@(T[:3,3]-foot)+foot;out[:3,3]=t+[x,y,table[0]*x+table[1]*y];return out

@dataclass
class Shot:
    """One still picture and the joints at that moment."""
    camera:int
    z:np.ndarray
    K:np.ndarray
    q:np.ndarray
    rgb:np.ndarray=None
    width:float=80.
    model:tuple=None

def thin(shot):
    """The same picture with every fourth model point, good enough to sort out rough guesses."""
    return Shot(shot.camera,shot.z,shot.K,shot.q,shot.rgb,shot.width,tuple(v[::4] for v in shot.model))
def render(points,T,K):
    """Nearest model point per pixel: (depth, index), inf where the arm is not."""
    c=(points-T[:3,3].astype('f4'))@T[:3,:3].astype('f4');z=c[:,2];ok=z>120;i=np.flatnonzero(ok);c=c[ok];z=z[ok];fx,fy,cx,cy=K
    a=np.rint((c[:,0]/z*fx+cx-2)/4).astype(int);b=np.rint((c[:,1]/z*fy+cy-2)/4).astype(int)
    ok=(a>=0)&(a<160)&(b>=0)&(b<120);i=i[ok];z=z[ok];cell=b[ok]*160+a[ok];o=np.argsort(-z,kind='stable')
    D=np.full(19200,np.inf);I=np.full(19200,-1);D[cell[o]]=z[o];I[cell[o]]=i[o]
    return D.reshape(120,160),I.reshape(120,160)

def off_table(shot,T,flat,table):
    """Share of the seen table that would lie where there is none: behind the arm or beyond the front edge."""
    c=cloud(shot.z,shot.K)[::2,::2].reshape(-1,3);c=c[(c[:,2]>200)&(abs(c@flat[0]+flat[1])<9)];x=(c@T[:3,:3].T+T[:3,3])[:,0]
    return float(((x<EDGE[0]-40)|(x>EDGE[1]+40)).mean()) if len(c)>100 else 0.
def fits(shot,T):
    """(share that lies on the arm, pixels that do, pixels where the camera looks through it)."""
    D,_=render(shot.model[0],T,shot.K);see=np.isfinite(D);e=shot.z[see]-D[see];known=shot.z[see]>0
    on=int((known&(abs(e)<16)).sum());through=int((known&(e>28)).sum());front=int((known&(e<-28)).sum())
    return (on-1.5*through-.25*front)/max(250.,on+through+.5*front),on,through

def search(shot,n,h,table,near=None):
    """Rough poses from nowhere: the arm as seen from above, layer by layer, slid over what the camera sees."""
    base=level(n,h,table);S,cell=128,20.
    c=cloud(shot.z,shot.K);up=c@n+h;ok=(shot.z>150)&(shot.z<2000)&(up>70)&(up<1150);p=c[ok]@base[:3,:3].T+base[:3,3];up=up[ok]
    if len(p)<120:return []
    m,_=shot.model;hm=m[:,2]-m[:,:2]@table[:2]-table[2];edges=np.array([70,130,190,260,340,430,530,650,800,1150.])
    def layers(p,up,centre,soft):
        g=np.zeros((len(edges)-1,S,S));k=np.searchsorted(edges,up)-1;ij=np.floor((p[:,:2]-centre)/cell).astype(int)+S//2
        ok=(k>=0)&(k<len(edges)-1)&(ij>=0).all(1)&(ij<S).all(1);g[k[ok],ij[ok,0],ij[ok,1]]=1
        if soft:g=np.maximum.reduce([g]+[.6*np.roll(g,s,a) for s,a in ((1,1),(-1,1),(1,2),(-1,2))])
        return g
    Fm=np.conj(np.fft.rfft2(layers(m,hm,np.array([300.,0.]),True)));out=[]
    look=np.arange(0,360,7.5) if near is None else near+np.arange(-30,31,6.)
    for a in np.deg2rad(look):
        r=turned(base,a,0,0,table);w=(p-base[:3,3])@(r[:3,:3]@base[:3,:3].T).T+r[:3,3];mid=np.median(w[:,:2],0)
        g=layers(w,up,mid,False);tall=np.fft.irfft2((np.fft.rfft2(g)*Fm).sum(0),(S,S))        # shift that lays the picture on the arm
        for _ in range(4):
            j=np.unravel_index(np.argmax(tall),tall.shape);d=(np.array(j)+S//2)%S-S//2;out.append((tall[j],a,*(np.array([300.,0.])-mid-d*cell)))
            for u in (-2,-1,0,1,2):
                for v in (-2,-1,0,1,2):tall[(j[0]+u)%S,(j[1]+v)%S]=0
    out.sort(key=lambda r:-r[0]);good=[]
    for _,a,x,y in out:
        t=turned(base,a,x,y,table)
        if off_table(shot,t,(n,h),table)<.12 and not any(shift(t,g).mean()<25 for g in good):good.append(t)
        if len(good)==18:break
    return good

def pairs(shot,T,reach):
    """Picture points close to the visible arm: camera point, model point, model normal."""
    D,I=render(shot.model[0],T,shot.K);b,a=np.nonzero(I>=0)
    if not len(b):return None
    c=cloud(shot.z,shot.K);z=shot.z;fx=shot.K[0];span=int(np.clip(np.ceil(reach*fx/4/700),1,9));best=np.full(len(b),np.inf);who=np.zeros((len(b),2),int)
    m=shot.model[0][I[b,a]];mc=(m-T[:3,3])@T[:3,:3]
    step=max(1,span//3)
    for u in range(-span,span+1,step):
        for v in range(-span,span+1,step):
            y=b+u;x=a+v;ok=(y>=0)&(y<120)&(x>=0)&(x<160);y=y.clip(0,119);x=x.clip(0,159)
            d=np.linalg.norm(c[y,x]-mc,axis=1);d[~ok|(z[y,x]<=0)]=np.inf;k=d<best;best[k]=d[k];who[k]=np.stack([y,x],1)[k]
    k=best<reach;return c[who[k,0],who[k,1]],m[k],shot.model[1][I[b[k],a[k]]]

def things(shot,T,table):
    """Coloured cups standing on the table: {colour: (x, y)} of their axis, seen from this camera."""
    if shot.rgb is None:return {}
    from scene_plan import axis
    p=cloud(shot.z,shot.K).reshape(-1,3);c=shot.rgb.reshape(-1,3).astype(float);w=p@T[:3,:3].T+T[:3,3]
    up=w[:,2]-w[:,:2]@table[:2]-table[2];ok=(p[:,2]>150)&(p[:,2]<1500);w,c,up=w[ok],c[ok],up[ok]
    ij=np.floor(w[:,:2]/20).astype(int);ij-=ij.min(0);size=ij.max(0)+1;cell=ij@[size[1],1];low=(up>14)&(up<130)
    num=np.bincount(cell[low],minlength=size.prod()).reshape(size);tall=np.bincount(cell[(up>=130)&(up<420)],minlength=size.prod()).reshape(size)
    left=num>=3;out={};twice=set()
    while left.any():
        i,j=np.unravel_index(np.argmax(num*left),size);stack=[(i,j)];left[i,j]=False;blob=[]
        while stack:
            u,v=stack.pop();blob.append((u,v))
            for a in range(max(0,u-1),min(size[0],u+2)):
                for b in range(max(0,v-1),min(size[1],v+2)):
                    if left[a,b]:left[a,b]=False;stack.append((a,b))
        blob=np.array(blob)
        if np.ptp(blob,axis=0).max()>6 or tall[tuple(blob.T)].sum()>12:continue
        g=np.isin(cell,blob@[size[1],1])&low
        if g.sum()<60:continue
        fit=axis(w[g],table,np.median(w[g],0));v=np.median(c[g],0);k=int(np.argmax(v))
        if fit is None or np.sort(v)[1]>v[k]*.8:continue
        name='红绿蓝'[k]
        if name in out:twice.add(name)
        out[name]=fit[:2]
    return {k:v for k,v in out.items() if k not in twice}       # two of one colour name nothing

def yaw_xy(a,b):
    """Turn and slide that lay the points a on b."""
    a,b=np.asarray(a),np.asarray(b);ma,mb=a.mean(0),b.mean(0);u,v=a-ma,b-mb
    t=np.arctan2((u[:,0]*v[:,1]-u[:,1]*v[:,0]).sum(),(u*v).sum());R=np.array([[np.cos(t),-np.sin(t)],[np.sin(t),np.cos(t)]]);return t,mb-R@ma

@dataclass
class Result:
    T:dict=field(default_factory=dict)          # camera -> 4x4, mm
    error:dict=field(default_factory=dict)      # camera -> expected mm
    on:dict=field(default_factory=dict)         # camera -> pixels on the arm
    table:np.ndarray=None
    cups:dict=field(default_factory=dict)       # colour -> mm between both cameras

def refine(shots,T,table,flat,cups=(),steps=30):
    """All cameras at once. Arm surface, table and the things both see pull together. Returns poses, table and expected errors."""
    T={i:t.copy() for i,t in T.items()};ids=list(T);n=len(ids);at={i:6*k for k,i in enumerate(ids)};size=6*n+3;table=table.copy()
    names=sorted({c for i in cups for c in cups[i] if sum(c in v for v in cups.values())>1}) if cups else []
    cam={i:{c:np.linalg.inv(T[i])[:3]@np.r_[xy,table@np.r_[xy,1.],1.] for c,xy in cups[i].items() if c in names} for i in cups} if cups else {}
    def cross(p):return np.array([[0,p[2],-p[1]],[-p[2],0,p[0]],[p[1],-p[0],0]])
    for it in range(steps):
        reach=max(14.,70*.86**it);soft=max(3.5,22*.86**it);H=np.zeros((size,size));g=np.zeros(size)
        def add(J,e,w):
            nonlocal H,g
            H+=J.T@(J*w[:,None]);g-=J.T@(w*e)
        for s in shots:
            if s.camera not in T:continue
            t=T[s.camera];k=at[s.camera];r=pairs(s,t,reach)
            if r is None or len(r[0])<25:continue
            c,m,nn=r;p=c@t[:3,:3].T+t[:3,3];e=((p-m)*nn).sum(1);J=np.zeros((len(e),size));J[:,k:k+3]=np.cross(p-t[:3,3],nn);J[:,k+3:k+6]=nn
            # Neighbouring pixels share their error, about one in twelve counts.
            add(J,e,1/(1+(e/soft)**2)**2/(12*soft**2 if it<steps-1 else 12*3.5**2))
        for i in ids:
            t=T[i];k=at[i];nc,h=flat[i];foot=[]
            for x,y in ((300,-200),(300,200),(700,-200),(700,200)):       # the measured table, sampled at four places
                ray=t[:3,:3]@nc;q=np.array([x,y,0.]);c0=t[:3,3]-h*ray;z=(ray@c0-ray[:2]@q[:2])/ray[2];foot.append([x,y,z])
            p=np.array(foot);e=p[:,2]-p[:,:2]@table[:2]-table[2];J=np.zeros((4,size));m=np.array([-table[0],-table[1],1.])
            J[:,k:k+3]=np.cross(p-t[:3,3],m);J[:,k+3:k+6]=m;J[:,-3:]=-np.column_stack([p[:,:2]/500,np.ones(4)]);add(J,e,np.full(4,1/2.**2))
        J=np.zeros((3,size));J[0,-3]=J[1,-2]=1;J[2,-3]=J[2,-1]=1;add(J,np.array([(table[0]-TABLE[0])*500,(table[1]-TABLE[1])*500,(table-TABLE)@[500,0,1]]),np.array([1/4.**2,1/4.**2,1/9.**2]))
        for c in names:
            have=[i for i in ids if c in cam.get(i,{})];p={i:T[i][:3,:3]@cam[i][c]+T[i][:3,3] for i in have}
            for a,b in zip(have,have[1:]):
                J=np.zeros((2,size))
                for i,sg in ((a,1),(b,-1)):J[:,at[i]:at[i]+3]=sg*cross(p[i]-T[i][:3,3])[:2];J[:,at[i]+3:at[i]+6]=sg*np.eye(3)[:2]
                e=(p[a]-p[b])[:2];add(J,e,1/(1+(e/12)**2)/3.5**2)
        x=np.linalg.solve(H+np.diag(np.tile([1.,1,1,1e-6,1e-6,1e-6],n).tolist()+[1e-9]*3),g)
        for i in ids:
            w,v=x[at[i]:at[i]+3],x[at[i]+3:at[i]+6];T[i][:3,:3]=rot(w)@T[i][:3,:3];T[i][:3,3]+=v
        table+=[x[-3]/500,x[-2]/500,x[-1]]
        if it>12 and reach<=14 and abs(x[:-3]).max()<.02:break
    C=np.linalg.pinv(H);error={}
    for i in ids:
        k=at[i];c=C[k:k+6,k:k+6];worst=0.
        for p in SPOTS:J=np.hstack([cross(p-T[i][:3,3]),np.eye(3)]);worst=max(worst,float(np.sqrt(max(0.,np.trace(J@c@J.T)))))
        error[i]=worst
    return T,table,error

SHAPE=None
def solve(shots,known=None,near=False):
    """shots: still pictures of both cameras. known: poses to start from. near: look only around those, which is quick.
    Raises Unknown when any camera stays uncertain."""
    global SHAPE
    if SHAPE is None:SHAPE=Shape()
    done={}
    for s in shots:
        key=(*np.round(s.q,4),round(s.width))
        if s.model is None:s.model=done.get(key) or SHAPE.at(s.q,s.width)
        done[key]=s.model
    known=dict(known or {});flat={};table=TABLE.copy();T={};ids=sorted({s.camera for s in shots})
    for i in ids:
        mine=[s for s in shots if s.camera==i]
        try:flat[i]=find_table(cloud(mine[-1].z,mine[-1].K))
        except Unknown as exc:raise Unknown(f'0{i+1} {exc}')
    
    def judge(i,t):
        r=[fits(s,t) for s in shots if s.camera==i];on=sum(v[1] for v in r)
        away=max(off_table(s,t,flat[i],table) for s in shots if s.camera==i)
        return (sum(v[0]*v[1] for v in r)/max(1,on)-3*away if on else -1.,on)
    def proof(r):return r[0][0]*max(100,r[0][1])           # how many pixels speak for it, not just which share
    for i in ids:
        mine=[s for s in shots if s.camera==i];tries=[]
        if i in known:
            t=refine(mine,{i:known[i]},table,flat)[0][i];tries.append((judge(i,t),t))
        if not near and (not tries or tries[0][0][0]<.55 or tries[0][0][1]<260):
            seeds=[t for s in sorted(mine,key=lambda s:-(s.z>0).sum())[:2] for t in search(s,*flat[i],table)]
            rough=[]
            for t in seeds:
                t=refine([thin(s) for s in mine],{i:t},table,flat,steps=8)[0][i];rough.append((judge(i,t),t))
            rough.sort(key=lambda r:-proof(r))
            for _,t in rough[:3]:
                t=refine(mine,{i:t},table,flat)[0][i];tries.append((judge(i,t),t))
        if tries:
            tries.sort(key=lambda r:-proof(r));(sc,on),t=tries[0]
            # A second place that explains the picture nearly as well means that nothing is known.
            rival=max((proof(r) for r in tries[1:] if shift(r[1],t).mean()>60),default=0.)
            if sc>.42 and on>=260 and rival<.75*proof(tries[0]):T[i]=t
    lost=[i for i in ids if i not in T]
    if len(lost)==len(ids):raise Unknown('两个机位都没认出机械臂')
    seen={}
    for i in T:seen[i]=things([s for s in shots if s.camera==i][-1],T[i],table)
    for i in lost:
        s=[s for s in shots if s.camera==i][-1];home=turned(level(*flat[i],table),0.,0.,0.,table);mine=things(s,home,table);other=next(iter(T));both=[c for c in mine if c in seen[other]]
        far=max((np.linalg.norm(seen[other][a]-seen[other][b]) for a in both for b in both),default=0.)
        if len(both)<2 or far<90:raise Unknown(f'0{i+1} 看不到机械臂，两路共同看到的彩色杯子也不够')
        a,xy=yaw_xy([mine[c] for c in both],[seen[other][c] for c in both]);R=turned(home,a,0,0,table)
        move=np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]]);left=max(np.linalg.norm(move@mine[c]+xy-seen[other][c]) for c in both)
        if left>25:raise Unknown(f'0{i+1} 和 0{other+1} 看到的杯子对不上')
        # level() stands at the origin, so the slide is found by where one cup ends up
        c=both[0];p=np.linalg.inv(home)@np.r_[mine[c],table@np.r_[mine[c],1.],1.];q=(R@p)[:2];d=np.mean([seen[other][k]-(R@(np.linalg.inv(home)@np.r_[mine[k],table@np.r_[mine[k],1.],1.]))[:2] for k in both],axis=0)
        R[:3,3]+=[d[0],d[1],table[0]*d[0]+table[1]*d[1]];T[i]=R;seen[i]={k:(R@(np.linalg.inv(home)@np.r_[mine[k],table@np.r_[mine[k],1.],1.]))[:2] for k in mine}
    T,table,error=refine(shots,T,table,flat,seen)
    r=Result(T,error,{i:judge(i,T[i])[1] for i in ids},table)
    last={i:things([s for s in shots if s.camera==i][-1],T[i],table) for i in ids}
    if len(ids)==2:
        a,b=(last[i] for i in ids);r.cups={c:float(np.linalg.norm(a[c]-b[c])) for c in a if c in b}
    return r
