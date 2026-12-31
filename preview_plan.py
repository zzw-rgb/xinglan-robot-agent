"""Local digital-twin planner. No hardware or network interfaces."""
import json,time,math,re
from dataclasses import dataclass
import numpy as np
from PyQt5.QtWidgets import QDialog,QLabel,QPushButton,QHBoxLayout,QVBoxLayout,QPlainTextEdit
from PyQt5.QtCore import Qt,QTimer
from art import box,color,line,dot,mid,C,TXT,MUT

ZERO=np.array([0.,0.,0.,0.,0.,0.,68.])

def number(x,lo=-1e6,hi=1e6):
    if type(x) not in (float,int) or not lo<=x<=hi:raise ValueError()
    return float(x)

def timing(x):
    if not math.isfinite(x):return '持续'
    if x<60:return f'{x:.1f} 秒'
    return f'{int(x//60)} 分 {int(x%60):02d} 秒'

@dataclass
class Track:
    path:np.ndarray
    qs:np.ndarray
    times:np.ndarray
    total:float
    label:str
    boundary:bool=False

def request(raw,start,tcp,absolute=False):
    d=json.loads(raw)
    if type(d)!=dict or d.get('tool')!='preview':raise ValueError()
    mode=d.get('mode','path')
    extras={'path':{'points'},'circle':{'diameter','plane','clockwise'},'jog':{'velocity'}}
    if mode not in extras or set(d)-extras[mode]-{'tool','mode','seconds','repeat','duration'}:raise ValueError()
    seconds=number(d.get('seconds',10 if mode=='circle' else 1),.01,86400)
    duration=number(d.get('duration',0),0,86400)
    repeat=number(d.get('repeat',1),0,100000)
    if not repeat.is_integer():raise ValueError()
    pts=[start.copy()]
    if mode=='jog':
        vel=d['velocity']
        if type(vel)!=list or len(vel)!=3 or repeat!=1:raise ValueError()
        v=np.array([number(x) for x in vel]);speed=np.linalg.norm(v)
        if speed<.001:raise ValueError()
        seconds=min(duration or math.inf,2200/speed)
        dest=start.copy();dest[:3]+=seconds*v;pts.append(dest)
        return np.array(pts),seconds,seconds,mode,f'直线  {speed:g} mm/s'
    if mode=='circle':
        dia=number(d['diameter'],.1,5000)
        plane=d.get('plane','XY').upper()
        if plane not in ('XY','XZ','YZ') or type(d.get('clockwise',False))!=bool:raise ValueError()
        a,b=['XYZ'.index(k) for k in plane]
        # Begin on the rim, centre inward in the requested plane.
        axis=np.array([tcp[a],tcp[b]])
        axis=axis/np.linalg.norm(axis) if np.linalg.norm(axis)>.001 else np.array([1.,0.])
        tangent=np.array([-axis[1],axis[0]])*(-1 if d.get('clockwise') else 1)
        count=max(96,math.ceil(math.pi*dia/8))
        for theta in np.linspace(0,math.tau,count+1)[1:]:
            dest=start.copy()
            dest[[a,b]]+=dia*.5*((math.cos(theta)-1)*axis+math.sin(theta)*tangent)
            pts.append(dest)
        pts[-1]=start.copy()
        label=f'{plane} 圆  Ø{dia:g} mm'
        seconds/=count
    else:
        rows=d['points']
        if type(rows)!=list or not 1<=len(rows)<=256:raise ValueError()
        for row in rows:
            if type(row)!=list or len(row) not in (3,6,7):raise ValueError()
            dest=pts[-1].copy()
            dest[:len(row)]=[number(x) for x in row]
            if not absolute:dest[:min(6,len(row))]+=start[:min(6,len(row))]
            if max(abs(dest[3:6]))>180 or not 0<=dest[-1]<=80:raise ValueError()
            if max(abs(dest-pts[-1]))>.0001:pts.append(dest)
        if len(pts)==1:raise NoMotion()
        if duration and repeat==1:seconds=duration/(len(pts)-1)
        if repeat!=1 and not np.allclose(pts[-1],start):
            pts.extend(pts[-2::-1])
        label=f'{len(pts)-1} 段路径'
    total=duration or (seconds*(len(pts)-1)*repeat if repeat else math.inf)
    return np.array(pts),seconds,total,mode,label

