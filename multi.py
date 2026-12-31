"""Independent multi-view workspace. Only explicit attachment sends a frame."""
import base64,time,sys
from PyQt5.QtCore import QProcess,QBuffer,QIODevice,QTimer
from art import *
import json
from vision_ui import Sight
NAMES=['D435i  ·  1703','D435  ·  5686','D435  ·  4728']
class Multi:
    pair=(0,2)
    def __init__(self,ui):
        self.ui=ui;self.proc=None;self.active=0;self.focus=False;self.depth=[False]*5
        self.frames={};self.ts={};self.mm={};self.checks={};self.errors=set();self.shared=False;self.stopping=False
        self.sight=Sight(self)
        self.split=False
        self.pending_view=None
        self.link=None;self.buf=b'';self.heat='cold';self.quitting=False
        self.preheat=ui.prefs.value('preheatSAM3',True,type=bool)
        if self.preheat and '--preview' not in sys.argv and sys.platform=='win32':
            QTimer.singleShot(300,self.auto_warm)

    def auto_warm(self):
        if self.preheat and not self.quitting and not self.link:self.ensure()

    def ensure(self):
        if self.link:return self.link
        self.buf=b''
        pr=self.link=QProcess(self.ui)
        pr.readyReadStandardOutput.connect(lambda:self.read(pr))
        pr.readyReadStandardError.connect(lambda:pr.readAllStandardError())
        pr.finished.connect(lambda *_:self.ended(pr))
        pr.errorOccurred.connect(lambda e:self.ended(pr) if e==QProcess.FailedToStart else None)
        if sys.platform=='win32':
            cmd='cd "$HOME/xinglan-robot-agent" && exec .venv/bin/python -u vision341/vision_session.py'
            pr.start('ssh.exe',['-T','-o','ClearAllForwardings=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=6','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2','robot-pc',cmd])
        else:pr.start(str(BASE/'.venv/bin/python'),['-u',str(BASE/'vision341/vision_session.py')])
        if self.preheat:
            self.heat='loading';pr.write(b'W')
        return pr

    def toggle_warm(self):
        self.preheat=not self.preheat
        self.ui.prefs.setValue('preheatSAM3',self.preheat)
        if self.preheat:
            if self.link:self.link.write(b'W')
            else:self.ensure()
        elif self.link:self.link.write(b'F')
        self.ui.notify('SAM3 后台预热已开启，空闲 10 分钟释放显存。' if self.preheat else '自动预热已关闭。当前跟踪结束后会释放模型。')

    def switch(self):
        if self.proc:self.close();return
        self.stopping=False;self.errors.clear();self.checks.clear()
        self.shared=bool(self.ui.proc and not self.ui.jointsOnly)
        self.proc=self.ensure()
        if self.preheat and self.heat!='ready':self.proc.write(b'W')
        self.proc.write(b'H' if self.shared else b'G')
        self.ui.log('开启多机位，只读相机画面')

    def offline(self,reason):
        active=bool(self.proc)
        if self.pending_view and not self.stopping and not self.quitting:
            self.sight.say('相机正被占用，未收到画面。' if reason=='busy' else '相机连接已中断，未能完成切换。')
        self.pending_view=None
        self.proc=None;self.sight.stop();self.sight.space.end()
        self.ts.clear();self.frames.clear();self.mm.clear();self.shared=False
        if active and not self.quitting:
            self.ui.notify('其他应用正在使用相机。' if reason=='busy' else '已关闭多机位' if self.stopping else '采集已结束，点击开启可重新连接')
        self.stopping=False

    def ended(self,pr):
        if self.link!=pr:return
        self.link=None;self.heat='cold';pr.deleteLater()
        self.offline('ended')

    def close(self):
        if self.proc and not self.stopping:
            self.pending_view=None
            self.sight.stop();self.stopping=True;self.proc.write(b'S')

    def shutdown(self):
        self.quitting=True
        if self.link:
            pr=self.link;pr.closeWriteChannel()
            if not pr.waitForFinished(6500):pr.terminate();pr.waitForFinished(1000)

    def read(self,pr):
        if pr!=self.link:return
        parts=(self.buf+bytes(pr.readAllStandardOutput())).split(b'\n')
        self.buf=parts.pop()
        for b in parts:
            try:
                if b.startswith(b'W'):self.heat=b[1:].decode();continue
                if b.startswith(b'X'):self.offline(b[1:].decode());continue
                if not self.proc or self.stopping:continue
                i=int(chr(b[0]));k=chr(b[1])
                if k=='V':self.sight.receive(i,json.loads(b[2:]));continue
                if k=='R':
                    self.sight.space.capture.frame(i,json.loads(b[2:]))
                    continue
                if k=='P':
                    p=json.loads(b[2:]);self.sight.eyes.packet(i,p)
                    if self.sight.space.enabled:self.sight.space.depth_frame(i,p)
                    continue
                if k=='!':self.errors.add(i);continue
                if k=='K':self.checks[i]=self.sight.eyes.word(i,b[2:].decode());continue
                if k=='M':
                    mm=int(b[2:])
                    self.mm[i]=mm if 0<mm<65535 else 0
                    continue
                im=QImage.fromData(base64.b64decode(b[2:]))
                if im.isNull():continue
                self.frames[i,k]=im;self.ts[i,k]=time.monotonic()
            except Exception:continue
    def get(self,i,k):
        if i==0 and self.shared and self.ui.fresh(k):return self.ui.cam.get(k)
        if time.monotonic()-self.ts.get((i,k),0)<1.8:return self.frames.get((i,k))
    def visible(self):
        return (self.active,) if self.focus else self.pair if self.split else (0,1,2)
    def status(self):
        s=self.sight
        return dict(live=[i+1 for i in range(3) if self.get(i,'C') is not None],
                    displayed=[i+1 for i in self.visible()] if self.ui.page=='cams' else [],
                    selected=[i+1 for i in self.visible()],
                    tracking={str(i+1):[o.get('z_mm') for o in items] if (items:=s.observations(i)) is not None else None for i in s.channels if s.stage},
                    paired_tracking=bool(self.sight.stage and self.sight.paired))
    def report(self,ids):
        ok=[f'0{i+1}' for i in ids if self.get(i,'C') is not None]
        missing=[f'0{i+1}' for i in ids if self.get(i,'C') is None]
        return ('、'.join(ok)+' 已有实时画面。' if ok else '')+('、'.join(missing)+' 暂无画面。' if missing else '')
    def confirm_view(self):
        if not self.pending_view:return
        ids,deadline=self.pending_view
        if self.ui.page!='cams' or ids!=self.visible():
            self.pending_view=None;return
        if time.monotonic()<deadline and any(i not in self.errors and self.get(i,'C') is None for i in ids):return
        self.pending_view=None
        title={1:'单机位',2:'双机位并排',3:'三路总览'}[len(ids)]
        self.sight.say('已切换到'+title+'。'+self.report(ids)+('当前录像仍使用录制开始时的机位。' if getattr(getattr(self.ui,'recorder',None),'active',False) else ''))
    def select(self,i):
        if i==self.active:return
        s=self.sight
        self.active=i
        if s.stage:s.rebind(self.visible())
    def choose(self,i):
        self.chosen=True
        if self.active==i:
            self.focus=not self.focus
            if self.sight.stage:self.sight.rebind(self.visible())
        else:self.select(i)
    def toggle(self,i):
        self.select(i);self.depth[i]=not self.depth[i]
    def current(self):
        return self.get(self.active,'D' if self.depth[self.active] else 'C')
    def selected_images(self,ids=None,display_mode=False):
        # Capture only on a user request. Never substitute another view or reuse a previous batch.
        ids=self.visible() if ids is None else ids
        if self.stopping or not self.proc:return False
        result=[]
        for i in ids:
            depth=display_mode and self.depth[i]
            img=self.get(i,'D' if depth else 'C')
            if img is None or img.isNull():return False
            buf=QBuffer();buf.open(QIODevice.WriteOnly)
            if not img.save(buf,'JPG',88):return False
            name=f'机位 0{i+1} '+('深度伪彩' if depth else '彩色')
            result.append((name,base64.b64encode(bytes(buf.data())).decode()))
        return result
    def attach(self):
        ui=self.ui
        if ui.attached:ui.attached=None;ui.attachedName='';ui.notify('已移除附图');return
        if ui.provider=='千跃':
            images=self.selected_images(display_mode=True)
            if not images:ui.notify('选中的机位尚未全部就绪，未附图。');return
            ui.attached=images;ui.attachedName=' + '.join(f'0{i+1}' for i in self.visible())+f' · {len(images)} 张'
            ui.notify('已附加 '+ui.attachedName+'，发送时交给千问。');return
        if ui.provider=='其他' and not ui.customVision:ui.notify('请在「其他 API」允许手动附图。');return
        img=self.current()
        if img is None:ui.notify('请先开启相机并选择有画面的机位');return
        if ui.provider=='本地' or ui.provider=='GPT' and not ui.key:ui.settings();return
        buf=QBuffer();buf.open(QIODevice.WriteOnly);img.save(buf,'JPG',88)
        ui.attached=base64.b64encode(bytes(buf.data())).decode()
        ui.attachedName=NAMES[self.active]+('  深度伪彩' if self.depth[self.active] else '  彩色')
        ui.notify('已附加 '+ui.attachedName+'，点击发送才会交给'+ui.provider)
    def save(self):
        import datetime
        img=self.sight.display(self.active)
        if img is None:self.ui.notify('当前机位没有可保存的画面');return
        folder=BASE/'captures';folder.mkdir(exist_ok=True)
        f=folder/(datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+f'_cam{self.active+1}'+('_depth' if self.depth[self.active] else '_rgb')+'.png')
        if self.sight.live() and self.active==self.sight.i and not self.depth[self.active]:
            img=img.copy()
            painter=QPainter(img)
            self.sight.tags(painter,self.active,0,0,img.width(),img.height())
            painter.end()
        self.ui.notify('已保存至 captures / '+f.name if img.save(str(f)) else '保存失败')
    def paint(self,p,t):
        ui=self.ui
        surface(p,28,104,944,762,t if ui.effects else 0,BLUE)
        label(p,54,144,'深度相机',23,TXT,True)
        n=sum(self.get(i,'C') is not None for i in range(3))
        label(p,159,145,f'{n}/3',15,C if n else MUT,True,True)
        def btn(k,x,y,w,title,fn,on=False):
            h=ui.button(k,x,y,w,38,fn)
            box(p,x,y,w,38,'#22405a' if h else '#133439' if on else '#172638','#418886' if on else '#324761',9)
            mid(p,x+w/2,y+19,title,14,C if on or h else TXT,True)
        status={'ready':'就绪','loading':'预热中','error':'失败','busy':'显存忙'}.get(self.heat,'待机')
        btn('samHeat',205,125,122,('预热 · ' if self.preheat else '关 · ')+status,self.toggle_warm,self.preheat)
        btn('scene',335,125,104,f'看图 · {len(self.visible())} 张',lambda:self.sight.handle('scene' if self.focus else 'split_scene' if self.split else 'grid_scene'))
        btn('track',447,125,97,'停止跟踪' if self.sight.stage else '目标跟踪',lambda:self.sight.stop(True) if self.sight.stage else self.sight.choose(),True)
        btn('saveImage',552,125,87,'保存单帧',self.save)
        btn('addImage',647,125,84,'移除附图' if ui.attached else '选组附图' if ui.provider=='千跃' else '单帧附图',self.attach,True)
        if self.split and not self.focus:btn('swap',739,125,90,'左右互换',lambda:self.sight.handle('swap'))
        else:btn('matrix',739,125,90,'三路总览' if self.focus else '双机位',lambda:self.sight.handle('grid' if self.focus else 'split'))
        btn('multiToggle',837,125,111,'关闭相机' if self.proc else '开启相机',lambda:self.sight.handle('close' if self.proc else 'open'),True)
        if self.focus and self.sight.stage:self.sight.paint_focus(p,btn)
        elif self.split and not self.focus:self.paint_split(p,btn)
        else:
            self.paint_grid(p,btn)
        label(p,54,837,'机位组合',15,TXT,True)
        x=145
        for ids in ((0,),(1,),(2,),(0,1),(0,2),(1,2),(0,1,2)):
            w={1:77,2:118,3:168}[len(ids)]
            title=' + '.join(f'0{i+1}' for i in ids)
            btn('group'+str(ids),x,818,w,title,lambda ids=ids:self.sight.handle('group',ids),set(self.visible())==set(ids))
            x+=w+8
    def paint_split(self,p,btn):
        s=self.sight
        for i,x in zip(self.pair,(52,507)):
            img=s.display(i)
            chosen=i==self.active
            hot=self.ui.button('cam'+str(i),x,181,440,455,lambda i=i:self.choose(i),'点击选中，再点放大')
            box(p,x,181,440,455,'#081421',C if chosen else BLUE if hot else LINE,13)
            ink=C if i==0 else BLUE if i==1 else '#ffbb73'
            dot(p,x+20,207,4,ink if img is not None else DIM)
            label(p,x+34,207,f'0{i+1}    '+NAMES[i],16,TXT,True)
            btn('dep'+str(i),x+328,188,99,'深度  ⇄' if self.depth[i] else '彩色  ⇄',lambda i=i:self.toggle(i))
            if img is not None:
                photo(p,img,x+4,235,432,324,False)
                s.tags(p,i,x+4,235,432,324)
            else:mid(p,x+220,397,'设备忙或不可用' if i in self.errors else '等待画面' if self.proc else '未开启',16,MUT)
            objects=s.observations(i)
            if objects is not None:
                obj=objects[0] if len(objects)==1 else {}
                text=f'{len(objects)} 个候选'
                if obj.get('xyz_mm'):text+=f"    ·    目标深度 {obj['z_mm']} mm"
            elif s.stage and s.paired:text='等待目标观测'
            else:text='实时画面' if img is not None else '暂无画面'
            label(p,x+18,584,text,16,ink,True)
            label(p,x+18,611,'基准检查    '+(self.checks.get(i,'采样中') if img is not None else '无数据'),14,MUT)
        box(p,52,650,895,155,'#102134',LINE,14)
        label(p,76,684,'双机位  /  '+(s.name if s.stage and s.paired else '实时画面'),19,TXT,True,False,510)
        if s.stage and s.fixed_pair():
            pair=s.review.pair(self.checks)
            report=f'可见表面中值差 {pair[2]:.0f} mm' if pair else s.review.reason
            label(p,76,727,report+'    ·    外参未验证，仅供观察',15,'#ffcc91',True,False,600)
            btn('splitTwin',757,669,166,'孪生叠加  ↗',s.twin,True)
        elif s.stage:
            label(p,76,727,'02 为腕部机位，两路分别测量，不进行固定外参叠加。',15,MUT)
        else:
            label(p,76,727,'说“用双机位盯着绿色杯子”，两路画面会分别标出目标。',15,MUT)
        label(p,76,772,'点下方切换组合。千问同时接收两张独立图片。',14,MUT)
        btn('splitScene',757,751,166,'双机位看图',lambda:s.handle('split_scene'))
    def paint_grid(self,p,btn):
        ui=self.ui
        for i,name in enumerate(NAMES):
            if self.focus and i!=self.active:continue
            x,y,w,h=(52,182,896,590) if self.focus else (52+i%2*455,181+i//2*318,440,306)
            chosen=i==self.active;img=self.sight.display(i)
            hot=ui.button('cam'+str(i),x,y,w,h,lambda i=i:self.choose(i),'点击选中，再点放大或还原')
            box(p,x,y,w,h,'#08121f',C if chosen else BLUE if hot else LINE,12)
            p.save();clip(p,x+1,y+40,w-2,h-41,10)
            if img is not None:
                photo(p,img,x+1,y+40,w-2,h-41,False)
                self.sight.tags(p,i,x+1,y+40,w-2,h-41)
            else:
                shade=(C,BLUE,'#b198ff')[i]
                radius=108 if self.focus else 65
                iris(p,x+w/2,y+h/2,radius,ui.clock+i*3 if ui.effects else 0,shade)
                icon(p,'cam',x+w/2,y+h/2,shade,27)
                mid(p,x+w/2,y+h/2+radius+30,'设备忙或不可用' if i in self.errors else '等待画面' if self.proc else '未开启',14,MUT)
            p.restore()
            dot(p,x+18,y+21,4,C if img is not None else DIM)
            label(p,x+32,y+20,f'0{i+1}   {name}',15,TXT,True)
            if i<3:
                mm=ui.dist if self.shared and i==0 and ui.fresh('D') else self.mm.get(i)
                if mm and img is not None:label(p,x+w-212,y+20,f'{mm} mm',13,BLUE,True,True,106,Qt.AlignRight)
                b=ui.button('dep'+str(i),x+w-96,y+4,88,32,lambda i=i:self.toggle(i),'切换彩色和对齐深度')
                box(p,x+w-91,y+7,81,26,'#193e50' if b else '#1b2a3e',None,7)
                mid(p,x+w-51,y+20,'深度  ⇄' if self.depth[i] else '彩色  ⇄',13,C)
        if not self.focus:
            surface(p,507,499,440,306,ui.clock if ui.effects else 0)
            label(p,532,531,'开机复核  ·  深度与参考帧对比',16,TXT,True)
            for j,name in enumerate(NAMES):
                active=self.get(j,'D') is not None
                m=ui.check0 if self.shared and j==0 and ui.fresh('D') else self.checks.get(j)
                text=(m or '采样中…') if active else '未开启'
                label(p,532,573+37*j,name,14,MUT,True)
                label(p,691,573+37*j,text,14,C if 'mm' in text else '#f8ca8f' if active else DIM,True,False,230,Qt.AlignRight)
            line(p,531,675,922,675)
            label(p,532,704,'任意组合跟踪   ·   仅 01 + 03 支持孪生叠加',15,'#ffcc91',True)
            label(p,532,740,'复核只检查场景变化，不能证明绝对精度。',14,MUT)
            btn('gridScene',532,755,183,'三机位看图',lambda:self.sight.handle('grid_scene'))
            btn('spaceOpen',725,755,197,'空间工作台  ↗',lambda:self.sight.handle('space_open'),True)

