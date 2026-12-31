"""星澜's loop on an invented table with a scripted model. No network, no hardware."""
import json,unittest
import numpy as np
from agent import Agent,contradiction,goal_schema,ready_actions,show,step_schema
from fake_table import Arm,Eyes,HIGH,LOW,Table
from tools import Refuse,TIP,Tools

R,G,B='红色杯子','绿色杯子','蓝色杯子'
def goal(*t,say='好',missing=()):return dict(say=say,missing=list(missing),targets=[dict(object=o,on=on,place=p) for o,on,p in t])
def step(*a,**k):return dict(next='下一步',actions=list(a),plan=k.get('plan',[]),completed=0)
def to(n,at='body'):return dict(tool='move_to',name=n,at=at)
def put(x,y=None):return dict(tool='move_place',place=x if y is None else dict(x=x,y=y))
HOLD=dict(tool='grip',mode='hold');OPEN=dict(tool='grip',mode='open')

class Script:
    """Answers in pieces of a few letters, like the stream."""
    def __init__(self,*replies):self.replies=list(replies);self.asked=[];self.now=None;self.n=0;self.gone=[]
    def ask(self,messages,schema,text,end,most):
        self.asked.append(messages[-1]['content']);self.n+=1
        r=self.replies.pop(0) if self.replies else '';r=r if isinstance(r,str) else json.dumps(r,ensure_ascii=False)
        self.now=[self.n,[r[i:i+9] for i in range(0,len(r),9)],text,end];return self.n
    def cancel(self,n):
        self.gone.append(n)
        if self.now and self.now[0]==n:self.now=None
    def tick(self):
        if not self.now:return
        n,parts,text,end=self.now
        if parts:text(parts.pop(0))
        else:self.now=None;end('' )

class World:
    def __init__(self,cups,*replies,slip=0.,seed=3):
        self.w=Table(cups,seed,slip);self.t=Tools(LOW,HIGH);self.t.tip=self.w.tip.copy();self.brain=Script(*replies);self.arm=Arm(self.w)
        self.said=[];self.end=[];self.started=[];self.eyes=Eyes(self.w,self.t);self.looked=[]
        self.a=Agent(self.t,self.brain,self.arm,self.said.append,search=lambda n,e:self.looked.append((n,e)),ended=lambda ok,m:self.end.append((ok,m)),began=self.started.append)
    def tick(self):
        w=self.w;self.brain.tick();self.arm.tick();self.t.moved(w.tip,w.now);self.eyes.tick()
        self.a.tick(w.now);w.now+=.03
    def run(self,text=None,until=None,most=9000):
        if text:self.a.start(text,self.w.now)
        for _ in range(most):
            if until() if until else not self.a.active:return
            self.tick()
        raise AssertionError(('never ended',self.a.phase,self.a.hist,self.a.left))
    def see(self,n=8):
        for _ in range(n):
            self.w.now+=.15
            for i in (0,2):self.t.see(i,self.w.now,'杯子',self.w.clouds(i))
    def do(self,a):
        for s in self.t.plan(a):self.w.run(s)
        return self.t.done(a,self.w.report(),self.w.now)

class Sees(unittest.TestCase):
    def test_every_cup_from_one_query(self):
        w=World({R:(420,-50),G:(640,-20),B:(490,150)});w.see()
        self.assertEqual(set(w.t.names),{R,G,B})
        for n in (R,G,B):
            t=w.t.board.things[n];self.assertLess(np.linalg.norm(t.xy-w.w.cups[n][:2]),4);self.assertAlmostEqual(t.width(26),54.5,delta=3)
    def test_same_colour_gets_two_names(self):
        w=World({R:(420,-50),G:(640,-20)});w.w.cups['红2']=np.array([420,140,95.]);w.see()
        self.assertEqual(set(w.t.names),{R,G,R+'2'})
    def test_stack(self):
        w=World({R:(450,0),G:(450,0,107),B:(450,0,119)});w.see();b=w.t.board
        on={n:(b.under(t).name if b.under(t) else '') for n,t in b.things.items()}
        self.assertEqual(on,{R:'',G:R,B:G})
    def test_one_camera_keeps_the_place(self):
        w=World({R:(420,-50)});w.see();p=w.t.board.things[R].xy.copy()
        for _ in range(12):w.w.now+=.15;w.t.see(0,w.w.now,'杯子',w.w.clouds(0))
        self.assertLess(np.linalg.norm(w.t.board.things[R].xy-p),1.)

