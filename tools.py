"""What is on the table, and the few basic tools the agent may use. No Qt, no model, no transport.

Millimetres in robot_base. Heights the model sees are fingertip heights, steps are controller TCP
heights, TIP higher. Nothing in here knows a task: only things, places and what went wrong.
"""
from collections import deque
import math
import numpy as np
from scene_plan import TIP,BITE,SQUEEZE,axis
from wrist import ABOVE,ASIDE,LEAST,NEAR

CUP=80.       # height of a cup until it has been measured on the table
NEST=14.      # an upside-down cup dropped over another one ends this much higher, until seen again
CLEAR=15.     # between a carried object or the fingertips and whatever they pass over
OVER=45.      # closer than two cups can stand side by side. A mostly hidden one is measured up to 30 off
TIGHTER=6.    # mm narrower after a missed grip, and never more than that. Cups are paper
APART=78.     # two cups side by side, centre to centre
FRESH=1.5     # s
LAG=.9        # s, oldest a picture may be
SLOW=15.      # mm/s for the last part of a descent
TOUCH=12.     # mm of it when something is put down. Around a cup it starts above the rim
SWAY=25.      # mm the carried object may hang beside the fingertip. More than that is a wrong reading
HOVER=22.     # mm between the carried object and the rim below while the cameras compare the two
EASE=5.       # mm higher at a rounded corner
SAME=4.       # mm. A look that changes less than this makes the next ones unnecessary
LOWER=15.     # mm. Nor is camera 02 believed when it would send the fingers further down than this
ODD=32.       # mm between camera 02 and the pair. More means one of them is wrong, not a little off
TABLE='桌面'
HAND='手里'

class Refuse(Exception):
    """A tool that did not move anything. The text tells the model what to change."""

def box_centre(cloud):
    lo,hi=np.percentile(cloud,[4,96],axis=0)
    return (lo+hi)/2,hi-lo

def estimate(cloud):
    """Centre, top and grip shape of one object from one camera's visible surface."""
    c=np.asarray(cloud,float);mid=np.median(c,0);top=float(np.percentile(c[:,2],97))
    fit=axis(c,np.array([0,0,top-CUP]),mid)
    if fit is not None:return np.r_[fit[:2],top],fit[2:],None
    centre,size=box_centre(c)
    return np.r_[centre[:2],top],None,size

class Thing:
    def __init__(self,name):
        self.name=name;self.rows={0:deque(maxlen=6),2:deque(maxlen=6)};self.off={0:np.zeros(2),2:np.zeros(2)}     # each camera against both
        self.pos=None;self.height=CUP;self.cone=None;self.size=None;self.seen=0.;self.guess=False
    def put(self,camera,now,pos,cone,size):self.rows[camera].append((now,pos,cone,size))
    def settle(self,now):
        """Median of what both cameras saw lately. Keeps the last value while hidden."""
        recent={i:[r for r in q if now-r[0]<FRESH] for i,q in self.rows.items()}
        used=[q for q in recent.values() if len(q)>=2]
        if not used or self.pos is None and len(used)<2:return
        spots=[np.median([r[1] for r in q],axis=0) for q in used]
        if len(spots)==2 and np.linalg.norm(spots[0][:2]-spots[1][:2])>45:return
        if len(spots)==1 and self.pos is not None and np.linalg.norm(spots[0][:2]-self.pos[:2])<30 and not self.guess:
            self.seen=now;return      # one camera has its own offset, do not let it drag the pair
        self.pos=np.mean(spots,axis=0);self.seen=now;self.guess=False
        if len(spots)==2:self.off={i:s[:2]-self.pos[:2] for i,s in zip([i for i,q in recent.items() if len(q)>=2],spots)}
        cones=[np.median([r[2] for r in q if r[2] is not None],axis=0) for q in used if any(r[2] is not None for r in q)]
        self.cone=cones or None
        sizes=[r[3] for q in used for r in q if r[3] is not None]
        self.size=np.median(sizes,axis=0) if sizes else None
    def width(self,below):
        """Across the fingers, this far below the top."""
        if self.cone:return float(2*min(r+k*below for r,k in self.cone))
        return float(self.size[1]) if self.size is not None else 54.
    @property
    def xy(self):return self.pos[:2]
    @property
    def top(self):return float(self.pos[2])