class NoMotion(Exception):pass

class Unreachable(Exception):pass

def build(seed,q0,path,seconds,total,mode,label):
    from skydive import solve,tip
    base=tip(seed)[:3,3]*1000
    qs=[q0.copy()];samples=[path[0]];times=[0.]
    closed=np.allclose(path[0],path[-1],atol=.0001)
    for i,(a,b) in enumerate(zip(path,path[1:])):
        delta=b-a
        count=max(1,math.ceil(max(np.linalg.norm(delta[:3])/10,max(abs(delta[3:6]))/3,abs(delta[6])/8)))
        for k in range(1,count+1):
            v=a+delta*(k/count)
            try:
                if np.linalg.norm(base+v[:3])>2100:raise ValueError()
                q=None
                for guess in ([q0,qs[-1]] if closed else [qs[-1]]):
                    try:candidate=solve(seed,v,guess)
                    except ValueError:continue
                    if np.isfinite(candidate).all() and max(abs(candidate-qs[-1]))<=.25 and np.linalg.norm(tip(candidate)[:3,3]*1000-base-v[:3])<=.25:
                        q=candidate;break
                if q is None:raise ValueError()
            except (ValueError,np.linalg.LinAlgError,ArithmeticError):
                if mode=='jog' and len(qs)>1:
                    return Track(np.array(samples),np.array(qs),np.array(times),times[-1],label,True)
                xyz=' / '.join(f'{x:.0f}' for x in base+v[:3])
                raise Unreachable(f'第 {i+1} 段在 XYZ {xyz} mm 附近未找到连续关节解。已保留当前姿态。')
            qs.append(q);samples.append(v);times.append((i+k/count)*seconds)
            yield i+1
    if closed:
        if max(abs(qs[-1]-q0))>.025:raise Unreachable('轨迹首尾的关节角不连续，请换个起点或缩小范围。')
        qs[-1]=q0.copy()
    return Track(np.array(samples),np.array(qs),np.array(times),total,label)

def report(s,msg,short=None):
    s.info=short or msg;s.ui.msgs.append(('星澜',msg))
    b=s.ui.bot
    if getattr(b,'planner',False) and b.speech:b.feedbackReply(msg)

def fields(s,values):
    s.pose=np.array(values,dtype=float);s.width=s.pose[-1]
    for field,value in zip(s.fields,values):
        old=field.blockSignals(True);field.setValue(value);field.blockSignals(old)

def offer(s,raw,manual=False):
    from skydive import tip
    u=s.ui
    if s.proposal:s.proposal.reject()
    u.pageTo('sky');s.control.cancel()
    if s.playing:pause(s)
    s.job=None
    if not s.started and u.fresh('J') and not manual:
        s.seed=np.array(u.q,dtype=float).copy();s.q=s.seed.copy()
        s.source='实测快照  '+time.strftime('%H:%M:%S')
    s.started=True
    try:
        path,seconds,total,mode,label=request(raw,s.pose,tip(s.q)[:3,3]*1000,manual)
    except NoMotion:
        report(s,'已在目标位置，无需移动。');return
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError,RecursionError):
        report(s,'轨迹数据无效，请检查坐标、旋转、时长和夹爪开度。','轨迹无效，未改变姿态。');return
    job=s.job=build(s.seed.copy(),s.q.copy(),path,seconds,total,mode,label)
    def compute():
        if job is not s.job or u.page!='sky':return
        deadline=time.monotonic()+.012
        try:
            while time.monotonic()<deadline:
                s.info='校验轨迹   %d / %d'%(next(job),len(path)-1)
        except StopIteration as result:
            s.job=None
            track=result.value
            if s.autoPreview or manual:begin(s,track)
            else:confirm(s,track,path if mode!='jog' else track.path[[0,-1]])
            return
        except Unreachable as exc:
            s.job=None;report(s,str(exc),'无连续解，已保留姿态。');return
        QTimer.singleShot(1,compute)
    compute()

