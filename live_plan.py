"""Spoken requests, model plans and visual routes -> real FR3 steps, mm in robot_base."""
import json,math,re,unicodedata
import numpy as np
from scene_plan import TIP,BITE,SQUEEZE,cup_width
from mission_intent import numeral
from preview_plan import request,NoMotion,number
from task_spec import expand_step
from rua_actions import strip_greeting

LOW,HIGH=np.array([240.,-250.,160.]),np.array([720.,240.,510.])
# Same axes the simulator uses for the same words.
WAYS={'上':(2,1),'下':(2,-1),'右':(0,1),'左':(0,-1),'前':(1,1),'后':(1,-1)}
UNIT={'毫米':1,'mm':1,'厘米':10,'公分':10,'cm':10,'米':1000,'m':1000}
STOP='不要|别|先不|不用|禁止|取消|如果|怎么|如何|为什么|能不能介绍|是否|了吗|吗$|仿真|模拟|预演|虚拟'

def outside(xyz,low=LOW,high=HIGH):
    """Reason when a waypoint leaves the site box, else ''."""
    for k,v,a,b in zip('XYZ',xyz,low,high):
        if not a<=v<=b:return f'{k} 会到 {v:.0f} mm，超出真机工作范围 {a:.0f} 到 {b:.0f} mm'
    return ''

def ensure(steps,low=LOW,high=HIGH):
    for s in steps:
        if s[0]=='to':
            reason=outside(s[1:4],low,high)
            if reason:raise ValueError(reason+'。')
    return steps

def to(p):return ['to',*(round(float(v),2) for v in p)]

def words(text):
    """Direct commands that need no model. Returns an operation tuple or None."""
    s=re.sub(r'[\s，。！？,.!?、~]','',unicodedata.normalize('NFKC',strip_greeting(text)).lower().replace('−','-'))
    s=re.sub(r'^(?:(?:请你|请|帮我|给我|麻烦你|麻烦|现在|让|把|将|控制|用|真机|实体机械臂|机械臂|机器人|fr3|末端|星澜))+','',s)
    if re.search(STOP,s):return
    s=re.sub('(?:一下|吧|呗|好吗)$','',s)
    if re.fullmatch('(?:夹爪)?(?:全部|完全)?(?:张开|打开|松开|松)(?:夹爪|爪子|手爪|手)?',s):
        return ('open',) if s!='打开' else None
    if re.fullmatch('(?:夹爪)?(?:合拢|闭合|合上|夹紧|夹住|关闭|收拢|并拢)(?:夹爪|爪子|手爪|手)?',s) and s!='关闭':return ('close',)
    m=re.fullmatch(r'(?:夹爪|爪子|手爪)?(?:张开|打开|开|合拢|合|闭合|收|夹|调)?(?:到|成|至)(\d+(?:\.\d+)?|[零一二三四五六七八九十两]+)(毫米|厘米|公分|mm|cm)(?:宽|开度)?',s)
    if m and re.match('夹|爪|手爪|张|合|闭',s):return ('grip',numeral(m[1])*UNIT[m[2]])
    if re.fullmatch('(?:回家|回到?home(?:点|位)?|home|回零|归零|复位|回到?(?:初始|原始|起始|最初)(?:位置|姿态|位)|回到?(?:原位|原点|起点)|返回(?:起点|原位|原点))',s):return ('home',)
    if re.fullmatch('(?:放下|放下来|把?(?:它|杯子|物体|东西|[红蓝绿]色?的?杯子?)放下(?:来)?|放到?桌(?:子|面)?上|放回(?:去|桌上|原处|桌面))',s):return ('place',)
    n=r'(\d+(?:\.\d+)?|[零一二三四五六七八九十百两]+)(毫米|厘米|公分|米|mm|cm|m)'
    m=re.fullmatch(r'(?:向|往|朝)?([上下左右前后])(?:方|边|面)?(?:抬高|移动|平移|抬|移|走|挪|升|降|动)?(?:了)?'+n,s)
    way=WAYS[m[1]] if m else None
    if not m:
        m=re.fullmatch(r'(抬高|抬起|抬升|升高|上升|提高|降低|下降|放低)(?:来)?'+n,s)
        if m:way=(2,-1 if m[1] in ('降低','下降','放低') else 1)
    if not m:
        m=re.fullmatch(r'(?:沿|基座)*([xyz])轴?(?:的)?(正方向|正向|正|\+|负方向|负向|负|-)(?:移动|平移|移|走)?'+n,s)
        if m:
            way=('xyz'.index(m[1]),-1 if m[2][0] in '负-' else 1)
            m=(None,None,m[3],m[4])
    if m:
        delta=[0.,0.,0.];delta[way[0]]=way[1]*numeral(m[2])*UNIT[m[3]]
        return ('by',*delta) if any(delta) else None

