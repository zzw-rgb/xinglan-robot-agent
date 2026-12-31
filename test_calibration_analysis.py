"""Offline coverage, pivot fitting and archive rejection checks."""
import json,tempfile,unittest,shutil
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np
from analysis_report import render,export
from calibration_analysis import scan,pivot,distinct,overlap,analyze,summarize,Reject
from vision_intent import intent
from qwen import skyRoute

def poses():
    # Known fixed point and known offset in synthetic EE frames, no device interaction.
    out=[]
    for axis,theta in [(0,0),(0,.4),(0,-.6),(1,.6),(1,-.5),(2,.7)]:
        a,b=(axis+1)%3,(axis+2)%3
        t=np.eye(4)
        t[a,a]=t[b,b]=np.cos(theta)
        t[a,b]=-np.sin(theta);t[b,a]=np.sin(theta)
        t[:3,3]=[250,240,50]-t[:3,:3]@[4,5,100]
        out.append(t)
    return out

class AnalysisTests(unittest.TestCase):
    def test_voice(self):
        for s in ['打开空间分析','星澜，进入标定误差分析页面']:
            self.assertEqual(intent(s),('space_analysis',''))
            self.assertEqual(skyRoute(s),'vision')
        self.assertNotEqual(intent('请不要打开空间分析'),('space_analysis',''))
    def test_independent_declaration(self):
        self.assertNotIn('ee_offset_mm',pivot(poses()))
        data=pivot(poses(),True)
        self.assertEqual(data['ee_offset_mm'],[4.,5.,100.])
        self.assertEqual(data['max_mm'],0)
        self.assertFalse(data['valid_for_motion'] or data['tcp_verified'])
    def test_bad_point_detected(self):
        p=poses()
        p[1][1,3]+=7
        self.assertGreater(pivot(p,True)['max_mm'],6.9)
    def test_repeated(self):
        ts=poses()
        p=ts[0].copy();p[0,3]+=4
        self.assertEqual(len(distinct([ts[0],p]*5)),1)
        self.assertNotIn('rms_mm',pivot(ts[:4]*4,True))
    def test_degenerate(self):
        ts=[]
        for i in range(6):
            t=np.eye(4);t[0,3]=i*10;ts.append(t)
        self.assertNotIn('ee_offset_mm',pivot(ts,True))
        ts[-1]=poses()[3]
        self.assertNotIn('ee_offset_mm',pivot(ts,True))
    def test_overlap(self):
        x,y=np.meshgrid(np.arange(155,750,10),np.arange(-395,400,10))
        def plane(z):
            return NS(points=np.stack((x,y,z+.04*x),axis=-1).reshape(-1,3),plane=np.array([.04,0,z]))
        r=overlap([plane(100),plane(88)])
        self.assertEqual(r['median_mm'],-12.)
        self.assertEqual(r['cells'],48)
        p=plane(88);p.points=p.points[:10]
        with self.assertRaises(Reject):overlap([plane(100),p])
    def test_bad_directory(self):
        with tempfile.TemporaryDirectory() as base:
            with self.assertRaises(Reject):scan(base)
            (Path(base)/'samples.json').write_text('{}')
            good,bad=scan(base)
            self.assertFalse(good)
            self.assertTrue(bad)
    def test_real_files(self):
        base=Path('verification/3.4.2/samples')
        if not base.exists():self.skipTest('no local camera fixtures')
        good,bad=scan(base)
        self.assertFalse(bad)
        self.assertEqual(len(good),2)
        self.assertEqual(summarize(good)['tcp']['distinct'],1)
        self.assertTrue(all(r['cells']>=38 and 18<r['probe_mm']<21 for r in good))
        self.assertEqual(summarize(good)['max_rotation_deg'],0)
        with self.assertRaises(Reject):summarize([good[0]]*2)
        with tempfile.TemporaryDirectory() as temp:
            good[0]['name']='<script>'
            target=export(temp,good,[('file','<untrusted>')])
            html=(target/'report.html').read_text(encoding='utf8')
            self.assertNotIn('<script>',html)
            self.assertNotIn('<untrusted>',html)
            self.assertFalse(json.loads((target/'analysis.json').read_text(encoding='utf8'))['valid_for_motion'])
            folder=next(base.iterdir())
            shutil.copytree(folder,Path(temp)/'copy')
            file=Path(temp)/'copy'/'samples.json'
            src=json.loads(file.read_text(encoding='utf8'))
            for k,v in [('file','../frame1-cam01.npz'),('offset_ms',500),('serial','fake'),('unit_mm',0)]:
                m=src['frames'][0]['views']['01'];old=m[k];m[k]=v
                file.write_text(json.dumps(src),encoding='utf8')
                with self.assertRaises(Reject):analyze(file.parent)
                m[k]=old