class Uses(unittest.TestCase):
    def setUp(self):self.w=World({R:(420,-50),G:(600,-20),B:(490,150)});self.w.see();self.w.t.begin();self.t=self.w.t
    def refuse(self,a):
        with self.assertRaises(Refuse) as c:self.t.plan(a)
        return str(c.exception)
    def test_pick_and_stack(self):
        w=self.w;w.do(to(R));self.assertIn('夹住',w.do(HOLD)[0]);self.assertEqual(w.w.held,R);self.assertAlmostEqual(w.w.width,45.5,delta=3)
        w.do(to(G,'on_top'));w.do(OPEN);self.assertEqual(w.w.on(R),G)
        self.assertEqual((w.w.hits,w.w.falls,w.w.crushed),([],[],[]))
    def test_never_opens_in_the_air(self):
        w=self.w;w.do(to(R));w.do(HOLD);w.do(dict(tool='nudge',dx=0,dy=0,dz=90));self.assertIn('掉落',self.refuse(OPEN))
    def test_occupied_place_names_who_and_where_else(self):
        w=self.w;w.do(to(R));w.do(HOLD);x,y=w.w.cups[G][:2];why=self.refuse(put(x+20,y));self.assertIn(G,why);self.assertIn('空位',why)
    def test_words_for_places(self):
        w=self.w;t=self.t;t.goal=[dict(object=R,on='桌面',place=dict(of=B,dx=0,dy=0)),dict(object=B,on='桌面',place=dict(of=R,dx=0,dy=0)),dict(object=G,on=R,place=None)]
        w.do(to(B));w.do(HOLD);self.assertIn(R,self.refuse(put('目标位置')))
        x,y=t.start[B]+[0,3];self.assertIn('不是蓝色杯子的',self.refuse(put(x,y)))
        w.do(put('空位'));w.do(OPEN);self.assertEqual(w.w.on(B),'桌面');w.do(to(R));w.do(HOLD);w.do(put('目标位置'));w.do(OPEN)
        self.assertLess(np.linalg.norm(w.w.cups[R][:2]-t.start[B]),4);self.assertEqual((w.w.hits,w.w.falls),([],[]))
    def test_opens_a_little_between_neighbours(self):
        w=self.w;w.do(to(R));w.do(HOLD);x,y=w.w.cups[G][:2];w.do(put(x+10,y+78));s=self.t.plan(OPEN)[0];self.assertEqual(s[0],'grip');self.assertTrue(58<s[1]<72)
        w.do(OPEN);self.assertIsNone(w.w.held);self.assertIsNone(self.t.hand);self.assertEqual(w.w.hits,[])
    def test_does_not_wedge_in_what_is_still_needed(self):
        w=self.w;x,y=w.w.cups[G][:2];self.t.goal=[dict(object=R,on='桌面',place=dict(x=x+10,y=y+80)),dict(object=G,on='桌面',place=dict(x=300,y=-150))]
        w.do(to(R));w.do(HOLD);self.assertIn('挤住',self.refuse(put('目标位置')))
        self.t.goal[1]['place']=dict(of=G,dx=0,dy=0);self.assertTrue(self.t.plan(put('目标位置')))
    def test_never_narrower_than_a_paper_cup_takes(self):
        w=self.w;w.do(to(R));self.assertIn('压坏',self.refuse(dict(tool='grip',mode=28)));w.do(HOLD);self.assertIn('压坏',self.refuse(dict(tool='grip',mode=20)));self.assertEqual(w.w.crushed,[])
        w.do(to(G,'above'));self.t.hand=None;self.t.board.things[R].pos[:2]=[300,-200];self.assertTrue(self.t.plan(dict(tool='grip',mode=20)))
    def test_hidden_cups_keep_their_order(self):
        b=self.t.board
        for i,n in enumerate((R,G,B)):
            b.things[n].pos=np.array([450.,80.,175.+12*i]);b.things[n].cone=[np.array([23.,.16])]
        b.things[R].pos[2]=b.things[G].pos[2]-2
        t=b.things[B];self.t.tip=np.array([450.,80.,t.top-26]);self.t.done(HOLD,dict(xyz=[450.,80.,t.top-26+60],width_mm=45.),1.)
        self.assertEqual(self.t.hand['name'],B);self.assertIs(b.under(b.things[G]),b.things[R]);self.assertIsNone(b.under(b.things[R]))
    def test_says_when_only_letting_go_is_left(self):
        w=self.w;t=self.t;t.goal=g=[dict(object=R,on='桌面',place=dict(x=560,y=-150))]
        w.do(to(R));w.do(HOLD);self.assertIn('move_place(目标位置)',t.left(g)[0]);w.do(put('目标位置'));self.assertIn('只差 grip(open)',t.left(g)[0]);w.do(OPEN);self.assertEqual(t.left(g),[])
        g=[dict(object=B,on=G,place=None)];w.do(to(B));w.do(HOLD);self.assertNotIn('只差',t.left(g)[0]);w.do(to(G,'on_top'));self.assertIn('只差 grip(open)',t.left(g)[0]);w.do(OPEN);self.assertEqual(w.w.on(B),G)
    def test_covered_cup(self):
        w=self.w;w.do(to(R));w.do(HOLD);w.do(to(G,'on_top'));w.do(OPEN);self.assertIn(R,self.refuse(to(G)))
    def test_opens_by_itself_and_only_as_far_as_neighbours_allow(self):
        self.t.width=30.;self.assertEqual(self.t.plan(to(R))[0],['open'])
        self.t.board.things[G].pos[:2]=self.t.board.things[R].xy+[0,84];s=self.t.plan(to(R))[0]
        self.assertEqual(s[0],'grip');self.assertTrue(62<s[1]<74)
        self.t.board.things[G].pos[:2]=self.t.board.things[R].xy+[0,64];self.assertIn(G,self.refuse(to(R)))
    def test_steps_stay_inside_and_above(self):
        for n in (R,G,B):
            for s in self.t.plan(to(n)):
                if s[0]=='to':self.assertTrue(np.all(np.array(s[1:4])>=LOW) and np.all(np.array(s[1:4])<=HIGH))
        self.assertIn('超出',self.refuse(put(900,0)));self.assertIn('没有',self.refuse(to('笔')))
    def test_unknown_box_is_flown_over(self):
        self.t.board.boxes=np.array([[[500,-60,95],[540,20,230]]],float);self.t.tip=np.array([420.,-50,200])
        self.assertGreater(max(s[3] for s in self.t.plan(to(G))),230+TIP)
    def test_free_spot_avoids_wished_places(self):
        x,y=self.t.free();self.t.crowded([dict(object=R,on='桌面',place=dict(x=x,y=y))]);self.assertGreater(np.linalg.norm(np.array(self.t.free())-[x,y]),75)

