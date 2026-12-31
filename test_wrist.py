"""The last look from camera 02: real saved pictures, invented tables, the control page. Nothing here reaches a robot."""
import json,unittest
import numpy as np
from art import BASE
from camera_pose import rot
from fake_table import Arm,DOWN,Eyes,Table,lens
from tools import TIP
from wrist import ABOVE,Wrist,mount,ring
import test_agent_loop as loop
from test_agent_loop import B,G,HOLD,OPEN,R,World,goal,step,to
import test_field_agent as page

REAL=BASE/'verification/3.4.1'

class Sums(unittest.TestCase):
    def test_there_and_back(self):
        w=Wrist();E=DOWN@rot(np.radians([3,-4,10]));tcp=np.array([460.,30,320]);p=np.random.default_rng(1).uniform([380,-40,90],[520,90,180],(50,3))
        cam=((p-tcp)@E-w.T[:3,3])@w.T[:3,:3];got=w.base(cam,E,tcp);lean=E[:,2]*(TIP/-E[2,2])
        np.testing.assert_allclose(got,p-[lean[0],lean[1],0],atol=1e-6)
    def test_ring_with_holes_and_strays(self):
        g=np.random.default_rng(2);a=g.uniform(0,2*np.pi,400);q=23*np.sqrt(g.random(400));p=np.c_[q*np.cos(a)+7,q*np.sin(a)-4]
        p=np.vstack([p[~((p[:,0]>12)&(p[:,1]>-9))],[[60,60],[-50,3]]]);c,r=ring(p)
        self.assertLess(np.linalg.norm(c-[7,-4]),2.5);self.assertAlmostEqual(r,23,delta=2.5)
    def test_too_little_is_no_answer(self):
        self.assertIsNone(Wrist.spot(np.zeros((20,3))));self.assertIsNone(Wrist.spot(np.random.default_rng(0).uniform(-60,60,(300,3))*[1,1,0]))
    @unittest.skipUnless((REAL/'frame1-cam02.npz').exists(),'saved pictures are not on this machine')
    def test_real_picture_of_the_red_cup(self):
        s=json.loads((REAL/'samples.json').read_text(encoding='utf8'));E=np.array(s['feedback'][0]['O_T_EE']).reshape(4,4).T;got=[]
        for f in (1,2,3):
            z=np.load(REAL/f'frame{f}-cam02.npz');K=s['frames'][f-1]['views']['02']['K'];d=z['depth_z16'].astype(float);r,g,b=np.moveaxis(z['rgb'].astype(float),-1,0)
            m=(r>1.6*g)&(r>1.3*b)&(d>120)&(d<900);m[:300]=False;m[:,:290]=m[:,420:]=False;y,x=np.where(m);near=d[y,x]<np.percentile(d[y,x],3)+130;y,x=y[near],x[near]
            t=np.linspace(0,len(x)-1,420).astype(int);y,x=y[t],x[t];k=d[y,x]
            got.append(Wrist.spot(Wrist().base(np.c_[(x-K[2])*k/K[0],(y-K[3])*k/K[1],k],E[:3,:3],E[:3,3]*1000)))
        got=np.array(got);self.assertLess(np.ptp(got,axis=0).max(),4)
        self.assertLess(np.linalg.norm(got.mean(0)[:2]-[418.8,-50]),8)          # where 01 and 03 have it, on average
        self.assertTrue(178<got.mean(0)[2]<190,got)                              # a 73 mm cup on the touched table at 110

