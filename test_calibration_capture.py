"""Capture invariants. No devices or live sessions required."""
import json, tempfile, unittest, base64, zlib
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import numpy as np
from calibration_capture import CAMERAS,Batch,Reject,save
from capture_ui import Capture
from vision_intent import intent
from qwen import skyRoute

K=[[510.,0,320.],[0,510.,240.],[0,0,1]]
CAL={sn:dict(camera_K=K) for sn in CAMERAS.values()}
def raw(t,**kwargs):
    s=dict(mode='Idle',error=0,q=[0]*7,dq=[0]*7,O_T_EE=np.eye(4).flatten().tolist(),observed_at=t/1000,t_ms=t)
    s.update(kwargs)
    return s

def buf(z):
    return base64.b64encode(zlib.compress(np.full((480,640),z,'<u2').tobytes()+b'\x00\xfe\x20'*(480*640))).decode()
VALID=buf(600)
def frame(b,i,t,**kwargs):
    p=dict(data=VALID,serial=CAMERAS[i],stamp=t,key=b.key,K=[510.,510.,320.,240.],unit_mm=1.,coeffs=[0]*5,
           color_number=t,depth_number=t,depth_ms=t,color_ms=t,distortion='none')
    p.update(kwargs)
    b.frame(i,p)

class CaptureTests(unittest.TestCase):
    def test_voice_opens_page_only(self):
        for s in ('打开标定采集工作台','星澜，进入标定采集'):
            self.assertEqual(intent(s),('space_capture',''))
            self.assertEqual(skyRoute(s),'vision')
        self.assertNotEqual(intent('不要打开标定采集'),('space_capture',''))
    def test_static_only(self):
        for args in [dict(mode='Move'),dict(error=1),dict(q=[0]*6),dict(q=[.003]*7),
                     dict(dq=[.011]*7),dict(q=[float('nan')]*7),dict(O_T_EE=[0]*16),
                     dict(observed_at=2),dict(t_ms=999)]:
            b=Batch(CAL)
            b.state(raw(1000))
            with self.assertRaises(Reject):b.state(raw(1100,**args))
    def test_bad_pixels_and_identity(self):
        for args in [dict(serial='wrong'),dict(K=[500,500,4,4]),dict(data=buf(0)),dict(data=VALID[:64]),dict(unit_mm=0)]:
            b=Batch(CAL)
            b.request()
            with self.assertRaises(Reject):frame(b,0,1200,**args)
    def test_old_packet_cannot_satisfy_new_request(self):
        b=Batch(CAL)
        b.request();key=b.key;b.request()
        frame(b,2,1200,key=key)
        self.assertFalse(b.pending)
        frame(b,2,1200)
        with self.assertRaises(Reject):frame(b,2,1300)
    def test_skew_and_brackets(self):
        for ts in [(950,1000,1010),(1000,1100,1101),(1110,1199,1210)]:
            b=Batch(CAL)
            for t in (1000,1100,1200):b.state(raw(t))
            b.request()
            for i,t in enumerate(ts):frame(b,i,t)
            if ts[0]==1110:
                self.assertFalse(b.pair())
                b.state(raw(1300))
                self.assertTrue(b.pair())
                b.request()
                with self.assertRaises(Reject):frame(b,1,1199)
            else:
                with self.assertRaises(Reject):b.pair()
    def test_complete_batch(self):
        b=Batch(CAL)
        for t in range(1000,2000,100):b.state(raw(t))
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(Reject):save(b,root,{})
            for t in [1050,1350,1750]:
                b.request()
                for i in range(3):frame(b,i,t+i)
                self.assertTrue(b.pair())
            with patch('calibration_capture.np.savez',side_effect=OSError):
                with self.assertRaises(OSError):save(b,root,{})
            self.assertFalse(list(Path(root).iterdir()))
            folder=save(b,root,dict(gap_mm=19.4))
            manifest=json.loads((folder/'samples.json').read_text(encoding='utf8'))
            self.assertFalse(manifest['valid_for_motion'] or manifest['tcp_verified'])
            self.assertEqual(len(list(folder.glob('*.npz'))),9)
            self.assertEqual(len(list(folder.glob('*.jpg'))),9)
            self.assertTrue((folder/'report.html').is_file())
            with np.load(folder/'frame3-cam01.npz',allow_pickle=False) as data:
                self.assertEqual(data['depth_z16'][0,0],600)
                self.assertEqual(data['rgb'][0,0].tolist(),[0,254,32])
    def test_cancel_does_not_toggle_borrowed_reader(self):
        for own in (True,False):
            u=NS(proc=Mock(),stopping=False,connectDevice=Mock(),field=NS(reader=None))
            m=NS(proc=Mock(),stopping=False,quitting=False)
            a=Capture(NS(u=u,m=m,s=Mock()))
            a.active=True;a.owned=own;a.reader=u.proc;a.camera=m.proc
            a.back();a.back()
            self.assertEqual(u.connectDevice.call_count,int(own))
            m.proc.write.assert_called_once_with(b'a')
            self.assertFalse(a.visible or a.active)
