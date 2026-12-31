"""Kinematic tabletop simulator. Inputs are logical operations, never FR3 commands."""
from dataclasses import dataclass,field
from copy import deepcopy
import math
import numpy as np
from twin import HOME
from scene_plan import Scene,pose,position,inverse,clearance

COLORS='红绿蓝'
PLACES={'左':(510.,-185.),'中':(510.,0.),'右':(510.,185.)}
ENTRY={'红':(390.,-158.),'蓝':(445.,163.),'绿':(645.,-15.)}
DIRECTIONS={'左':(0,-1),'右':(0,1),'前':(1,0),'后':(-1,0)}
FLOOR=95.
H=90.
GRIP=H-9.
HIGH=325.
SPACE=112.

@dataclass
class State:
    cups:dict=field(default_factory=lambda:dict(ENTRY))
    q:np.ndarray=field(default_factory=lambda:np.array(HOME))
    width:float=68.
    held:str=''
    focus:str=''
    on:dict=field(default_factory=dict)
    def copy(self):return deepcopy(self)
    def bottom(self,c):
        seen=set()
        while c in self.on:
            if c in seen:raise ValueError('杯子不能互相支撑。')
            seen.add(c);c=self.on[c]
        return FLOOR+H*len(seen)
    def above(self,c):
        return next((k for k,v in self.on.items() if v==c),'')
    def check(self):
        if len(set(self.on.values()))!=len(self.on):raise ValueError('一个杯顶只能支撑一只杯子。')
        for c,base in self.on.items():
            if c not in self.cups or base not in self.cups or self.held in (base,c) or self.cups[c]!=self.cups[base]:
                raise ValueError('支撑关系与当前位置不符。')
            self.bottom(c)
        roots={k:p for k,p in self.cups.items() if k!=self.held and k not in self.on}
        if any(not free(roots,k,p) for k,p in roots.items()):raise ValueError('桌面位置重叠或超出范围。')
        return self
    def xyz(self,c):
        if c==self.held:return position(self.q)-[0,0,GRIP]
        return np.array([*self.cups[c],self.bottom(c)])

@dataclass(frozen=True)
class Op:
    kind:str
    cup:str
    dest:tuple=()
    height:float=150.
    radius:float=0.
    clockwise:bool=True
    support:str=''
    def title(self):
        if self.support:return self.cup+'杯 → '+self.support+'杯上'
        if self.kind=='hover':return self.cup+'杯 · '+('环绕' if self.radius else '悬停')
        if self.kind=='pick':return '拿起'+self.cup+'杯'
        if self.kind=='home':return '返回起点'
        dst=next((k+'区' for k,v in PLACES.items() if self.dest==v),None)
        return self.cup+'杯 → '+(dst or ('临时位' if self.kind=='buffer' else '目标位'))

def inside(pt):
    x,y=pt
    return 300<=x<=690 and abs(y)<=290 and np.hypot(x,y)<735

def free(cups,c,pt):
    return inside(pt) and all(k==c or math.dist(xy,pt)>=SPACE for k,xy in cups.items())

def distribute(cups,targets):
    # Resolve dependency cycles with a free buffer, including two-way swaps.
    src=dict(cups)
    if any(not free(targets,c,v) for c,v in targets.items()):raise ValueError('目标位重叠或超出桌面。')
    pending=[c for c,v in targets.items() if math.dist(src[c],v)>1]
    ops=[]
    while pending:
        c=next((k for k in pending if free(src,k,targets[k])),None)
        if c:
            ops.append(Op('move',c,targets[c]));src[c]=targets[c];pending.remove(c)
        else:
            if any(k not in pending and any(math.dist(v,targets[j])<SPACE for j in pending) for k,v in src.items()):
                raise ValueError('目标位被其他杯子占用，可以说“交换红杯和蓝杯”。')
            c=next((k for k in pending if any(j!=k and math.dist(src[k],targets[j])<SPACE for j in pending)),None)
            if not c or len(ops)>=8:raise ValueError('无法安排临时位置。')
            dest=next((p for p in [(355.,0.),(645.,0.),(355.,215.),(355.,-215.),(640.,215.),(640.,-215.)]
                       if free(src,'',p) and free(targets,'',p)),None)
            if dest is None:raise ValueError('缺少可用的临时位置。')
            ops.append(Op('buffer',c,dest));src[c]=dest
    return ops

