"""Continuous straight segments through one Physical-Skydive bridge session.

Same native bridge, readings, box, mass, path and self-collision checks as
fr3_control.execute(). Two differences: waypoints share one session, and the
target advances as fast as the bridge's own joint limit allows instead of 10 mm/s.
The native limits stay in charge: 0.09 rad/s derating, 0.15 rad/s stop, 5 mm tracking,
workspace box, 150 ms command watchdog.

The bridge judges |dq| + 0.2 s * ddq. Above .09 it slows down at once, and it only recovers
below .06. The robot keeps its commanded position in float32, so ddq flickers, more so the
further the arm reaches. FLICKER leaves room for that, else the bridge derates to 2 percent.
Checked by replaying the logs of 2026-12-27: 37 s for a move that took 36 s.
"""
import json,math,shutil,time
from uuid import uuid4
import numpy as np

JOINT=.078        # rad/s planned at most
BUDGET=.088       # rad/s, the bridge derates above .09
FLICKER=.24       # s, 0.2 s look-ahead of the bridge with a margin of 1.2
ROUND=2.**-24*1e6 # float32 rounding of a metre value as an acceleration, per binade
TOP=60.           # mm/s ceiling in free space
RAMP=45.          # mm/s2
TICK=.025
CORNER=1.2        # mm, intermediate waypoint
BEND=15.          # mm, a rounded corner starts this far before it
FRESH=.6          # s, a reading this young needs no second one while the arm stands still
SESSION=240.      # s, the bridge ends at 300

def _mat(x=0,y=0,z=0,a=0,b=0):
    c,s=math.cos(a),math.sin(a);C,S=math.cos(b),math.sin(b)
    return np.array([[C,-S,0,x],[c*S,c*C,-s,y],[s*S,s*C,c,z],[0,0,0,1.]])
LINKS=[(0,0,.333,0),(0,0,0,-math.pi/2),(0,-.316,0,math.pi/2),(.0825,0,0,math.pi/2),
       (-.0825,.384,0,-math.pi/2),(0,0,0,math.pi/2),(.088,0,0,math.pi/2)]
def jacobian(q):
    m=_mat();ms=[]
    for v,j in zip(LINKS,q):m=m@_mat(*v,j);ms.append(m)
    p=(m@_mat(z=.2104))[:3,3];a=np.array([k[:3,2] for k in ms]);o=np.array([k[:3,3] for k in ms])
    return np.vstack([np.cross(a,p-o).T,a.T])
def allowed(q,u,cap=TOP):
    """Fastest mm/s along unit direction u that the bridge accepts without derating."""
    u=np.asarray(u,float);inv=np.linalg.pinv(jacobian(q),rcond=1e-3)[:,:3];need=np.abs(inv@u)
    grain=ROUND*2.**np.floor(np.log2(np.maximum(np.abs(reach(q)),1e-3)))*(np.abs(u)>.02)
    room=np.clip(BUDGET-FLICKER*(np.abs(inv)@grain),.012,JOINT)
    return min(cap,float((room/np.maximum(need,1e-6)).min())*1000)
def reach(q):
    """Metres. Where the controller frame is."""
    m=_mat()
    for v,j in zip(LINKS,q):m=m@_mat(*v,j)
    return (m@_mat(z=.2104))[:3,3]

def bend(start,goals,caps,size=BEND):
    """Rounds every corner so that nothing has to stop there. Returns goals, caps and the index of
    the original goal each one belongs to. The curve stays inside the corner, less than size away."""
    p=np.vstack([start,goals]).astype(float);out=[];cap=[];who=[]
    for i,(g,c) in enumerate(zip(p[1:],caps)):
        if i<len(caps)-1:
            a,b=p[i]-g,p[i+2]-g;la,lb=np.linalg.norm(a),np.linalg.norm(b)
            if la>4 and lb>4 and -(a@b)<math.cos(math.radians(35))*la*lb and a@b<.9*la*lb:
                ra,rb=min(size,la*.45),min(size,lb*.45);low=min(c,caps[i+1])
                for t in np.linspace(0,1,6):
                    out.append(g+a/la*ra*(1-t)**2+b/lb*rb*t**2);cap.append(c if t==0 else low);who.append(i)
                continue
        out.append(g);cap.append(c);who.append(i)
    return np.array(out),cap,who

