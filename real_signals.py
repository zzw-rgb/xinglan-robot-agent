"""Real observations only. No hardware commands or inferred permission to move."""
import time, math, re
from collections import deque
import numpy as np

def hand_reading(hand):
    if not isinstance(hand,dict) or type(hand.get('grasped')) is not bool:return
    fields=('width_mm','max_mm','t_ms','age_ms')
    if not all(type(hand.get(k)) in (int,float) and math.isfinite(hand[k]) for k in fields):return
    w,m,t,a=[hand[k] for k in fields]
    if 0<=w<=m+0.2 and 0<m<100 and t>0 and 0<=a<=160:
        return dict(width_mm=round(w,2),max_mm=round(m,2),grasped=hand['grasped'],t_ms=t,age_ms=a)

class Signals:
    def __init__(self):
        self.reset()
    def reset(self):
        self.at=None
        self.hand=None
        self.last_t=0
        self.flags={}
        self.trace=deque(maxlen=6)
        self.history=deque(maxlen=90)
        self.force=None
        self.anchor=None
        self.alert=''
        self.contact_at=None
        self.collision_at=None
    def feed(self,s,now):
        if self.at is not None and now-self.at>.5:
            self.trace.clear();self.hand=None;self.anchor=None
            self.history.clear()
        self.at=now
        self.flags={k:s.get(k) if type(s.get(k)) is bool else None for k in ('collision','contact')}
        if self.flags['contact']:self.contact_at=now
        if self.flags['collision']:self.collision_at=now
        h=hand_reading(s.get('hand'))
        force=s.get('force_base')
        self.force=None
        if isinstance(force,list) and len(force)==6 and all(type(x) in (int,float) and math.isfinite(x) for x in force):
            value=math.hypot(*force[:3])
            if math.isfinite(value):self.force=round(value,2)
        self.history.append((now,h['width_mm'] if h and h['t_ms']>self.last_t else None,self.force))
        if not h or h['t_ms']<=self.last_t:
            self.hand=None;self.trace.clear();self.anchor=None;return
        self.last_t=h['t_ms']
        self.trace.append((now,h['width_mm'],h['grasped']))
        self.hand=h
        if self.anchor is not None:
            if not h['grasped']:self.alert='夹持信号丢失，请核查释放或滑落'
            elif abs(h['width_mm']-self.anchor)>1.5:self.alert='夹持开度变化，疑似滑移'
        if not h['grasped']:self.anchor=None
        if len(self.trace)>=4:
            part=list(self.trace)[-4:]
            if self.anchor is None and part[-1][0]-part[0][0]>=.24 and all(x[2] for x in part):
                widths=[x[1] for x in part]
                if max(widths)-min(widths)<=.6:self.anchor=float(np.median(widths))
    def summary(self,now):
        if self.at is None or not 0<=now-self.at<.45:
            return dict(fresh=False,hand=None,contact=None,collision=None,state='无新鲜读数',warning=self.alert)
        h=self.hand
        if h and (now-self.at)*1000+h['age_ms']>450:h=None
        state=('夹爪反馈缺失' if not h else '未报告夹持' if not h['grasped'] else
               '夹持信号持续，目标待核对' if self.anchor is not None else '检测到夹持信号，待稳定')
        return dict(fresh=True,hand=h,state=state,warning=self.alert,force_norm_n=self.force,**self.flags,
                    contact_seen=self.contact_at is not None,collision_seen=self.collision_at is not None)

class Wrist:
    """Camera optical axis residual. The camera centre is not a calibrated fingertip."""
    def __init__(self):
        self.clear()
    def clear(self,reason='等待 02 目标'):
        self.rows=deque(maxlen=5);self.reason=reason;self.epoch=None
    def put(self,data,name,now):
        try:
            if data['camera']!=1:return
            if self.epoch!=data['epoch']:self.clear()
            if not 0<=data['age_ms']<=850:self.clear('02 结果过期');return
            objects=data['objects']
            color=next((i for i,s in enumerate(('红','蓝','绿')) if s in name),None)
            if color is not None:
                objects=[o for o in objects if len(o.get('colors',[]))==3 and
                         o['colors'][color]>=.30 and np.argmax(o['colors'])==color]
            if len(objects)!=1:self.clear('目标不唯一' if objects else '02 未见目标');return
            o=objects[0]
            stamp=data['stamp']
            if not isinstance(stamp,int) or stamp<=0:raise ValueError
            if self.rows:
                delta=stamp-self.rows[-1][0]
                if delta<=0:self.clear('02 帧序号异常');return
                if delta>1100 or now-self.rows[-1][1]>1.2:self.clear()
            self.epoch=data['epoch']
            x,y,b,h=o['box']
            fx,fy,cx,cy=data['K']
            if not (x>1 and y>1 and b>=7 and h>=7 and x+b<639 and y+h<479 and
                    0<fx<2000 and 0<fy<2000 and 0<cx<640 and 0<cy<480):
                self.clear('目标边缘不全或内参异常');return
            v=np.asarray(o.get('xyz_mm'),float)
            if v.shape!=(3,) or not np.isfinite(v).all() or not 100<=v[2]<=2000 or o['valid']<65:v=None
            self.rows.append((stamp,now,v,data['age_ms'],(x+b*.5,y+h*.5),(cx,cy)))
        except (KeyError,TypeError,ValueError,IndexError):self.clear('02 数据不完整')
    def summary(self,now):
        if not self.rows:return {'status':self.reason}
        stamp,t,_,age,_,axis=self.rows[-1]
        if not 0<=now-t or (now-t)*1000+age>1200:return {'status':'02 观测过期'}
        if len(self.rows)<3:return {'status':f'02 稳定观测 {len(self.rows)} / 3'}
        rows=list(self.rows)[-3:]
        centers=np.array([r[4] for r in rows])
        if np.ptp(centers,axis=0).max()>14:return {'status':'目标移动，等待稳定'}
        center=np.median(centers,axis=0)
        residual=dict(stamp=stamp,axis_px=list(axis),center_px=center.tolist(),offset_px=np.round(center-axis,1).tolist())
        if any(r[2] is None for r in rows):return dict(residual,status='仅二维，深度不足')
        pts=np.stack([a[2] for a in rows])
        if np.ptp(pts,axis=0).max()>12:return dict(residual,status='仅二维，深度波动')
        return dict(residual,status='腕部相机光轴偏差',xyz_mm=np.median(pts,axis=0).tolist(),
                    optical_frame='相机右、下、前，非基座或夹爪目标')