@dataclass
class Step:
    op:Op
    start:State
    end:State
    times:np.ndarray
    joints:np.ndarray
    widths:np.ndarray
    held:list
    stages:list
    tcp:np.ndarray
    margin:float
    error:float
    @property
    def duration(self):return self.times[-1]
    def sample(self,t):
        if t>=self.duration:return self.end.copy(),self.stages[-1]
        i=min(len(self.times)-2,max(0,int(np.searchsorted(self.times,t,side='right'))-1))
        v=(t-self.times[i])/(self.times[i+1]-self.times[i])
        st=self.start.copy()
        st.q=self.joints[i]*(1-v)+self.joints[i+1]*v
        st.width=self.widths[i]*(1-v)+self.widths[i+1]*v
        st.held=self.held[i]
        if st.held:st.on.pop(st.held,None)
        elif self.start.held or any(self.held[:i]):
            st.cups=dict(self.end.cups);st.on=dict(self.end.on)
        return st,self.stages[i+1]

def inspect_scene(state,omit):
    boxes=[[state.xyz(k)-[34,34,0],state.xyz(k)+[34,34,H]] for k in state.cups if k!=omit]
    return Scene(None,None,np.array([[0.,0.,FLOOR]]),np.array(boxes),None)

def compile_step(start,op,cancelled):
    start.check()
    state=start.copy();c=op.cup;state.focus=c or state.focus
    if state.held and (c!=state.held or op.kind in ('home','hover','pick')):
        raise ValueError(f'还拿着{state.held}杯。请先指定放置位置。')
    if c and state.above(c) and op.kind!='hover':raise ValueError(f'需要先挪开{c}杯上方的{state.above(c)}杯。')
    src=state.on.get(c,'')
    dest_z=FLOOR
    if op.support:
        b=op.support
        if b not in state.cups or b==c or state.above(b) or op.dest!=state.cups[b]:
            raise ValueError('杯顶已占用或支撑关系无效。')
        dest_z=state.bottom(b)+H
    if op.dest and not op.support and not free(state.cups,c,op.dest):
        if not inside(op.dest):raise ValueError('目标超出虚拟桌面，请减小位移。')
        other=next(k for k,p in state.cups.items() if k!=c and math.dist(p,op.dest)<SPACE)
        raise ValueError(f'目标靠近{other}杯，杯心至少相隔 {SPACE:g} 毫米。可改位置或交换。')
    if op.kind=='hover' and (not 85<=op.height<=400 or not (op.radius==0 or 25<=op.radius<=180)):
        raise ValueError('悬停高度或环绕半径无效。')
    times=[0.];qs=[state.q];points=[position(state.q)];widths=[state.width]
    hands=[state.held];stages=['准备'];margin=float('inf');error=0.
    R=pose(np.array(HOME))[:3,:3]
    def pose_at(q,width,stage,dt,scene,target=None):
        nonlocal margin,error
        if cancelled():raise InterruptedError()
        dq=max(abs(q-state.q))
        if dq>.16:raise ValueError('关节变化过快，请换一个位置。')
        for v in ((q+state.q)*.5,q):
            d=clearance(v,max(width,state.width),scene)
            if d<8:raise ValueError(stage+'时机械臂间隙不足，请更换目标。')
            margin=min(d,margin)
            if state.held:
                pt=position(v);bottom=pt[2]-GRIP
                if bottom<FLOOR-.5:raise ValueError('杯底低于桌面。')
                for k,xy in state.cups.items():
                    if k==state.held:continue
                    top=state.bottom(k)+H
                    touching=(k==src and stage=='提升') or (k==op.support and stage in ('放置','松爪'))
                    if touching and math.dist(xy,pt[:2])<.6 and bottom>=top-.5:continue
                    if bottom<top+12 and math.dist(xy,pt[:2])<82:
                        raise ValueError('搬运经过'+k+'杯，请调整放置位置。')
        state.q=q;state.width=width
        times.append(times[-1]+max(dt,dq/1.2));qs.append(q);points.append(position(q))
        hands.append(state.held);widths.append(width);stages.append(stage)
        if target is not None:error=max(error,float(np.linalg.norm(points[-1]-target)))
    def travel(pt,stage,scene,speed=195):
        begin=points[-1];length=np.linalg.norm(pt-begin)
        if length<.2:return
        n=max(2,math.ceil(length/10))
        for dest in np.linspace(begin,pt,n+1)[1:]:
            pose_at(inverse(state.q,dest,R),state.width,stage,length/n/speed,scene,dest)
    def grip(value,name,holding,scene):
        pose_at(state.q,value,name,.42,scene)
        state.held=hands[-1]=holding
    full=inspect_scene(state,state.held)
    high=max(HIGH,max(state.bottom(k)+H for k in state.cups if k!=state.held)+GRIP+30,dest_z+GRIP+88)
    if points[-1][2]<high-1:travel(np.r_[points[-1][:2],high],'抬升',full)
    if op.kind=='home':
        travel(position(HOME),'返回起点',full)
    elif op.kind=='hover':
        pt=np.r_[state.cups[c],state.bottom(c)+H+op.height]
        travel(np.r_[pt[:2],high],'接近',full);travel(pt,'悬停',full)
        if op.radius:
            for a in np.linspace(0,math.tau,45):
                travel(pt+op.radius*np.array([math.sin(a)*(-1 if op.clockwise else 1),math.cos(a),0]),'环绕',full,115)
            travel(pt,'返回悬停点',full)
    else:
        others=inspect_scene(state,c)
        if not state.held:
            xy=state.cups[c]
            travel(np.r_[xy,high],'接近',full)
            grip(78.,'张爪','',full)
            travel(np.r_[xy,state.bottom(c)+GRIP],'下探',others,115)
            grip(53.,'夹取',c,others)
            state.on.pop(c,None)
            travel(np.r_[xy,high],'提升',others,130)
        if op.dest:
            travel(np.r_[op.dest,high],'搬运',others)
            travel(np.r_[op.dest,dest_z+GRIP],'放置',others,115)
            err=np.linalg.norm(state.xyz(c)-np.r_[op.dest,dest_z])
            if err>.5:raise ValueError('落点复核未通过。')
            grip(78.,'松爪','',others)
            state.cups[c]=op.dest
            if op.support:state.on[c]=op.support
            travel(np.r_[op.dest,high],'撤回',others,150)
    if len(qs)==1:pose_at(state.q,state.width,'复核',.3,full)
    if error>.5:raise ValueError('路径复核未通过。')
    return Step(op,start.copy(),state,np.array(times),np.array(qs),np.array(widths),hands,stages,np.array(points),margin,error)

def compile_all(initial,ops,cancelled=lambda:False):
    if not ops or len(ops)>12:raise ValueError('请提供 1 到 12 个有效步骤。')
    steps=[];state=initial
    for op in ops:
        if cancelled():raise InterruptedError()
        try:step=compile_step(state,op,cancelled)
        except ValueError as exc:raise ValueError(f'第 {len(steps)+1} 步 · {exc}') from exc
        # Check the actual release pose, not just the stored destination.
        if op.dest:
            release=step.stages.index('松爪')
            reached=position(step.joints[release])
            if (step.held[release] or step.held[release-1]!=op.cup or
                np.linalg.norm(reached-np.r_[op.dest,step.end.bottom(op.cup)+GRIP])>.5 or
                step.end.on.get(op.cup,'')!=op.support):
                raise ValueError('虚拟杯子的落点或间距复核未通过。')
        step.end.check()
        if not np.isfinite(step.joints).all() or not np.isfinite(step.widths).all():
            raise ValueError('关节或夹爪轨迹包含无效值。')
        steps.append(step);state=step.end
    return steps
