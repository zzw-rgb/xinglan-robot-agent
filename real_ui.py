"""Real feedback desk: gripper, wrist view, forces and the execution log."""
import time,re
from art import *
from real_signals import Signals,Wrist,proximity,describe
GOLD='#ffc782'
class Desk:
    def __init__(self,u):
        self.u=u;self.sensor=Signals();self.wrist=Wrist()
        self.journal=[];self.since=0.
        self.obstacle='尚无同步数据';self.held_center=None
    def feed(self,s):
        previous=self.sensor.summary(time.monotonic())
        self.sensor.feed(s,time.monotonic())
        current=self.sensor.summary(time.monotonic())
        wrist=self.wrist.summary(time.monotonic())
        h=current.get('hand')
        if not h or not h['grasped'] or self.sensor.anchor is None:
            self.held_center=None
        elif 'center_px' in wrist:
            if self.held_center is None or self.held_center[0]!=self.wrist.epoch:
                self.held_center=(self.wrist.epoch,wrist['center_px'])
            elif math.dist(self.held_center[1],wrist['center_px'])>18 and not current['warning']:
                self.sensor.alert='夹持期间目标偏移，需核查滑落或遮挡'
                current['warning']=self.sensor.alert
        if current.get('collision_seen') and not previous.get('collision_seen'):
            self.u.controls.say('FR3 报告碰撞信号，请现场核查。')
        if current['warning'] and current['warning']!=previous['warning']:self.u.controls.say(current['warning'])
    def status(self):
        now=time.monotonic();u=self.u
        sig=self.sensor.summary(now) if u.fresh('J') else Signals().summary(now)
        w=self.wrist.summary(now) if u.multi.sight.stage and u.multi.proc and not u.multi.stopping else {'status':'等待 02 跟踪'}
        if not sig['fresh']:self.obstacle='等待 FR3 读数'
        elif now-self.since>.25:
            self.since=now
            self.obstacle=proximity(u.multi.sight.space.world,u.raw,now)
        return dict(telemetry=sig,wrist=w,surface_notice=self.obstacle,hardware_write_enabled=u.fr3.on)
    def goal(self,text):
        u=self.u
        if u.field.opened or u.capturing or u.stopping:return
        if not u.proc and u.page!='robot' and '真机' not in text:return
        return re.fullmatch(r'(?:星澜[，, ]*)?(?:请|请你|帮我|让真机|用真机|真机|我要|机械臂)*(?:抓取|抓起|抓住|抓|拿起)(?:一下)?(?:那个|这个)?([红蓝绿黄白黑]色?的?杯子?)[。！! ]*',text.strip())
    def handle_goal(self,text):
        """A spoken grasp before control is enabled."""
        if not self.goal(text):return False
        self.u.field.hint();return True
    def show(self,query=''):
        u=self.u
        if u.capturing or u.field.opened or u.sky.mission.active or u.sky.flow.active or u.sky.playing:
            u.controls.say('当前任务仍在进行，请结束后再切换真机反馈。');return
        u.pageTo('robot');u.mode='REAL'
        if query:
            status=self.status()
            if '回执' in query:
                u.controls.say('最近一次执行 '+'  '.join(self.journal[-1]) if self.journal else '本次还没有执行过真机动作。')
            else:
                text=describe(status['telemetry'],status['wrist'])
                if '外力' in query:
                    value=status['telemetry'].get('force_norm_n')
                    text=(f'估计外力大小 {value:.2f} 牛。' if value is not None else '暂无新鲜外力读数。')+text
                if '腕部' in query and 'offset_px' not in status['wrist']:text+=status['wrist']['status']+'。'
                if not u.proc:text+='点「连接 FR3」读取当前状态。'
                u.controls.say(text)
        return True
    def views(self):
        u=self.u;m=u.multi;w=m.sight.space
        if m.shared or m.stopping or u.capturing or u.recorder.active or w.job:
            u.notify('相机或空间工作台正在处理其他任务。');return
        if not m.proc:m.switch()
        if m.proc and not w.enabled:
            w.enabled=True;w.reason='等待深度';m.proc.write(b'P')
        if not m.sight.stage:m.sight.handle('group',(0,1,2),embedded=True)
        u.notify('已请求三路图像与 01、03 深度。腕部对位需跟踪一个有深度的目标。')
    def watch(self,name=''):
        u=self.u;m=u.multi
        if m.stopping or m.shared or u.capturing or u.recorder.active or m.sight.space.job:return
        self.views()
        if m.proc:
            if name:m.sight.handle('group_track',((0,1,2),name),embedded=True)
            else:
                from PyQt5.QtWidgets import QInputDialog
                name,ok=QInputDialog.getText(u,'腕部目标','输入要跟踪的物品名称',text=m.sight.name)
                if not ok or not name.strip():return False
                m.sight.handle('group_track',((0,1,2),name.strip()[:36]),embedded=True)
            return bool(m.sight.stage and m.sight.name==name.strip()[:36])
    def draw(self,p,t):
        u=self.u;data=self.status();s=data['telemetry'];h=s['hand'];w=data['wrist']
        t=t if u.effects else 0
        surface(p,28,104,944,762,t)
        label(p,52,144,'真机反馈',24,TXT,True)
        label(p,178,144,'FR3   /   LIVE' if u.fr3.on else 'FR3   /   FEEDBACK',14,C,True,True)
        def btn(k,x,title,fn):
            hot=u.button('real'+k,x,124,132,40,fn)
            box(p,x,124,132,40,'#1a5062' if hot else '#122d42','#33647c',10)
            mid(p,x+66,144,title,14,C,True)
        btn('View',385,'读取三机位',self.views)
        btn('Track',528,'选择跟踪目标',self.watch)
        btn('Tool',671,'关闭控制' if u.field.reader else '开启真机控制',u.field.close if u.field.reader else u.field.activate)
        btn('Back',814,'返回机械臂',lambda:u.setMode('3D'))
        box(p,50,186,425,345,grad(0,194,0,500,'#0b1c32','#081324'),'#2c475f',15)
        label(p,70,214,'夹爪开度',16,TXT,True)
        label(p,248,214,'FRANKA   /   HAND',13,C if h else MUT,True,True,206,Qt.AlignRight)
        x=262;y=328
        if h:
            gap=105*h['width_mm']/max(1,h['max_mm'])
            halo(p,x,y,172,'#1783bd',88)
            for r in (124,148):
                p.setPen(pen('#23516d',1));p.setBrush(Qt.NoBrush)
                p.drawEllipse(QRectF(x-r,y-r*.43,2*r,r*.86))
            for sign in (-1,1):
                a=x+sign*gap
                b=a if sign>0 else a-17
                box(p,b,y-40,17,80,grad(b,y,b+17,y,'#6cb9f7','#e2f9ff','#72cde7'),'#96e8ff',5)
                line(p,a,y-22,a,y+22,C,3)
                halo(p,a,y,14,C,85)
            for j in range(41):
                xx=x-141+7.05*j
                line(p,xx,412,xx,412-(10 if j%5==0 else 5),C if abs(x-xx)<gap else '#315273',2)
            mid(p,x,256,f"{h['width_mm']:.2f} mm",25,TXT,True,True,w=320)
            mid(p,x,443,s['state'],15,C,True,w=370)
        else:
            mid(p,x,324,'等待夹爪反馈',21,MUT,True,w=320)
            mid(p,x,369,'断连后不沿用上次开度',14,DIM,w=320)
        line(p,71,468,453,468)
        mid(p,x,496,s['warning'] or '夹持标志不能识别物体或确认提起',14,GOLD if s['warning'] else MUT,w=395)
        box(p,493,186,453,345,'#0a1729','#29465d',15)
        label(p,512,214,'腕部对位   /   02',16,TXT,True)
        label(p,708,214,'光轴参考',13,BLUE,True,w=218,align=Qt.AlignRight)
        image=u.multi.get(1,'C')
        if image is not None:
            photo(p,image,557,240,324,243,False)
            if 'center_px' in w:
                ax,ay=[a*324/640+b for a,b in zip(w['axis_px'],(557,240))]
                dx,dy=[a*324/640+b for a,b in zip(w['center_px'],(557,240))]
                line(p,ax,ay,dx,dy,'#ffd37a',2)
                halo(p,dx,dy,16,'#ffcc67',145);dot(p,dx,dy,4,TXT)
                for i in (-1,1):
                    line(p,ax+i*6,ay,ax+i*18,ay,C,2)
                    line(p,ax,ay+i*6,ax,ay+i*18,C,2)
        else:mid(p,719,352,'等待腕部画面',18,MUT,w=300)
        text=w['status']
        if 'xyz_mm' in w:
            dx,dy,z=w['xyz_mm']
            text=f'光轴偏差   X {dx:+.0f}    Y {dy:+.0f}     深度 {z:.0f} mm'
        elif 'offset_px' in w:
            dx,dy=w['offset_px']
            text=f'目标框   X {dx:+.0f}    Y {dy:+.0f} px    ·    '+w['status']
        mid(p,719,505,text,14,C if 'xyz_mm' in w else MUT,True,w=422)
        for j,(name,flag) in enumerate([('接触信号','contact'),('碰撞信号','collision')]):
            xx=50+193*j
            val=s[flag]
            seen=s.get(flag+'_seen')
            box(p,xx,548,180,88,'#112138','#2e455f',11)
            label(p,xx+16,573,name,14,MUT)
            label(p,xx+16,606,'有信号' if val else '本轮曾触发' if seen else '未报告' if val is False else '未知',17,GOLD if seen else TXT,True)
        box(p,436,548,510,88,'#10233a','#294766',11)
        label(p,455,573,'末端附近 100 mm   /   深度提示，不能判定净空',14,MUT,w=475)
        label(p,455,606,data['surface_notice'],17,GOLD,True,w=474)
        box(p,50,654,575,189,'#0a1628','#283e5b',13)
        label(p,71,682,'真机执行记录',17,TXT,True)
        label(p,283,682,'控制已开启' if u.fr3.on else '控制未开启',14,C if u.fr3.on else MUT,True,w=320,align=Qt.AlignRight)
        line(p,71,706,603,706)
        if not self.journal:
            icon(p,'history',337,747,BLUE,24)
            mid(p,337,788,'每次动作完成后，这里显示实测结果。',15,MUT,w=530)
        for i,(at,a,msg) in enumerate(self.journal):
            yy=732+i*40
            label(p,70,yy,at,14,BLUE,True,True,w=77)
            label(p,152,yy,a,13,C,True,True,w=125)
            label(p,280,yy,msg,13,TXT,w=334)
        box(p,640,654,306,189,'#0b1a30','#283e5b',13)
        label(p,660,681,'实测趋势',16,TXT,True)
        label(p,775,681,'最近 8 秒',13,MUT,w=150,align=Qt.AlignRight)
        now=time.monotonic()
        for ix,title,value,unit,hue in ((1,'开度',h and h['width_mm'],'mm',C),(2,'估计外力',s.get('force_norm_n'),'N',BLUE)):
            yy=715+(ix-1)*66
            label(p,660,yy,title,14,MUT)
            label(p,755,yy,f'{value:.2f} {unit}' if value is not None else '—',15,hue,True,True,w=170,align=Qt.AlignRight)
            for y0 in (yy+17,yy+42):line(p,660,y0,925,y0,'#213851')
            if value is None:continue
            rows=[(row[0],row[ix]) for row in self.sensor.history if 0<=now-row[0]<=8]
            valid=[b for a,b in rows if b is not None]
            if not valid:continue
            low=min(valid);span=max(1.,max(valid)-low);center=(max(valid)+low)/2
            last=None
            for a,v in rows:
                if v is None:last=None;continue
                xx=925-265*(now-a)/8
                cy=yy+29.5-23*(v-center)/span
                if last and a-last[0]<.35:line(p,last[1],last[2],xx,cy,hue,1.6)
                last=(a,xx,cy)
            if last:halo(p,xx,cy,9,hue,140);dot(p,xx,cy,2.6,hue)