def proximity(world,raw,now,shift=(0,0,0)):
    """Visible surface intrusion cue near an EE segment. Cannot establish clearance."""
    if not raw or raw.get('error') or raw.get('mode')!='Idle':return '等待空闲末端读数'
    try:
        start=np.asarray(raw['O_T_EE'][12:15],float)*1000
        delta=np.asarray(shift,float)
        if start.shape!=(3,) or delta.shape!=(3,) or not np.isfinite([start,delta]).all():return '读数无效'
        views=[world.frames[i] for i in (0,2)]
        if any(not 0<=now-f.arrived<1.25 or abs(f.stamp-raw['observed_at']*1000)>950 for f in views):
            return '深度与末端时间不匹配'
        if abs(views[0].stamp-views[1].stamp)>620:return '两视角不同步'
        near=[]
        for i,f in zip((0,2),views):
            if i in world.errors:return '深度校验异常'
            p=f.points-start
            if len(p)<200 or not np.isfinite(p).all():return '有效点不足'
            u=np.clip((p@delta)/max(1.,float(delta@delta)),0,1)
            distance=np.linalg.norm(p-u[:,None]*delta,axis=1)
            if (distance<100).sum()>=4:near.append(f'0{i+1}')
        return ('、'.join(near)+' 近区有表面，含本体可能') if near else '未见近区点簇，盲区未知'
    except (KeyError,ValueError,TypeError,AttributeError):return '等待 01、03 点云'

def question(text):
    s=re.sub(r'[\s，,。？！!？?]','',text)
    if re.fullmatch(r'(?:星澜)?(?:帮我|请|能不能)?(?:看一下|看看|查询|检查|查看|显示)?(?:一下)?(?:现在|当前)?(?:真机)?(?:夹爪(?:现在|当前)?(?:开了多少|开多大|开度多少|开度有多大)|(?:末端)?(?:估计)?外力(?:有多大|是多少|多少)?|有(?:没有)?(?:碰撞|接触)|(?:夹爪|杯子)?(?:抓稳|抓住|滑落|滑掉)了)(?:吗)?',s):return True
    return bool(re.fullmatch(r'(?:星澜|千跃)?(?:帮我|请|你能)?(?:打开|查看|显示|查询|检查|看看)?(?:一下)?(?:真机反馈|真机监测|现场监测|夹爪反馈|夹爪开度|夹爪状态|夹持状态|抓住了吗|抓稳了吗|有没有滑落|腕部偏差|腕部对位|碰撞反馈|接触反馈|现场回执|真机回执)(?:是多少|怎么样|如何|吗)?',s))

def describe(state,wrist):
    h=state['hand']
    text=(f"夹爪开度 {h['width_mm']:.2f} 毫米，" if h else '')+state['state']+'。'
    if state['warning']:text+=state['warning']+'。'
    if state.get('collision_seen'):text+='本次连接期间有碰撞信号，请现场核查。'
    if state.get('contact_seen'):text+='本次连接期间有接触信号。'
    if state.get('fresh') and state.get('collision_seen') is False and state.get('contact_seen') is False:
        text+='本次观测未报告接触或碰撞。'
    if 'xyz_mm' in wrist:
        x,y,z=wrist['xyz_mm']
        text+=f'02 光轴偏差 X {x:+.0f}、Y {y:+.0f} 毫米，表面深度 {z:.0f} 毫米。'
    elif 'offset_px' in wrist:
        x,y=wrist['offset_px']
        text+=f"02 目标框相对光轴 X {x:+.0f}、Y {y:+.0f} 像素，{wrist['status']}。"
    return text
