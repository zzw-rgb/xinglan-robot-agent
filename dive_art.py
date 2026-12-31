"""Live QwenDive workspace. Drawn locally, without video loops."""
from art import *
from qwen import EDGE
LILAC='#b59dff'
def poly(x,y):
    a=QPolygonF(len(x))

    ptr=a.data();ptr.setsize(len(x)*16)
    arr=np.frombuffer(ptr,dtype=np.float64).reshape(-1,2)
    arr[:,0]=x;arr[:,1]=y
    return a
A=np.linspace(0,2*pi,241)
rng=np.random.default_rng(68)
stars=rng.uniform([-475,-290,0],[475,290,6.28],(420,3))
def core(p,t,level,busy,idx):
    p.save();p.translate(500,376)
    p.setCompositionMode(QPainter.CompositionMode_Plus)
    aqua,blue,lilac=[('#37ebff','#427aff','#ac69ff'),('#50fff1','#318afc','#3372ff'),('#ffc485','#ff5b74','#ba56ff'),('#92d9ff','#5d78ee','#84ffe2')][idx]
    halo(p,0,0,319,blue,41);halo(p,-74,0,171,aqua,45);halo(p,82,-30,213,lilac,48)
    for i in range(5):
        s=stars[i::5];p.setPen(pen(color(blue if i%2 else aqua,42+20*sin(t+i)),.9+i*.21))
        p.drawPoints(poly(s[:,0]+np.sin(s[:,2]+t*.14)*10,s[:,1]+np.cos(s[:,2]+t*.22)*18))
    p.rotate(-13+5*sin(t*.27))
    for j in range(3):
        a=A+t*(.18+j*.09);r=257+j*18
        x,y=np.cos(a)*r,np.sin(a)*(68+j*13)
        p.setPen(pen(color([aqua,blue,lilac][j],66),.85));p.drawPolyline(poly(x,y))
        for i in (0,120):
            for z in range(6):
                k=i+z*4;p.setPen(pen(color([aqua,blue,lilac][j],24+z*33),1.4))
                p.drawPolyline(poly(x[k:k+5],y[k:k+5]))
            k=i+24;halo(p,x[k],y[k],15,[aqua,blue,lilac][j],152);dot(p,x[k],y[k],2.2,'#c4faff')
    # A three-dimensional shell of luminous, phase-shifted threads
    p.setBrush(Qt.NoBrush)
    strength=.4*busy+level
    p.scale(1+.048*strength,1+.048*strength)
    for j in range(2):
        p.save();p.rotate(j*115+t*4)
        g=grad(-140,0,155,0,color(aqua,100),color(blue,55),color(lilac,91))
        p.setPen(QPen(QBrush(g),.82))
        for i in range(56):
            b=i/55;phi=pi*2*b
            az=A+.17*np.sin(3*A+phi+t*.62)
            r=126+(25+12*strength)*np.sin(3*A+phi*.85+t*.87+j*2)+15*np.sin(2*A-phi-t*.42)+12*np.cos(5*A+t*.64+phi)
            x=r*np.cos(az);y=r*np.sin(az)
            y=y*(.75+.25*cos(phi+t*.35))+30*sin(phi+t*.6)*np.cos(A+j)
            p.drawPolyline(poly(x,y))
        p.restore()
    for k in range(3):
        r=183+10*k
        a=A+t*(.06+.04*k)*(-1)**k
        x=np.cos(a)*r;y=np.sin(a)*r
        p.setPen(pen(color([aqua,lilac,blue][k],(86,56,110)[k]),(1.6,.8,1.1)[k]))
        p.drawPoints(poly(x,y))
        for i in (15,108,202):
            p.drawPolyline(poly(x[i:i+15],y[i:i+15]))
            dot(p,x[i],y[i],2,color(aqua,170))
    for j in range(2):
        a=A+t*(.27+j*.15);r=59+8*np.cos(5*a+t+2*j)
        p.setPen(pen(color([aqua,lilac][j],135),1));p.drawPolyline(poly(r*np.cos(a),r*np.sin(a)))
    halo(p,0,0,92,blue,120);halo(p,0,0,47,aqua,90+80*level)
    p.restore()
    for i in range(-6,7):
        a=(1-abs(i)/7)*(10+13*(1+sin(t*(3+busy*4)+i*1.13))*(.35+strength))
        line(p,500+i*6,376-a,500+i*6,376+a,'#d2fffe',3.2)