def confirm(s,track,path,flow=None):
    u=s.ui;n=len(path)-1
    dialog=QDialog(u)
    dialog.setWindowFlags(Qt.Dialog|Qt.FramelessWindowHint)
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.setWindowTitle('确认数字孪生预演')
    dialog.setStyleSheet('QDialog{background:#0c192b;border:1px solid #365775;border-radius:15px} QLabel{color:#dceafa;font-size:15px} QPushButton{padding:12px} QPlainTextEdit{background:#081523;color:#cdf2ff;font:14px Consolas;padding:8px}')
    v=QVBoxLayout(dialog);v.setContentsMargins(26,24,26,24);v.setSpacing(14)
    def text(msg,ink='#b6cbe2',size=15):
        w=QLabel(msg);w.setWordWrap(True);w.setStyleSheet(f'color:{ink};font-size:{size}px');v.addWidget(w)
    text('仿真预演    /    确认轨迹',TXT,22)
    if flow:
        text(flow.outline,C)
        text(s.source+'   ·   '+timing(sum(t.total for t,_ in flow.tracks))+'   ·   下方为任务起点与每步终点')
        if flow.flags['record']:text('将录制控制台和已打开的相机画面。没有机位时仅录制控制台。')
    else:text(f'{s.source}   ·   {track.label}   ·   {timing(track.total)}',C)
    if track.boundary:text('将停在最后一个可解采样点。','#ffbe80')
    text('各点相对起点的位置（mm）、旋转（°）和夹爪开度（mm）',MUT,14)
    rows=QPlainTextEdit();rows.setReadOnly(True)
    rows.setLineWrapMode(QPlainTextEdit.NoWrap)
    rows.setPlainText('    '+''.join(f'{k:>8}' for k in ['X','Y','Z','Rx','Ry','Rz','Grip'])+'\n'+'\n'.join(f'{i:02d}  '+''.join(f'{v:8.2f}' for v in pt) for i,pt in enumerate(path)))
    rows.setFixedHeight(min(217,63+21*(n+1)));v.addWidget(rows)
    text('已检查采样点逆解，未检查碰撞。仅播放动画，真机不动。',MUT,14)
    row=QHBoxLayout();v.addLayout(row)
    cancel=QPushButton('取消');cancel.clicked.connect(dialog.reject);row.addWidget(cancel)
    go=QPushButton('确认预演');go.setObjectName('ok')
    go.setStyleSheet('QPushButton{background:#5eebd8;color:#072334;font-weight:bold} QPushButton:hover{background:#9ffff0}')
    row.addWidget(go,2)
    cancel.setDefault(True);go.setAutoDefault(False)
    def closed(code):
        if s.proposal is not dialog:return
        s.proposal=None
        if code and u.page=='sky':
            if u.msgs and u.msgs[-1]==('星澜',notice):u.msgs.pop()
            if flow:flow.approve()
            else:begin(s,track)
        else:
            if flow:flow.cancel();return
            s.info='已取消预演。'
            if u.msgs and u.msgs[-1]==('星澜',notice):u.msgs.pop()
            u.msgs.append(('仿真预演',s.info))
    go.clicked.connect(dialog.accept);dialog.finished.connect(closed)
    dialog.setFixedWidth(612);dialog.adjustSize();s.proposal=dialog
    s.info=f'{n} 段轨迹已校验，等待确认。'
    notice=f'{track.label}已就绪，点击确认即可预演。'
    report(s,notice)
    dialog.open()

def begin(s,track):
    s.track=track;s.rate=1.;s.elapsed=0.;s.index=0.;s.paused=False
    s.playing=True;s.stamp=time.monotonic()
    msg=f'{track.label}  ·  {timing(track.total)}'
    if track.boundary:msg+='，到最后一个可解采样点停止'
    s.ui.msgs.append(('仿真预演','正在预演 '+msg+'。'))
    advance(s)

