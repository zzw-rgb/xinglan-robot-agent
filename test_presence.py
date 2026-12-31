"""星澜's states, remarks and suggestions, and the clip converter. No window, no network, no robot."""
import shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from PyQt5.QtGui import QImage
import presence
from make_clip import convert
from presence import Presence

class States(unittest.TestCase):
    def setUp(self):
        self.g=NS(phase='',job=None,acting=None,active=False,past=[],offer='',goal=[]);self.tools=NS(hand=None,met=[])
        self.a=NS(opened=True,linked=False,active=False,phase='待命',crew=NS(agent=self.g,tools=self.tools),say=Mock(),cups=lambda:[('红色杯子',None,80,False)])
        self.u=NS(clock=1.,talkLevel=0.,partial='',bot=None,level=0.,nodAt=-20,effects=True,look=(0.,0.),isMinimized=lambda:False,recorder=NS(active=False),input=Mock(),
                  provider='千跃',probe=NS(data=dict(vlm=True)),field=NS(opened=False),sky=NS(practice=self.a));self.p=Presence(self.u);self.go()
    def go(self,dt=.1,**k):
        for n,v in k.items():setattr(self.a,n,v)
        self.u.clock+=dt;self.p.tick();return self.p.state
    def work(self):self.g.active=True;self.g.goal=[dict(object='红色杯子',on='桌面')];return self.go(active=True,phase='自主执行')
    def end(self,ok=True):self.g.active=False;self.g.past=[dict(要求='把红杯子拿下来')];return self.go(active=False,phase='已完成' if ok else '已停止')
    def test_follows_the_work(self):
        self.assertEqual(self.p.state,'idle');self.assertEqual(self.work(),'work');self.g.job=object();self.assertEqual(self.go(),'think');self.g.acting={};self.assertEqual(self.go(),'work')
        self.assertEqual(self.end(),'done');self.assertEqual(self.go(8),'idle');self.work();self.assertEqual(self.end(False),'fail')
        self.u.talkLevel=.3;self.assertEqual(self.go(),'talk');self.u.talkLevel=0.;self.u.bot=NS(speech=True);self.u.level=.4;self.assertEqual(self.go(20),'listen')
    def test_opening_a_page_is_no_success(self):
        """A page left finished and opened again must not cheer."""
        self.a.opened=False;self.go();self.a.phase='已完成';self.a.opened=True;self.assertEqual(self.go(),'idle');self.assertEqual(self.p.suggestion(),'')
    def test_suggestion_waits_for_the_person(self):
        self.work();self.end();self.assertEqual(self.p.suggestion(),'放回去');self.a.say.assert_not_called();self.p.take();self.a.say.assert_called_once_with('放回去');self.assertEqual(self.p.suggestion(),'')
        self.work();self.end(False);self.assertEqual(self.p.suggestion(),'再来一次');self.go(30);self.assertEqual(self.p.suggestion(),'')
    def test_never_moves_the_real_arm(self):
        self.a.linked=True;self.work();self.end();self.p.take();self.a.say.assert_not_called();self.u.input.setText.assert_called_once_with('放回去')
    def test_nothing_offered_with_a_cup_in_the_hand(self):
        self.tools.hand=dict(name='红色杯子');self.work();self.end(False);self.assertEqual(self.p.suggestion(),'');self.p.touch();self.assertIn('还在我手里',self.p.remark)
    def test_remarks(self):
        self.p.touch();self.assertIn('红色杯子',self.p.remark);self.assertEqual(self.u.nodAt,self.u.clock);old=self.p.remark;self.p.touch();self.assertNotEqual(self.p.remark,old)
        self.work();self.assertEqual(self.p.until,0);self.p.touch();self.assertRegex(self.p.remark,'停|还差');self.assertGreater(self.p.until,0);self.end();self.assertEqual(self.p.until,0)
        self.u.probe.data['vlm']=False;self.go(90);self.p.touch();self.assertIn('没上线',self.p.remark)
    def test_own_clips(self):
        im=QImage(4,3,QImage.Format_RGB32);clip=lambda ok:NS(offsets=[1] if ok else [],at=Mock(return_value=im),index=0);have={'stella':clip(1),'nod':clip(1),'xl-work':clip(1)}
        with patch('presence.layer',lambda k:have.get(k) or clip(0)):
            self.assertEqual(self.p.picture(False)[0],'stella');self.work();self.assertEqual(self.p.picture(False)[0],'xl-work');self.assertGreater(self.p.picture(False)[4],.5)
            self.go(1);self.assertEqual(self.p.picture(False)[4],0);self.assertEqual(self.p.picture(True)[0],'stella');self.end();self.assertEqual(self.p.picture(False)[0],'stella')
    def test_gesture_is_played_once(self):
        """done lasts 7 s and fail 9 s, the clips 5 s. They must not start over, while work goes round."""
        im=QImage(4,3,QImage.Format_RGB32);clip=NS(offsets=[1]*100,fps=20,at=Mock(return_value=im),index=0);have={k:clip for k in ('stella','xl-work','xl-done','xl-fail')};none=NS(offsets=[],at=Mock(return_value=im),index=0)
        with patch('presence.layer',lambda k:have.get(k,none)):
            for ok,name in ((True,'done'),(False,'fail')):
                self.work();self.go(6);self.assertEqual(self.p.picture(False)[0],'xl-work')
                self.end(ok);self.go(4.5);self.assertEqual(self.p.picture(False)[0],'xl-'+name)
                self.assertEqual(self.go(1),name);self.assertEqual(self.p.picture(False)[0],'stella')
    def test_still_without_effects(self):
        self.u.effects=False;self.u.look=(1.,1.);self.work();self.assertEqual((self.p.zoom,self.p.pan),(1.,[0.,0.]))

@unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg')
class Clips(unittest.TestCase):
    def test_convert(self):
        with tempfile.TemporaryDirectory() as t:
            v=t+'/a.mp4';subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=size=320x180:rate=24:duration=1',v],check=True)
            for kind,size in (('done',(720,540)),('background',(1120,630))):
                out,n,fps=convert(v,kind,t)
                raw=out.read_bytes();self.assertEqual(struct.unpack('<4sII',raw[:12]),(b'RUA1',fps,n));first=struct.unpack('<I',raw[12:16])[0];im=QImage.fromData(raw[12+4*n:12+4*n+first],'JPEG');self.assertEqual((im.width(),im.height()),size)
            old=(Path(t)/'xl-done.rua').read_bytes();convert(v,'done',t,.5);self.assertEqual((Path(t)/'xl-done.rua.old').read_bytes(),old)
            Path(t,'b.mp4').write_text('no video')
            for f,k in ((t+'/b.mp4','done'),(t+'/none.mp4','done'),(v,'other')):self.assertRaises(ValueError,convert,f,k,t)

if __name__=='__main__':unittest.main()
