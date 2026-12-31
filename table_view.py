"""Virtual tabletop and task timeline share a single simulation clock."""
from art import *
from mission_art import MissionView,ICE,VIOLET,GOLD,RED
from table_plan import PLACES,FLOOR,position
from aurora import sparks

INK={'红':'#ff7483','蓝':'#5db6ff','绿':'#5beeb2'}
class TableView(MissionView):
    def __init__(self,a):
        super().__init__(a)
        self.framekey=None
    def polygon(self,p,vertices,fill,stroke):
        pts=np.asarray(vertices)@self.mat+self.base
        p.setBrush(QBrush(QColor(fill)) if isinstance(fill,str) else QBrush(fill))
        p.setPen(pen(stroke,1.2));p.drawPolygon(QPolygonF([QPointF(*pt) for pt in pts]))
    def stage(self,p,t):
        a=self.a;st=a.state;op=a.current.op if a.current else None
        interactive=not a.active and not a.replay
        positions={c:st.xyz(c) for c in st.cups}
        key=(tuple(st.q),st.width,a.az,a.el,a.zoom,tuple(tuple(v) for v in positions.values()))
        if self.framekey!=key:
            self.img,origin,_,scale=self.u.studio.render(st.q,1320,868,a.az,a.el,a.zoom,st.width,positions)
            self.mat=np.array([[-sin(a.az),cos(a.az),0],[sin(a.el)*cos(a.az),sin(a.el)*sin(a.az),-cos(a.el)]]).T*scale/2000
            self.base=np.array(origin)/2+[44,182]
            self.framekey=key
        p.save();clip(p,44,182,660,434,13)
        box(p,44,182,660,434,grad(44,182,704,616,'#071327','#102b47','#071929'),None,0)
        halo(p,294,356,330,'#2168c5',90);halo(p,590,385,220,'#2847a4',78)
        if self.u.effects:sparks(p,t,50,186,649,385,51)
        for k in range(-11,12):
            ink=color('#558ccc',75 if k%5==0 else 32)
            self.stroke(p,np.array([[k*100,-900,0],[k*100,900,0]]),ink,1)
            self.stroke(p,np.array([[-800,k*100,0],[1550,k*100,0]]),ink,1)
        for radius,alpha in [(137,165),(172,89),(315,52),(575,40)]:
            self.ring(p,np.zeros(3),radius,color(ICE,alpha),1)
        for k in range(12):
            theta=t*.23+k*pi/6
            self.ring(p,np.zeros(3),315,color(ICE,90),1.5,theta,theta+.21)
        self.ring(p,np.zeros(3),172,C,2,t,t+1.45)
        corners=np.array([[238,-330,FLOOR],[735,-330,FLOOR],[735,330,FLOOR],[238,330,FLOOR]])
        self.polygon(p,corners-[0,0,24],'#0a1a32','#346197')
        self.polygon(p,corners,grad(0,300,0,570,'#193d5a','#0c2f46','#102036'),'#4e8ead')
        for x in range(250,735,50):self.stroke(p,np.array([[x,-330,FLOOR],[x,330,FLOOR]]),'#234965',.65)
        for y in range(-300,330,50):self.stroke(p,np.array([[238,y,FLOOR],[735,y,FLOOR]]),'#234965',.65)
        for k,(name,xy) in enumerate(PLACES.items()):
            xyz=np.r_[xy,FLOOR];target=op and op.dest==xy
            for r in (49,56):self.ring(p,xyz,r,color(C if target else ICE,175 if target else 95),1.3)
            if target:self.ring(p,xyz,56,C,2,t*2,t*2+2)
            x,y=np.array([776,xy[1],FLOOR])@self.mat+self.base
            if 68<x<677 and 218<y<590:
                if interactive and st.focus:
                    hot=self.u.button('slot'+name,x-22,y-12,44,24,lambda v=name:a.issue('把'+st.focus+'杯放到'+v+'区'),'预演放到'+name+'区')
                    box(p,x-22,y-12,44,24,'#13606a' if hot else '#102c44','#428090',7)
                mid(p,x,y,name+'区',12,C if interactive and st.focus else '#a3d5ef',True,w=60)
        for c,xyz in positions.items():
            foot=np.r_[xyz[:2],FLOOR]
            v=foot@self.mat+self.base
            halo(p,*v,32,INK[c],92)
            self.ring(p,foot,39,INK[c],1.2)
            if c==st.focus or op and op.cup==c:
                self.ring(p,foot,44,INK[c],2,t*1.6,t*1.6+4.2)
        if a.current:
            step=a.current
            self.stroke(p,step.tcp,color(VIOLET,62),7)
            self.stroke(p,step.tcp,color(VIOLET,220),1.7)
            n=int(np.searchsorted(step.times,a.elapsed))
            if n:self.stroke(p,np.vstack((step.tcp[:n],position(st.q))),C,2)
            if op.dest:self.ring(p,np.r_[op.dest,FLOOR+1],48,C,2)
        p.drawImage(QRectF(44,182,660,434),self.img)
        for c,xyz in positions.items():
            if c==st.held:continue
            pt=(xyz+[0,0,98])@self.mat+self.base
            if st.above(c):pt[0]-=48
            if 81<pt[0]<668 and 239<pt[1]<580:
                dot(p,*pt,2.4,INK[c]);line(p,*pt,*(pt+[0,-11]),INK[c],1)
                hot=interactive and self.u.button('select'+c,pt[0]-21,pt[1]-32,42,61,lambda v=c:a.issue('锁定'+v+'杯'),'选中'+c+'杯')
                box(p,pt[0]-20,pt[1]-31,40,20,'#164058' if hot else '#07192c',color(INK[c],225 if st.focus==c else 120),6)
                mid(p,pt[0],pt[1]-21,c+'杯',11,INK[c],True,w=39)
        box(p,57,195,155,28,'#0b1a2e','#2e516b',9)
        dot(p,71,209,3.4,C);label(p,83,209,a.source+'  /  仿真',12,C,True,w=125)
        label(p,62,592,'拖动旋转    滚轮缩放',12,MUT)
        label(p,437,592,'50 mm 网格',12,MUT,False,False,248,Qt.AlignRight)
        p.restore()
        self.button(p,'Reset',593,194,97,'复位视角',a.reset_view,h=31)
    def paint(self,p,t):
        a=self.a;u=self.u;s=a.s
        if not u.effects:t=0
        surface(p,28,104,944,762,t if u.effects else 0,VIOLET)
        label(p,49,143,'仿真预演',25,TXT,True);label(p,167,144,'虚拟桌面',17,C,True)
        box(p,256,128,60,27,'#162d46','#335378',12);mid(p,286,141,'4.3',13,ICE,True,True,w=55)
        self.button(p,'Import',341,124,105,'导入桌面',a.scan)
        self.button(p,'Camera',454,124,100,'相机定位',lambda:s.workspace(False))
        self.button(p,'Record',562,124,100,'停止录制' if u.recorder.active else '开始录制',u.recorder.toggle,u.recorder.active)
        self.button(p,'Auto',670,124,148,'直接预演  ✓' if s.autoPreview else '先确认再预演',a.set_auto,s.autoPreview)
        self.button(p,'Manual',826,124,126,'手动预演  →',a.close)
        self.stage(p,t)
        box(p,717,182,239,434,'#0b172a','#27415c',13)
        label(p,735,207,'任务序列',16,TXT,True)
        tone=RED if a.phase in ('已停止','计划未通过') else GOLD if a.phase in ('待确认','已暂停') else C
        label(p,844,207,'回放中' if a.replay else a.phase,14,tone,True,False,94,Qt.AlignRight)
        line(p,735,230,937,230)
        if a.steps:
            start=max(0,min(len(a.steps)-5,a.index-2))
            for j,step in enumerate(a.steps[start:start+5],start):
                y=258+(j-start)*41
                current=a.index==j
                if current:box(p,727,y-17,219,34,'#123244','#276578',8)
                c=INK.get(step.op.cup,ICE)
                dot(p,742,y,4,c);label(p,753,y,f'{j+1:02}',13,MUT,True,True,w=23)
                label(p,781,y,step.op.title(),13,TXT if current else MUT,current,w=110)
                label(p,887,y,'完成' if j<a.index else f'{step.duration/a.speed:.1f}s',12,C if j<a.index else ICE,True,True,48,Qt.AlignRight)
            label(p,734,461,f'{len(a.steps)} 步    /    {a.method}  {a.cost:.2f} s',13,MUT,w=210)
        else:
            label(p,735,258,'描述目标，或点选示例',14,MUT)
            for j,(title,cmd) in enumerate([('按蓝、红、绿排序','把杯子按蓝红绿从左到右排列'),('交换红杯和蓝杯','交换红杯和蓝杯'),('把红杯放到中区','把红杯放到中区'),('绕绿杯观察一圈','移动到绿杯上方绕一圈')]):
                self.button(p,'Example'+str(j),733,284+j*46,207,title,lambda x=cmd:a.issue(x),h=36)
        line(p,735,480,937,480)
        pt=position(a.state.q)
        for j,(name,val) in enumerate([('持有物',a.state.held+'杯' if a.state.held else '空爪'),('夹爪开度',f'{a.width:.1f} mm'),('末端高度',f'{pt[2]:.1f} mm')]):
            label(p,735,507+j*29,name,13,MUT);label(p,823,507+j*29,val,14,TXT,True,j!=0,113,Qt.AlignRight)
        mid(p,836,596,'仅运动学仿真  ·  真机不动',12,GOLD,w=214)
        label(p,53,648,a.progress()[:38],16,tone,True,w=634)
        label(p,689,648,f'{a.played/a.speed:.1f}  /  {a.duration/a.speed:.1f} s' if a.steps else 'SIMULATION  /  FR3',15,ICE,True,True,253,Qt.AlignRight)
        for i,step in enumerate(a.steps):
            left=54+888*sum(x.duration for x in a.steps[:i])/a.duration
            width=888*step.duration/a.duration-3
            box(p,left,671,width,6,'#253953',None,3)
            pct=1 if i<a.index else (a.elapsed/step.duration if i==a.index else 0)
            if pct:box(p,left,671,width*pct,6,grad(left,0,left+width,0,VIOLET,C),None,3)
        if not a.steps:box(p,54,671,888,5,'#253953',None,3)
        val=a.played/a.duration if a.duration else 0
        halo(p,54+885*val,674,15,C,155);dot(p,54+885*val,674,4,C)
        label(p,53,705,'TCP    '+'    '.join(f'{k} {v:+.1f}' for k,v in zip('XYZ',pt))+'   mm',13,ICE,True,True)
        label(p,450,705,'杯子为虚拟模型，放置后保留新布局。' if not a.steps else f'最小采样间隙 {min(x.margin for x in a.steps):.1f} mm    ·    {sum(len(x.times) for x in a.steps)} 个姿态',13,MUT,False,False,492,Qt.AlignRight)
        title={'待确认':'▶   开始预演','播放中':'暂停','已暂停':'▶   继续','导入中':'导入中…','规划中':'规划中…','理解中':'理解中…'}.get(a.phase,'＋   新建任务')
        self.button(p,'Start',53,734,184,title,a.toggle,h=46,primary=True)
        for j,(key,name,fn) in enumerate([('Step','单步',lambda:a.play(True)),('Stop','停止',lambda:a.transport('stop')),('Edit','修改指令',a.prompt),('Speed',f'{a.speed:g} ×',lambda:setattr(a,'speed',{.5:1.,1.:1.5,1.5:2.,2.:3.}.get(a.speed,.5))),('Replay','回放',lambda:a.handle('回放上次任务')),('Log','任务记录',s.flow.show_history)]):
            self.button(p,key,248+j*117,734,108,name,fn,h=46)
        self.button(p,'Undo',53,800,119,'撤销上一步',lambda:a.handle('撤销'),h=35)
        self.button(p,'Restart',181,800,110,'重置桌面',lambda:a.handle('重置桌面'),h=35)
        hint='点杯子，再选目标区。也可以直接说出任务。'
        if a.active:hint='暂停后可以改指令，已完成的步骤会保留。'
        elif a.state.focus:hint=f'已选{a.state.focus}杯，点击左区、中区或右区预演放置。'
        label(p,312,818,hint,14,MUT,w=399)
        label(p,707,818,'Esc 停止仿真',13,BLUE,False,False,235,Qt.AlignRight)
