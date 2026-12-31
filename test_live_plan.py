"""Speech and model output -> real steps. Pure."""
import json,unittest
import numpy as np
from live_plan import words,chain,compile_plan,compile_route,simplify,LOW,HIGH
from types import SimpleNamespace as NS

AT=[500.,0.,350.]
class Words(unittest.TestCase):
    def test_simple(self):
        for t,o in {'张开夹爪':('open',),'星澜，松开':('open',),'把夹爪打开':('open',),'合拢夹爪':('close',),'夹紧':('close',),
                    '回家':('home',),'复位':('home',),'机械臂回到初始位置':('home',),'放下':('place',),'把红杯放下':('place',),'放到桌上':('place',),
                    '向上5厘米':('by',0,0,50),'往下移动三厘米':('by',0,0,-30),'真机向上 20 毫米':('by',0,0,20),'抬高两厘米':('by',0,0,20),
                    '降低10mm':('by',0,0,-10),'X轴正方向移动20毫米':('by',20,0,0),'基座 X- 20 mm':('by',-20,0,0),'向右十厘米':('by',100,0,0),'向前5cm':('by',0,50,0)}.items():
            self.assertEqual(words(t),o,t)
    def test_width(self):
        for t,w in {'夹爪开到50毫米':50,'夹爪张开到五厘米':50,'夹到 45 毫米':45,'星澜，把夹爪合到60mm':60,'夹爪到30毫米宽':30,'张开到70毫米':70}.items():
            self.assertEqual(words(t),('grip',w),t)
        for t in ('移动到50毫米','到50毫米','不要夹到50毫米','抬到50毫米','上升到30厘米'):self.assertIsNone(words(t),t)
    def test_not_commands(self):
        for t in ('不要张开夹爪','怎么张开夹爪','夹爪张开了吗','打开深度相机','关闭','打开','你好','抓红色杯子','仿真里向上5厘米','先向上5厘米再向右3厘米',
                  '停','取消','向上一点','把杯子往上抬是什么意思','打开仿真','向上0厘米'):
            self.assertIsNone(words(t),t)

    def test_chain(self):
        self.assertEqual(chain('先向上2厘米，再向左3厘米，最后合拢夹爪'),[('by',0,0,20),('by',-30,0,0),('close',)])
        self.assertEqual(chain('张开夹爪然后向下5厘米'),[('open',),('by',0,0,-50)])
        for t in ('先向上2厘米，再画个圆','回家，再向上3厘米','不要向上2厘米，再合拢','向上一点再向左3厘米'):self.assertIsNone(chain(t),t)