class Board:
    """Every object both fixed cameras agree on. One detector query returns all cups with their colours."""
    def __init__(self):
        self.things={};self.new={};self.plates=None;self.boxes=np.empty((0,2,3));self.at=0.
        self.shift=np.zeros(3)      # what camera 02 found the two fixed ones to be off by, added to all they say
    def flat(self,plates,boxes,by=None):
        """Table and obstacles as the pair sees them, moved like everything else."""
        d=self.shift if by is None else by;p=np.array(plates,float);p[:,2]+=d[2]-p[:,:2]@d[:2]
        self.plates=p;self.boxes=np.asarray(boxes,float).reshape(-1,2,3)+d
    def table(self,xy=(480.,0.)):
        if self.plates is None:return 95.
        return float(np.mean(np.asarray(self.plates)@np.r_[xy,1.]))
    def put(self,camera,now,noun,found,skip=lambda name,pos:False):
        """found: (colour, cloud in robot_base) for every mask of one query, best first."""
        self.at=now;taken=[];rows={}
        for colour,cloud in found:
            if len(cloud)<50:continue
            pos,cone,size=estimate(cloud);pos=pos+self.shift
            if any(c==colour and np.linalg.norm(pos-p)<25 for c,p in taken):continue
            taken.append((colour,pos));rows.setdefault((colour+'色' if colour else '')+noun,[]).append((pos,cone,size))
        for base,items in rows.items():
            pool=[t for t in [*self.things.values(),*self.new.values()] if t.name.rstrip('23456789')==base]
            def last(t):
                q=[r for d in t.rows.values() for r in d]
                return t.pos if t.pos is not None else max(q,key=lambda r:r[0])[1]
            pairs=sorted((np.linalg.norm(last(t)[:2]-v[0][:2]),i,t.name) for i,v in enumerate(items) for t in pool)
            free={t.name:t for t in pool};left=dict(enumerate(items))
            for d,i,name in pairs:
                # A single object of its kind may have been moved anywhere.
                if i in left and name in free and (d<60 or len(items)==1 and len(pool)==1):
                    v=left.pop(i);t=free.pop(name)
                    if not skip(name,v[0]):t.put(camera,now,*v)
            for v in left.values():
                n=1;name=base
                while name in self.things or name in self.new:n+=1;name=base+str(n)
                t=self.new[name]=Thing(name);t.put(camera,now,*v)
        for name,t in list(self.new.items()):
            t.settle(now)
            if t.pos is not None and min(len(q) for q in t.rows.values())>=3:
                self.things[name]=self.new.pop(name)
            elif now-max(r[0] for q in t.rows.values() for r in q)>2.5:del self.new[name]
        for t in self.things.values():
            t.settle(now)
            if t.seen==now and not t.guess and self.under(t) is None and self.above(t) is None:
                t.height=float(np.clip(t.top-self.table(t.xy),15,300))     # only when all of it shows
    def under(self,t):
        """The object this one stands on, or None for the table."""
        below=[o for o in self.things.values() if o is not t and o.pos is not None
               and np.linalg.norm(o.xy-t.xy)<OVER and o.top<t.top-6]
        return max(below,key=lambda o:o.top) if below else None
    def above(self,t):
        return next((o for o in self.things.values() if o is not t and self.under(o) is t),None)
    def base(self,t):
        """Height of its lower edge."""
        return self.table(t.xy) if self.under(t) is None else t.top-t.height

