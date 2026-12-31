"""The control page: 星澜 at work. One camera for the rendered arm, the cups and everything drawn around them.

Shared by the real arm and by 仿真预演. Shows measured poses and what the agent believes, plans and still misses.
"""
from collections import deque
import time
from mission_art import *
from aurora import layer,motion
from dive_art import poly
from agent import TABLE,HAND
from scene_plan import TIP

X,Y,W,H=42,172,666,462          # stage
PX,PW=720,236                   # panel
INK={'红':'#ff6f7d','蓝':'#58b6ff','绿':'#5ff0a6'}
MINT='#7dffc0'
paths.update({
 'open':'M12 3v6M5 21V13l4-4h6l4 4v8M5 13H3m16 0h2M2 17h-1m21 0h1','shut':'M12 3v6M9 21v-7l1-5h4l1 5v7M3 16h4l-2-2m2 2-2 2M21 16h-4l2-2m-2 2 2 2',
 'home':'M4 11l8-7 8 7M6 10v10h12V10M10 20v-6h4v6','down':'M12 3v11m-5-5 5 5 5-5M4 20h16','play':'M8 5v14l11-7z','pause':'M8 5v14M16 5v14',
 'dice':'M4 4h16v16H4zM8.5 8.5h.01M15.5 8.5h.01M12 12h.01M8.5 15.5h.01M15.5 15.5h.01','stack':'M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5',
 'bolt':'M13 2L4 14h7l-1 8 9-12h-7z','check':'M5 12l5 5L20 7','speed':'M4 18a9 9 0 1 1 16 0M12 14l4-5','list':'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01','rec':'M12 5a7 7 0 1 1 0 14 7 7 0 0 1 0-14M12 10a2 2 0 1 1 0 4 2 2 0 0 1 0-4'})
SAY=['把三个杯子摞起来，绿的垫底','红色和蓝色对调一下','把红杯子挪到蓝杯子旁边','从左到右排成一排：蓝、红、绿']

def ink(name):return INK.get(name[:1],GOLD)
def mix(a,b,k):
    a,b=QColor(a),QColor(b);return QColor(*(int(u+(v-u)*k) for u,v in zip(a.getRgb()[:3],b.getRgb()[:3])))
def doing(s):
    """A step as a small sentence."""
    return '到'+s if s.endswith(('上方','杯身','身上','顶上')) or s.startswith('桌面') else s
def short(name):return name[:1] if name[:1] in INK and name.endswith('杯子') else name[:4]

def mind(p,x,y,r,t,hues,power):
    """The hub's thread shell, small. It breathes slowly and boils while she thinks."""
    p.save();p.translate(x,y);p.setCompositionMode(QPainter.CompositionMode_Plus);p.setBrush(Qt.NoBrush)
    a,b,c=hues;halo(p,0,0,r*2.1,b,58+40*power);halo(p,-r*.4,0,r*1.2,a,46);halo(p,r*.5,-r*.2,r*1.2,c,50)
    A=np.linspace(0,2*pi,97)
    for j in range(2):
        q=A+t*(.22+j*.13)*(-1)**j;rr=r*(1.52+j*.17)
        p.save();p.rotate(-18+36*j+5*sin(t*.3));xx,yy=np.cos(q)*rr,np.sin(q)*rr*(.27+.09*j)
        p.setPen(pen(color((a,c)[j],70),.9));p.drawPolyline(poly(xx,yy))
        for k in range(5):p.setPen(pen(color((a,c)[j],60+k*44),1.5));p.drawPolyline(poly(xx[k*3:k*3+4],yy[k*3:k*3+4]))
        halo(p,xx[15],yy[15],9,(a,c)[j],190);dot(p,xx[15],yy[15],1.7,TXT);p.restore()
    for j in range(2):
        p.save();p.rotate(j*115+t*5);g=grad(-r,0,r,0,color(a,112),color(b,64),color(c,104));p.setPen(QPen(QBrush(g),.8))
        for i in range(26):
            f=2*pi*i/25;az=A+.17*np.sin(3*A+f+t*.62)
            s=r*(.80+(.16+.10*power)*np.sin(3*A+f*.85+t*(.87+power)+j*2)+.095*np.sin(2*A-f-t*.42)+.06*power*np.sin(7*A+f+t*3.1))
            xx=s*np.cos(az);yy=s*np.sin(az)*(.75+.25*cos(f+t*.35))+r*.19*sin(f+t*.6)*np.cos(A+j);p.drawPolyline(poly(xx,yy))
        p.restore()
    halo(p,0,0,r*.62,b,130);halo(p,0,0,r*.34,a,120+60*power)
    for i in range(-4,5):
        v=(1-abs(i)/5)*(3+(3+8*power)*(1+sin(t*(2.4+5*power)+i*1.2)));line(p,i*4.4,-v,i*4.4,v,'#dcffff',2.3)
    p.restore()