class March:
    """Pure polyline follower in mm. Never runs far ahead of the controller output."""
    def __init__(self,points,caps):
        self.p=np.asarray(points,float);d=np.diff(self.p,axis=0)
        self.size=np.linalg.norm(d,axis=1);self.dir=d/np.maximum(self.size,1e-9)[:,None]
        self.at=np.r_[0,np.cumsum(self.size)];self.length=float(self.at[-1]);self.caps=caps
        self.s=self.v=0.
    @property
    def k(self):return int(min(len(self.size)-1,np.searchsorted(self.at,self.s,side='right')-1))
    @property
    def u(self):return self.dir[self.k]
    @property
    def point(self):
        k=self.k;return self.p[-1] if self.s>=self.length else self.p[k]+self.dir[k]*(self.s-self.at[k])
    def step(self,output,limit,dt):
        k=self.k;want=min(limit,self.caps[k],math.sqrt(2*RAMP*max(0.,self.length-self.s))+2)
        for i in range(k+1,len(self.caps)):   # slow down before a slower part
            want=min(want,math.sqrt(self.caps[i]**2+2*RAMP*max(0.,self.at[i]-self.s)))
        # Stopping distance of the native profile plus transport delay.
        if np.linalg.norm(self.point-np.asarray(output))>want*want/240+want*.12+1:want=0.
        self.v+=max(-3*RAMP*dt,min(RAMP*dt,want-self.v))
        self.s=min(self.length,self.s+max(0.,self.v)*dt)
        return self.point

def runs(start,goals):
    """Waypoints joined where the direction turns less than 35 degrees. [(first,last)]"""
    p=np.vstack([start,goals]).astype(float);out=[];first=0
    for i in range(1,len(goals)):
        a,b=p[i]-p[i-1],p[i+1]-p[i];n=np.linalg.norm(a)*np.linalg.norm(b)
        if n<1e-9 or a@b<math.cos(math.radians(35))*n:out.append((first,i-1));first=i
    return out+[(first,len(goals)-1)]

def follow(b,goals,caps,hold,control,initial,alive=lambda:True,progress=lambda i:None,shape=None):
    """goals in metres, robot_base. Returns like drive(). shape maps goals onto the mock's own origin."""
    live=b.mode=='execute';site=hold.site;b.gear=1
    begin=time.monotonic();due=None;part=0;march=None;stalled=None;last=begin;shown=-1;asked=False
    outcome,reason='CANCELLED','停止、失焦、任务变更或观测过期';peak=0.
    while True:
        row=b.receive(timeout=2 if due is None else .15)
        if row['kind']=='finished':raise control.BridgeError('unexpected native stop')
        if not row['ready']:continue
        now=time.monotonic();robot=row['robot'];pose=control.matrix_pose7(robot['O_T_EE'])
        if live:
            site.check_position(pose);control.compatible_mass(site,robot['m_total'],robot['F_x_Ctotal'])
        here=np.array(pose[:3])*1000
        if due is None:
            if live:
                control.at_start(initial,pose,robot['q'],row['gripper']);q=None
            else:q=np.array(initial['q_rad'],float)
            lock=list(row['target_pose7'][3:])
            if len(lock)!=4 or abs(math.hypot(*lock)-1)>1e-5:raise control.Refused('控制器未给出可锁定的姿态')
            start=list(pose);points=np.array([g[:3] for g in goals],float)*1000
            if shape:points=shape(here,points)
            parts=runs(here,points);corner=here;due=now;before=None
        if not hold.ok() or not alive():break
        if now-begin>SESSION or not 0<=now-row['host_monotonic_ns']/1e9<=.1:
            outcome,reason='FAILED','超时或控制反馈迟到';break
        if now<due:continue
        if row['sequence']!=b.seq or (b.seq and not row['enabled']):
            if now-due>.1:outcome,reason='FAILED','未确认上一指令或使能已丢失';break
            continue
        dt=min(.05,max(.001,now-last)) if b.seq else TICK
        last=now;due=now+TICK*.5         # every state packet, 20 ms. Longer steps shake the joints
        first,end=parts[part];goal=points[end]
        if march is None:
            march=March(np.vstack([corner,points[first:end+1]]),caps[first:end+1]);stalled=None
        output=np.array(row['output_column_major'][12:15])*1000
        if q is not None:            # the mock has no joints, integrate them
            if before is not None:q=q+np.linalg.pinv(jacobian(q))@np.r_[(output-before)/1000*(shape.sign if shape else 1),0,0,0]
            before=output
        speed=max(map(abs,robot['dq']));peak=max(peak,speed)
        final=part==len(parts)-1;off=float(np.linalg.norm(here-goal))
        if march.s>=march.length and asked and row['settled'] and np.linalg.norm(output-goal)<.05:
            stalled=stalled or now
            arrived=off<=(control.ECHO_M*1000 if final else CORNER) and (speed<.015 or not final)
            if arrived or now-stalled>=(.4 if off<=control.REACH_M*1000 else control.BLOCKED_S):
                if off>control.REACH_M*1000:
                    outcome,reason='BLOCKED','轨迹已停但末端未到目标，可能接触物体';break
                if final:outcome,reason='COMPLETED',None;break
                part+=1;corner=goal;march=None;asked=False;due=now;continue
        k=march.k
        if first+k!=shown:shown=first+k;progress(shown)
        u=march.u*(shape.sign if shape else 1)
        target=march.step(output,allowed(robot['q'] if q is None else q,u) if march.size[k]>1e-6 else TOP,dt)
        asked=march.s>=march.length
        hold.message='连续移动';b.drive(target/1000,7);hold.sent=True
    b.send(b.last['target_pose7'],enable=False,stop=True)
    final=b.finish()
    if final['status']!='COMPLETE':outcome,reason='FAILED','控制器中断，需要查看终止原因'
    return dict(status=outcome,reason=reason,mode=b.mode,commands=b.seq,controller=final,initial_pose7=start,
                target_pose7=[*(points[parts[part][1]]/1000),*lock],last_pose7=control.matrix_pose7(b.last['robot']['O_T_EE']),
                index=max(0,shown),peak_joint_rate=peak,duration_s=time.monotonic()-begin)