class Corrects(unittest.TestCase):
    def world(self,off,cups=None):
        w=World(cups or {R:(420,-50),G:(600,-20),B:(490,150)});off=np.array(off,float);w.w.lag={i:v+off for i,v in w.w.lag.items()};w.see();w.t.begin();w.t.near=True;return w
    def look(self,w,name):
        a=to(name);steps=w.t.look_down(a,w.t.plan(a))
        for s in steps:w.w.run(s)
        if not steps:return
        w.t.moved(w.w.tip,w.w.now);w.t.stare(name,w.w.now);eyes=Eyes(w.w,w.t,lag=.2)
        for _ in range(40):w.w.now+=.05;eyes.tick()
        return w.t.looked()
    def test_everything_moves_together(self):
        w=self.world([12,-9,-13]);t=w.t;b=t.board;before={n:v.pos.copy() for n,v in b.things.items()};plates=b.plates.copy() if b.plates is not None else None
        b.plates=np.array([[.04,.02,80.],[.04,.02,90.]]);b.boxes=np.array([[[300.,0,90],[320,10,140]]]);table=b.table((500,0));start={n:v.copy() for n,v in t.start.items()}
        self.assertTrue(self.look(w,R));d=t.fixes[-1][1];self.assertLess(np.linalg.norm(d-[-12,9,13]),6)
        self.assertLess(np.linalg.norm(b.things[R].xy-w.w.cups[R][:2]),3)
        for n in (G,B):np.testing.assert_allclose(b.things[n].pos,before[n]+d,atol=1.5)
        for n in start:np.testing.assert_allclose(t.start[n],start[n]+d[:2])
        self.assertAlmostEqual(b.table((500+d[0],d[1])),table+d[2],places=6);np.testing.assert_allclose(b.boxes[0,0],[300,0,90]+d)
        w.w.tip=np.array([600.,-200,350]);w.t.moved(w.w.tip,w.w.now);w.w.now+=2;t.path.clear();w.see(12);self.assertLess(np.linalg.norm(b.things[G].xy-w.w.cups[G][:2]),4)      # and stays so
    def test_a_confirmed_place_is_not_looked_at_again(self):
        w=self.world([12,0,-13]);self.assertTrue(self.look(w,R));self.assertEqual(w.t.look_down(to(R),w.t.plan(to(R))),[])
        self.assertTrue(self.look(w,G));self.assertLess(np.linalg.norm(w.t.fixes[-1][1]),4);self.assertIsNone(self.look(w,B))
    def test_nonsense_is_not_believed(self):
        w=self.world([0,0,0]);t=w.t;p=t.board.things[R].pos.copy()
        for d in ([38,10,0],[0,0,-20],[0,0,40]):
            t.stare(R,0.);t.peek['rows']=[p+d,p+d];self.assertTrue(t.looked());self.assertFalse(t.fixes[-1][2]);np.testing.assert_array_equal(t.board.things[R].pos,p)
        t.stare(R,5.);t.closer(5.05,[('红',p)]);t.closer(5.3,[('绿',p),('红',p+[90,0,0])]);self.assertEqual(t.peek['rows'],[])     # too early, wrong colour, another one
        t.peek['rows']=[p,p+[9,0,0]];self.assertFalse(t.looked())
    def test_goes_on_without_an_answer(self):
        w=self.world([4,0,0]);w.eyes.wrist=False;notes=[];w.a.note=notes.append;w.brain.replies=[goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN)];w.run('红的放到绿的上面')
        self.assertEqual(w.w.on(R),G);self.assertTrue(any('没看清' in n for n in notes));self.assertEqual(w.t.blank,1);self.assertEqual(w.w.hits,[])
    def test_whole_task_with_bad_cameras(self):
        hits=[]
        for near in (False,True):
            n=0
            for h in range(8):
                w=self.world([15*np.cos(h*.785),15*np.sin(h*.785),-12]);w.t.near=near
                w.brain.replies=[goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN)]+[step()]*20
                try:w.run('红的放到绿的上面')
                except AssertionError:pass
                n+=bool(w.w.hits or w.w.falls or w.w.on(R)!=G)
            hits.append(n)
        self.assertGreater(hits[0],1);self.assertEqual(hits[1],0)

class Page(page.Crewed):
    """The control page asks camera 02 only while the hand stands above something."""
    def close(self):
        T=mount();objects=[dict(score=.9,box=b,cloud=np.rint(v).astype(int).tolist(),colors=[float(c==x) for x in '红蓝绿'],valid=40) for c,v,b in lens(self.table)]
        return dict(stage='result',epoch=self.sight.epoch,camera=1,age_ms=60,stamp=self.clock*1000,objects=objects)
    def tick(self):
        super().tick();c=self.a.crew
        if c and c.peeking:self.a.crew.close_up(self.close(),self.clock)
    def test_asks_corrects_and_lets_go(self):
        self.sight.m.errors=set();self.sight.request='plastic cup';self.table.lag={i:v+[13,-6,-12] for i,v in self.table.lag.items()};sent=[];self.sight.send=lambda p,extra=():sent.append(extra)
        self.u.raw['O_T_EE'][:12]=[1,0,0,0,0,-1,0,0,0,0,-1,0]
        self.plan(goal((R,G,None),say='红色放到绿色上'),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(self.idle)
        self.assertEqual(self.table.on(R),G);self.assertEqual((self.table.hits,self.table.falls,self.table.crushed),([],[],[]))
        self.assertEqual(sent[-2:],[(1,),()]);self.assertFalse(self.a.crew.asking)
        name,d,used=self.a.crew.tools.fixes[0];self.assertEqual((name,used),(R,True));self.assertLess(np.linalg.norm(d-[-13,6,12]),6)
    def test_line_to_the_detector_and_the_way_back(self):
        from vision_ui import Sight
        w=[];m=page.NS(proc=page.NS(write=w.append));Sight.send(page.NS(i=0,epoch=3,channels=(0,2),m=m),'plastic cup',(1,));self.assertEqual(json.loads(w[0][1:]),[0,3,'plastic cup',[0,2,1]])
        got=[];crew=page.NS(epoch=3,peeking=True,close_up=lambda d,now:got.append(d['camera']))
        s=page.NS(stage='result',i=0,epoch=3,channels=(0,2),u=page.NS(field=page.NS(crew=crew)),selector=None,review=None);d=dict(epoch=3,stage='result',camera=1,age_ms=100)
        Sight.receive(s,0,d);self.assertEqual(got,[1]);crew.peeking=False;Sight.receive(s,0,d);self.assertEqual(got,[1])
    def test_cut_off_by_the_edge_does_not_count(self):
        c=self.a.crew;c.tools.peek=dict(name=R,since=0.,rows=[],round=True);d=self.close()
        for o in d['objects']:o['box']=[0,100,80,80]
        c.close_up(d,self.clock);self.assertEqual(c.tools.peek['rows'],[]);c.tools.peek=None
for n in dir(page.Crewed):
    if n.startswith('test_') and n not in Page.__dict__:setattr(Page,n,None)

if __name__=='__main__':unittest.main()
