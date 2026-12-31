"""Cameras that were moved. Made-up depth pictures of the arm, the table and three cups, seen from invented places."""
import base64,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import numpy as np
import camera_pose as cp,camera_watch as cw
from dual_view import Review,SERIALS
from vision_intent import intent

REST=[-.2302,-.3541,.1189,-2.0112,-.0021,1.6872,.6827];LEANING=[-.429,-.485,.197,-2.445,-.082,2.490,.191];TABLE=np.array([.043,.0233,70.])
CUPS={'红':(415,-52),'绿':(645,-20),'蓝':(490,190)};INK={'红':(180,30,25),'绿':(60,140,60),'蓝':(5,95,150)}
grid,cp.GRID=cp.GRID,.0024;DENSE=cp.Shape();cp.GRID=grid
CAL=Review().cal;K={i:cw.intrinsics(CAL[SERIALS[i]]) for i in (0,2)};HOME={i:cw.pose(CAL[SERIALS[i]]) for i in (0,2)}

def look(eye,to,roll=0.):
    f=np.subtract(to,eye).astype(float);f/=np.linalg.norm(f);r=np.cross(f,[0,0,1.]);r/=np.linalg.norm(r);T=np.eye(4)
    T[:3,:3]=np.stack([r,np.cross(f,r),f],1)@cp.rot(np.array([0,0,roll]));T[:3,3]=eye;return T
def picture(i,T,q,cups=CUPS,seed=0,arm=True):
    rng=np.random.default_rng(seed);fx,fy,cx,cy=K[i];o=T[:3,3];r=np.stack(((cp.X-cx)/fx,(cp.Y-cy)/fy,np.ones_like(cp.X)),-1)@T[:3,:3].T
    z=np.zeros((120,160));rgb=np.full((120,160,3),(60,110,60),float)
    t=(TABLE[2]+TABLE[:2]@o[:2]-o[2])/(r[...,2]-r[...,:2]@TABLE[:2]);h=o+t[...,None]*r;ok=(t>0)&(h[...,0]>25)&(h[...,0]<865)&(abs(h[...,1])<700);z[ok]=t[ok]
    t=(-650-o[0])/r[...,0];w=(t>0)&(z==0)&(t<4000);z[w]=t[w];rgb[w]=(30,90,60)                 # curtain behind the arm
    def put(p,col):
        c=(p-o)@T[:3,:3];c=c[c[:,2]>100];a=np.rint((c[:,0]/c[:,2]*fx+cx-2)/4).astype(int);b=np.rint((c[:,1]/c[:,2]*fy+cy-2)/4).astype(int)
        v=(a>=0)&(a<160)&(b>=0)&(b<120);m=np.full((120,160),np.inf);np.minimum.at(m,(b[v],a[v]),c[v,2]);u=m<np.where(z>0,z,1e9);z[u]=m[u];rgb[u]=col
    if arm:put(DENSE.at(np.array(q))[0],(225,225,230))
    for name,(x,y) in cups.items():
        a=rng.random(9000)*2*np.pi;hh=rng.random(9000)*80;s=33-hh*.1;low=TABLE@[x,y,1.];top=24*np.sqrt(rng.random(3000))
        put(np.vstack([np.stack([x+s*np.cos(a),y+s*np.sin(a),low+hh],1),np.stack([x+top*np.cos(a[:3000]),y+top*np.sin(a[:3000]),np.full(3000,low+80)],1)]),INK[name])
    put(rng.random((6000,3))*[180,180,400]+[1000,100,0],(90,90,95))                                # somebody's things beside the table
    z=z*(1+rng.normal(0,.004))+rng.normal(0,1,z.shape)*(1.2+z/700);z[(rng.random(z.shape)<.02)|(z<170)]=0
    return z,rgb
def shots(T,q=REST,**k):
    out=[]
    for i in (0,2):z,rgb=picture(i,T[i],q,seed=i,**k);out.append(cp.Shot(i,z,K[i],np.array(q),rgb))
    return out
def moved(T,by,aim=(450,0,190)):
    eye=T[:3,3]+by;return look(eye,np.array(aim,float))

class Solving(unittest.TestCase):
    def near(self,r,T,mm=15):
        for i in T:self.assertLess(cp.shift(T[i],r.T[i]).max(),mm,i)
        self.assertLess(max(r.error.values()),cp.ENOUGH+3)
    def test_both_cameras_somewhere_else(self):
        T={0:moved(HOME[0],[-150,220,60]),2:moved(HOME[2],[180,140,120])};self.near(cp.solve(shots(T),HOME),T)
    def test_without_any_earlier_place(self):
        T={0:moved(HOME[0],[60,-120,40]),2:moved(HOME[2],[-90,60,30])};self.near(cp.solve(shots(T,LEANING)),T)
    def test_arm_out_of_sight_of_one_camera(self):
        """Then the cups both see tie it to the other one."""
        T={0:moved(HOME[0],[0,100,0]),2:look([600,560,420],[560,60,95])};s=shots(T);s[1].model=None
        r=cp.solve(s,HOME);self.assertLess(cp.fits(s[1],r.T[2])[1],260);self.near(r,T)
    def test_nothing_to_go_by_is_said(self):
        T=dict(HOME)
        for k in (dict(arm=False),dict(arm=False,cups={})):
            with self.assertRaises(cp.Unknown):cp.solve(shots(T,**k),None)
    def test_saved_place_is_believed_only_while_it_fits(self):
        T={0:HOME[0],2:HOME[2]};s=shots(T);self.assertEqual(cw.judge(s,T),{0:'ok',2:'ok'})
        for i in (0,2):
            for by in ([60,0,0],[0,60,0],[0,0,40]):
                off=dict(T);off[i]=T[i].copy();off[i][:3,3]+=by
                self.assertIn('moved',cw.judge(s,off).values(),(i,by))