class Tools:
    """Turns one tool call into steps for the arm, or refuses with numbers that help."""
    def __init__(self,low,high):
        self.board=Board();self.low=np.asarray(low,float);self.high=np.asarray(high,float)
        self.tip=np.array([450.,0.,400.]);self.width=80.;self.hand=None;self.start={};self.changed=0.;self.watch=deque(maxlen=12);self.path=deque(maxlen=60)
        self.dropped='';self.wanted=[];self.goal=[];self.placed=None;self.met=[];self.stuck=False
        self.near=False;self.peek=None;self.blank=0;self.fixes=[]      # camera 02: may be used, what it is asked for, looks without an answer
    @property
    def names(self):return list(self.board.things)
    def begin(self):self.start={n:t.xy.copy() for n,t in self.board.things.items()}
    # Cameras
    def see(self,camera,now,noun,found):
        def skip(name,pos):
            """Views that would mislead: the carried object, and anything the hand is reaching into."""
            if self.hand and self.hand['name']==name:
                calm=now-self.path[0][0]>LAG*.85 and all(np.linalg.norm(p-self.tip)<1.5 for _,p,_ in self.path) if self.path else False
                self.watch.append((now,self.tip.copy(),pos,camera if calm else None));return True
            t=self.board.things.get(name)
            if t is None:return False
            if now<self.changed+LAG:return True
            # Seen clearly somewhere else: that is news, not a view spoiled by the hand.
            if np.linalg.norm(pos[:2]-t.xy)>60:return False
            # What hangs in the hand hides things too, it reaches further down than the fingertips.
            return any(np.linalg.norm(t.xy-p[:2])<110 and p[2]-low<t.top+45 for _,p,low in self.path)
        self.board.put(camera,now,noun,found,skip)
    def slipped(self):
        """Text when the cameras show that the object stayed behind, else ''. Also confirms a hold."""
        h=self.hand;p=self.placed
        if p:
            t=self.board.things.get(p['name'])
            if t is None or h and h['name']==p['name']:self.placed=None
            elif not t.guess:
                self.placed=None
                if np.linalg.norm(t.xy-p['from'])<30 and np.linalg.norm(p['to']-p['from'])>45:
                    self.dropped=t.name;return f'{t.name}其实没有被夹起来，还在原处：先重新到它的 body，再夹一次，会自动夹窄一点'
        if not h or h['sure'] or not h.get('left'):return ''
        rows=[r[:3] for r in self.watch if r[0]>h['left']+.6][-4:]
        if len(rows)<3:return ''
        away=[tip-np.r_[h['xy'],h['z']] for _,tip,_ in rows]
        if min(np.linalg.norm(a) for a in away)<45:return ''
        up=[np.linalg.norm(p-np.r_[h['xy'],h['top']]-a)<.45*np.linalg.norm(a) for a,(_,_,p) in zip(away,rows)]
        still=[np.linalg.norm(p[:2]-h['xy'])<35 and abs(p[2]-h['top'])<22 for _,_,p in rows]
        if all(up):h['sure']=True
        elif all(still):
            name=h['name'];self.hand=None;self.changed=rows[-1][0]-.5;self.dropped=name
            self.board.things[name].pos=np.r_[h['xy'],h['top']]
            return f'没夹住{name}：手抬起后它还留在原处。夹爪开度 {self.width:.0f}，再重新到它的 body 夹一次，会自动夹窄一点'
        return ''
    def sway(self):
        """How far the carried object hangs beside the fingertip in the eyes of the cameras, (0,0) until measured.
        Both cameras may be off by a centimetre. The object carried and the one below it are off by the same."""
        return self.hand['sway'] if self.hand and self.hand.get('sway') is not None else np.zeros(2)
    def compare(self):
        """Measures the sway while the hand stands still. True once it is known."""
        h=self.hand
        if not h:return True
        if h.get('sway') is not None:return True
        t=self.board.things.get(h['name']);got=[]
        for i in (0,2):
            q=[p[:2]-tip[:2] for _,tip,p,c in self.watch if c==i and np.linalg.norm(tip-self.tip)<1.5][-4:]
            if len(q)>=2:got.append(np.median(q,axis=0)-(t.off[i] if t else 0))
        if len(got)<2 or np.linalg.norm(got[0]-got[1])>12:return False
        s=np.mean(got,axis=0)
        if np.linalg.norm(s)>SWAY:return False
        h['sway']=s;self.moved(self.tip,self.path[-1][0]);return True
    def hover(self,a):
        """Steps to a place right above the object something is put on. [] when there is nothing to compare."""
        h=self.hand;t=self.board.things.get(a.get('name'))
        if not h or not t or a.get('at')!='on_top' or h.get('sway') is not None or h.get('hovered') or self.board.above(t) not in (None,self.board.things.get(h['name'])):return []
        h['hovered']=True;z=min(self.high[2]-TIP-1,t.top+h['below']+HOVER)
        return self.route(*t.xy,z) if z>=t.top+h['below']+CLEAR else []
    # Camera 02
    def look_down(self,a,steps):
        """Steps to a place above the object the fingers are about to go around, [] when there is no need to look."""
        t=self.board.things.get(a.get('name'))
        if not self.near or self.hand or t is None or a['tool']!='move_to' or a.get('at')!='body':return []
        if getattr(t,'checked',None) is not None and np.linalg.norm(t.checked-t.pos)<4:return []
        # The last look only confirmed what 01 and 03 say by now. That holds for this task.
        if self.fixes and self.fixes[-1][2] and np.linalg.norm(self.fixes[-1][1])<SAME:return []
        z=min(self.high[2]-TIP-1,t.top+ABOVE)
        if z<t.top+LEAST:return []
        return [s for s in steps if s[0]!='to']+self.route(max(t.xy[0]-ASIDE,self.low[0]+1),t.xy[1],z)
    def stare(self,name,now):
        """The hand stands above it. Whoever feeds the cameras sees this and asks camera 02."""
        self.peek=dict(name=name,since=now+.12,rows=[],round=bool(self.board.things[name].cone))
    def closer(self,at,spots):
        """What camera 02 saw at that moment: (colour, x y top). Counts only while the hand stood still."""
        p=self.peek
        if p is None or at<p['since']:return
        t=self.board.things.get(p['name'])
        if t is None:return
        near=[s for c,s in spots if s is not None and (not c or t.name.startswith(c) or t.name[:1] not in '红绿蓝') and np.linalg.norm(s[:2]-t.xy)<NEAR]
        if near:p['rows'].append(min(near,key=lambda s:np.linalg.norm(s[:2]-t.xy)))
    def looked(self):
        """True once two looks agree. The difference then moves everything the fixed cameras said."""
        p=self.peek
        if p is None:return True
        if len(p['rows'])<2:return False
        a=np.array(p['rows'][-3:])
        if np.ptp(a,axis=0).max()>6:return False
        t=self.board.things[p['name']];d=np.median(a,axis=0)-t.pos;self.peek=None;self.blank=0
        if np.linalg.norm(d[:2])>ODD or not -LOWER<d[2]<ODD:self.fixes.append((t.name,d,False));return True
        self.fixes.append((t.name,d,True));self.move_all(d);t.checked=t.pos.copy();t.guess=False;return True
    def unseen_below(self):
        """Time is up. After two looks without an answer camera 02 is left alone."""
        if self.peek is None:return False
        self.peek=None;self.blank+=1
        if self.blank>=2:self.near=False
        return True
    def move_all(self,d):
        """The same places, a little elsewhere. Only with an empty hand."""
        d=np.asarray(d,float);b=self.board;b.shift=b.shift+d
        for t in [*b.things.values(),*b.new.values()]:
            if t.pos is not None:t.pos=t.pos+d
            if getattr(t,'checked',None) is not None:t.checked=t.checked+d
            for q in t.rows.values():
                for i,(at,p,c,s) in enumerate(q):q[i]=(at,p+d,c,s)
        if b.plates is not None:b.flat(b.plates,b.boxes,d)
        self.start={n:p+d[:2] for n,p in self.start.items()};self.wanted=[p+d[:2] for p in self.wanted]
        if self.placed:
            for k in ('from','to'):self.placed[k]=np.asarray(self.placed[k],float)+d[:2]
            self.placed['top']+=d[2]
    def doubtful(self):
        """True when a short carry has not been confirmed and the fingers would open next to where it stood."""
        h=self.hand
        return bool(h and not h['sure'] and h.get('left') and np.linalg.norm(self.tip[:2]-h['xy'])<115)
    def unclear(self,a,to):
        """True when a move relies on something the cameras are about to show: where a cup just uncovered or put down
        really is, or that the last one has truly left the place this move goes through."""
        t=self.board.things.get(a.get('name')) if a.get('at')=='body' else None
        if t is not None and t.guess and (np.linalg.norm(t.xy-self.tip[:2])>=110 or self.tip[2]>=t.top+45):return True
        if self.hand is None and self.width<72 and any(t.guess for t in self.board.things.values()) and self.tip[2]>self.board.table(self.tip[:2])+BITE+80:return True
        return self.ghost(self.tip,to,90) is not None
    def ghost(self,a,b,r):
        """The last object put down, as long as no camera has seen that it really left, if a path passes its old place."""
        p=self.placed;t=p and self.board.things.get(p['name'])
        if not t or not t.guess or np.linalg.norm(p['to']-p['from'])<45:return
        a,b=np.asarray(a[:2],float),np.asarray(b[:2],float);d=b-a;n=float(d@d);s=np.clip((p['from']-a)@d/n,0,1) if n>1 else 0.
        return p if np.linalg.norm(a+s*d-p['from'])<r else None
    def moved(self,tip,now):
        """Measured fingertip position. The carried object goes along."""
        self.tip=np.asarray(tip,float);h=self.hand
        # Pictures arrive late, so the hand also hides what it touched a moment ago.
        self.path.append((now,self.tip,h['below'] if h else 0.))
        while now-self.path[0][0]>LAG:self.path.popleft()
        if h:
            t=self.board.things.get(h['name'])
            if t is not None:t.pos=np.array([*(self.tip[:2]+self.sway()),h['top']+self.tip[2]-h['z']])     # where to expect it in the picture
        if h and not h.get('left') and (self.tip[2]>h['z']+50 or np.linalg.norm(self.tip[:2]-h['xy'])>70):h['left']=now
    # Geometry
    def bounds(self,p):
        lo=self.low-[0,0,TIP];hi=self.high-[0,0,TIP]
        if np.any(p<lo) or np.any(p>hi):
            raise Refuse(f'拒绝：({p[0]:.0f},{p[1]:.0f}) Z={p[2]:.0f} 超出工作范围，X {lo[0]:.0f} 到 {hi[0]:.0f}，Y {lo[1]:.0f} 到 {hi[1]:.0f}，指尖 Z {lo[2]:.0f} 到 {hi[2]:.0f}')
        return p
    def others(self,*skip):
        held=self.hand['name'] if self.hand else None
        return [t for n,t in self.board.things.items() if n!=held and n not in skip]
    def floor(self,a,b,n):
        """Lowest fingertip height at n places along a straight line over the table that clears everything there."""
        a,b=np.asarray(a[:2],float),np.asarray(b[:2],float);p=a+np.linspace(0,1,n)[:,None]*(b-a);top=np.full(n,self.board.table(b)+20)
        def raise_to(z,centre,r):
            near=np.linalg.norm(p-centre,axis=1)<r;top[near]=np.maximum(top[near],z)
        for t in self.others():raise_to(t.top,t.xy,90)
        g=self.ghost(a,b,90)
        if g:raise_to(g['top'],np.asarray(g['from'],float)[:2],90)
        for lo,hi in self.board.boxes:
            if not self.known(lo,hi):raise_to(hi[2],(lo[:2]+hi[:2])/2,60+np.linalg.norm(hi[:2]-lo[:2])/2)
        return top+CLEAR+(self.hand['below'] if self.hand else 0.)
    def known(self,lo,hi):
        """A depth box that is just one of the tracked objects."""
        c=(lo[:2]+hi[:2])/2;spots=[t.xy for t in self.board.things.values()]+list(self.start.values())
        return any(np.linalg.norm(c-p)<60 for p in spots)
    def route(self,x,y,z,slow=0.):
        """The shortest way over whatever stands between: straight up as far as needed, along a tight
        string over the obstacles, straight down. Low and close to the base the real arm is several
        times faster than high and far out. The last slow mm are taken carefully."""
        goal=self.bounds(np.array([x,y,z],float));p=self.tip;flat=float(np.linalg.norm(goal[:2]-p[:2]));out=[]
        if flat>3:
            n=max(3,int(flat/6)+2);low=self.floor(p,goal,n);high=low.max();top=self.high[2]-TIP
            if high>top:raise Refuse(f'拒绝：越过途中物体要抬到 Z={high:.0f}，超过上限 {top:.0f}。先把挡路的物体移开')
            low[0]=max(low[0],p[2]);low[-1]=max(low[-1],z);at=np.linspace(0,flat,n);keep=[]
            for i in range(n):         # upper hull
                while len(keep)>1 and (low[keep[-1]]-low[keep[-2]])*(at[i]-at[keep[-2]])<=(low[i]-low[keep[-2]])*(at[keep[-1]]-at[keep[-2]]):keep.pop()
                keep.append(i)
            way=[np.array([*(p[:2]+(goal[:2]-p[:2])*at[i]/flat),low[i]]) for i in keep]
            lift=way[0][2]-p[2];drop=way[-1][2]-z
            # Corners are rounded, the curve may dip into the clearance by a few mm but never use it up.
            if lift>2:way[0][2]=min(top,way[0][2]+EASE)
            else:way.pop(0)
            if drop>2:way[-1][2]=min(top,way[-1][2]+EASE)
            out=[list(w) for w in way]
        last=out[-1][2] if out else p[2]
        if slow and last-z>slow+3:out.append([x,y,z+slow])
        if not out or np.linalg.norm(np.array(out[-1])-goal)>.05:out.append([x,y,z,SLOW] if slow and last-z>2 else [x,y,z])
        return [['to',*(round(float(v),2) for v in (q[0],q[1],q[2]+TIP)),*q[3:]] for q in out]
    def blocked(self,x,y,z,*skip,width=None):
        """Neighbours in the way of the fingers at this width, or of the carried object."""
        width=self.width if width is None else width
        for t in self.others(*skip):
            dx,dy=abs(t.xy-[x,y]);d=math.hypot(dx,dy)
            if self.hand:
                if d<APART and z-self.hand['below']<t.top+4:return t,d
            elif dx<47 and dy<width/2+45 and z<t.top+5:return t,d
        for lo,hi in self.board.boxes:
            if not self.known(lo,hi) and z<hi[2] and lo[0]-30<x<hi[0]+30 and lo[1]-45<y<hi[1]+45:return None,0
    def thing(self,name):
        t=self.board.things.get(name)
        if t is None:raise Refuse(f'拒绝：现场没有{name}，现在能看到的是'+'、'.join(self.names))
        return t
    def free(self):
        """An empty place on the table, close to the hand."""
        spots=[t.xy for t in self.others()]+list(self.start.values())+self.wanted;best=None
        for x in range(300,691,30):
            for y in range(-190,191,30):
                if any(lo[0]-50<x<hi[0]+50 and lo[1]-50<y<hi[1]+50 for lo,hi in self.board.boxes if not self.known(lo,hi)):continue
                d=min([130.]+[np.linalg.norm(p-[x,y]) for p in spots]);v=d-.05*np.linalg.norm(self.tip[:2]-[x,y])
                if best is None or v>best[0]:best=(v,x,y)
        return best[1:] if best else None
    def spot(self):
        f=self.free();return f'({f[0]},{f[1]})' if f else '没有'
    def where(self,p,who=None):
        """Offset from an object. The place itself, or an offset from its own place, means where it was at the start."""
        if 'of' in p:
            n=p['of'];d=np.array([p['dx'],p['dy']],float)
            if n==who or np.linalg.norm(d)<APART*.6:
                if n not in self.start:raise Refuse(f'拒绝：没有记录{n}开始时的位置')
                return self.start[n]+d
            return self.thing(n).xy+d
        return np.array([p['x'],p['y']],float)
    # Tools. Each returns steps, an empty list means nothing to move.
    def caught(self):
        """The name of what hangs between the closed fingers although the hand was thought empty. From then on it counts as held."""
        t=self.at_tip() if self.hand is None and self.width<72 else None
        if t is None or t.guess:return ''
        low=t.top-t.height;rest=max([o.top for o in self.others(t.name) if np.linalg.norm(o.xy-t.xy)<OVER and o.top<t.top-6],default=self.board.table(t.xy))
        if low<rest+25:return ''
        self.hand=dict(name=t.name,below=float(self.tip[2]-low),width=self.width,z=float(self.tip[2]),xy=t.xy.copy(),top=t.top,sure=True,least=self.width-TIGHTER);self.placed=None;self.dropped=''
        return t.name
    def plan(self,a):
        n=self.caught()
        if n:raise Refuse(f'拒绝：手里其实夹着{n}，先把它放到该放的地方')
        return getattr(self,'do_'+a['tool'])(a)
    def do_move_to(self,a):
        t=self.thing(a['name']);x,y=t.xy;at=a['at'];h=self.hand
        if h and h['name']==t.name:raise Refuse(f'拒绝：{t.name}就在手里')
        if at=='above':return self.route(x,y,min(self.high[2]-TIP-1,t.top+40+(h['below'] if h else 0)))
        if at=='on_top':
            if not h:raise Refuse('拒绝：手里没有物体，先夹住要放的物体')
            up=self.board.above(t)
            if up is not None and up.name!=h['name']:raise Refuse(f'拒绝：{t.name}上面已经有{up.name}。放到{up.name}上，或先把手里的放到“空位”，再移开{up.name}')
            x,y=t.xy-self.sway();return self.route(x,y,t.top+2+h['below'],TOUCH)
        if h:raise Refuse(f'拒绝：手里还拿着{h["name"]}，先把它放到“目标位置”或“空位”')
        up=self.board.above(t)
        if up is not None:raise Refuse(f'拒绝：{up.name}在{t.name}上面，先拿走{up.name}')
        table=self.board.table(t.xy);z=max(t.top-BITE,self.low[2]-TIP+1,table+15)
        if z>t.top-8:raise Refuse(f'拒绝：{t.name}顶面只有 Z={t.top:.0f}，太矮，夹不到')
        need=t.width(t.top-z)
        if need>70:raise Refuse(f'拒绝：{t.name}宽约 {need:.0f}，夹爪最多开 80，夹不下')
        # Open wide, or only as far as neighbours allow.
        for w in (80.,need+14):
            b=self.blocked(x,y,z,t.name,width=w)
            if not b:break
        else:
            n=b[0].name if b[0] else '障碍物'
            raise Refuse(f'拒绝：手指会撞上旁边的{n}，两者中心只隔 {b[1]:.0f}。先处理{n}，把它夹起来放到“空位”')
        fit=need+8<=self.width<=w+2
        return ([] if fit else [['open'] if w==80. else ['grip',round(w,1)]])+self.route(x,y,z,t.top-z+6)
    def do_move_place(self,a):
        h=self.hand;p=a['place'];name=h and h['name'];own=next((g for g in self.goal if g['object']==name),None)
        if p=='目标位置':
            if not h:raise Refuse('拒绝：手里没有物体，没有目标位置')
            if own is None:raise Refuse(f'拒绝：目标里没有要求{name}在哪，用“空位”或坐标')
            if own['on']!=TABLE:raise Refuse(f'拒绝：{name}应该在{own["on"]}上，用 move_to({own["on"]}, on_top)' if own['on']!=HAND else f'拒绝：{name}应该留在手里')
            p=own.get('place') or '空位'
        if p=='空位':
            f=self.free()
            if not f:raise Refuse('拒绝：桌面没有空位了')
            p=dict(x=f[0],y=f[1])
        elif isinstance(a['place'],dict) and h:
            for g in self.goal:
                if g['object']!=name and g['on']==TABLE and g.get('place') and np.linalg.norm(self.where(g['place'],g['object'])-[p['x'],p['y']])<40:
                    raise Refuse(f'拒绝：({p["x"]:.0f},{p["y"]:.0f}) 是{g["object"]}的目标位置，不是{name}的。用“目标位置”或“空位”')
        x,y=(float(v) for v in self.where(p,name));table=self.board.table((x,y))
        if not h:return self.route(x,y,table+CUP+40)
        z=table+1+h['below'];b=self.blocked(x,y,z)
        if b:
            who=b[0].name if b[0] else '没认出的障碍物'
            if a['place']!='目标位置' and self.home(own):raise Refuse(f'拒绝：({x:.0f},{y:.0f}) 被{who}占着。{name}的目标位置现在空着，直接 move_place(目标位置)')
            raise Refuse(f'拒绝：({x:.0f},{y:.0f}) 被{who}占着，中心只隔 {b[1]:.0f}。先把手里的放到“空位”，再把{who}移走')
        if self.goal:
            self.left(self.goal);todo={g['object'] for g in self.goal}-set(self.met)
            for t in self.others():
                # The fingers open along Y. A neighbour there could not be picked up any more.
                dx,dy=abs(t.xy-[x,y])
                if t.name in todo and dx<47 and dy<84:raise Refuse(f'拒绝：放在 ({x:.0f},{y:.0f}) 会挤住{t.name}，之后手指夹不到它。先把手里的放到“空位”，把{t.name}移好再放这里')
        x,y=np.array([x,y])-self.sway();return self.route(x,y,z,TOUCH)
    def do_nudge(self,a):
        p=self.tip+[a['dx'],a['dy'],a['dz']];self.bounds(p);h=self.hand;table=self.board.table(p[:2])
        if p[2]-(h['below'] if h else 0)<table-1:raise Refuse(f'拒绝：会碰到桌面 Z={table:.0f}')
        b=self.blocked(*p,*(t.name for t in self.others() if np.linalg.norm(t.xy-p[:2])<18 and not h))
        if b:raise Refuse(f'拒绝：会撞上{b[0].name if b[0] else "障碍物"}')
        return [['to',*(round(float(v),2) for v in p+[0,0,TIP]),SLOW]]
    def do_grip(self,a):
        h=self.hand;m=a['mode']
        if m=='open':
            if h:
                rest,name=self.support();gap=self.tip[2]-h['below']-rest
                if gap>12:
                    if name!=TABLE:raise Refuse(f'拒绝：{h["name"]}的底部离{name}顶面还有 {gap:.0f}，松开会掉落。要叠上去就 move_to({name}, on_top)，要放桌面就 move_place(空位)')
                    raise Refuse(f'拒绝：{h["name"]}的底部离桌面还有 {gap:.0f}，松开会掉落。先 move_place 放到桌面')
            if not h and self.width>78:return []
            # Between close neighbours the fingers open only as far as there is room.
            x,y,z=self.tip
            near=[abs(t.xy[1]-y) for t in self.others() if abs(t.xy[0]-x)<47 and z<t.top+5 and 30<abs(t.xy[1]-y)<85]
            if h and near:
                w=2*(min(near)-45)
                if w>=h['width']+12:return [['grip',round(float(min(w,80)),1)]]
            return [['open']]
        if m!='hold':
            w=float(np.clip(m,0,80))
            if h and w>h['width']+2:raise Refuse('拒绝：手里有物体，松开用 open')
            t=self.at_tip()
            if h or t is not None:
                least=h['least'] if h else t.width(t.top-self.tip[2])-SQUEEZE-TIGHTER
                if w<least-.5:raise Refuse(f'拒绝：合到 {w:.0f} 会把{h["name"] if h else t.name}压坏，最窄 {least:.0f}。'+('现在的开度已经夹着它' if h else '用 grip(hold)，宽度自动算'))
            return [['grip',round(w,1)]]
        if h:raise Refuse(f'拒绝：已经夹着{h["name"]}')
        t=self.at_tip()
        if t is None:
            n=min(self.others(),key=lambda o:np.linalg.norm(o.xy-self.tip[:2]),default=None)
            raise Refuse('拒绝：两指之间没有物体。'+(f'最近的是{n.name}，横向离 {np.linalg.norm(n.xy-self.tip[:2]):.0f}，指尖 Z={self.tip[2]:.0f}，它的顶面 Z={n.top:.0f}。先 move_to 它的 body' if n else ''))
        w=t.width(t.top-self.tip[2])-SQUEEZE-(TIGHTER if self.dropped==t.name else 0)
        return [['grip',round(float(np.clip(w,8,72)),1)]]
    def do_look(self,a):
        if a['name'] in self.names:raise Refuse(f'拒绝：{a["name"]}已经在 state.objects 里，不用找')
        return []
    def support(self):
        """Height and name of what is right below the carried object."""
        h=self.hand;low=self.tip[2]-h['below'];on=self.board.things.get(h.get('onto'))
        if on is not None and np.linalg.norm(on.xy-self.tip[:2])<OVER and abs(on.top-low)<30:return on.top,on.name
        below=[t for t in self.others() if np.linalg.norm(t.xy-self.tip[:2])<OVER and t.top<low+10]
        if below:
            t=max(below,key=lambda t:t.top);return t.top,t.name
        return self.board.table(self.tip[:2]),TABLE
    def at_tip(self):
        near=[t for t in self.others() if np.linalg.norm(t.xy-self.tip[:2])<18 and t.top-60<self.tip[2]<t.top-4]
        return max(near,key=lambda t:t.top,default=None)
    # Results, from the measured end position and width
    def done(self,a,report,now):
        """(text, as expected) once the arm has reported the end of a tool call."""
        self.moved(np.asarray(report['xyz'],float)-[0,0,TIP],now);old=self.width;self.width=float(report['width_mm'])
        if a['tool']!='grip':
            h=self.hand
            if h:h['onto']=a['name'] if a.get('at')=='on_top' else None
            if h and (a['tool']=='move_place' or a.get('at')=='on_top'):
                return f'到位，{h["name"]}的底部已经贴着{TABLE if a["tool"]=="move_place" else a["name"]}，要放下就 grip(open)',True
            return '到位',True
        if a['mode']=='open':
            if not self.hand:return f'夹爪开度 {self.width:.0f}',True
            h=self.hand;t=self.board.things[h['name']];rest,name=self.support();at=self.tip[:2]+self.sway();self.hand=None;self.changed=now
            nest=NEST if name!=TABLE else t.height
            if not h['sure']:self.placed=dict(name=t.name,to=at.copy(),top=h['top'],**{'from':h['xy']})
            t.pos=np.array([*at,rest+nest]);t.guess=True;t.seen=0.;self.dropped=''
            for q in t.rows.values():q.clear()
            return f'已松开{t.name}，它现在在{name}上',True
        if self.hand:
            self.hand['width']=self.width;return f'仍夹着{self.hand["name"]}，开度 {self.width:.0f}',True
        t=self.at_tip()
        if t is None or a['mode']!='hold' and self.width>t.width(t.top-self.tip[2])-2:return f'夹爪开度 {self.width:.0f}',True
        self.hand=dict(name=t.name,below=float(self.tip[2]-self.board.base(t)),width=self.width,z=float(self.tip[2]),
                       xy=t.xy.copy(),top=t.top,sure=False,least=t.width(t.top-self.tip[2])-SQUEEZE-TIGHTER)
        inside=sorted((o for o in self.others() if t.cone and np.linalg.norm(o.xy-t.xy)<OVER and o.top<t.top),key=lambda o:-o.top)
        for i,o in enumerate(inside,1):
            # Cups hidden inside the one just taken reach almost as high, each one clearly lower than the last.
            o.pos[2]=max(o.top,t.top-7) if i==1 else min(max(o.top,t.top-7*i),inside[i-2].top-7);o.guess=True
            for q in o.rows.values():q.clear()
        self.watch.clear()
        return f'夹爪合到 {self.width:.0f}，应该夹住了{t.name}，抬起后由相机确认',True
    def retreat(self):
        """Fingers up and away from what was just released, so the cameras can see it."""
        near=[t for t in self.others() if np.linalg.norm(t.xy-self.tip[:2])<60 and t.top+50>self.tip[2]]
        if not near:return []
        z=min(self.high[2]-TIP-1,max(t.top for t in near)+75);return [['to',*(round(float(v),2) for v in (*self.tip[:2],z+TIP))]]
    # What the model reads
    def left(self,goal,tol=20.):
        """What the wished end state still lacks, from the live scene, and what is in the way."""
        out=[];ways=0;met=[]
        def way(name,g):
            """Who occupies the place where this object belongs."""
            if g['on'] in self.board.things:
                u=self.board.above(self.board.things[g['on']])
                return u.name if u is not None and u.name!=name else ''
            if not g.get('place'):return ''
            try:p=self.where(g['place'],name)
            except Refuse:return ''
            return next((o.name for o in self.others(name) if np.linalg.norm(o.xy-p)<APART-3),'')
        for g in goal:
            t=self.board.things.get(g['object']);name=g['object']
            if t is None:out.append(f'看不到{name}');continue
            held=bool(self.hand and self.hand['name']==name)
            if g['on']==HAND:
                if not held:out.append(f'{name}应该夹在手里，并抬离桌面')
                elif not self.hand['sure']:out.append(f'{name}已经夹着，还要抬到高处让相机确认')
                continue
            if held:
                rest,what=self.support();there=what==g['on'] and self.tip[2]-self.hand['below']-rest<=12
                if there and (what!=TABLE or self.home(g) and np.linalg.norm(self.where(g['place'],name)-self.tip[:2]-self.sway())<tol):
                    out.append(f'{name}已经在{"目标位置" if what==TABLE else what+"上"}，还夹着，只差 grip(open)');continue
            if held:w=way(name,g);ways+=bool(w);out.append(f'{name}还在手里，应该在{g["on"]}上'+(f'，但那里现在被{w}占着，先放“空位”' if w else '，它的目标位置现在空着，直接 move_place(目标位置)' if self.home(g) else ''));continue
            under=self.board.under(t);on=under.name if under is not None else TABLE
            w=way(name,g);tail=f'，但那里现在被{w}占着' if w else ''
            if on!=g['on']:ways+=bool(w);out.append(f'{name}应该在{g["on"]}上，现在在{on}上'+tail);continue
            if g.get('place'):
                try:p=self.where(g['place'],name)
                except Refuse:out.append(f'{name}的目标位置无法计算');continue
                if np.linalg.norm(p-t.xy)>tol:out.append(f'{name}应该在 ({p[0]:.0f},{p[1]:.0f})，现在在 ({t.xy[0]:.0f},{t.xy[1]:.0f})'+tail);ways+=bool(w);continue
            met.append(name)
        self.met=met;self.stuck=bool(out) and ways==len(out)
        return out
    def home(self,g):
        """True when this object's own place on the table is known and free."""
        if not g or g['on']!=TABLE or not g.get('place'):return False
        try:p=self.where(g['place'],g['object'])
        except Refuse:return False
        return all(np.linalg.norm(o.xy-p)>=APART-3 for o in self.others(g['object']))
    def crowded(self,goal):
        """Text when wished places are taken by something that stays, or by each other."""
        spots=[]
        for g in goal:
            if g['on']!=TABLE or not g.get('place'):continue
            try:p=self.bounds(np.array([*self.where(g['place'],g['object']),self.low[2]-TIP+1]))[:2]
            except Refuse as exc:return str(exc).replace('拒绝：','')
            spots.append((g['object'],p))
        self.wanted=[p for _,p in spots]
        moving={g['object'] for g in goal}
        rest=[(t.name,t.xy) for t in self.board.things.values() if t.name not in moving and self.board.under(t) is None]
        for i,(n,p) in enumerate(spots):
            for m,q in spots[i+1:]+rest:
                if np.linalg.norm(p-q)<APART-3:
                    return f'{n}的位置 ({p[0]:.0f},{p[1]:.0f}) '+(f'被{m}占着，而{m}没有要求移动' if any(m==r[0] for r in rest) else f'和{m}的位置重叠')
        return ''
    def unseen(self,goal,now):
        """Goal objects whose place is still only assumed after they were put down."""
        return [g['object'] for g in goal if (t:=self.board.things.get(g['object'])) and t.guess and not (self.hand and self.hand['name']==t.name)]
    def state(self):
        h=self.hand;rows=[]
        for t in self.others():
            u=self.board.under(t);rows.append(dict(name=t.name,x=round(t.xy[0]),y=round(t.xy[1]),top=round(t.top),on=u.name if u is not None else TABLE,
                                                   **({'width':round(float(t.size[1]))} if t.size is not None and not t.cone else {})))
        return dict(table=round(self.board.table()),tip=[round(float(v)) for v in self.tip],gripper=round(self.width),free_spot=self.spot(),
                    holding=dict(name=h['name'],confirmed=h['sure']) if h else None,objects=rows)