def advance(s):
    if not s.playing or s.track is None:return
    track=s.track
    now=time.monotonic()
    s.elapsed=min(track.total,s.elapsed+(now-s.stamp)*s.rate)
    s.stamp=now
    period=track.times[-1];phase=s.elapsed%period
    done=s.elapsed>=track.total
    if done and phase<1e-7:phase=period
    i=max(0,min(len(track.path)-2,int(np.searchsorted(track.times,phase,side='right'))-1))
    a=(phase-track.times[i])/(track.times[i+1]-track.times[i])
    s.index=i+a
    s.q=track.qs[i]*(1-a)+track.qs[i+1]*a
    fields(s,track.path[i]*(1-a)+track.path[i+1]*a)
    remaining='循环' if math.isinf(track.total) else f'{track.total:g} s'
    s.info=f'{s.elapsed:.1f} / {remaining}    ·    {s.rate:g}×'
    if done:
        s.playing=False;s.paused=False
        s.info='已到最后一个可解采样点。' if track.boundary else '已完成，保留终点姿态。'
        if not getattr(getattr(s,'flow',None),'active',False):
            s.ui.msgs.append(('仿真预演',s.info+'仅仿真，未检查碰撞。'))

def pause(s):
    if not s.playing:return
    advance(s)
    if s.playing:s.paused=True;s.playing=False;s.info='已暂停，可继续。'

def resume(s):
    if not s.paused or s.track is None:
        s.ui.notify('没有暂停中的轨迹。');return
    s.paused=False;s.playing=True;s.stamp=time.monotonic();advance(s)

def speed(s,mult,resume_after=False):
    if not s.playing and not s.paused:
        s.ui.notify('请先开始预演。');return
    advance(s)
    s.rate=min(8.,max(.125,s.rate*mult))
    if resume_after and s.paused:resume(s)
    s.info=f'播放速度  {s.rate:g}×'

def command(text):
    t=re.sub(r'[\s，。！、,.!?？]','',text)
    t=re.sub(r'^(?:星澜|千跃|星蓝|星兰)?(?:请|帮我|给我)?','',t)
    if t in ('退出完全控制','关闭完全控制'):return 'exit'
    if t in ('停','停止','停下','停下来','停一下','别动了','停住','停止预演','停止运动','停止移动','取消预演','请停止','停在这里','马上停止','现在停下'):return 'stop'
    if t in ('复位','复位一下','归零','重置预演','还原','回到起点','回到原点','回到最开始的位置','返回起点','返回原位','回到初始位置','回到初始姿态'):return 'reset'
    if t in ('暂停','暂停预演','暂停一下','暂停任务','等一下','等等'):return 'pause'
    if t in ('继续','继续预演','继续刚才的动作','继续运动','继续移动','恢复播放','继续任务'):return 'resume'
    if re.fullmatch(r'(?:继续(?:刚才的动作)?)?(?:速度)?(?:放慢|减慢|慢|减速|加快|快|加速)(?:一点儿?|一些|一倍|一半|点|一下|点儿)?',t):
        return ('resume_' if t.startswith('继续') else '')+('slow' if '慢' in t or '减速' in t else 'fast')
    return ''

def transport(s,op):
    if op=='exit':s.setAuto(False)
    elif op=='reset':s.reset()
    elif op=='stop':s.stopPreview()
    elif op=='pause':
        if s.job is not None:s.stopPreview()
        elif s.playing:pause(s)
        else:s.ui.notify('没有正在播放的轨迹。')
    elif op=='resume':resume(s)
    else:speed(s,.5 if op.endswith('slow') else 2.,op.startswith('resume_'))

def progress(s,p):
    if s.track is None:return
    path=s.track.path
    xyz=path[:,:3];axes=np.argsort(-np.ptp(xyz,axis=0),kind='stable')[:2]
    xy=xyz[:,axes]*[1,-1]
    extent=np.ptp(xy,axis=0).max()
    if extent<.1:return
    xy=(xy-(xy.max(axis=0)+xy.min(axis=0))/2)*68/extent+[538,310]
    box(p,490,263,96,116,color('#071326',216),'#2c4763',12)
    for i,(a,b) in enumerate(zip(xy,xy[1:])):
        line(p,*a,*b,'#456687',2)
    mark=xy[-1]
    for i,(a,b) in enumerate(zip(xy,xy[1:])):
        k=min(1,max(0,s.index-i))
        if k>0:line(p,*a,*(a+(b-a)*k),C,2.5)
        if i<=s.index<=i+1:mark=a+(b-a)*k
    dot(p,*mark,4,TXT)
    mid(p,538,362,''.join('XYZ'[i] for i in axes)+'  '+f'{extent:.0f} mm',12,C,True,True)