def dashboard(ui,p,t):
    d=ui.probe.data;ok=d.get('vlm');gw=d.get('gateway')
    t=t if ui.effects else 0
    p.save();clip(p,28,104,944,564,17)
    box(p,28,104,944,564,grad(28,160,928,579,'#0b1b30','#081325','#10162b'),LINE,17)
    halo(p,466,370,335,'#1676df',83)
    halo(p,684,440,245,'#7146f2',68)
    for z in range(84):
        xx=262+(z*211)%491
        yy=129+(z*157)%428
        dot(p,xx,yy,1.3 if z%7==0 else .75,color(BLUE,90+55*sin(t*1.7+z)))
    for j in range(26):
        y=520+j*j*.53
        line(p,28,y,972,y,color('#315086',min(80,10+j*2)))
    for i in range(-28,29):
        line(p,500+i*13,520,500+i*49,688,color('#305589',45))
    core(p,t,ui.level,'推理' in ui.voiceStatus,list(ui.personas).index(ui.person))
    ui.button('core',330,208,340,331,ui.toggleVoice,'点击切换语音，开始前会请求确认')
    label(p,56,149,'QwenDive',32,TXT,True)
    label(p,229,151,'千跃',19,C,True)
    label(p,58,184,'QWEN4  /  35B-A3B  ·  FP8',14,'#a4bddf',True,True)
    hot=ui.button('missionHome',58,212,178,41,ui.real.show,'打开真机反馈工作台，不自动连接设备')
    box(p,58,212,178,41,'#175260' if hot else '#102f43','#33868b',10)
    icon(p,'cube',79,232,C,18);label(p,98,232,'真机反馈',15,C,True);icon(p,'right',217,232,C,14)
    from speech_brief import model_status
    sam={'ready':'已就绪','loading':'预热中','error':'加载失败','busy':'显存忙'}.get(ui.multi.heat,'待机')
    for x,name,state in [(625,'语音合成',model_status()),(777,'SAM3',sam)]:
        hue=C if state=='已就绪' else '#ffbe7c' if state in ('加载失败','显存忙') else MUT
        dot(p,x+9,191,3,hue);label(p,x+20,191,name+'  '+state,13,hue,True,False,136)
    action='检查模型' if ok else '启动模型'
    hot=ui.button('modelStart',625,128,140,40,ui.startModel,'连接 03 并启动千跃，重复点击仅查看状态')
    box(p,625,128,140,40,'#205257' if hot else '#113b42','#347679',10)
    icon(p,'plug',650,148,C,18);label(p,669,148,action,15,C,True)
    hot=ui.button('desktop',777,128,166,40,ui.desktopClient,'打开原版 Windows 桌面助手，默认托盘待机')
    box(p,777,128,166,40,'#22415c' if hot else '#15243b','#395073',10)
    icon(p,'swap',800,148,LILAC,18);label(p,818,148,'千跃桌面助手',15,TXT,True);icon(p,'right',925,148,LILAC,15)
    for j,(name,value,c) in enumerate([('语音识别','SenseVoice' if EDGE.is_file() else '未安装',C if EDGE.is_file() else DIM),
           ('视觉输入','已附图' if ui.attached else 'D435i  待附图' if ui.multi.get(0,'C') is not None else '未开启',C if ui.multi.get(0,'C') is not None else MUT),
           ('首字延迟',str(ui.latency)+' ms' if ui.latency else '—  ms',BLUE),
           ('识别耗时',str(ui.asr)+' ms' if ui.asr else '—  ms',LILAC)]):
        x=58 if j<2 else 801;y=303+j%2*95
        icon(p,['mic','eye','activity','wave'][j],x+7,y,c,16)
        label(p,x+23,y,name,14,MUT)
        label(p,x,y+29,value,17,c,True)
    done=d.get('got',0)/max(1,d.get('total',1))
    st=d.get('stage','正在连接 03')
    cap=C if ok else '#ffd294' if gw else MUT
    label(p,58,611,st,16,cap,True)
    if d.get('total'):
        label(p,194,611,f"{d['got']/1e9:.2f} / {d['total']/1e9:.2f} GB    ·    {d['count']} / 33  分片",14,MUT)
        if d.get('held'):label(p,535,611,'GPU 06 / 07  ·  临时占位',13,'#eebd88')
        label(p,706,611,'gpu-server    /    '+f'{done*100:.1f}%',15,TXT,True,True,236,Qt.AlignRight)
    box(p,58,636,884,5,'#1b2e47',None,2)
    if done>0:
        w=max(4,884*done);box(p,58,636,w,5,grad(58,636,58+w,636,LILAC,BLUE,C),None,2)
        halo(p,58+w,638,12,C,139)
    p.restore()
    for i,c in enumerate([C,LILAC]):
        x=28+i*480;row=next((r for r in d.get('cards',[]) if r[0]==6+i),None)
        surface(p,x,685,464,181,t,c)
        label(p,x+25,720,'GPU  0'+str(6+i),20,c,True,True)
        label(p,x+128,720,'RTX 5880 Ada',14,MUT,True,True)
        if not row:
            label(p,x+25,797,'等待 03 遥测',15,MUT);continue
        _,used,total,util,temp,power=row
        label(p,x+261,720,f'{temp:.0f} °C    {power:.0f} W',15,TXT,True,True,178,Qt.AlignRight)
        label(p,x+25,765,'显存',14,MUT)
        label(p,x+72,765,f'{used/1024:.1f} / {total/1024:.1f} GB',16,TXT,True,True)
        label(p,x+281,765,f'利用率   {util:.0f}%',14,MUT,True,False,158,Qt.AlignRight)
        box(p,x+25,786,414,5,'#233549',None,2)
        box(p,x+25,786,max(2,min(414,414*used/total)),5,grad(x+25,786,x+440,786,'#326697',c),None,2)
        values=ui.probe.traces[6+i]
        for j in range(60):
            u=x+26+6.96*j;v=values[j+len(values)-60] if j>=60-len(values) else None
            line(p,u,842,u,838-(v or 0)*.32,c if v!=None else '#243a51',3)
        if len(values)>1:
            midx=(t%4)/4*412;halo(p,x+25+midx,840,12,c,58)