class Mirror:
    """The synthetic bridge always starts at one place. Mirror axes so any route fits its box."""
    def __init__(self,initial,low,high):self.xyz=np.array(initial['pose7'][:3])*1000;self.low=low;self.high=high;self.sign=np.ones(3)
    def __call__(self,origin,points):
        d=points-self.xyz
        for k in range(3):
            for s in (1,-1):
                v=origin[k]+s*d[:,k]
                if v.min()>=self.low[k]*1000+1 and v.max()<=self.high[k]*1000-1:self.sign[k]=s;break
        self.origin=origin
        return origin+d*self.sign
    def back(self,p):return self.xyz+(np.asarray(p)-self.origin)*self.sign

def ended(control,row,before):
    """The last 1 kHz row of a finished session, in the form of a separate reading. It says what the
    arm measured while it was still held, so it is marked and never used as proof of an idle arm."""
    r=row['robot'];g=row['gripper']
    return dict(before,pose7=list(control.matrix_pose7(r['O_T_EE'])),q_rad=list(r['q']),dq_rad_s=list(r['dq']),
                hand=dict(before['hand'],width=g['width'],max_width=g['max_width'],is_grasped=bool(g['is_grasped'])),
                errors=bool(r.get('current_errors')),contact=any(r.get('cartesian_contact') or ()),
                collision=any(r.get('cartesian_collision') or ()),modes=None,after_motion=True)
def moved_since(before,now):
    """Has anybody touched the arm or the fingers since a marked reading?"""
    return (math.dist(before['pose7'][:3],now['pose7'][:3])>.001 or max(abs(a-b) for a,b in zip(before['q_rad'],now['q_rad']))>.01
            or abs(before['hand']['width']-now['hand']['width'])>.002)
def reading(robot):
    """One proper reading of the idle arm before it moves. Each takes about 1.1 s, so none is repeated."""
    c=robot.control;last=robot.sample
    if not last.get('after_motion'):
        robot.site.check_read(last)
        if time.monotonic()-robot.read_at<FRESH:return last
    now=robot.arm.sample();robot.site.check_read(now)
    if last.get('after_motion'):
        if moved_since(last,now):raise c.Refused('起点或夹爪已变化，需要新读数和新动作')
    else:c.at_start(last,now['pose7'],now['q_rad'],now['hand'])
    robot.sample=now;robot.read_at=time.monotonic();return now