FAULTS={'communication_constraints_violation':'控制通信中断','cartesian_reflex':'末端受力过大触发保护','joint_reflex':'关节受力过大触发保护',
    'joint_velocity_violation':'关节速度超限','cartesian_velocity_violation':'末端速度超限','joint_position_limits_violation':'关节到达限位',
    'self_collision_avoidance_violation':'自碰撞保护','cartesian_position_limits_violation':'末端到达限位','power_limit_violation':'功率超限'}
def fault(raw):
    """Readable FR3 error with the controller's own name."""
    names=[str(n) for n in (raw or {}).get('errors') or []]
    text='、'.join((FAULTS[n]+'（'+n+'）') if n in FAULTS else n for n in names[:3])
    return 'FR3 报错'+('：'+text if text else '')+'。请在 Desk 里确认现场并清除错误，再重新开启真机控制'

def chain(text):
    """'先…再…最后…' made only of plain commands. Returns every step, or None for the model."""
    one=words(text)
    if one:return [one]
    s=unicodedata.normalize('NFKC',strip_greeting(text))
    if re.search(STOP,re.sub(r'\s','',s)):return
    parts=[p for p in re.split(r'[,，、;；。\s]+|然后|接着|之后|并且|最后|再|先',s) if p]
    if not 2<=len(parts)<=12:return
    ops=[words(p) for p in parts]
    if not all(ops) or any(o[0]=='place' for o in ops) or any(o[0]=='home' for o in ops[:-1]):return
    return ops

def fmt(delta):
    return '，'.join(f'基座 {k}{v:+.0f} mm' for k,v in zip('XYZ',delta) if abs(v)>=.5)

