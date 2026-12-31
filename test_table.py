import unittest,itertools,json
import numpy as np
from types import SimpleNamespace as NS
from table_plan import State,Op,ENTRY,PLACES,COLORS,compile_all,distribute,position
from table_words import actions,dispatch,order,normalize,Clarify
from table_session import Layout
from twin import LIMITS
from qwen import skyRoute

class TableTests(unittest.TestCase):
    def build(self,text,st=None):
        st=st or State()
        return compile_all(st,actions(text,st))
    def test_orders(self):
        for seq in itertools.permutations(COLORS):
            tasks=self.build('按'+''.join(seq)+'从左到右排好')
            self.assertEqual(tasks[-1].end.cups,dict(zip(seq,PLACES.values())))
            self.assertEqual(len(tasks),3)
            for step in tasks:
                self.assertLessEqual(step.error,.5)
                self.assertGreaterEqual(step.margin,8)
                self.assertTrue(np.all(np.diff(step.times)>0))
                lo,hi=np.array(LIMITS).T
                self.assertTrue(((step.joints>lo)&(step.joints<hi)).all())
                self.assertTrue(np.all((step.widths>=0)&(step.widths<=80)))
    def test_dependencies(self):
        for seq in itertools.permutations(COLORS):
            for target in itertools.permutations(COLORS):
                cups=dict(zip(seq,PLACES.values()))
                goals=dict(zip(target,PLACES.values()))
                for op in distribute(cups,goals):
                    self.assertNotIn(op.dest,cups.values())
                    cups[op.cup]=op.dest
                self.assertEqual(cups,goals)
    def test_swap(self):
        steps=self.build('帮我把红色杯子和蓝色杯子交换位置')
        self.assertEqual(steps[0].op.kind,'buffer')
        self.assertEqual(steps[-1].end.cups,{'红':ENTRY['蓝'],'蓝':ENTRY['红'],'绿':ENTRY['绿']})
    def test_grip(self):
        state=State()
        self.assertFalse(actions('锁定蓝色的',state))
        step=self.build('抓取它',state)[0]
        self.assertEqual(step.end.held,'蓝')
        self.assertGreater(step.end.xyz('蓝')[2],200)
        result=self.build('放到中区',step.end)[0]
        self.assertFalse(result.end.held)
        self.assertEqual(result.end.cups['蓝'],PLACES['中'])
        self.assertEqual(state.cups,ENTRY)
        self.assertEqual(result.sample(result.duration)[0].cups,result.end.cups)
    def test_combo(self):
        steps=self.build('先抓起红杯，然后放到中间，最后回到起点')
        self.assertEqual(len(steps),3)
        self.assertLess(np.linalg.norm(steps[-1].tcp[-1]-position(State().q)),.5)
        for x,y in zip(steps,steps[1:]):
            self.assertTrue(np.allclose(x.joints[-1],y.joints[0]))
            self.assertEqual(x.end.cups,y.start.cups)
    def test_spacing(self):
        c=self.build('从右到左按蓝绿红排列，间距15厘米')[-1].end
        self.assertEqual(c.cups['红'],(510,-150))
        self.assertEqual(c.cups['蓝'],(510,150))
    def test_offset(self):
        c=self.build('把红色杯子放到蓝色杯子左边十五厘米')[-1].end
        self.assertEqual(c.cups['红'],(445,13))
        held=self.build('拿起红杯')[-1].end
        self.assertEqual(self.build('放到蓝杯左边十五厘米',held)[-1].end.cups,c.cups)
    def test_hover_orbit(self):
        step=self.build('移动到绿色杯子上方十五厘米，绕着它观察一圈')[0]
        self.assertEqual(step.op.radius,35)
        self.assertEqual(step.end.cups,ENTRY)
        self.assertFalse(step.end.held)
    def test_no_partial(self):
        st=State()
        with self.assertRaises(ValueError):self.build('先把红杯放到中间，再把绿杯也放到中间',st)
        self.assertEqual(st.cups,ENTRY)
        with self.assertRaises(InterruptedError):compile_all(st,[Op('pick','蓝')],lambda:True)
        self.assertFalse(st.held)
    def test_rejections(self):
        for cmd in ['让真机交换红杯和蓝杯','不要抓红杯','如果把绿杯放到中间','把红杯向左移动400毫米','把红杯放到蓝杯左边5厘米','按红红蓝排序','把杯子排成三角形','把红杯放到右边30','抓住红杯再抓蓝杯']:
            with self.assertRaises(ValueError,msg=cmd):self.build(cmd)
        with self.assertRaises(Clarify):actions('抓取杯子',State())
    def test_routing(self):
        for cmd in ['导入桌面','重置桌面','按蓝红绿排列','改成左区','交换红杯和蓝杯','回放上次任务','把蓝杯放到中区','撤销上一步']:
            self.assertEqual(skyRoute(cmd,True),'mission')
        for cmd in ['开三机位','假设交换蓝杯和红杯','启动录制','请帮我连接真机','查看深度图']:
            self.assertFalse(dispatch(cmd))
    def test_model(self):
        text='把红杯跟蓝杯换个地方摆'
        raw=json.dumps({'command':'交换红杯和蓝杯'})
        self.assertEqual(normalize(text,chr(96)*3+'json\n'+raw+'\n'+chr(96)*3),'交换红杯和蓝杯')
        for cmd in ['交换蓝杯和红杯','交换红杯和绿杯','把红杯放到蓝杯旁边','交换红杯和蓝杯后启动真机','交换红杯和蓝杯然后移动']:
            with self.assertRaises(ValueError):normalize(text,json.dumps(dict(command=cmd)))
    def test_snapshot(self):
        world=NS(quality=lambda check:('',10),frames={})
        raw={}
        sight=NS(selector=NS(raw=raw),space=NS(world=world),m=NS(checks={}))
        l=Layout()
        for i in range(5):
            stamp=100*i
            for j in [0,2]:
                world.frames[j]=NS(stamp=stamp)
                cand=[(dict(colors=rgb),np.array([*ENTRY[c],133]),186,None) for c,rgb in zip('红蓝绿',np.eye(3).tolist())]
                raw[j]=(1.,stamp,cand)
            res=l.collect(sight,1.)
            if i<4:self.assertIsNone(res)
            self.assertIsNone(l.collect(sight,1.))
        self.assertEqual(res,ENTRY)
        self.assertIsNone(l.collect(sight,3.))
