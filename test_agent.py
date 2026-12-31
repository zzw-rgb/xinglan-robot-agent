"""Goal reasoning and regression cases. No network, device IO or motion."""
import math
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from table_agent import solve,verify,decode,validate_intent,grounded
from table_plan import State,compile_all,ENTRY,PLACES
from table_session import Table
from rua_actions import commands
from console import Console

class GoalTests(unittest.TestCase):
    def test_grounding(self):
        s=State()
        self.assertEqual(grounded(s,['红','绿'],'','交换它们的位置')['本轮指令'],'交换红杯和绿杯的位置')
        self.assertIn('红杯',grounded(s,[],'','最左边那只')['本轮指令'])
        s.cups['红'],s.cups['蓝']=s.cups['蓝'],s.cups['红']
        self.assertIn('蓝杯',grounded(s,[],'','最左边那只')['本轮指令'])
        text='把三只杯子从右往左按蓝绿红排成一行，间距十五厘米'
        payload=grounded(s,[],'',text)
        self.assertEqual(payload['指定顺序_从左到右'],list('红绿蓝'))
        _,goal=solve(s,{'goals':[{'红':'左','蓝':'右','绿':'中'}]},payload['场景']['zones'])
        validate_intent(text,[],s,goal,{})
        self.assertEqual(goal.cups['蓝'],(510,150))
    def plan(self,state,*groups):
        ops,goal=solve(state,dict(goals=list(groups)))
        steps=compile_all(state,ops)
        verify(steps[-1].end,goal)
        return steps
    def test_swap_then_stack(self):
        steps=self.plan(State(),{'红':'蓝','蓝':'红'},{'红':{'on':'蓝'}})
        self.assertEqual(len(steps),4)
        end=steps[-1].end
        self.assertEqual(end.cups['红'],ENTRY['红'])
        self.assertEqual(end.on,{'红':'蓝'})
        self.assertEqual(end.bottom('红')-end.bottom('蓝'),90)
        self.assertIn('松爪',steps[-1].stages)
        self.assertEqual(steps[-1].sample(steps[-1].duration)[0].on,end.on)
        self.assertFalse(solve(end,dict(goals=[{'红':{'on':'蓝'}}]))[0])
    def test_dependency(self):
        packed=self.plan(State(),{'绿':{'on':'红'},'红':{'on':'蓝'}})[-1].end
        self.assertEqual(packed.bottom('绿'),275.)
        steps=self.plan(packed,{'红':'中','蓝':'左','绿':'右'})
        self.assertEqual(steps[0].op.cup,'绿')
        self.assertFalse(steps[-1].end.on)
    def test_layout_changes(self):
        for c in ['绿','红','蓝']:
            st=State();a,b=[k for k in st.cups if c!=k]
            ops,goal=solve(st,dict(goals=[{c:{'between':[a,b]}}]))
            self.assertEqual(len(ops),1)
            self.assertEqual(goal.cups[c],tuple((u+v)/2 for u,v in zip(st.cups[a],st.cups[b])))
    def test_invalid(self):
        for group in [{'红':{'on':'红'}},{'红':{'on':'蓝'},'蓝':{'on':'红'}},
              {'红':{'on':'蓝'},'绿':{'on':'蓝'}},{'绿':'蓝'},{'红':[400,True]},
              {'pick':'红','tool':'sync'},{'home':1},{'红':[400,float('nan')]},{'hover':'蓝','jaw':20}]:
            with self.assertRaises(ValueError):solve(State(),dict(goals=[group]))
        with self.assertRaises(ValueError):decode('{"goals":[],"goals":[]}')
    def test_refs(self):
        a=NS(u=NS(msgs=[('我','交互红杯和绿色杯子'),('视觉','蓝杯'),('星澜','蓝杯'),('我','交换它们的位置')]),context_start=0)
        self.assertEqual(Table.references(a,'交换它们的位置'),['红','绿'])
        a.context_start=3
        self.assertFalse(Table.references(a,'交换它们的位置'))
        with self.assertRaises(ValueError):validate_intent('交换它们的位置',['红','绿'],State(),State(),{})
    def test_metric(self):
        s=State(cups=dict(zip('红蓝绿',PLACES.values())))
        with self.assertRaises(ValueError):validate_intent('排成一行间距15厘米',[],State(),s,{})
        ops,g=solve(s,dict(goals=[dict(regular=list('绿蓝红'),side=180)]))
        for a,b in zip('绿蓝红','蓝红绿'):self.assertAlmostEqual(math.dist(g.cups[a],g.cups[b]),180)
    def test_hold_and_place(self):
        steps=self.plan(State(),dict(pick='红'),{'红':dict(on='蓝')})
        self.assertEqual(steps[0].end.held,'红')
        self.assertFalse(steps[1].end.held)
    def test_enter_mode(self):
        self.assertEqual(commands('打开真机'),('connect',))
        self.assertEqual(commands('切换到仿真模式'),('sky',))
        start=Mock();u=NS(proc=object(),stopping=False,sky=NS(handLink=NS(pending=False)),
            controls=NS(pending=None),connectDevice=Mock(),notify=Mock())
        Console.enterSimulation(u,start)
        u.connectDevice.assert_called_once();start.assert_not_called()
        self.assertIs(start,u.afterRelease)
        u.proc=None;Console.enterSimulation(u,start)
        start.assert_called_once()