class Watching(unittest.TestCase):
    def setUp(self):
        self.clock=100.;self.file=Path(tempfile.mkdtemp())/'camera_pose.json';self.new()
        p=unittest.mock.patch('camera_watch.time',NS(monotonic=lambda:self.clock,strftime=time.strftime));p.start();self.addCleanup(p.stop)
    def new(self):
        self.sent=[];m=NS(proc=NS(write=self.sent.append),stopping=False,shared=False,checks={});self.u=NS(proc=1,raw=dict(q=1),q=list(REST),ts={'J':0.},fresh=lambda k:True,log=Mock(),
            fr3=NS(last=None),real=NS(sensor=NS(hand=None)),field=NS(opened=True,active=False))
        self.sight=NS(m=m,u=self.u,review=Review(),say=Mock(),space=NS(enabled=False,world=Mock(),memory=Mock()));self.e=cw.Eyes(self.sight,self.file,thread=False);self.told=[];self.e.on_change=self.told.append
    def run_for(self,T,seconds,q=REST,**k):
        self.u.q=list(q);s=shots(T,q,**k) if T else []
        for n in range(int(seconds/.1)):
            self.clock+=.1;self.u.ts['J']=self.clock
            if n%4==0:
                for v in s:
                    raw=np.rint(v.z).astype('<u2').tobytes()+v.rgb.astype('u1').tobytes()
                    self.e.packet(v.camera,dict(serial=SERIALS[v.camera],K=v.K.tolist(),stamp=int(self.clock*1000),pixels=base64.b64encode(raw).decode()))
            for i in (0,2):self.sight.m.checks[i]=self.e.word(i,'场景变化')
            self.e.tick(self.clock)
    def places(self):return self.e.believed()
    def test_moved_camera_is_found_again_and_remembered(self):
        T={0:moved(HOME[0],[-100,150,30]),2:HOME[2]};self.assertEqual(self.e.word(0,'参考差 3 mm'),'正在对位');self.run_for(T,5)
        self.assertTrue(self.e.ready,self.e.why);self.assertLess(cp.shift(T[0],self.places()[0]).max(),15);self.assertIn(b'P',self.sent)
        self.assertTrue(self.sight.m.checks[0].startswith('参考差'));self.assertIn('01 挪过位置',self.sight.say.call_args[0][0]);self.assertEqual(self.told,[True,False])
        old=self.places();self.new();np.testing.assert_allclose(self.places()[0],old[0],atol=1e-6)            # next start
        self.assertFalse(self.e.ready);self.run_for(T,3);self.assertTrue(self.e.ready);self.sight.say.assert_not_called()
    def test_bumped_in_the_middle(self):
        T=dict(HOME);self.run_for(T,4);self.assertTrue(self.e.ready);self.u.field.active=True
        T[2]=moved(HOME[2],[120,60,0]);self.run_for(T,5);self.assertTrue(self.e.ready);self.assertEqual(self.told[-2:],[True,False]);self.assertLess(cp.shift(T[2],self.places()[2]).max(),15)
    def test_nothing_while_the_arm_moves(self):
        for k in range(4):self.run_for(HOME,1.2,np.array(REST)+k*.05)
        self.assertFalse(self.e.ready);self.assertIsNone(self.e.job)
    def test_says_what_is_missing_and_goes_on_trying(self):
        T={0:moved(HOME[0],[-100,150,30]),2:HOME[2]};self.run_for(T,8,arm=False,cups={})
        self.assertFalse(self.e.ready);self.assertTrue(self.e.lost);self.assertEqual(self.sight.m.checks[0],'场景变化');self.assertIn('杯子',self.sight.say.call_args[0][0])
        self.run_for(T,7);self.assertTrue(self.e.ready,self.e.why)
    def test_without_the_arm_the_first_day_counts(self):
        self.u.proc=None;self.assertEqual(self.e.word(0,'参考差 3 mm'),'参考差 3 mm');self.assertEqual(self.e.word(1,'腕部局部 2 mm'),'腕部局部 2 mm')
    def test_broken_file_is_ignored(self):
        self.file.write_text('{"cameras":{}}');self.new();self.assertFalse(self.e.custom)
    def test_words(self):
        for t in ('重新标定相机','相机挪了','摄像头换位置了','校准一下相机','星澜，摄像头被人碰了','重新对一下机位','相机移动过'):self.assertEqual(intent(t),('space_fix',''),t)
        for t in ('检查标定','相机标定状态','打开相机','把红色杯子挪到右边','关闭摄像头','杯子移动了吗'):self.assertNotEqual((intent(t) or ('',''))[0],'space_fix',t)

if __name__=='__main__':unittest.main()