class LiveView(MissionView):
    def __init__(self,a):
        super().__init__(a);self.focus=np.array([330.,0.,300.]);self.near=1.;self.was='';self.burst=None;self.rate=deque([0.]*80,80);self.seen=None;self.bar=0.;self.clouded=None
    # What is going on, in one word and one colour
    def mood(self):
        a=self.a;g=a.crew.agent if a.crew else None;live=a.live
        if a.phase in ('自主执行','真机执行') and live.paused:return '已暂停',GOLD,.1
        if a.phase=='自主执行' and g:
            if g.phase in ('看现场','找东西'):return '看现场',ICE,.45
            if g.phase=='定目标':return '理解目标',VIOLET,1.
            if g.job is not None and g.acting is None:return '思考中',VIOLET,1.
            if g.phase=='核对':return '相机核对',ICE,.5
            return '动手中',C,.6
        if a.phase=='真机执行':return '执行中',C,.55
        if a.phase=='已完成':return '做好了',MINT,.2
        if a.phase=='已停止':return '已停下',RED,.05
        if a.active:return a.phase,ICE,.5
        return '待命',ICE,.12
    def hues(self,tone):
        return {VIOLET:('#6fb7ff','#8b5cff','#ff7be0'),RED:('#ff9a8a','#ff4d6d','#b04dff'),GOLD:('#ffd89a','#ff9d4d','#ff6f91'),MINT:('#9dffd0','#27e6a5','#58c8ff')}.get(tone,('#50fff1','#318afc','#8f73ff'))
    # Geometry
    def aim(self,t):
        """Slow drift, and a little closer while something is being done."""
        a=self.a;busy=a.active;k=.06 if self.u.effects else 1.
        self.focus+=(np.array([375.,0.,318.] if busy else [335.,0.,322.])-self.focus)*k;self.near+=((1.06 if busy else 1.)-self.near)*k
        self.az=a.az+(.085*sin(t*.17) if self.u.effects else 0.);self.el=min(1.4,a.el+(.016*sin(t*.23+1) if self.u.effects else 0.))
        az,el=self.az,self.el;self.scale=.455*a.zoom*self.near
        self.mat=np.array([[-sin(az),cos(az),0],[sin(el)*cos(az),sin(el)*sin(az),-cos(el)]]).T*self.scale
        self.base=np.array([X+W/2,Y+H/2+8])-self.focus@self.mat
    def at(self,*v):return np.array(v,float)@self.mat+self.base
    def shape(self,p,xyz,fill,edge=None,w=1.):
        p.setBrush(QBrush(fill));p.setPen(pen(edge,w) if edge else Qt.NoPen);v=np.asarray(xyz,float)@self.mat+self.base;p.drawPolygon(poly(v[:,0],v[:,1]))
    def goals(self):
        """Where every wished object ends up: [(name, lower edge or None, reached, where in words)]."""
        a=self.a
        if not a.crew:return []
        g=a.crew.agent;o=a.crew.tools;b=o.board;rows=[];spot={}
        for w in g.goal:
            n=w['object'];p=w.get('place') or {};words=HAND if w['on']==HAND else short(w['on'])+'杯上' if w['on'][:1] in INK else w['on']+'上'
            if w['on']==TABLE:
                words='桌面'
                if p:
                    words=f'({p["x"]:.0f}, {p["y"]:.0f})' if 'x' in p else '原来的位置' if p['of']==n else short(p['of'])+('杯' if p['of'][:1] in INK else '')+('旁边' if p['dx'] or p['dy'] else '原来的位置')
                    try:xy=o.where(p,n);spot[n]=np.array([*xy,b.table(xy)])
                    except Exception:pass
            rows.append([n,w['on'],n in o.met,words])
        for _ in rows:
            for n,on,_,_ in rows:
                if n in spot or on in (TABLE,HAND):continue
                if on in spot:spot[n]=spot[on]+[0,0,14]
                elif on in b.things and not any(r[0]==on for r in rows) and b.things[on].pos is not None:t=b.things[on];spot[n]=np.array([*t.xy,b.base(t)+14])
        return [(n,spot.get(n),met,words) for n,_,met,words in rows]
    # The stage
    def stage(self,p,t):
        a=self.a;path=a.path
        if a.linked and a.show_views and not path:self.fixed_views(p,t);return
        self.aim(t);word,tone,power=self.mood();fx=self.u.effects;now=time.monotonic()
        if a.phase!=self.was:
            if a.phase in ('已完成','已停止') and self.was:self.burst=(now,tone)
            self.was=a.phase
        since=now-self.burst[0] if self.burst else 9.
        tip=a.tcp()-[0,0,TIP];cups=a.cups();goals=self.goals();held=next((n for n,_,_,_ in cups if a.crew and a.crew.tools.hand and a.crew.tools.hand['name']==n),'')
        table=a.crew.tools.board.table((480,0)) if a.crew else 95.
        p.save();clip(p,X,Y,W,H,15);self.sky(p,t,tone,power)
        self.floor(p,t,tone);self.desk(p,t,table,word=='看现场',tone)
        if self.show_cloud and a.linked:self.points(p)
        for n,v,h,guess in cups:
            c=ink(n);halo(p,*self.at(*v),44*self.scale/.5,c,105)
            self.ring(p,v+[0,0,1],43,color(c,150),1.3)
        ghosts=[]
        for n,v,met,_ in goals:
            if v is None or met:continue
            ghosts.append((n[:1],v,80.,.36+.14*sin(t*2.6)));self.landing(p,v,t,ink(n))
        if len(a.trail)>1:self.comet(p,np.array(a.trail[-900:])-[0,0,TIP],tone)
        # Rendered in the same frame as everything around it.
        k=float(np.clip(self.u.scale*self.u.devicePixelRatioF(),1.,2.));flow=-9.;light=QColor(tone);glow=.0
        if fx:
            if since<1.5:flow=since*1.25;glow=1.1
            elif a.active and not a.live.paused:flow=(t*(.62 if tone==VIOLET else .95))%1.75;glow=.62
            else:flow=(t*.30)%2.6;glow=.22
        solid=[(n[:1],v,h,1.) for n,v,h,_ in cups]
        if path is not None and not cups:solid=[(a.goal.name[:1],np.r_[path.scene.top[:2],table],max(30.,path.scene.top[2]-table),1.)]
        try:img=self.u.studio.scene(a.q,int(W*k),int(H*k),self.az,self.el,self.scale*1000*k,self.eye(),a.width,solid,ghosts,flow,[v/255*glow for v in light.getRgb()[:3]],table/1000,True,t if fx else 0.,[v/255 for v in light.getRgb()[:3]])
        except Exception:img=None
        if img is not None:p.drawImage(QRectF(X,Y,W,H),img)
        if path is not None:self.route(p,t,path)
        if a.planned is not None and len(a.planned)>1 and a.active:self.plan(p,t,np.array(a.planned)-[0,0,TIP])
        for n,v,met,_ in goals:
            if v is None or met:continue
            start=next((u+[0,0,h] for m,u,h,_ in cups if m==n),None)
            if start is not None:self.arc(p,t,start,v+[0,0,80],ink(n),n==held)
        self.laser(p,t,tip,cups,held,table,tone);self.lock(p,t,cups)
        self.tags(p,cups,held)
        if since<1.4 and fx:
            v=self.at(*tip);s=since/1.4
            for j in range(3):
                q=max(0.,s-j*.13)
                if q:self.ring(p,np.array([*tip[:2],table+2]),40+q*520,color(self.burst[1],210*(1-q)),3.2*(1-q)+.4)
            halo(p,*v,60+190*s,self.burst[1],150*(1-s))
            if self.burst[1]==RED:box(p,X,Y,W,H,Qt.transparent,color(RED,230*(1-s)),15)
        self.hud(p,t,word,tone)
        if not a.linked:self.shots(p,t)
        p.restore()
        box(p,X,Y,W,H,Qt.transparent,mix('#24425f',tone,.25+.2*power*sin(t*3)),15)
        self.chip(p,'Cloud','eye',594,185,'点云',lambda:setattr(self,'show_cloud',not self.show_cloud),self.show_cloud) if a.linked else None
        self.chip(p,'Reset','reset',651,185,'视角',a.reset_view)
    def shots(self,p,t):
        """The two real pictures the cups were taken from."""
        a=self.a;s=a.glance or a.scene
        if s is None:return
        w,h=158,76;x=X+W-w-10;y=Y+58
        for j,i in enumerate((0,2)):
            top=y+j*(h+8);box(p,x-1,top-1,w+2,h+2,'#071528',color(ICE,150),9)
            if i not in s.shots:mid(p,x+w/2,top+h/2,f'0{i+1}  等待画面',12,MUT);continue
            im,cut=s.shots[i];k=max(w/im.width(),h/im.height());p.save();clip(p,x,top,w,h,8);dx=x+(w-im.width()*k)/2;dy=top+(h-im.height()*k)*.5;p.drawImage(QRectF(dx,dy,im.width()*k,im.height()*k),im)
            for (u,v,ww,hh),c in s.boxes.get(i,[]):
                box(p,dx+u*k,dy+(v-cut)*k,ww*k,hh*k,Qt.transparent,ink(c or '?'),3)
            box(p,x,top,34,17,color('#050c1c',205),None,0);label(p,x+7,top+9,f'0{i+1}',11,TXT,True,True);p.restore()
        label(p,x,y+2*h+22,'实时画面' if s.live else f'真实照片  {s.taken[5:]}',11,ICE,True,w=w,align=Qt.AlignRight)
    def eye(self):
        """World point in the middle of the picture, metres."""
        off=np.array([X+W/2,Y+H/2])-(self.focus@self.mat+self.base)
        up=np.array([-sin(self.el)*cos(self.az),-sin(self.el)*sin(self.az),cos(self.el)]);side=np.array([-sin(self.az),cos(self.az),0.])
        return (self.focus+(side*off[0]-up*off[1])/self.scale)/1000
    def sky(self,p,t,tone,power):
        box(p,X,Y,W,H,grad(X,Y,X+W*.6,Y+H,'#060d1f','#0b2140','#0a1430'),None,0)
        p.save();p.setOpacity(.30);photo(p,layer('aurora').at(t,motion(self.u)),X,Y-40,W,H*.82);p.restore()
        box(p,X,Y+H*.30,W,H*.7,grad(0,Y+H*.30,0,Y+H*.62,color('#081a33',0),color('#081a33',215),color('#071329',245)),None,0)
        halo(p,X+W*.45,Y+H*.55,330,'#1467c8',88);halo(p,X+W*.86,Y+H*.42,250,VIOLET,34);halo(p,X+W*.55,Y+H*.95,290,tone,34+44*power*(.6+.4*sin(t*2.2)))
        if self.u.effects:sparks(p,t,X,Y,W,H*.8,58)
    def floor(self,p,t,tone):
        o=np.zeros(3);halo(p,*self.at(0,0,0),150*self.scale/.5,'#12c8e6',95)
        for r,c,w in ((250,'#2b6d84',1),(214,'#3d93ab',1.6),(182,'#1f5f74',1),(150,C,1.6)):self.ring(p,o,r,color(c,205),w)
        phi=np.arange(72)*pi/36;v=np.column_stack([np.cos(phi),np.sin(phi),phi*0])
        for j,u in enumerate(v):
            m=np.array([u*222,u*(243 if j%6==0 else 232)])@self.mat+self.base;line(p,*m[0],*m[1],color(ICE,190 if j%6==0 else 85),1.3)
        for r,s,b,l in ((214,.42,0,1.15),(214,.42,pi,.6),(182,-.3,1.2,1.5),(250,.2,2.2,.8)):self.ring(p,o,r,color(C,235),2.4,b+t*s,b+t*s+l)
    def desk(self,p,t,z,scan,tone):
        """The part of the table the arm may work on."""
        (x0,y0),(x1,y1)=(240,-250),(720,240);v=[[x0,y0,z],[x1,y0,z],[x1,y1,z],[x0,y1,z]];m=np.array(v)@self.mat+self.base
        self.shape(p,v,grad(*m[0],*m[2],color('#1b5d8c',92),color('#123c66',70),color('#3a2f86',84)),color('#6fc6ff',120),1.2)
        gx,gy=np.meshgrid(np.arange(x0+30,x1,50),np.arange(y0+25,y1,50));d=np.column_stack([gx.ravel(),gy.ravel(),np.full(gx.size,z)])@self.mat+self.base
        p.setPen(pen(color('#9fdcff',120),1.7));p.drawPoints(poly(d[:,0],d[:,1]))
        for x,y,i,j in ((x0,y0,1,1),(x1,y0,-1,1),(x1,y1,-1,-1),(x0,y1,1,-1)):self.stroke(p,np.array([[x+i*52,y,z],[x,y,z],[x,y+j*52,z]]),color(C,235),2.4)
        if scan:
            s=.5+.5*sin(t*1.9);x=x0+(x1-x0)*s;b=60*(1 if cos(t*1.9)>0 else -1);e=min(x1,max(x0,x-b));m=self.at(x,0,z),self.at(e,0,z)
            self.shape(p,[[x,y0,z],[x,y1,z],[e,y1,z],[e,y0,z]],grad(*m[0],*m[1],color(ICE,150),color(ICE,0)));self.stroke(p,np.array([[x,y0,z],[x,y1,z]]),color('#e2ffff',230),2)
    def points(self,p):
        a=self.a;w=a.space
        if not w.enabled or w.reason or not {0,2}.issubset(getattr(w.world,'frames',{})):return
        if self.clouded!=w.world.revision:self.clouded=w.world.revision;v=np.vstack([w.world.frames[i].points for i in (0,2)]);self.some=v[::max(1,len(v)//14000)]
        v=self.some@self.mat+self.base;hi=self.some[:,2]>157
        for m,c in ((~hi,color(ICE,70)),(hi,color('#8f9bff',95))):p.setPen(pen(c,1.3));p.drawPoints(poly(v[m,0],v[m,1]))
    def landing(self,p,v,t,c):
        for j in range(2):
            s=(t*.6+j/2)%1;self.ring(p,v+[0,0,2],30+38*(1-s),color(c,190*s),1.5)
        self.ring(p,v+[0,0,2],50,color(c,215),1.7,t*1.3,t*1.3+pi*.8);self.ring(p,v+[0,0,2],50,color(c,215),1.7,t*1.3+pi,t*1.3+pi*1.8)
    def comet(self,p,trail,tone):
        v=trail@self.mat+self.base;n=len(v)
        if n>170:p.setBrush(Qt.NoBrush);p.setPen(pen(color(ICE,46),1.1));p.drawPolyline(poly(v[:-160:3,0],v[:-160:3,1]))
        v=v[-170:];n=len(v);k=max(2,n//16)
        for i in range(0,n-1,k):
            s=(i+k)/n;part=v[i:i+k+1];p.setBrush(Qt.NoBrush)
            for c,w in ((color(tone,62*s*s),13*s+1),(color('#dffffb',230*s*s),2.4*s+.3)):p.setPen(pen(c,w));p.drawPolyline(poly(part[:,0],part[:,1]))
    def plan(self,p,t,way):
        """What the arm is about to do, as light flowing along it."""
        self.stroke(p,way,color(VIOLET,60),7);self.stroke(p,way,color('#cbb8ff',150),1.4)
        d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(way,axis=0),axis=1))]
        if d[-1]<5:return
        for j in range(5):
            s=((t*.42+j/5)%1)*d[-1];v=np.array([np.interp(s,d,way[:,i]) for i in range(3)])@self.mat+self.base;halo(p,*v,9,VIOLET,190);dot(p,*v,1.9,TXT)
        for u in way[1:]:
            v=u@self.mat+self.base;p.setBrush(Qt.NoBrush);p.setPen(pen(color('#d8c9ff',220),1.3));p.drawEllipse(QPointF(*v),4.2,4.2)
    def arc(self,p,t,a,b,c,live):
        """From where a thing is to where it should be."""
        if np.linalg.norm((a-b)[:2])<25:return
        s=np.linspace(0,1,41)[:,None];top=max(a[2],b[2])+110;m=np.array([*(a+b)[:2]/2,top*1.25-(a[2]+b[2])*.125]);v=((1-s)**2*a+2*s*(1-s)*m+s*s*b)@self.mat+self.base
        p.setBrush(Qt.NoBrush);q=QPen(color(c,190 if live else 105),1.8 if live else 1.3);q.setDashPattern([3,4]);q.setDashOffset(-t*9);p.setPen(q);p.drawPolyline(poly(v[:,0],v[:,1]))
        for j in range(3):
            u=v[int(((t*.36+j/3)%1)*40)];halo(p,*u,10,c,210);dot(p,*u,2,TXT)
    def laser(self,p,t,tip,cups,held,table,tone):
        """Straight down from the fingertips to whatever is below, with the distance."""
        low=tip[2];self.gap=None
        if held:low=next(v[2] for n,v,_,_ in cups if n==held)
        under=max([v[2]+h for n,v,h,_ in cups if n!=held and np.linalg.norm(v[:2]-tip[:2])<30 and v[2]+h<low+4]+[table]);gap=low-under
        a,b=self.at(*tip[:2],low),self.at(*tip[:2],under+1);v=self.at(*tip)
        if gap>6:
            for w,o in ((7,34),(3,90),(1.2,235)):line(p,*a,*b,color(tone,o),w)
            self.ring(p,np.array([*tip[:2],under+1]),17+4*sin(t*4),color(tone,235),1.7);halo(p,*b,20,tone,170)
            if gap>45:m=a*.62+b*.38;self.gap=(m[0]-73,m[1]-10,64,f'{gap:.0f} mm',tone)
        halo(p,*v,24,tone,200);dot(p,*v,2.8,TXT)
    def lock(self,p,t,cups):
        """Brackets around what the hand is going for."""
        a=self.a;g=a.crew.agent if a.crew else None
        if not g or not g.aimed or not a.active:return
        row=next((r for r in cups if r[0]==g.aimed[0]),None)
        if row is None:return
        n,v,h,_=row;lo,hi=self.at(*v),self.at(*(v+[0,0,h]));r=38*self.scale+3*sin(t*5);x,y=(lo+hi)/2;hh=(lo[1]-hi[1])/2+13+3*sin(t*5);c='#eaffff'
        for i in (-1,1):
            for j in (-1,1):q,s=x+i*(r+5),y+j*hh;line(p,q,s,q-i*12,s,c,2.1);line(p,q,s,q,s-j*12,c,2.1)
    def tags(self,p,cups,held):
        used=[]
        if self.gap:
            x,y,w,s,c=self.gap;used.append((x,y+10,w));box(p,x,y,w,20,color('#061426',215),color(c,130),9);mid(p,x+w/2,y+10,s,12,TXT,True,True,w)
        for n,v,h,_ in sorted(cups,key=lambda r:-r[1][2]):
            q=self.at(*(v+[0,0,h]));w=30+13*len(n);right=q[0]<X+W-w-40;x=q[0]+(30 if right else -30-w);y=q[1]-14
            while any(abs(y-b)<25 and x<a+c and a<x+w for a,b,c in used):y+=25
            used.append((x,y,w));c=ink(n);e=x if right else x+w
            line(p,q[0]+(6 if right else -6),q[1]+3,e,y,color(c,170),1.1)
            box(p,x,y-11,w,22,color('#071528',222),color(c,225 if n==held else 130),11);dot(p,x+12,y,3.6,c);label(p,x+21,y,n,12,TXT,True,w=w)
    def route(self,p,t,path):
        """Hover, orbit and the plain single grasp still follow a computed path."""
        way=path.tcp
        if self.show_obstacles:
            for lo,hi in path.scene.boxes[:-1]:
                if np.linalg.norm((lo+hi)[:2]/2-path.scene.top[:2])<63:continue
                c=np.array([[lo[0],lo[1]],[hi[0],lo[1]],[hi[0],hi[1]],[lo[0],hi[1]],lo[:2]])
                for z in (lo[2],hi[2]):self.stroke(p,np.column_stack([c,np.full(5,z)]),color(GOLD,140),1)
        self.stroke(p,way,color(VIOLET,55),9);self.stroke(p,way,VIOLET,2);top=path.scene.top
        for r in (43,60):self.ring(p,top,r,color(C,170),1.4)
        self.ring(p,top,60,TXT,2.2,t*1.8,t*1.8+1.4)
        for j in range(4):v=self.at(*way[int(((t*.2+j/4)%1)*(len(way)-1))]);halo(p,*v,10,ICE,180);dot(p,*v,2,TXT)
        v=self.at(*top);box(p,v[0]+34,v[1]-13,92,24,color('#071528',220),color(C,150),12);mid(p,v[0]+80,v[1]-1,self.a.goal.name[:6] if self.a.goal else '目标',12,TXT,True,w=88)
    def hud(self,p,t,word,tone):
        a=self.a
        box(p,X,Y,W,54,grad(0,Y,0,Y+54,color('#050c1c',225),color('#050c1c',0)),None,0);box(p,X,Y+H-46,W,46,grad(0,Y+H-46,0,Y+H,color('#050c1c',0),color('#050c1c',215)),None,0)
        halo(p,62,197,12,RED if a.linked else ICE,120+110*sin(t*4));dot(p,62,197,3.6,RED if a.linked else ICE)
        label(p,74,197,'LIVE    FRANKA FR3' if a.linked else 'SIMULATION    FR3',13,TXT,True,True)
        label(p,58,Y+H-20,'拖动旋转  ·  滚轮缩放',12,MUT);label(p,430,Y+H-20,'实测姿态  ·  杯子位置来自 01 + 03' if a.linked else '模拟机械臂和相机  ·  大脑与真机相同',12,MUT,w=262,align=Qt.AlignRight)
    # Right side
    def side(self,p,t):
        a=self.a;word,tone,power=self.mood();x=PX;c=x+PW/2
        box(p,x,Y,PW,H,grad(x,Y,x+PW,Y+H,'#0e2138','#081425','#111a37'),None,15)
        p.save();clip(p,x,Y,PW,H,15);halo(p,c,Y+92,170,self.hues(tone)[1],80)
        if self.u.effects:sparks(p,t,x,Y,PW,190,22)
        mind(p,c,Y+94,56,t,self.hues(tone),power if self.u.effects else 0.);p.restore()
        box(p,x,Y,PW,H,Qt.transparent,mix('#24425f',tone,.35),15)
        label(p,x+18,Y+24,'星澜',15,TXT,True)
        if a.crew:
            n=a.crew.agent.turn
            if n and a.crew.agent.active:label(p,x+PW-118,Y+24,f'第 {n} 次决定',12,MUT,w=100,align=Qt.AlignRight)
        mid(p,c,Y+184,word,19,tone,True,w=PW-20)
        g=a.crew.agent if a.crew else None;y=Y+208
        said=(g.wish or g.text) if g and g.goal and (g.active or a.phase in ('已完成','已停止')) else a.text if a.active else ''
        if said:
            rows=self.wrap(said,206,13,2)
            for r in rows:mid(p,c,y,r,13,'#cfe0f5',w=PW-16);y+=18
        else:mid(p,c,y,'说一个目标，我自己拆步骤' if self.a.online else '千问没上线，先说单步动作',13,MUT,w=PW-16);y+=18
        y+=4;line(p,x+18,y,x+PW-18,y,color('#5d86b5',70));y+=20
        if g and g.goal and said:self.checklist(p,t,x,y,g)
        elif a.active:self.progress(p,t,x,y)
        else:self.ideas(p,x,y)
    def wrap(self,text,width,size,most):
        from PyQt5.QtGui import QFontMetricsF
        m=QFontMetricsF(font(size));rows=[''];
        for ch in text:
            if m.width(rows[-1]+ch)>width and ch not in '，。、；：！？）':rows.append('')
            rows[-1]+=ch
        if len(rows)>most:rows=rows[:most];rows[-1]=rows[-1][:-1]+'…'
        return rows
    def checklist(self,p,t,x,y,g):
        goals=self.goals();n=sum(m for _,_,m,_ in goals);w=PW-36
        label(p,x+18,y,'目标',13,MUT,True);label(p,x+PW-98,y,f'{n} / {len(goals)}',14,MINT if n==len(goals) else TXT,True,True,80,Qt.AlignRight);y+=23
        hand=self.a.crew.tools.hand
        for name,_,met,where in goals[:4]:
            c=ink(name);now=hand and hand['name']==name and not met
            box(p,x+14,y-12,w+8,24,color(c,44 if now else 20),color(c,190) if now else None,8)
            if met:dot(p,x+27,y,7,MINT);icon(p,'check',x+27,y,'#04251a',10)
            else:
                p.setBrush(Qt.NoBrush);p.setPen(pen(color(c,120),1.6));p.drawEllipse(QPointF(x+27,y),6.4,6.4)
                p.setPen(pen(c,2));p.drawArc(QRectF(x+20.6,y-6.4,12.8,12.8),int(-t*200*16)%5760,90*16)
            label(p,x+42,y,short(name)+('杯' if name[:1] in INK else ''),13,c,True);label(p,x+78,y,'→  '+where,13,MUT if met else TXT,w=140);y+=28
        y+=4;label(p,x+18,y,'动作',13,MUT,True);label(p,x+PW-118,y,f'{len(g.trace)} 步',12,MUT,w=100,align=Qt.AlignRight);y+=23
        rows=g.trace[-max(1,int((Y+H-10-y)//22+1)):]
        for j,r in enumerate(rows):
            run=r[1] is None;c=TXT if run else MUT if r[1] else RED
            if j<len(rows)-1:line(p,x+27,y+6,x+27,y+16,color('#4d7aa8',140),1.2)
            if run:
                s=(t*.8)%1;box(p,x+14,y-11,w+8,22,grad(x+14+(w+90)*s-90,0,x+14+(w+90)*s,0,color(C,16),color(C,82),color(C,16)),color(C,130),8);halo(p,x+27,y,13,C,190)
            dot(p,x+27,y,3.4,C if run or r[1] else RED);label(p,x+42,y,doing(r[0])[:14],13,c,run,w=w-34);y+=22
    def progress(self,p,t,x,y):
        a=self.a;n,k=a.live.total,a.live.index;c=x+PW/2;s=k/max(1,n);r=46;y+=62
        p.setBrush(Qt.NoBrush);p.setPen(pen('#1d3853',7));p.drawEllipse(QPointF(c,y),r,r)
        p.setPen(QPen(QBrush(grad(c-r,y,c+r,y,VIOLET,ICE,C)),7,Qt.SolidLine,Qt.RoundCap));p.drawArc(QRectF(c-r,y-r,2*r,2*r),90*16,int(-5760*max(.02,s)))
        a1=pi/2-2*pi*max(.02,s);halo(p,c+r*cos(a1),y-r*sin(a1),16,C,220);mid(p,c,y-4 if n else y,f'{k} / {n}' if n else '…',19,TXT,True,True,90);n and mid(p,c,y+17,'步',12,MUT)
        mid(p,c,y+74,(a.live.text or a.phase if a.linked else a.live.text or a.phase.replace('真机','仿真'))[:14],14,TXT,True,w=PW-24)
    def ideas(self,p,x,y):
        a=self.a;label(p,x+18,y,'试试说',13,MUT,True);y+=16
        for j,s in enumerate(SAY):
            def go(s=s):
                if a.linked:a.u.input.setText(s);a.u.input.setFocus()
                else:a.say(s)
            hot=self.u.button('idea'+str(j),x+14,y,PW-28,38,go,'填到输入框，按回车执行' if a.linked else '马上在仿真里做一遍')
            box(p,x+14,y,PW-28,38,grad(x,y,x+PW,y,'#174a63' if hot else '#10273f','#2b3476' if hot else '#151f3d'),color(ICE,170 if hot else 60),10)
            dot(p,x+29,y+19,2.6,(C,ICE,VIOLET,MINT)[j]);label(p,x+40,y+19,s,12,TXT if hot else '#c4d6ec',w=PW-58);y+=45
    # Frame and lower part
    def chip(self,p,k,ic,x,y,txt,fn,on=False,w=52):
        hot=self.u.button('mission'+k,x,y,w,26,fn);box(p,x,y,w,26,color('#123a4d' if on or hot else '#0a182b',215),color(C,150 if on or hot else 50),13);mid(p,x+w/2,y+13,txt,12,C if on or hot else MUT,True,w=w)
    def key(self,p,k,ic,x,y,w,txt,fn,on=False,h=44,tip=''):
        hot=self.u.button('mission'+k,x,y,w,h,fn,tip or txt)
        box(p,x,y,w,h,grad(x,y,x,y+h,'#1f4d66' if hot else '#143f45' if on else '#142842','#12283f' if hot else '#0e2a33' if on else '#0c1930'),color(C if on else '#7fc4ff',190 if hot else 120 if on else 62),11)
        line(p,x+12,y+.8,x+w-12,y+.8,color('#d6f3ff',95 if hot else 36))
        from PyQt5.QtGui import QFontMetricsF
        tw=QFontMetricsF(font(14,True)).width(txt);s=x+w/2-(tw+(24 if ic else 0))/2
        if ic:icon(p,ic,s+8,y+h/2,C if hot or on else ICE,17)
        label(p,s+(24 if ic else 0),y+h/2,txt,14,TXT if not on else C,True,w=w)
    def header(self,p,t):
        a=self.a;u=self.u;word,tone,_=self.mood()
        label(p,50,138,'真机控制' if a.linked else '仿真预演',26,TXT,True)
        moving=a.live.busy and not a.live.paused;txt='机械臂运动中' if moving else '已暂停' if a.live.paused else '控制已开启' if a.linked else '模拟机械臂';c=(RED if a.linked else C) if moving else GOLD if a.live.paused else C if a.linked else ICE
        box(p,172,122,136,32,color(c,36),color(c,150),16)
        if moving:halo(p,189,138,16,c,130+100*sin(t*6))
        dot(p,189,138,4,c);label(p,201,138,txt,14,c,True,w=110)
        self.key(p,'Record','rec',498,120,112,'停止录制' if u.recorder.active else '录制',u.recorder.toggle,u.recorder.active,36)
        self.key(p,'Log','list',618,120,112,'任务记录',a.s.flow.show_history,h=36)
        if a.linked:self.key(p,'Manual','cross',738,120,218,'关闭真机控制',a.close,h=36)
        else:
            self.key(p,'Table','stack',738,120,104,'虚拟桌面',lambda:a.s.workspace(True),h=36,tip='不用千问的固定规划仿真')
            self.key(p,'Manual','setting',850,120,106,'手动调节',a.close,h=36,tip='回到手动预演')
    def meter(self,p,t):
        a=self.a;low,high=a.box;tcp=np.asarray(a.tcp(),float);y=702;now=time.monotonic();g=179.6
        if self.seen is None or now-self.seen[0]>.09:
            if self.seen is not None:self.rate.append(float(np.linalg.norm(tcp-self.seen[1])/max(.02,now-self.seen[0])))
            self.seen=(now,tcp)
        for j,(k,c) in enumerate(zip('XYZ',(C,ICE,VIOLET))):
            x=50+j*g*.94;w=160;s=float(np.clip((tcp[j]-low[j])/(high[j]-low[j]),0,1))
            box(p,x,y,w,52,color('#0a1a2f',215),'#1d3853',11);label(p,x+13,y+17,k,15,c,True,True);label(p,x+40,y+17,f'{tcp[j]:+.1f}',17,TXT,True,True,w=110,align=Qt.AlignRight)
            for i in range(21):line(p,x+13+i*6.7,y+(35 if i%5 else 32),x+13+i*6.7,y+40,color(c,120 if i/20<=s else 45),1.3)
            v=x+13+134*s;halo(p,v,y+38,12,c,200);line(p,v,y+30,v,y+44,TXT,2)
        x=50+3*g*.94;w=172;box(p,x,y,w,52,color('#0a1a2f',215),'#1d3853',11);mm=float(a.width);s=mm/80*27;cx=x+46
        for i in (-1,1):box(p,cx+i*(s+4)-4,y+13,8,26,grad(0,y+13,0,y+39,'#d8efff','#5e86ad'),None,3)
        line(p,cx-36,y+12,cx+36,y+12,'#7fa8cf',4);h=a.crew and a.crew.tools.hand
        if h:box(p,cx-s,y+18,2*s,19,color(ink(h['name']),230),None,4)
        label(p,x+88,y+17,'夹爪',12,MUT);label(p,x+88,y+36,f'{mm:.0f} mm',16,TXT,True,True)
        x+=w+10;w=956-10-x;box(p,x,y,w,52,color('#0a1a2f',215),'#1d3853',11);r=np.array(self.rate);top=max(60.,r.max());xs=np.linspace(x+84,x+w-10,len(r));ys=y+44-r/top*34
        label(p,x+13,y+17,'速度',12,MUT);label(p,x+13,y+36,f'{r[-3:].mean():.0f}',16,TXT,True,True);label(p,x+45,y+37,'mm/s',10,MUT)
        q=poly(np.r_[xs,xs[-1],xs[0]],np.r_[ys,y+45,y+45]);p.setPen(Qt.NoPen);p.setBrush(QBrush(grad(0,y+8,0,y+45,color(C,110),color(C,0))));p.drawPolygon(q)
        p.setBrush(Qt.NoBrush);p.setPen(pen(C,1.6));p.drawPolyline(poly(xs,ys));halo(p,xs[-1],ys[-1],10,C,210)
    def foot(self,p,t):
        a=self.a;word,tone,power=self.mood();path=a.path
        title=a.progress().replace('真机','仿真') if not a.linked else a.progress()
        if a.phase in ('待命','') and not a.active:title='说一个目标，星澜自己拆步骤、动手、核对' if a.online else a.info
        title=doing(title);rows=self.wrap(title.replace('\n',' '),640,16,1);label(p,52,655,rows[0],16,tone if a.active or a.phase!='待命' else TXT,True,w=680)
        goals=self.goals();v=1. if a.phase in ('已完成','核对结果') else max(0,a.live.index-1)/max(1,a.live.total) if a.phase=='真机执行' else 0.
        if a.phase=='自主执行' and goals:v=(sum(m for _,_,m,_ in goals)+(.5 if a.crew.tools.hand else 0.))/len(goals)
        self.bar+=(min(1.,v)-self.bar)*(.12 if self.u.effects else 1.);s=self.bar
        took=time.monotonic()-a.begin if a.active and a.begin else 0.
        label(p,700,655,(f'{took:.0f} 秒      ' if took else '')+f'{s:.0%}' if a.active or s>.01 else '01  +  03   /   双视角' if a.linked else '01  +  03   /   模拟相机',14,ICE,True,True,246,Qt.AlignRight)
        box(p,52,678,894,7,'#132a44',None,3.5)
        if s>.004:
            e=894*s;box(p,52,678,e,7,grad(52,0,52+e,0,VIOLET,'#58a8ff',C),None,3.5)
            if a.active and self.u.effects:
                q=52+(e+160)*((t*.45)%1)-160;p.save();clip(p,52,678,e,7,3.5);box(p,q,678,160,7,grad(q,0,q+160,0,color('#ffffff',0),color('#ffffff',190),color('#ffffff',0)),None,0);p.restore()
            halo(p,52+e,681.5,19,C,200);dot(p,52+e,681.5,4.4,TXT)
        self.meter(p,t);self.keys(p,t)
        label(p,52,836,'做到一半可以改口，也可以说“然后再……”' if a.active else '自动限速 15–40 mm/s，接近物体时放慢' if a.linked else '和真机用同一套判断。先在这里排练，再上真机',13,MUT,w=560)
        label(p,626,836,'Esc 立即停止' if a.linked else 'Esc 停止仿真',14,RED if a.linked else ICE,True,w=320,align=Qt.AlignRight)
    def main(self,p,t):
        """The two big ones: go on or pause, and stop."""
        a=self.a;run=a.phase in ('真机执行','自主执行');y=770;h=46
        hot=self.u.button('missionStart',50,y,176,h,a.toggle,'空格以外都可以直接说');s=(t*.35)%1.6
        box(p,50,y,176,h,grad(50,y,226,y+h,'#8bffe4' if hot else '#4ff0d2','#5cb8ff','#8d8bff'),None,12)
        if self.u.effects:p.save();clip(p,50,y,176,h,12);q=50+176*s*1.3-90;box(p,q,y,80,h,grad(q,0,q+80,0,color('#ffffff',0),color('#ffffff',90),color('#ffffff',0)),None,0);p.restore()
        txt='继续' if run and a.live.paused else '暂停' if run else '正在规划' if a.active else '新目标';icon(p,'play' if txt=='继续' else 'pause' if run else 'plus',103,y+h/2,'#042033',19);label(p,120,y+h/2,txt,17,'#042033',True)
        hot=self.u.button('missionStop',236,y,140,h,lambda:a.transport('stop'),'立即停止机械臂' if a.linked else '停止仿真')
        if a.active:halo(p,306,y+h/2,84,RED,60+45*sin(t*5))
        box(p,236,y,140,h,grad(236,y,376,y+h,'#ff9aa5' if hot else '#ff5f77','#ff9a62'),None,12);icon(p,'stop',280,y+h/2,'#2b0710',16);label(p,297,y+h/2,'停止',17,'#2b0710',True)
    def keys(self,p,t):
        a=self.a;y=771;self.main(p,t)
        if a.linked:
            for k,ic,x,w,txt,op in (('Open','open',386,96,'张开','open'),('Close','shut',490,96,'合拢','close'),('Home','home',594,96,'回家','home')):
                self.key(p,k,ic,x,y,w,txt,lambda op=op:a.then(lambda:a.perform((op,))))
            self.key(p,'Place','down',698,y,96,'放下',lambda:a.then(lambda:a.perform(('place',))),a.held_z is not None)
            self.key(p,'Audit','reset',802,y,144,'标定诊断',a.show_audit)
        else:
            self.key(p,'New','dice',386,y,108,'换个摆法',lambda:a.transport('reset'))
            self.key(p,'Pile','stack',500,y,78,'摞着' if a.mode=='散开' else '散开',lambda:a.then(lambda:a.lay('摞着' if a.mode=='散开' else '散开')),tip='换成另一种开局')
            self.key(p,'Real','eye',584,y,108,'真实画面',a.real_scene,a.scene is not None or a.glance is not None,tip='照真实照片里杯子的位置摆。开着相机时用实时画面')
            self.key(p,'Faults','bolt',698,y,126,'故意夹空  开' if a.faults else '故意夹空  关',a.toggle_faults,a.faults,tip='四次里有一次夹不住，看她怎么补救')
            self.key(p,'Speed','speed',830,y,116,'真机速度' if a.arm.real else f'速度  {a.arm.rate:g} ×',a.next_speed)
    def paint(self,p,t):
        a=self.a;u=self.u
        if a.linked and a.audit_visible:
            from audit_view import draw_audit
            draw_audit(a.space,p,a);return
        if not u.effects:t=0.
        surface(p,28,104,944,762,t,self.mood()[1]);self.header(p,t);self.stage(p,t);self.side(p,t);self.foot(p,t)
