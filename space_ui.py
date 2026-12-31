"""Read-only space workspace. Uses the active camera session and SAM tracker."""
import time
from PyQt5.QtWidgets import QInputDialog
from art import *
from dual_view import INK
from spatial import Map,Memory,VIEWS,PROBE
from vision_intent import target_prompt
from depth_audit import DepthAudit
from capture_ui import Capture

GOLD='#ffbf80'

def key_for(name):
    return target_prompt(name) or name.strip().lower()

class Workspace:
    def __init__(self,sight):
        self.s=sight
        self.m=sight.m
        self.u=sight.u
        self.world=Map(sight.review.cal)
        self.audit=DepthAudit(sight.review.cal)
        self.capture=Capture(self)
        self.audit_visible=False
        self.memory=Memory()
        self.enabled=False
        self.job=None
        self.after={}
        self.cache=None
        self.arm_cache=None
        self.arm=False
        self.pair=None
        self.reason='未开启'
        self.gap=None
    def depth_frame(self,i,packet):
        self.world.put(i,packet)
        self.audit.put(i,packet,self.world)
    def restart_audit(self):
        if self.job and self.job[0]!='space_check':
            self.s.say('正在复核其他目标，未重置采样。');return
        self.audit.reset()
        if getattr(getattr(self.u,'field',None),'opened',False):return
        self.job=('space_check','',time.monotonic()+15)
        self.after={i:f.stamp for i,f in self.world.frames.items()}
        self.u.log('正在重新采集 01 和 03 的深度样本。')
    def export_audit(self):
        import json,datetime,uuid
        from depth_audit import model_delta
        from pathlib import Path
        from PyQt5.QtCore import QStandardPaths
        data=self.audit.snapshot()
        if data['gap_mm'] is None:
            self.s.say('还没有两路有效的诊断读数，未保存。');return
        now=datetime.datetime.now().astimezone()
        root=Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))/'RUA'/'diagnostics'
        filename=root/(now.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.json')
        try:
            root.mkdir(parents=True,exist_ok=True)
            with filename.open('x',encoding='utf8') as f:
                json.dump(dict(time=now.isoformat(),frames_per_view=13,valid_for_motion=False,
                    tcp_verified=False,ee_model_delta_mm=model_delta(self.u.raw,self.u.fresh('J')),
                    view_map={0:'01',2:'03'},diagnostics=data),f,ensure_ascii=False,allow_nan=False,indent=2)
        except (OSError,ValueError):
            self.s.say('诊断文件保存失败，请检查文档目录权限。');return
        self.s.say('已保存本次诊断数值，不含画面。文件位于 '+str(filename))
    def cancel_target(self):
        if self.job and self.job[0]!='space_check':self.job=None
        self.memory.reset()
        self.pair=None
    def progress(self):
        if not self.job:return ''
        task={'space_save':'保存位置','space_diff':'对比变化','space_check':'复核桌面'}[self.job[0]]
        if self.reason:return task+' · '+self.reason
        if self.job[0]=='space_check':return task+' · 等待新帧'
        if self.s.stage=='loading' and self.m.heat!='ready':return task+' · 等待 SAM3 就绪'
        return task+' · '+(self.memory.why or '等待新帧')
    def abort(self):
        self.job=None
        self.s.say('已取消空间任务，保留原有参考。')
    def end(self):
        self.capture.back()
        if self.job and not self.m.quitting:self.s.say('相机已关闭，本次空间复核未完成。')
        self.job=None
        self.cancel_target()
        self.enabled=False
        self.world.reset()
        self.audit.reset();self.audit_visible=False
        self.reason='相机已关闭'
        self.gap=None
        self.cache=None
    def reset_view(self):
        self.u.az=-1.06;self.u.el=.60;self.u.zoom=1.
    def summary(self):
        out=dict(workspace=self.u.page=='robot' and self.u.mode=='SPACE',active=self.enabled,
                 reference_only=True,remembered=[v[0] for v in self.memory.refs.values()])
        if self.enabled:
            out['depth_diagnostics']=self.audit.snapshot()
            reason,gap=self.world.quality(self.m.checks)
            out.update(review=reason or f'桌面参考高度差 {gap:.0f} mm，外参未验证',task=self.job[0] if self.job else None)
            if not reason and self.s.stage and self.s.live() and self.pair:
                out.update(query=self.s.name,comparison=self.comparison())
        return out
    def comparison(self):
        result,dist=self.memory.compare(key_for(self.s.name))
        if dist is None:return result
        return f'{result}，01 偏移约 {dist[0]:.0f} 毫米，03 约 {dist[1]:.0f} 毫米'
    def handle(self,action,name=''):
        u=self.u;m=self.m;s=self.s
        if action=='space_fix':
            if not u.proc:s.say('要先连接 FR3，我才能照着机械臂对相机。');return
            if not m.proc and not m.stopping and not m.shared:m.switch()
            if not m.proc or m.stopping or m.shared:s.say('固定机位暂时用不了，等相机释放后再说一次。');return
            s.eyes.force();s.say('好，我照着机械臂重新对一下 01 和 03，几秒钟就好，这段时间先别碰机械臂和相机。');return
        if action=='space_capture':
            if self.capture.active:return
            self.handle('space_check')
            if self.enabled and u.page=='robot' and (self.audit_visible or u.field.audit_visible):
                self.capture.show()
            return
        if action=='space_check':
            if self.capture.active:return
            self.capture.visible=False
        if action=='space_check' and self.job and self.job[0]!='space_check':
            s.say('当前已有位置复核任务。请等待结束或取消。');return
        if action=='space_check' and getattr(getattr(u,'field',None),'opened',False):
            u.field.show_audit();return
        if action=='space_clear':
            self.memory.refs.clear()
            u.archive.write(u)
            self.job=None
            s.say('本次会话的位置参考已清空。');return
        if action=='space_list':
            items=[f'{x[0]}（{x[1]}）' for x in self.memory.refs.values()]
            s.say('已保存的位置有'+'、'.join(items)+'。' if items else '还没有位置参考。可以说“记住绿色杯子的位置”。');return
        if action=='space_exit':
            if self.enabled and m.proc:m.proc.write(b'p')
            self.job=None
            self.end()
            if u.mode=='SPACE':u.mode='3D' if u.studio else 'RGB';u.reset()
            s.say('已退出空间工作台，未改变相机或跟踪开关。');return
        if not name and action in ('space_save','space_track','space_diff','space_recall'):
            if s.stage or key_for(s.name) in self.memory.refs:name=s.name
            elif action=='space_save' or action=='space_track':
                s.say('要记住哪个物体？请说“记住绿色杯子的位置”，或点“选择目标”。');return
        key=key_for(name)
        ref=self.memory.refs.get(key)
        if action=='space_recall':
            if not ref:s.say('没有这个目标的位置参考。');return
            a,b=ref[2]
            coords=lambda p:'、'.join(str(round(x)) for x in p)
            s.say(f'{ref[1]} 记录的{ref[0]}，相对基座的近似 XYZ（毫米）分别为 01（{coords(a)}）和 03（{coords(b)}）。这是当时的可见表面，仅供观察。');return
        if action=='space_diff' and not ref:
            if s.stage and (not name or key==key_for(s.name)):s.say(s.report(True)+'还没有保存双视角位置参考。')
            else:s.say('没有对应的位置参考。请先说“记住绿色杯子的位置”。')
            return
        if (u.sky.flow.active or u.sky.playing or u.sky.proposal or u.sky.paused or u.sky.syncPending):
            s.say('仿真预演有未完成的任务，未切换工作台。');return
        if m.stopping or m.shared or (not m.proc and u.proc and not u.jointsOnly):
            s.say('固定机位原始深度暂不可用，请在相机释放后再试。');return
        if not m.proc:m.switch()
        if not m.proc:s.say('未能启动相机。');return
        if not self.enabled:
            m.proc.write(b'P')
            self.enabled=True
            self.reason='等待深度'
        if name and (not s.stage or key!=key_for(s.name) or not set(VIEWS).issubset(s.channels)):
            ids=m.visible() if set(VIEWS).issubset(m.visible()) else VIEWS
            s.handle('group_track',(ids,name))
            if not s.stage or key_for(s.name)!=key or not set(VIEWS).issubset(s.channels):return
        if u.mode!='SPACE':self.reset_view()
        u.pageTo('robot');u.mode='SPACE'
        self.audit_visible=action=='space_check'
        if self.audit_visible:
            self.restart_audit();return
        if action in ('space_open','space_check'):
            if not self.job:
                self.job=('space_check','',time.monotonic()+12)
                self.after={i:f.stamp for i,f in self.world.frames.items()}
            u.log('正在检查固定机位的深度、内参和桌面。');return
        if action=='space_track':return
        self.memory.reset()
        self.after={i:v[1] for i,v in s.review.views.items()}
        self.job=(action,key,time.monotonic()+(12 if m.heat=='ready' else 34))
        u.log('正在等待 01 和 03 连续五次稳定观测。')
        self.tick(time.monotonic())
    def tick(self,now):
        self.capture.tick(now)
        if not self.enabled:return
        m=self.m;s=self.s
        self.reason,self.gap=self.world.quality(m.checks)
        self.pair=None
        if not self.reason and s.stage and set(VIEWS).issubset(s.channels):
            self.pair=s.review.pair(m.checks)
            if self.pair:
                stamps=tuple(s.review.views[i][1] for i in VIEWS)
                if any(abs(a-self.world.frames[i].stamp)>950 for i,a in zip(VIEWS,stamps)):
                    self.pair=None;s.review.reason='目标与桌面不同步'
                elif not self.job or self.job[0]=='space_check' or all(a>self.after.get(i,-1) for i,a in zip(VIEWS,stamps)):
                    self.memory.push(key_for(s.name),stamps,self.pair[1])
        if not self.pair:
            self.memory.reset()
            self.memory.why=self.reason or (s.review.reason if s.stage else '请先选择目标')
        if not self.job:return
        action,key,deadline=self.job
        if action=='space_check' and self.audit_visible:
            if self.audit.snapshot()['gap_mm'] is None and now<deadline:return
            msg=self.audit.describe()
        elif action!='space_check' and getattr(s,'selector',None) and s.selector.since and now-s.selector.since>.7:
            msg=s.selector.ambiguous+'尚未锁定。'
        elif now>=deadline:
            msg='复核未完成，'+(self.reason or self.memory.why)+'。没有写入新参考。'
        elif self.reason:return
        elif action=='space_check':
            if any(self.world.frames[i].stamp<=self.after.get(i,-1) for i in VIEWS):return
            msg=f'已取得 01 和 03 的桌面点云。参考点高度相差约 {self.gap:.0f} 毫米。外参仅供观察，02 腕部画面独立保留。'
        elif not s.stage or key_for(s.name)!=key:
            msg='目标跟踪已变更，已取消位置对比。'
        elif self.memory.current is None:return
        elif action=='space_save':
            if not self.memory.save(key,s.name):return
            self.u.archive.write(self.u)
            msg=f'已记住{s.name}在两个视角下的表面位置。之后可以问我“它移动了吗？”'
        else:msg=s.name+'相对上次参考，'+self.comparison()+'。'
        self.job=None;s.say(msg)
    def choose(self):
        name,ok=QInputDialog.getText(self.u,'空间工作台','要跟踪的物体，如绿色杯子或红色方块',text=self.s.name)
        if ok and name.strip():self.handle('space_track',name.strip()[:36])

    def points(self,p,mat,base):
        u=self.u
        key=(self.world.revision,u.az,u.el,u.zoom,tuple(base),tuple(mat.ravel()))
        if key!=self.cache:
            frames=[self.world.frames[i] for i in VIEWS]
            xyz=np.vstack([f.points for f in frames])
            rgb=np.vstack([f.colors for f in frames])
            z=xyz@np.array([cos(u.el)*cos(u.az),cos(u.el)*sin(u.az),sin(u.el)])
            order=np.argsort(z)
            xy=np.rint((xyz@mat+base-[240,171])*1.5).astype(int)[order]
            x,y=xy.T
            valid=(x>=3)&(x<1077)&(y>=3)&(y<702)
            x=x[valid];y=y[valid]
            col=np.empty((len(x),4),np.uint8)
            col[:,:3]=np.clip(rgb[order][valid]*.93+[13,26,43],0,255)
            col[:,3]=218
            pix=np.zeros((705,1080,4),np.uint8)
            for dx,dy in ((0,0),(1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1),(1,-1),(-1,1),(2,0),(-2,0),(0,2),(0,-2)):
                pix[y+dy,x+dx]=col
            self.cloud=QImage(pix.data,1080,705,1080*4,QImage.Format_RGBA8888).copy()
            self.cache=key
        p.drawImage(QRectF(240,171,720,470),self.cloud)
    def draw_scene(self,p):
        u=self.u;az=u.az;el=u.el
        axes=np.array([[-sin(az),cos(az),0],[sin(el)*cos(az),sin(el)*sin(az),-cos(el)]]).T
        arm=self.arm and u.studio and u.fresh('J')
        scale=523.
        center=np.array([.425,0,.210])@axes
        if arm:
            key=(tuple(np.round(u.q,3)),az,el)
            if self.arm_cache!=key:
                self.body,self.origin,_,self.size=u.studio.render(u.q,840,640,az,el,1.)
                self.arm_cache=key
            bounds=(np.array([[0,0],[840,640]])-self.origin)/self.size
            desk=np.array([[x,y,.09] for x in (.12,.89) for y in (-.43,.43)])@axes
            group=np.vstack((bounds,desk))
            center=(group.min(axis=0)+group.max(axis=0))*.5
            scale=min(scale,*([688,377]/np.ptp(group,axis=0)))
        scale*=u.zoom
        mat=axes*(scale/1000)
        base=np.array([595,417])-center*scale
        p.save();clip(p,240,220,720,397,12)
        halo(p,594,411,365,'#145989',82)
        for j in range(-6,7):
            c='#254963' if j==0 else '#172f49'
            line(p,*([j*100+400,-600,0]@mat+base),*([j*100+400,600,0]@mat+base),c)
            line(p,*([-200,j*100,0]@mat+base),*([1000,j*100,0]@mat+base),c)
        if not self.reason:self.points(p,mat,base)
        if arm:
            ratio=scale/self.size
            p.setOpacity(.70);p.drawImage(QRectF(*(base-np.array(self.origin)*ratio),840*ratio,640*ratio),self.body);p.setOpacity(1.)
        for v,c,k in zip(np.eye(3)*115,(C,BLUE,'#be9dff'),'XYZ'):
            end=base+v@mat
            line(p,*base,*end,c,2);mid(p,end[0],end[1]-10,k,12,c,True,True,24)
        if self.reason:
            box(p,381,380,440,78,'#0e2032','#2a4761',13)
            mid(p,601,404,self.reason,18,GOLD,True,w=410)
            mid(p,601,435,'暂不叠加点云和历史位置',14,MUT,w=410)
        else:
            ref=self.memory.refs.get(key_for(self.s.name))
            if ref:
                for i,v in zip(VIEWS,ref[2]):
                    pt=v@mat+base
                    p.setBrush(Qt.NoBrush);p.setPen(pen('#eaf4ff',1.6))
                    p.drawEllipse(QPointF(*pt),10,10)
                    if self.pair:line(p,*pt,*(self.pair[1][i]@mat+base),INK[i],1.6)
            if self.pair:
                for i in VIEWS:
                    surface=self.pair[0][i]@mat+base
                    p.setPen(pen(color(INK[i],145),2))
                    p.drawPoints(QPolygonF([QPointF(*v) for v in surface]))
                    pos=self.pair[1][i]@mat+base
                    halo(p,*pos,30,INK[i],140)
                    dot(p,*pos,5,INK[i])
                    tip=pos+[44 if i else -44,-35]
                    line(p,*pos,*tip,INK[i],1.5)
                    box(p,tip[0]-17,tip[1]-13,34,23,'#081629',INK[i],6)
                    mid(p,tip[0],tip[1]-1,f'0{i+1}',13,INK[i],True,True,32)
        p.restore()
    def paint(self,p):
        if self.audit_visible:
            from audit_view import draw_audit
            draw_audit(self,p);return
        u=self.u;s=self.s;m=self.m
        def btn(k,x,y,w,title,fn,on=False):
            hot=u.button('space'+k,x,y,w,38,fn)
            box(p,x,y,w,38,'#1b4751' if hot else '#103639' if on else '#13243a','#378881' if on else '#2d4660',9)
            mid(p,x+w/2,y+19,title,14,C if on or hot else TXT,True,w=w-4)
        surface(p,28,104,944,564,u.clock if u.effects else 0)
        label(p,53,143,'空间工作台',23,TXT,True)
        label(p,195,144,'SPATIAL   /   4.3',14,C,True,True)
        u.fieldButton(p,309,122,127)
        btn('Cams',443,124,101,'深度相机',lambda:u.pageTo('cams'))
        btn('Home',553,124,93,'重置视角',self.reset_view)
        btn('Arm',655,124,144,'隐藏机械臂' if self.arm and u.fresh('J') else '叠加实时机械臂',self.toggle_arm,self.arm and u.fresh('J'))
        btn('Exit',808,124,138,'退出工作台',lambda:self.handle('space_exit'))
        line(p,53,177,946,177)
        self.draw_scene(p)
        label(p,53,208,'固定机位复核',17,TXT,True)
        for n,i in enumerate(VIEWS):
            y=235+n*112
            err=self.world.check(i,m.checks)
            box(p,52,y,183,99,'#0d1a2b','#21374e',11)
            dot(p,70,y+22,4,INK[i]);label(p,82,y+22,f'0{i+1}',16,INK[i],True,True)
            label(p,108,y+22,err or m.checks[i],13,GOLD if err else TXT,False,False,116,Qt.AlignRight)
            f=self.world.frames.get(i) if not err else None
            label(p,66,y+51,'桌面高度',13,MUT)
            label(p,133,y+51,f'{PROBE@f.plane:.0f} mm' if f else '—',14,TXT,True,True,88,Qt.AlignRight)
            label(p,66,y+76,'采样点数',13,MUT)
            label(p,133,y+76,f'{len(f.points):,}' if f else '—',14,TXT,True,True,88,Qt.AlignRight)
        label(p,54,478,'同点高度差',14,MUT)
        label(p,53,514,'—' if self.gap is None else f'{self.gap:.1f} mm',26,GOLD,True,True)
        label(p,54,552,'近似外参 · 仅供观察',14,GOLD,True)
        label(p,54,578,'02 腕部独立看图',13,MUT)
        btn('Check',53,603,178,'重新复核' if self.enabled else '开启空间复核',lambda:self.handle('space_check'))
        label(p,258,204,'基座坐标系   /   网格 100 mm',13,MUT)
        label(p,616,204,'实时机械臂未叠加' if not (self.arm and u.fresh('J')) else '实时关节 · 夹爪示意',13,MUT,False,False,326,Qt.AlignRight)
        label(p,260,635,'空心圈为历史参考   ·   实心点为当前观测',13,MUT)
        label(p,724,635,'拖动旋转   /   滚轮缩放',13,MUT,False,False,218,Qt.AlignRight)
        box(p,28,684,944,182,PANEL,LINE,16)
        label(p,53,717,'位置记忆',19,TXT,True)
        ref=self.memory.refs.get(key_for(s.name))
        label(p,151,717,str(len(self.memory.refs))+' 项',14,BLUE)
        btn('Keep',216,698,155,'跨次记忆  '+('开' if u.archive.enabled else '关'),lambda:u.archive.toggle(u),u.archive.enabled)
        state=self.reason or self.memory.why or '双视角稳定'
        label(p,383,717,self.progress() if self.job else state,14,C if not self.reason else GOLD,True,False,560,Qt.AlignRight)
        line(p,53,742,946,742)
        name=s.name if s.stage or ref else '未选目标'
        label(p,54,772,name[:15],16,TXT,True,w=252)
        label(p,267,772,'参考 '+ref[1] if ref else '尚未保存',13,MUT,w=168)
        desc='实时 · '+self.comparison() if ref and s.stage else '选择目标后，等待双视角稳定再保存参考。' if not ref else '跟踪未开启，可点“对比变化”重新观察。'
        label(p,435,772,desc,14,TXT,False,False,508,Qt.AlignRight)
        btn('Pick',53,804,157,'选择目标',self.choose,True)
        btn('Save',219,804,173,'记住当前位置',lambda:self.handle('space_save'),True)
        btn('Diff',401,804,148,'对比变化',lambda:self.handle('space_diff'))
        btn('List',558,804,141,'查看记忆',lambda:self.handle('space_list'))
        btn('Clear',708,804,114,'清空记忆',lambda:self.handle('space_clear'))
        btn('Stop',831,804,115,'停止跟踪' if s.stage else '位置回顾',lambda:s.stop(True) if s.stage else self.handle('space_recall'))
    def toggle_arm(self):
        if not self.u.studio or not self.u.fresh('J'):
            self.u.notify('需要三维渲染和实时 FR3 关节反馈，未叠加示意姿态。');return
        self.arm=not self.arm
        if self.arm:self.u.zoom=1.
