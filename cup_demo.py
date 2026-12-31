"""SkyDive recording of a read-only observation and a virtual reach. No robot transport."""
import sys,time,wave,json,subprocess
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QDialog,QApplication
from art import *
from twin import Studio,chain,mat,FS,VS
from skydive import solve,tip
A=BASE/'assets/cup'
LIME='#a6fc70';VIOLET='#b0a4ff';AMBER='#ffcd93'
DURATION=21
def ease(x):
 x=max(0,min(1,x));return x*x*(3-2*x)
def surface(ctx,shader):
 data=[]
 ring=[(.0001,0),(.034,0),(.035,.024),(.035,.055),(.032,.061),(.024,.93),(.024,.965),(.022,1),(.019,1),(.017,.983),(.0001,.983)]
 for j,((r,h),(s,g)) in enumerate(zip(ring,ring[1:])):
    for k in range(64):
        def vertex(id,u,y):
            a=pi*2*id/64;nx=(g-h)*.077;nz=r-s;l=math.hypot(nx,nz)
            return [u*cos(a),u*sin(a),y*.077,nx*cos(a)/l,nx*sin(a)/l,nz/l,.0,1.,.0]
        a,b,c,d=vertex(k,r,h),vertex(k+1,r,h),vertex(k+1,s,g),vertex(k,s,g)
        data.extend([a,b,c,a,c,d])
 return ctx.vertex_array(shader,[(ctx.buffer(np.array(data,'f').tobytes()),'3f 3f 12x','p','n')])
class Scene(Studio):
 def __init__(self):
    super().__init__()
    self.glass=self.ctx.program(vertex_shader=VS,fragment_shader=FS.replace('frag=vec4(col,1.);','frag=vec4(vec3(.22,.8,.09)*(.16+.84*light)+vec3(.36,.7,.13)*edge+vec3(.4)*pow(max(0.,dot(N,normalize(L+V))),18.),1.);'))
    self.cup=surface(self.ctx,self.glass)
    self.fbo=self.ctx.simple_framebuffer((1500,939),components=4)
 def render_demo(self,q,center,cup,az,el,scale):
    x=np.array([-sin(az),cos(az),0])
    z=np.array([cos(el)*cos(az),cos(el)*sin(az),sin(el)])
    rot=np.stack([x,np.cross(z,x),z]);v=np.eye(4);v[:3,:3]=rot;v[:3,3]=-rot@center
    fb=self.fbo;fb.use();fb.clear(0,0,0,0,depth=1.)
    for program in [self.shader,self.glass]:
        program['view'].write(v.T.astype('f').tobytes())
        program['scales'].value=(scale*2/1000,scale*2/626)
    for m,key in zip(chain(q,80),self.names):
        self.shader['model'].write(m.T.astype('f').tobytes());self.mesh[key].render()
    self.glass['model'].write(mat(*cup).T.astype('f').tobytes());self.cup.render()
    rgb=fb.read(components=4)
    im=QImage(rgb,1500,939,6000,QImage.Format_RGBA8888).mirrored(False,True)
    def project(pt):
        a,b=(rot@(pt-center))[:2]
        return 532+a*scale,421-b*scale
    return im,project