def compile_plan(raw,xyz,width,low=LOW,high=HIGH):
    """Model JSON -> dict(label, steps, repeat, seconds). Every point is checked first."""
    obj=json.loads(raw)
    if not isinstance(obj,dict):raise ValueError('没有得到有效动作。')
    if obj.get('tool')=='sequence':items=obj.get('steps')
    else:obj.pop('from_live',None);items=[obj]
    if not isinstance(items,list) or not 1<=len(items)<=12:raise ValueError('一次任务支持 1 至 12 步动作。')
    pos=np.array(xyz,float);grip=float(width);steps=[];labels=[];repeat=1;seconds=0.
    for item in items:
        d=expand_step(item)
        times=number(d.get('repeat',1),0,1000);limit=number(d.get('duration',0),0,86400)
        if d.get('mode')=='jog':
            v=np.array([number(x) for x in d['velocity']]);speed=float(np.linalg.norm(v))
            if v.shape!=(3,) or speed<.001:raise ValueError('方向无效。')
            u=v/speed
            room=min(((high if u[i]>0 else low)[i]-pos[i])/u[i] for i in range(3) if abs(u[i])>1e-6)
            room=min(room-1,speed*limit if limit else math.inf)
            if room<1:raise ValueError('这个方向已经到工作范围边缘。')
            pos=pos+u*room;steps.append(to(pos));labels.append('持续移动，'+fmt(u*room));continue
        start=np.r_[np.zeros(6),min(80.,grip)]
        d.pop('repeat',None);d.pop('duration',None)
        try:rows,_,_,mode,label=request(json.dumps(d),start,pos)
        except NoMotion:continue
        except (TypeError,KeyError,ValueError,OverflowError) as exc:raise ValueError('动作数据无效，请换一种说法。') from exc
        if np.abs(rows[:,3:6]).max()>.5:raise ValueError('真机末端姿态由底层控制器锁定，目前不能旋转，只能平移和开合。')
        if mode=='circle':
            # Chords near 25 mm keep the outline round without hundreds of stops.
            n=int(np.clip(round(math.pi*number(d['diameter'],.1,5000)/25),12,36))
            rows=rows[np.unique(np.rint(np.linspace(0,len(rows)-1,n+1)).astype(int))]
        origin=pos.copy();part=[]
        for a,b in zip(rows,rows[1:]):
            if np.abs(b[:3]-a[:3]).max()>=.5:
                pos=origin+b[:3];part.append(to(pos))
            if abs(b[6]-a[6])>.5:
                part.append(['open'] if b[6]>=78 else ['close'] if b[6]<=3 else ['grip',round(float(b[6]),1)])
                grip=b[6]
        if not part:continue
        if times!=1 or limit:
            if len(items)==1:repeat,seconds=(0 if limit else int(times)),limit
            else:part=part*max(1,min(50,int(times)))
            if repeat!=1 and np.abs(pos-origin).max()>=.5:
                part.append(to(origin));pos=origin
        steps+=part
        if mode=='circle':labels.append(label)
        elif len(part)<=6 and times==1:
            at=origin
            for s in part:
                if s[0]=='to':labels.append(fmt(np.array(s[1:])-at));at=np.array(s[1:])
                else:labels.append('张开' if s[0]=='open' else '合拢' if s[0]=='close' else f'夹爪到 {s[1]:g} mm')
        else:labels.append(f'{len(part)} 段路径')
    if not steps:raise ValueError('已经在目标位置，无需移动。')
    if len(steps)>600:raise ValueError('动作步数过多，请拆开说。')
    return dict(label=' → '.join(labels)[:80],steps=ensure(steps,low,high),repeat=repeat,seconds=seconds)

def simplify(points,tol=1.2):
    """Douglas-Peucker. Drops samples that lie on a straight run."""
    p=np.asarray(points,float);keep={0,len(p)-1};stack=[(0,len(p)-1)]
    while stack:
        a,b=stack.pop()
        if b-a<2:continue
        d=p[b]-p[a];size=np.linalg.norm(d);q=p[a+1:b]-p[a]
        dist=np.linalg.norm(q-np.outer(np.clip(q@d/size**2,0,1),d),axis=1) if size>1e-6 else np.linalg.norm(q,axis=1)
        i=int(np.argmax(dist))
        if dist[i]>tol:keep.add(a+1+i);stack+=[(a,a+1+i),(a+1+i,b)]
    return p[sorted(keep)]

def compile_route(path,grasp,low=LOW,high=HIGH,tighter=0.):
    """A checked visual route. Returns steps and the grasp height (None without grasp)."""
    end=path.approach if grasp else len(path.tcp)
    steps=[to(v) for v in simplify(path.tcp[:end])[1:]]
    if not steps or np.linalg.norm(np.array(steps[-1][1:])-path.goal)>1:steps.append(to(path.goal))
    if not grasp:return ensure(steps,low,high),None
    top=np.asarray(path.scene.top,float)
    table=float(np.max(path.scene.plates@np.r_[top[:2],1.]))
    # TCP heights. The fingertips are TIP lower and stay 15 mm above the table.
    z=max(top[2]+TIP-BITE,low[2]+1,table+TIP+15)
    if z>top[2]+TIP-8:
        raise ValueError(f'杯顶高度约 {top[2]:.0f} mm，手指够不到杯身。请把杯子垫高。')
    xy=path.goal[:2];near=np.r_[xy,top[2]+TIP+8]
    slow=[*to(np.r_[xy,z]),15.]
    lift=np.r_[xy,min(max(path.goal[2],z+110),high[2]-2)]
    grip=round(float(np.clip(cup_width(path.scene,top[2]+TIP-z)-SQUEEZE-tighter,25,70)),1)
    return ensure([['open'],*steps,*([to(near)] if near[2]<path.goal[2]-1 else []),slow,['grip',grip],to(lift)],low,high),z