class Words(unittest.TestCase):
    def test_actions_while_text_arrives(self):
        s=json.dumps(step(to(R),HOLD),ensure_ascii=False);n=[len(ready_actions(s[:i])) for i in range(len(s)+1)]
        self.assertEqual(sorted(set(n)),[0,1,2]);self.assertLess(n.index(1),len(s)*.6)
    def test_contradictions(self):
        T='桌面'
        self.assertEqual(contradiction([dict(object=R,on=T,place=None),dict(object=B,on=R,place=None),dict(object=G,on=B,place=None)]),'')
        self.assertIn('对方',contradiction([dict(object=R,on=G,place=None),dict(object=G,on=R,place=None)]))
        self.assertIn('同时',contradiction([dict(object=R,on=G,place=None),dict(object=B,on=G,place=None)]))
        self.assertIn('自己',contradiction([dict(object=R,on=R,place=None)]))
        self.assertIn('两次',contradiction([dict(object=R,on=T,place=None),dict(object=R,on=G,place=None)]))
    def test_schema_is_json(self):json.dumps([goal_schema([R,G]),step_schema([R])])
    def test_shown_in_plain_words(self):
        self.assertEqual([show(a) for a in (to(R),HOLD,to(G,'on_top'),OPEN,put(400,20))],['红色杯子杯身','夹住','绿色杯子顶上','松开','桌面 (400, 20)'])