class Plans(unittest.TestCase):
    def go(self,d,at=AT,w=80.):return compile_plan(json.dumps(d),at,w)
    def test_path(self):
        p=self.go(dict(tool='preview',points=[[0,0,50],[30,0,50],[0,0,0]]))
        self.assertEqual(p['steps'],[['to',500,0,400],['to',530,0,400],['to',500,0,350]])
    def test_gripper(self):
        p=self.go(dict(tool='preview',points=[[0,0,0,0,0,0,0],[0,0,40,0,0,0,0],[0,0,40,0,0,0,80]]))
        self.assertEqual(p['steps'],[['close'],['to',500,0,390],['open']])
        p=self.go(dict(tool='preview',points=[[0,0,10,0,0,0,50]]));self.assertEqual(p['steps'],[['to',500,0,360],['grip',50.]]);self.assertIn('50 mm',p['label'])
    def test_rotation_refused(self):
        with self.assertRaisesRegex(ValueError,'不能旋转'):self.go(dict(tool='preview',points=[[0,0,10,0,0,45]]))
    def test_bounds(self):
        with self.assertRaisesRegex(ValueError,'工作范围'):self.go(dict(tool='preview',points=[[0,0,-250]]))
        with self.assertRaisesRegex(ValueError,'工作范围'):self.go(dict(tool='preview',mode='circle',diameter=900))
    def test_circle(self):
        for d in (30,120,200):
            p=self.go(dict(tool='preview',mode='circle',diameter=d,plane='XY'))
            q=np.array([s[1:] for s in p['steps']])
            self.assertTrue(np.allclose(q[-1],AT));self.assertLessEqual(len(q),36)
            self.assertAlmostEqual(np.ptp(np.vstack([q,AT])[:,1]),d,delta=d*.05)
    def test_repeat_and_duration(self):
        p=self.go(dict(tool='preview',mode='circle',diameter=60,repeat=3));self.assertEqual((p['repeat'],p['seconds']),(3,0))
        p=self.go(dict(tool='preview',mode='circle',diameter=60,repeat=0,duration=60));self.assertEqual((p['repeat'],p['seconds']),(0,60))
        p=self.go(dict(tool='preview',points=[[50,0,0]],repeat=2));self.assertEqual(p['steps'][-1],['to',500,0,350])
    def test_jog_stops_at_edge(self):
        p=self.go(dict(tool='preview',mode='jog',velocity=[10,0,0]));self.assertEqual(p['steps'],[['to',719,0,350]])
        p=self.go(dict(tool='preview',mode='jog',velocity=[0,0,-10],duration=4));self.assertEqual(p['steps'],[['to',500,0,310]])
    def test_sequence_and_star(self):
        p=self.go(dict(tool='sequence',steps=[dict(tool='preview',points=[[0,0,20]]),dict(tool='preview',mode='polygon',vertices=5,skip=2,diameter=80,seconds=6)]))
        self.assertEqual(p['steps'][0],['to',500,0,370]);self.assertEqual(len(p['steps']),6)
        self.assertTrue(np.allclose(p['steps'][-1][1:],[500,0,370],atol=.02))
    def test_sequence_steps_restart_from_zero(self):
        p=self.go(dict(tool='sequence',steps=[dict(tool='preview',points=[[0,0,20]]),dict(tool='preview',points=[[-30,0,0]]),dict(tool='preview',points=[[0,0,0,0,0,0,0]])]))
        self.assertEqual(p['steps'],[['to',500,0,370],['to',470,0,370],['close']])
    def test_bad(self):
        for raw in ('[]','{}','{"tool":"chat"}','{"tool":"preview","points":[["a",0,0]]}','{"tool":"preview","points":[]}'):
            with self.assertRaises(ValueError,msg=raw):compile_plan(raw,AT,80)

class Routes(unittest.TestCase):
    def path(self,top):
        goal=np.array([500.,0,top+150.])
        tcp=np.vstack([np.linspace([400,0,400],[500,0,400],11),np.linspace([500,0,400],goal,8)[1:],np.linspace(goal,[500,0,top-8],10)])
        return NS(tcp=tcp,goal=goal,approach=18,scene=NS(top=np.array([500.,0,top]),plates=np.array([[0,0,90.],[0,0,92.]]),size=np.array([[26.,.18],[23.1,.15]])))
    def test_grasp(self):
        s,z=compile_route(self.path(205.),True)
        # Fingertips are 60 mm below the TCP and end 26 mm under the cup top.
        self.assertEqual(z,239);self.assertEqual(s,[['open'],['to',500,0,400],['to',500,0,355],['to',500,0,273],['to',500,0,239,15.],['grip',45.],['to',500,0,355]])
        self.assertEqual(compile_route(self.path(205.),True,tighter=6)[0][5],['grip',39.])
        s,z=compile_route(self.path(176.),True);self.assertTrue(208<=z<=241)   # recorded real grasps
        self.assertGreaterEqual(s[-1][3],z+100)
    def test_low_cup(self):
        # Never closer than 15 mm between fingertips and table (Z 92 here).
        self.assertEqual(compile_route(self.path(125.),True)[1],167)
        with self.assertRaisesRegex(ValueError,'够不到'):compile_route(self.path(114.),True)
    def test_hover(self):
        p=self.path(205.);p.tcp=p.tcp[:18];s,z=compile_route(p,False);self.assertIsNone(z);self.assertEqual(s[-1],['to',500,0,355])
    def test_simplify(self):
        a=np.linspace(0,2*np.pi,41);c=np.stack([35*np.cos(a),35*np.sin(a),0*a],1);k=simplify(c)
        self.assertGreater(len(k),8);self.assertTrue(np.allclose(k[-1],c[-1]))
if __name__=='__main__':unittest.main()
