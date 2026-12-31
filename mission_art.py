"""Visual task deck. All overlays share one orthographic projection."""
from art import *
from scene_plan import position
from aurora import sparks

ICE='#6adfff';VIOLET='#b09aff';GOLD='#ffbf7b';RED='#ff929e'

class MissionView:
    def __init__(self,a):
        self.a=a;self.u=a.u;self.cloudkey=self.ghostkey=self.robotkey=None
        self.show_obstacles=True;self.show_cloud=True
    def button(self,p,k,x,y,w,txt,fn,on=False,h=36,primary=False):
        hot=self.u.button('mission'+k,x,y,w,h,fn)
        if primary:
            fill=grad(x,y,x+w,y,'#8bffe4' if hot else '#51eacc','#62baff')
            box(p,x,y,w,h,fill,None,10)
            mid(p,x+w/2,y+h/2,txt,16,'#041829',True,w=w-4)
        else:
            box(p,x,y,w,h,'#1c4557' if hot else '#113339' if on else '#101f34','#2f817b' if on else '#344764',9)
            mid(p,x+w/2,y+h/2,txt,14,C if on or hot else TXT,True,w=w-4)
    def robot(self,p,q,ghost=False):
        a=self.a
        key=(tuple(np.round(q,4)),a.az,a.el,a.width)
        attr='ghost' if ghost else 'robot'
        if getattr(self,attr+'key')!=key:
            img,origin,_,scale=self.u.studio.render(q,848,696,a.az,a.el,1.,a.width)
            if ghost:
                g=QPainter(img);g.setCompositionMode(QPainter.CompositionMode_SourceIn)
                g.fillRect(img.rect(),grad(0,0,0,696,'#91eeff','#649fff','#956aff'))
                g.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                for y in range(0,696,8):line(g,0,y,848,y,'#192961',3)
                g.end()
            setattr(self,attr+'key',key);setattr(self,attr+'data',(img,np.array(origin),scale))
        img,origin,scale=getattr(self,attr+'data')
        ratio=self.scale*1000/scale
        p.save()
        if ghost:p.setOpacity(.39)
        p.drawImage(QRectF(*(self.base-origin*ratio),848*ratio,696*ratio),img)
        p.restore()
    def ring(self,p,xyz,r,c,width=1,begin=0,end=2*pi):
        phi=np.linspace(begin,end,88)
        xyz=xyz+np.stack([np.cos(phi)*r,np.sin(phi)*r,np.zeros(len(phi))],axis=1)
        self.stroke(p,xyz,c,width)
    def stroke(self,p,xyz,c,width):
        pts=xyz@self.mat+self.base
        p.setPen(pen(c,width));p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(*pt) for pt in pts]))
    def cloud(self,p):
        a=self.a;w=a.space
        live=a.active and w.enabled and not w.reason
        if not live and not a.path:return
        key=(w.world.revision if live else id(a.path),a.az,a.el,a.zoom)
        if self.cloudkey!=key:
            pts=np.vstack([w.world.frames[i].points for i in (0,2)]) if live else a.path.scene.points
            pix=np.zeros((660,1020,4),np.uint8)
            xy=np.rint((pts@self.mat+self.base-[40,180])*1.5).astype(int)
            x,y=xy.T
            mask=(x>=1)&(y>=1)&(x<1018)&(y<658)
            x=x[mask];y=y[mask];z=pts[mask,2]
            inks=np.empty((len(z),4),np.uint8)
            inks[:]=[64,214,246,133]
            inks[z>157]=[134,147,255,108]
            inks[z>270]=[117,153,240,53]
            for dx,dy in ((0,0),(1,0),(0,1)):pix[y+dy,x+dx]=inks
            self.dots=QImage(pix.data,1020,660,4080,QImage.Format_RGBA8888).copy()
            self.cloudkey=key
        p.drawImage(QRectF(40,180,680,440),self.dots)
    def stage(self,p,t):
        a=self.a;path=a.path
        az,el=a.az,a.el
        self.scale=.415*a.zoom
        self.mat=np.array([[-sin(az),cos(az),0],[sin(el)*cos(az),sin(el)*sin(az),-cos(el)]]).T*self.scale
        self.base=np.array([374,423])-[343,0,335]@self.mat
        p.save();clip(p,42,178,666,448,14)
        box(p,42,178,666,448,grad(42,178,480,626,'#0a1429','#0e2140','#0a172d'),None,14)
        halo(p,354,388,315,'#1165b6',90);halo(p,545,410,239,'#553da5',50)
        if self.u.effects:sparks(p,t,46,185,650,388,67)
        if not path:
            # A tilted orbital field is only shown before there is a real route.
            for j,tint in enumerate((ICE,VIOLET,C)):
                theta=np.linspace(0,2*pi,144)
                pts=np.stack([356+269*np.cos(theta),395+(76+j*20)*np.sin(theta)+73*np.cos(theta+j*.93+t*.12)],axis=1)
                p.setBrush(Qt.NoBrush);p.setPen(pen(color(tint,67),1.1))
                p.drawPolyline(QPolygonF([QPointF(*pt) for pt in pts]))
                for k in range(3):
                    pt=pts[int((t*.074+j*.52+k/3)%1*143)]
                    halo(p,*pt,18,tint,175);dot(p,*pt,2.7,TXT)
            for k in range(52):
                x=114+(k*83)%485;y=246+(k*71)%272
                dot(p,x,y,1.2,color(ICE,75+72*sin(t*1.5+k)))
        for k in range(-11,12):
            c=color('#4885cf',80 if k%5==0 else 38)
            self.stroke(p,np.array([[k*100,-900,0],[k*100,900,0]]),c,1)
            self.stroke(p,np.array([[-600,k*100,0],[1350,k*100,0]]),c,1)
        if self.show_cloud:self.cloud(p)
        for r in (148,178,208):self.ring(p,np.zeros(3),r,color(ICE,117 if r==178 else 58))
        self.ring(p,np.zeros(3),178,C,2,t,t+1.65)
        if path:
            if self.show_obstacles:
                for lo,hi in path.scene.boxes[:-1]:
                    if np.linalg.norm((lo+hi)[:2]/2-path.scene.top[:2])<63:continue
                    corners=np.array([[lo[0],lo[1],lo[2]],[hi[0],lo[1],lo[2]],[hi[0],hi[1],lo[2]],[lo[0],hi[1],lo[2]],lo])
                    roof=corners+[0,0,hi[2]-lo[2]]
                    self.stroke(p,roof,color(GOLD,174),1);self.stroke(p,corners,color(GOLD,105),1)
                    for x,y in zip(corners[:-1],roof):self.stroke(p,np.array([x,y]),color(GOLD,106),1)
            if a.phase not in ('已完成','已停止'):self.robot(p,path.joints[-1],True)
        self.robot(p,a.q)
        if not path and a.phase=='待命':
            label(p,472,369,'XINGLAN   /   4.3',14,ICE,True,True,w=210)
            label(p,470,411,'视觉自主预演',24,TXT,True,w=220)
            label(p,472,451,'说出目标，我自己拆解',14,MUT,w=222)
        elif not path and a.active:
            y=245+(.5+.5*sin(t*1.7))*308
            box(p,75,y-68,446,68,grad(0,y-68,0,y,color(C,0),color(C,41)),None,0)
            line(p,75,y,521,y,color(ICE,159),1.1)
        if path:
            top=path.scene.top
            goal=path.goal
            if path.attached:
                offset=max(0.,position(a.q)[2]-path.tcp[path.attached,2]) if a.elapsed>=path.times[path.attached] else 0.
                center=top+[0,0,offset]
                ink={'红':'#ff7078','蓝':'#51b8ff','绿':'#61ef96'}.get(a.goal.name[:1],C)
                depth=top[2]-max(path.scene.plates@np.r_[top[:2],1])
                for j,v in enumerate(np.linspace(0,1,17)):
                    self.ring(p,center-[0,0,depth*v],path.widths[-1]*.5+v*10,color(ink,230 if j in (0,16) else 130),2)
            angle=t*1.7
            for lift in range(4):
                v=top+[0,0,(goal[2]-top[2])*((t*.28+lift/4)%1)]
                self.ring(p,v,31,color(C,75),1,angle,angle+pi*1.55)
            for radius in (43,66):
                self.ring(p,top,radius,color(C,170),1.5)
            self.ring(p,top,67,TXT,2.2,t*1.8,t*1.8+1.45)
            pt=top@self.mat+self.base
            dest=goal@self.mat+self.base
            halo(p,*pt,43,C,170);dot(p,*pt,4,'#ecfffe')
            line(p,*pt,*dest,color(C,175),1.3)
            for j in range(4):dot(p,*(pt+(dest-pt)*((t*.34+j/4)%1)),2,TXT)
            for ink,size in [(color(VIOLET,50),12),(color(VIOLET,117),6),(VIOLET,2.2)]:self.stroke(p,path.tcp,ink,size)
            if a.index>=1:self.stroke(p,path.tcp[:a.index+1],C,3)
            for j in range(3):
                v=path.tcp[int(((t*.18+j/3)%1)*(len(path.tcp)-1))]@self.mat+self.base
                halo(p,*v,10,ICE,160);dot(p,*v,2,TXT)
            for v,txt,ink,dy in [(dest,f'+{a.goal.height:g} mm',VIOLET,-30),(pt,a.goal.name[:7],C,22)]:
                d=1 if v[0]<573 else -1
                end=v+[d*26,dy]
                line(p,*v,*end,ink,1.3)
                x=end[0] if d==1 else end[0]-96
                box(p,x,end[1]-13,96,26,'#09172a',color(ink,168),7)
                mid(p,x+48,end[1],txt,13,ink,True,w=94)
        tcp=position(a.q)@self.mat+self.base
        halo(p,*tcp,23,'#48fff3',198);dot(p,*tcp,3.5,TXT)
        box(p,43,178,664,55,grad(0,178,0,233,color('#081529',238),color('#081529',0)),None,0)
        label(p,60,203,'FR3   /   SIMULATION',14,C,True,True)
        label(p,58,604,'拖动旋转    滚轮缩放    ·    网格 100 mm',12,MUT)
        if path and not a.active:label(p,537,604,'路径快照',13,GOLD,True,False,146,Qt.AlignRight)
        if a.active and a.sight.stage:
            for cam in (0,2):
                items=a.sight.observations(cam)
                image=a.sight.m.get(cam,'C')
                if image is None or not items or len(items)!=1:continue
                x,y,w,h=items[0]['box']
                size=max(w,h)*1.8
                crop=QRectF(x+w/2-size/2,y+h/2-size*.34,size,size*.68)
                box(p,554,238,135,118,'#081526','#326681',10)
                p.drawImage(QRectF(561,245,121,82),image,crop)
                for xx,yy,dx,dy in [(566,250,1,1),(677,250,-1,1),(566,322,1,-1),(677,322,-1,-1)]:
                    line(p,xx,yy,xx+dx*11,yy,C,2);line(p,xx,yy,xx,yy+dy*11,C,2)
                dot(p,568,341,3,C);label(p,578,341,'LIVE   /   0'+str(cam+1),12,C,True,True,w=102)
                break
        p.restore()
        self.button(p,'Cloud',423,188,83,'点云',lambda:setattr(self,'show_cloud',not self.show_cloud),self.show_cloud,30)
        self.button(p,'Bounds',513,188,85,'障碍框',lambda:setattr(self,'show_obstacles',not self.show_obstacles),self.show_obstacles,30)
        self.button(p,'Reset',605,188,88,'重置视角',a.reset_view,False,30)
    def fixed_views(self,p,t):
        a=self.a;s=a.sight
        box(p,42,178,666,448,grad(42,178,480,626,'#0a1429','#0e2140','#0a172d'),None,14)
        label(p,62,213,'双视角观测',19,TXT,True)
        label(p,215,214,'01   +   03     /     RGB-D',14,ICE,True,True)
        label(p,440,213,'目标   '+a.goal.name[:10],15,C,True,False,245,Qt.AlignRight)
        for j,i in enumerate((0,2)):
            x=59+323*j
            im=s.display(i)
            box(p,x,247,308,305,'#091524','#294765',12)
            dot(p,x+17,267,4,C if im is not None else GOLD)
            label(p,x+30,267,f'机位 0{i+1}',14,TXT,True)
            label(p,x+113,267,a.observation(i),13,ICE,True,False,180,Qt.AlignRight)
            if im is None:mid(p,x+154,399,'等待相机画面',14,MUT)
            else:photo(p,im,x+4,288,300,225,False)
            check=s.m.checks.get(i,'等待深度复核')
            label(p,x+15,531,'深度基准',13,MUT)
            label(p,x+99,531,check,14,C if check.startswith('参考差') else GOLD,True,False,193,Qt.AlignRight)
        mid(p,375,589,'01 和 03 都看到目标并且位置一致后，机械臂就开始动。',14,MUT,w=619)
    def paint(self,p,t):
        a=self.a;s=a.s;u=self.u;path=a.path
        if not u.effects:t=0.
        surface(p,28,104,944,762,t if u.effects else 0,ICE)
        label(p,50,142,'仿真预演',25,TXT,True);label(p,169,143,'自主任务',18,C,True)
        box(p,260,128,77,28,'#192c47','#304969',14);mid(p,299,142,'仅仿真',13,ICE,True)
        self.button(p,'Record',374,124,106,'停止录制' if u.recorder.active else '开始录制',u.recorder.toggle,u.recorder.active)
        self.button(p,'Auto',489,124,159,'直接预演  ✓' if s.autoPreview else '先确认再预演',a.set_auto,s.autoPreview)
        self.button(p,'Log',657,124,113,'任务记录',s.flow.show_history)
        self.button(p,'Manual',779,124,171,'返回手动预演  →',a.close)
        self.stage(p,t)
        box(p,721,178,235,448,'#0b1628','#243c59',14)
        self.steps(p,t,path)
        self.footer(p,t,path)
    def steps(self,p,t,path):
        a=self.a;s=a.s
        label(p,740,205,'执行进度',16,TXT,True)
        step={'待命':-1,'理解任务':0,'定位目标':1,'计算路径':2,'待确认':3,'预演中':3,'已暂停':3,'已完成':4,'已停止':-1}[a.phase]
        tone=GOLD if a.phase in ('待确认','已暂停') or a.hold else RED if a.phase=='已停止' else C
        label(p,830,205,a.phase,14,tone,True,False,108,Qt.AlignRight)
        lock=a.goal and a.goal.lock
        if lock and step==4:step=2
        for j,name in enumerate(('理解指令','双视角定位','稳定性复核') if lock else ('理解指令','双视角定位','路径与碰撞检查','数字孪生预演','校验终点')):
            y=246+j*36
            if j<(2 if lock else 4):line(p,750,y+8,750,y+28,'#246660' if j<step else LINE,1.5)
            if step==j:halo(p,750,y,19,tone,120+45*sin(t*3))
            dot(p,750,y,5,tone if j==step else C if j<step else '#32455f')
            label(p,768,y,name,14,TXT if j<=step else MUT,j==step)
            label(p,893,y,'完成' if j<step or (j==step and a.phase=='已完成') else f'0{j+1}',12,C if j<=step else DIM,False,False,45,Qt.AlignRight)
        line(p,740,411,936,411)
        for j,(name,num) in enumerate([('目标',a.goal.name[:9] if a.goal else '未选择'),('悬停高度',f'{a.goal.height:g} mm' if a.goal else '—'),('环绕半径',f'{a.goal.radius:g} mm' if a.goal and a.goal.radius else '—'),('视角表面差',f'{path.scene.gap:.1f} mm' if path else '—'),('重规划次数',str(a.revisions))]):
            y=439+j*32
            if j==2 and a.goal and a.goal.grasp:name,num='夹爪开度',f'{a.width:.1f} mm'
            label(p,740,y,name,14,MUT)
            label(p,816,y,num,14,GOLD if j==3 else TXT,True,j!=0,121,Qt.AlignRight)
        mid(p,838,602,'近似外参  ·  桌面障碍粗检',12,GOLD,w=222)
    def footer(self,p,t,path):
        a=self.a
        tone=GOLD if a.phase in ('待确认','已暂停') or a.hold else RED if a.phase=='已停止' else C
        title=a.progress()
        label(p,54,658,title if len(title)<=37 else title[:35]+'…',16,tone,True,w=626)
        value=a.elapsed/path.duration if path else 0.
        label(p,662,658,f'{a.elapsed:.1f} / {path.duration:.1f} s     {value:.0%}' if path else '01 + 03   /   固定视角',15,ICE,True,bool(path),282,Qt.AlignRight)
        box(p,54,683,889,5,'#1f3149',None,3)
        if value:box(p,54,683,889*value,5,grad(54,0,943,0,VIOLET,ICE,C),None,3)
        dot(p,54+889*value,685.5,5,C)
        halo(p,54+889*value,685.5,18,C,136)
        label(p,54,717,'TCP    '+'    '.join(f'{k} {v:+.1f}' for k,v in zip('XYZ',position(a.q)))+'   mm',14,ICE,True,True)
        label(p,468,717,(path.path+f'   ·   {len(path.joints)} 个姿态   ·   最小估计间隙 {path.clearance:.0f} mm') if path else a.source,13,MUT,False,False,474,Qt.AlignRight)
        self.sim_keys(p)
        hint='青色为已走路径，紫色为计划路径。间隙仅为模型采样估计。' if path else '试试说“移动到绿色杯子上方十五厘米，绕着它观察一圈”'
        if path and path.attached:hint='彩色线框为虚拟杯子，合爪后随夹爪移动。仅演示运动学，未模拟接触力。'
        label(p,54,824,hint,14,MUT,w=645)
        label(p,685,824,'Esc 停止仿真',13,BLUE,False,False,258,Qt.AlignRight)
    def sim_keys(self,p):
        a=self.a;s=a.s
        self.button(p,'Start',54,745,210,{'待确认':'▶   开始预演','已暂停':'▶   继续预演','预演中':'暂停预演'}.get(a.phase,'正在规划…' if a.active else '＋   新建任务'),a.toggle,h=46,primary=True)
        self.button(p,'Stop',275,745,119,'停止',lambda:a.transport('stop'),h=46)
        self.button(p,'Retry',405,745,142,'重新规划',lambda:a.handle('重新规划'),h=46)
        self.button(p,'Speed',558,745,118,f'{a.speed:g} ×',lambda:setattr(a,'speed',2. if a.speed==1 else .5 if a.speed>=2 else 1.),h=46)
        self.button(p,'New',687,745,125,'修改指令',a.prompt,h=46)
        self.button(p,'Replay',823,745,120,'虚拟桌面',lambda:s.workspace(True),h=46)