class Works(unittest.TestCase):
    cups={R:(420,-50),G:(600,-20),B:(490,150)}
    def clean(self,w):self.assertEqual((w.w.hits,w.w.falls,w.w.crushed),([],[],[]))
    def test_program_decides_when_it_is_done(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));w.run('红的放绿的上')
        self.assertTrue(w.end[0][0]);self.assertEqual(w.w.on(R),G);self.clean(w);self.assertEqual(len(w.brain.asked),2)
    def test_first_action_before_the_reply_is_complete(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN,plan=['很长的后续']*9))
        w.run('红的放绿的上',until=lambda:w.arm.cb is not None);self.assertTrue(w.brain.now[1])
    def test_refusal_drops_the_rest_and_asks_again(self):
        w=World(self.cups,goal((R,G,None)),step(HOLD,to(B),HOLD),step(to(R),HOLD,to(G,'on_top'),OPEN));w.run('红的放绿的上')
        self.assertTrue(w.end[0][0]);self.assertIn('两指之间没有物体',w.brain.asked[2]);self.assertEqual(w.w.on(B),'桌面');self.clean(w)
    def test_missed_grip_is_seen_and_closed_tighter(self):
        w=World(self.cups,goal((R,'手里',None)),step(to(R),HOLD),step(to(R),HOLD));w.w.slip=1.
        real=w.w.fingers;w.w.fingers=lambda x:(real(x),setattr(w.w,'slip',0. if w.w.slips else 1.))
        w.run('拿起红的');self.assertTrue(w.end[0][0],w.end);self.assertEqual((w.w.held,w.w.slips),(R,1));self.assertIn('没夹住',w.brain.asked[2]);self.assertLess(w.w.width,42)
    def test_shared_camera_error_cancels(self):
        """Both cameras 11 mm off sideways. The cup is lined up with the one below as the cameras see them, so it still lands on it."""
        def run(line):
            w=World({R:(480,0),G:(600,100)},goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));w.w.lag={0:np.array([3.,13.,-8.]),2:np.array([-3.,9.,8.])}
            if not line:w.t.hover=lambda a:[]
            w.see(20);w.run('把红色杯子放到绿色杯子上面');return w
        w=run(True);self.assertTrue(w.end[0][0]);self.assertEqual(w.w.hits,[]);self.assertEqual(w.w.on(R),G);self.assertLess(abs(w.w.cups[R][1]-w.w.cups[G][1]),4)
        w=run(False);self.assertGreater(abs(w.w.cups[R][1]-w.w.cups[G][1]),8)
    def test_covered_by_what_is_carried(self):
        """A cup held right above another one hides it. What still shows of it must not become its height."""
        w=World({R:(480,0),G:(600,100)});w.see(20);t=w.t;old=t.board.things[G].top
        t.hand=dict(name=R,below=50.,width=45.,z=150.,xy=np.array([480.,0.]),top=175.,sure=True,least=40.,left=0.);tip=np.array([600.,100.,old+52.])
        for k in range(20):
            w.w.now+=.15;t.moved(tip,w.w.now)
            for c in (0,2):t.see(c,w.w.now,'杯子',[(x,p[p[:,2]<old-35] if x=='绿' else p) for x,p in w.w.clouds(c)])
        self.assertAlmostEqual(t.board.things[G].top,old,delta=4)
    def test_wrong_reading_is_not_used(self):
        w=World({R:(480,0),G:(600,100)});w.see(20);t=w.t;t.hand=dict(name=R,below=50.,width=45.,z=150.,xy=np.array([480.,0.]),top=175.,sure=True,least=40.)
        def look(d0,d2):
            t.hand.pop('sway',None);t.watch.clear();t.path.clear();t.tip=np.array([600.,100.,260.])
            for k in range(12):t.moved(t.tip,w.w.now);w.w.now+=.1
            for k in range(4):
                for c,d in ((0,d0),(2,d2)):t.watch.append((w.w.now,t.tip.copy(),np.array([600.+d[0],100.+d[1],285.]),c))
            return t.compare()
        self.assertTrue(look((0,9),(0,7)));self.assertLess(np.linalg.norm(t.sway()-[0,8]),3);self.assertFalse(look((0,40),(0,38)));self.assertFalse(look((0,12),(0,-12)));self.assertEqual(t.sway().tolist(),[0,0])
    def test_stacked_on_what_it_was_moved_to(self):
        """The height of a cup seen past the hand may be off. Red then counted as standing on the lowest cup, below green."""
        w=World({R:(480,0),G:(480,0,107),B:(600,100)});w.see(20);t=w.t;b=t.board;t.begin()
        def do(a):
            box=[];w.arm.do(t.plan(a),lambda ok,r:box.append(r))
            while not box:w.arm.tick();t.moved(w.w.tip,w.w.now);w.w.now+=.03
            return t.done(a,box[0],w.w.now)
        do(dict(tool='move_to',name=B,at='body'));do(dict(tool='grip',mode='hold'));do(dict(tool='move_to',name=G,at='on_top'))
        b.things[G].pos[2]+=14;self.assertIn(G,do(dict(tool='grip',mode='open'))[0]);self.assertEqual(b.above(b.things[G]).name,B)
    def test_never_opens_on_an_unexpected_cup(self):
        """She thinks the hand is empty, but the cameras show a cup hanging in it."""
        w=World({R:(480,0),G:(600,100)});w.see(20);t=w.t;t.begin()
        t.tip=np.array([500.,60.,270.]);t.width=44.;t.board.things[R].pos=np.array([497.,58.,294.])
        with self.assertRaises(Refuse) as e:t.plan(dict(tool='move_to',name=G,at='body'))
        self.assertIn(R,str(e.exception));self.assertEqual(t.hand['name'],R)
        with self.assertRaises(Refuse):t.plan(dict(tool='grip',mode='open'))
        t.hand=None;t.board.things[R].pos=np.array([480.,0.,176.]);t.tip=np.array([480.,0.,150.]);self.assertEqual(t.caught(),'')
    def test_missed_grip_noticed_after_release(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN),step(to(R),HOLD,to(G,'on_top'),OPEN));w.w.slip=1.
        real=w.w.fingers;w.w.fingers=lambda x:(real(x),setattr(w.w,'slip',0. if w.w.slips else 1.))
        w.run('红的放绿的上');self.assertTrue(w.end[0][0],w.end);self.assertEqual(w.w.on(R),G);self.assertRegex(w.brain.asked[2],'没夹住|没有被夹起来')
    def test_own_arithmetic_is_asked_about_once(self):
        bad=goal((R,'桌面',dict(of=R,dx=0,dy=-100)),(B,'桌面',dict(of=B,dx=100,dy=0)));good=goal((R,'桌面',dict(of=B,dx=0,dy=0)),(B,'桌面',dict(of=R,dx=0,dy=0)))
        w=World(self.cups,bad,good);w.run('红色和蓝色对调',until=lambda:len(w.brain.asked)>2);self.assertIn('不要自己算差值',w.brain.asked[1]);self.assertEqual(w.a.goal[0]['place']['of'],B)
        w=World(self.cups,goal((R,'桌面',dict(of=R,dx=80,dy=0))));w.run('红色杯子往右挪8厘米',until=lambda:len(w.brain.asked)>1);self.assertNotIn('疑问',w.brain.asked[1])
    def test_short_carry_waits_for_the_cameras(self):
        w=World({B:(411,-61),R:(560,120)},goal((B,'桌面',dict(x=380,y=0))),step(to(B),HOLD,put(380,0),OPEN),step(to(B),HOLD,put(380,0),OPEN));w.w.slip=1.
        real=w.w.fingers;w.w.fingers=lambda x:(real(x),setattr(w.w,'slip',0. if w.w.slips else 1.))
        w.run('蓝的往前挪');self.assertTrue(w.end[0][0],w.end);self.assertEqual(w.w.hits,[]);self.assertLess(np.linalg.norm(w.w.cups[B][:2]-[380,0]),8)
    def test_moved_cup_stops_the_arm(self):
        w=World(self.cups,goal((G,'手里',None)),step(to(G),HOLD),step(to(G),HOLD));old=w.arm.stop;stops=[]
        w.arm.stop=lambda f:(stops.append(1),old(f));w.w.tip=np.array([300.,-200,300]);w.t.tip=w.w.tip.copy()
        w.run('拿起绿的',until=lambda:w.arm.cb is not None);w.w.cups[G][:2]=[560,70];w.run();self.assertTrue(stops);self.assertEqual(w.w.held,G);self.clean(w)
    def test_change_of_mind(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN),goal((R,B,None)),step(to(B,'on_top'),OPEN))
        w.run('红的放绿的上',until=lambda:w.w.held==R);w.a.hear('不对，放到蓝的上面',w.w.now);w.run()
        self.assertEqual(w.w.on(R),B);self.assertIn('改口',w.brain.asked[2]);self.clean(w)
    def test_afterwards_waits_its_turn(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN),goal((B,R,None)),step(to(B),HOLD,to(R,'on_top'),OPEN))
        w.run('红的放绿的上',until=lambda:w.w.held==R);w.a.hear('然后再把蓝的放最上面',w.w.now);w.run()
        self.assertEqual((w.w.on(R),w.w.on(B)),(G,R));self.assertEqual(len(w.end),2);self.assertEqual(len(w.started),2)
    def test_stop(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD));w.run('红的放绿的上',until=lambda:w.arm.cb is not None)
        w.a.stop();p=w.w.tip.copy();self.assertFalse(w.a.active);self.assertFalse(w.end[0][0])
        w.arm.cb=None;[w.tick() for _ in range(50)];self.assertTrue(np.allclose(p,w.w.tip));self.assertIsNone(w.w.held)
    def test_impossible_goal_moves_nothing(self):
        w=World(self.cups,goal(say='我不能倒水'));w.run('倒水');self.assertFalse(w.end[0][0]);self.assertIn('不能倒水',w.end[0][1]);self.assertEqual(w.w.path,0)
    def test_bad_goal_is_returned_to_the_model(self):
        w=World(self.cups,goal((R,G,None),(G,R,None)),goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));w.run('套上')
        self.assertIn('有问题',w.brain.asked[1]);self.assertTrue(w.end[0][0])
    def test_forgotten_object_is_asked_about_once(self):
        g=goal((R,'桌面',None),(G,R,None));w=World(self.cups,g,g,step(to(G),HOLD,to(R,'on_top'),OPEN));w.run('把三个都摞起来')
        self.assertIn(B,w.brain.asked[1]);self.assertTrue(w.end[0][0]);self.assertEqual(len(w.brain.asked),3)
    def test_unused_reference_is_asked_about(self):
        g=lambda of:goal((R,'桌面',dict(of=of,dx=0,dy=-90)));w=World({R:(420,50),B:(560,60)},g(R),g(B),step(to(R),HOLD,put(560,-30),OPEN));w.run('把红杯子挪到蓝杯子后面')
        self.assertIn('参照物',w.brain.asked[1]);self.assertTrue(w.end[0][0]);self.assertLess(np.linalg.norm(w.w.cups[R][:2]-[560,-30]),6)
    def test_missing_thing_is_searched(self):
        w=World(self.cups,goal(missing=[dict(name='笔',english='pen')]));w.run('把笔拿起来')
        self.assertEqual(w.looked,[('笔','pen')]);self.assertIn('没有看到笔',w.end[0][1]);self.assertEqual(w.w.path,0)
    def test_silent_model_gives_up(self):
        w=World(self.cups);w.run('套上');self.assertFalse(w.end[0][0]);self.assertIn('没有回应',w.end[0][1])
    def test_never_endless(self):
        w=World(self.cups,goal((R,G,None)),*[step(HOLD)]*30);w.run('套上');self.assertFalse(w.end[0][0]);self.assertIn('还差',w.end[0][1]);self.assertLess(len(w.brain.asked),12)
    def test_hidden_result_is_reported_as_unsure(self):
        w=World(self.cups,goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));w.run('套上',until=lambda:w.w.held==R)
        w.eyes.hidden={'红'};w.run();self.assertIn('没看清',w.end[0][1])

if __name__=='__main__':unittest.main()