class CupReplay(QDialog):
 def __init__(self,parent=None):
    super().__init__(parent);self.setWindowTitle('RUA    /    仿真预演    ·    绿色杯子回放')
    self.scene=Scene();self.photo=QImage(str(A/'c0.jpg'))
    rec=json.loads((A/'run.json').read_text());self.rec=rec
    cal=json.loads((A/'review.json').read_text(encoding='utf-8-sig'))
    self.diff=cal['cross_camera_cup_mm']
    self.color=rec['model'];m=self.color
    assert m['goal']=='正上方' and '绿' in m['target']
    self.box=np.array(m['box'])*[.64,.48,.64,.48]
    x0,y0,x1,y1=self.box
    x=int(round((x0+x1)*.5));y=int(round(y0+.22*(y1-y0)))
    self.uv=x,y
    with np.load(A/'z0.npz') as z:
        fx,fy,cx,cy=z['K'];pix=z['depth'][y-4:y+5,x-4:x+5]
        depth=np.median(pix[pix>0])*z['sc']
    self.range=round(depth*1000)
    camera=cal['cameras']['000000000001']
    p=np.array([(x-cx)/fx*depth,(y-cy)/fy*depth,depth,1])
    self.top=(np.array(camera['T_base_color_approx'])@p)[:3]
    self.cup=self.top-[0,0,.077]
    self.goal=self.top+[0,0,.080]
    self.seed=np.array(json.loads((A/'start.json').read_text()))
    self.start=tip(self.seed)[:3,3]
    self.path=np.array([self.start,[*self.start[:2],self.goal[2]+.115],self.goal+[0,0,.115],self.goal])
    self.nodes=[(0.,self.seed)]
    for j,(a,b) in enumerate(zip(self.path,self.path[1:])):
        n=max(1,int(np.ceil(max(abs(b-a))/.025)))
        for h in range(1,n+1):
            q=self.nodes[-1][1];step=(a+(b-a)*h/n-tip(q)[:3,3])*1e3
            assert max(abs(step))<50
            qnew=solve(q,[*step,0,0,0,80]);self.nodes.append((j+h/n,qnew))
    assert np.linalg.norm(tip(qnew)[:3,3]-self.goal)<.0005
    with wave.open(str(A/'cmd.wav'),'rb') as f:self.sound=np.frombuffer(f.readframes(f.getnframes()),'<i2').astype('f')/32768
    self.t=0;self.timer=QTimer(self);self.timer.timeout.connect(self.advance);self.t0=None
    self.resize(1360,765)
 def begin(self):
    self.t0=time.monotonic();self.played=False;self.timer.start(33)
 def advance(self):
    self.t=min(DURATION,time.monotonic()-self.t0)
    if self.t>=1 and not self.played and sys.platform=='win32':
        self.played=True
        import winsound
        try:winsound.PlaySound(str(A/'cmd.wav'),winsound.SND_FILENAME|winsound.SND_ASYNC)
        except RuntimeError:pass
    if self.t>=DURATION:self.timer.stop()
    self.update()
 def keyPressEvent(self,e):
    if e.key()==Qt.Key_Space:self.begin()
    else:super().keyPressEvent(e)
 def pose(self,t):
    r=ease((t-8.5)/2.25)+ease((t-10.75)/3.5)+ease((t-14.25)/2.65)
    for (a,q),(b,w) in zip(self.nodes,self.nodes[1:]):
        if r<=b:return q+(w-q)*(r-a)/(b-a),r
    return self.nodes[-1][1],3.
 def paintEvent(self,e):
    t=self.t;p=QPainter(self);p.setRenderHints(p.Antialiasing|p.SmoothPixmapTransform|p.TextAntialiasing)
    p.fillRect(self.rect(),QColor(BG));s=min(self.width()/1600,self.height()/900)
    p.translate((self.width()-1600*s)/2,(self.height()-900*s)/2);p.scale(s,s)
    mark(p,34,21,41);label(p,90,41,'RUA',27,TXT,True)
    line(p,168,25,168,57);label(p,189,41,'仿真预演',24,C,True)
    label(p,321,42,'绿色杯子定位与悬停',18,TXT,True)
    box(p,1087,22,212,39,'#142a39','#21465b',10);mid(p,1193,42,'Qwen4   /   gpu-server',16,BLUE,True,True)
    box(p,1316,22,252,39,'#332820','#735437',10);mid(p,1442,42,'仅仿真   ·   真机未移动',16,AMBER,True,False,244)
    line(p,32,82,1568,82)
    q,r=self.pose(t);tcp=tip(q)[:3,3]
    focus=ease((t-11.8)/6);alpha=ease((t-6.4)/1.5)
    center=np.array([.325,-.095,.312])*(1-focus)+np.array([.588,-.052,.232])*focus
    az=-1.0+.55*ease(t/15)-.34*ease((t-16)/5);el=.265+.14*sin(t*.22)+.17*focus
    scale=713+530*focus
    im,pt=self.scene.render_demo(q,center,self.cup,az,el,scale)
    p.save();clip(p,32,108,1000,626,18)
    box(p,32,108,1000,626,grad(32,108,995,720,'#0d1c30','#0c1727','#071321'),LINE,18)
    halo(p,520,406,460,'#196ab7',64)
    for i in range(-15,22):
        line(p,*pt([i*.05,-2,0]),*pt([i*.05,2,0]),'#193447')
        line(p,*pt([-2,i*.05,0]),*pt([2,i*.05,0]),'#193447')
    platform(p,*pt([0,0,0]),t,133)
    z=self.cup[2]
    a=[pt([i,j,z]) for i,j in [(.33,-.40),(.94,-.40),(.94,.40),(.33,.40)]]
    p.setBrush(QBrush(color('#122e3e',219)));p.setPen(pen('#276077'));p.drawPolygon(QPolygonF([QPointF(*xy) for xy in a]))
    for j in range(-7,8):line(p,*pt([.33,j*.05,z]),*pt([.94,j*.05,z]),'#205064')
    for j in range(7,19):line(p,*pt([j*.05,-.4,z]),*pt([j*.05,.4,z]),'#205064')
    if alpha:
        p.setBrush(Qt.NoBrush)
        for radius in [.042,.053+.003*sin(t*4)]:
            p.setPen(pen(color(LIME,180*alpha),1.3));p.drawPolyline(QPolygonF([QPointF(*pt(self.cup+[radius*cos(k),radius*sin(k),0])) for k in np.linspace(0,2*pi,85)]))
        for j,(a,b) in enumerate(zip(self.path,self.path[1:])):
            for u in np.linspace(0,1,21):
                dot(p,*pt(a+(b-a)*u),1.8,color(C if j+u<=r else BLUE,230*alpha if j+u<=r else 104*alpha))
    p.drawImage(QRectF(32,108,1000,626),im)
    if alpha:
        tx,ty=pt(self.top);gx,gy=pt(self.goal)
        for k in np.linspace(0,1,13):dot(p,tx+(gx-tx)*k,ty+(gy-ty)*k,1.8,color(LIME,190*alpha))
        halo(p,tx,ty,18,LIME,80);dot(p,tx,ty,3,LIME)
        p.setPen(pen(LIME,1.7));p.setBrush(Qt.NoBrush);p.drawEllipse(QPointF(gx,gy),9,9)
        side=1 if tx<819 else -1
        line(p,tx+12*side,ty,tx+58*side,ty,LIME)
        mid(p,tx+100*side,ty,'绿色杯',16,LIME,True)
        if t>=16.8:
            line(p,gx+16,gy,gx+66,gy,C)
            mid(p,gx+118,gy,'80 mm',18,C,True,True)
    x,y=pt(tcp);halo(p,x,y,20,C,135);dot(p,x,y,3.3,C)
    box(p,50,121,225,79,color('#0b1828',200),None,10)
    label(p,60,146,'FR3   /   数字孪生',20,TXT,True)
    label(p,60,180,'起点来自只读关节快照',14,MUT)
    stage=['语音输入','语音转写','识别绿色杯','抬高夹爪','平移对中','下降至目标高度','模拟悬停']
    num=sum(t>=tt for tt in (5.45,5.9,8.5,10.75,14.25,16.9))
    box(p,806,129,200,40,'#13333e','#25636a',10);mid(p,906,149,stage[num],17,C,True)
    box(p,54,648,956,65,color('#081320',238),'#29445a',12)
    label(p,78,680,'仿真 TCP',15,MUT,True)
    for j,axis in enumerate('XYZ'):
        label(p,199+j*161,680,axis,15,BLUE,True,True)
        label(p,222+j*161,680,f'{tcp[j]*1000:7.1f}',19,TXT,True,True)
    line(p,678,664,678,696,'#29455e')
    label(p,708,680,'杯顶上方高度',15,MUT)
    label(p,863,680,f'{(tcp[2]-self.top[2])*1e3:.1f} mm' if r>=2 else '未对中',18,C,True)
    p.restore()
    box(p,1052,108,516,626,PANEL,LINE,17)
    icon(p,'cam',1085,144,C,20);label(p,1108,144,'D435i   ·   现场快照',18,TXT,True)
    label(p,1376,145,'640 × 480',14,MUT,True,True,164,Qt.AlignRight)
    p.save();clip(p,1072,175,476,357,12)
    p.drawImage(QRectF(1072,175,476,357),self.photo)
    if 5.9<=t<7.1:
        yy=175+((t-5.9)/1.2)*357;line(p,1072,yy,1548,yy,C,2)
    if t>=7.1:
        x,y,w,h=self.box;f=476/640;X=1072+f*x;Y=175+f*y;W=(w-x)*f;H=(h-y)*f
        p.setPen(pen(LIME,2.5));p.setBrush(Qt.NoBrush);p.drawRoundedRect(QRectF(X,Y,W,H),4,4)
        u,v=self.uv;dot(p,1072+u*f,175+v*f,4,'#ffffff')
        line(p,X+W,Y+6,X+W+43,Y-17,LIME,1.5)
        box(p,X+W+43,Y-34,126,34,'#113025',LIME,7);mid(p,X+W+106,Y-17,'绿色杯  ·  倒扣',14,LIME,True)
    p.restore()
    for j,(a,b,c) in enumerate([('模型检测','绿色杯子   /   倒扣' if t>=7.1 else '等待视觉识别',LIME if t>=7.1 else MUT),('杯顶深度',str(self.range)+' mm' if t>=7.1 else '—',TXT),('双机位位置差',f'{self.diff:.1f} mm' if t>=7.1 else '—',AMBER)]):
        label(p,1082,565+j*41,a,15,MUT)
        label(p,1255,565+j*41,b,17,c,True,False,280,Qt.AlignRight)
    box(p,1074,675,472,40,'#2a231f',None,8)
    mid(p,1310,695,'外参为估算值，禁止用于真机执行',15,AMBER,False,False,458)
    box(p,32,753,1536,119,grad(32,753,1568,870,'#10273b','#101c30','#111a2a'),LINE,16)
    for i in range(31):
        k=int((t-1)*16000)+240*(i-15)
        level=np.mean(abs(self.sound[k:k+240])) if 0<=k<len(self.sound)-240 else 0
        h=min(32,2+level*185);line(p,66+5*i,810-h,66+5*i,810+h,C if level else '#35536c',2.6)
    label(p,258,787,'中文合成语音   /   SenseVoice 本地转写',14,BLUE,True)
    text=self.rec['text']
    label(p,258,829,text if t>=5.45 else '正在听取指令…' if t>=1 else '准备接收语音',25,TXT,True,False,774)
    line(p,1040,774,1040,848)
    note=['只读观测','转写完成','千问视觉定位','离开桌面','移动至杯子上方','保持夹爪开度','预演结束   ·   未接触杯子'][num]
    label(p,1074,789,'仿真预演    /    '+note,17,C,True)
    label(p,1074,829,'仅生成模拟轨迹，不发送真机指令' if t<7.1 else f"ASR   {self.rec['asr_ms']} ms       VLM   {self.color['ms']} ms",15,MUT,True,t>=7.1)
    box(p,45,868,1510*max(0.001,t/DURATION),3,C,None,1)
    p.end()