def mock_path(robot,goals,caps,hold,alive,progress):
    """Native bridge in mock mode. No IP, token or FCI."""
    import field_mock
    c=robot.control;arm=robot.arm;site=hold.site;before=arm.sample();site.check_read(before)
    for g in goals:site.check_position([*g[:3],*before['pose7'][3:]])
    # The synthetic start is 246 mm above the box floor, longer strokes need a second session.
    todo=[];last=np.array(before['pose7'][:3])
    for i,(g,cap) in enumerate(zip(goals,caps)):
        n=max(1,math.ceil(np.abs(np.subtract(g[:3],last)).max()/.2))
        todo+=[(i,last+(np.array(g[:3])-last)*k/n,cap) for k in range(1,n+1)];last=np.array(g[:3])
    while todo:
        now=np.array(arm.snapshot['pose7'][:3]);n=1
        while n<len(todo) and all(np.abs(t[1]-now).max()<=.2 for t in todo[:n+1]):n+=1
        part,todo=todo[:n],todo[n:]
        native=robot.folder/('mock_'+uuid4().hex[:12]);native.mkdir(mode=0o700)
        bridge=field_mock.Bridge(native,ip=None);assert bridge.mode=='mock' and bridge.ip is None
        start=arm.sample();shape=robot.shape=Mirror(start,site.low,site.high);robot.sample=start
        try:
            with bridge:
                hold.started=True
                r=follow(bridge,[t[1].tolist() for t in part],[t[2] for t in part],hold,c,start,alive,lambda k:progress(part[k][0]),shape)
        finally:robot.shape=None;robot.sign=shape.sign
        pose=list(start['pose7']);pose[:3]=(shape.back(np.array(r['last_pose7'][:3])*1000)/1000).tolist()
        arm.snapshot['pose7']=pose;r['index']=part[r['index']][0]
        if r['status']!='COMPLETED':break
    return dict(r,sample=arm.sample(),trace=str(native))

def nominal(sample,limit=.08,real=.0815):
    """The offline model of the fingers ends at 80 mm, the real ones rest anywhere between 80.0 and 81. On 2026-12-28 an
    open hand at 80.0017 mm had every path refused. Only what the path check is told is rounded down."""
    h=sample['hand'];return dict(sample,hand=dict(h,width=limit)) if limit<h['width']<=real else sample

def execute_path(robot,goals,caps,hold,alive,progress,smooth=False):
    """fr3_control.execute() for several waypoints, metres in robot_base. smooth rounds the corners."""
    from execution.fr3_path import check_path
    c=robot.control;site=hold.site;Refused=c.Refused;plain=goals
    if smooth:
        at=(robot.arm.sample() if robot.mock else robot.sample)['pose7'][:3]
        g,caps,who=bend(np.array(at)*1000,np.array([v[:3] for v in goals],float)*1000,caps)
        goals=(g/1000).tolist();show=progress;progress=lambda i:show(who[i])
    if robot.mock:
        r=mock_path(robot,goals,caps,hold,alive,progress)
        return dict(r,index=who[r['index']]) if smooth else r
    if (not robot.token or not hold.ok() or 'MOVE' not in site.allowed or site.arm_backend!='cce'
            or c.Site.read(site.path)!=site or not robot.sample):
        raise Refused('需要本次现场授权、有效配置及未过期的动作')
    sample=reading(robot);start=sample['pose7']
    phases=[('P'+str(i+1),[*g[:3],*start[3:]]) for i,g in enumerate(plain)]
    for _,p in phases:site.check_position(p)
    for g in goals:site.check_position([*g[:3],*start[3:]])
    run=robot.folder/('path_'+uuid4().hex[:12]);run.mkdir(mode=0o700)
    try:c.simulate_lines(start,phases,run);check_path(nominal(sample),phases,run)
    except ValueError as exc:raise Refused('路径没通过关节限位或自碰检查：'+str(exc)[:80]) from exc
    if shutil.disk_usage(run).free<json.loads((c.ROOT/'configs/offline.json').read_text())['min_free_mib']*1024**2:
        raise Refused('轨迹记录盘剩余不足 2 GiB')
    native=run/'native';native.mkdir();ip=c.endpoint()
    if c.Site.read(site.path)!=site or not hold.ok():raise Refused('执行前现场配置或控制信号已失效')
    hold.started=True
    with c.Bridge(native,home=False,ip=ip,confirmation=robot.token,gf220=None) as bridge:
        result=follow(bridge,goals,caps,hold,c,sample,alive,progress)
        post=result['sample']=ended(c,bridge.last,sample)
    if smooth:result['index']=who[result['index']]
    if post['errors'] or post['contact'] or post['collision']:
        result.update(status='FAILED',reason='动作后读数：有报错、接触或碰撞');return result
    if result['status']=='COMPLETED':
        if (math.dist(post['pose7'][:3],goals[-1][:3])>c.REACH_M or
                c.orientation_error(post['pose7'],[*goals[-1][:3],*result['target_pose7'][3:]])>c.load('gamepad_home.json')['orientation_tolerance_rad']):
            result.update(status='FAILED',reason='动作后读数未证实达到目标')
    return result
