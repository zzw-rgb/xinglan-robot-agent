import unittest
from unittest.mock import Mock
from rua_audio import open_mic,MicError

class MicTest(unittest.TestCase):
    def setUp(self):
        self.sd=Mock()
        self.sd.PortAudioError=OSError
        self.sd.query_hostapis.return_value=[{'name':k} for k in ['MME','Windows WASAPI','Windows WDM-KS']]
        self.virtual=dict(hostapi=0,name='麦克风 (ToDesk Virtual Audio)',max_input_channels=2)
        self.phones=dict(hostapi=1,name='耳机 (EDIFIER W820NB三金标版)',max_input_channels=0)
        self.mic=dict(self.phones,max_input_channels=1)
    def test_only_headphone_or_phantom(self):
        self.sd.query_devices.return_value=[self.virtual,self.phones,dict(self.mic,hostapi=2)]
        with self.assertRaises(MicError):open_mic(self.sd)
        self.sd.InputStream.assert_not_called()
    def test_pick_by_name(self):
        for idx in [2,5,1]:
            self.sd.query_devices.return_value=[self.virtual]*idx+[self.mic]
            stream,api=open_mic(self.sd)
            self.assertEqual(api,'Windows WASAPI')
            self.assertEqual(self.sd.InputStream.call_args.kwargs['device'],idx)
    def test_fallback_same_headset(self):
        self.sd.query_devices.return_value=[self.virtual,dict(self.mic,hostapi=0),self.mic]
        self.sd.InputStream.side_effect=[OSError(),Mock()]
        stream,api=open_mic(self.sd)
        self.assertEqual(api,'MME')
        self.assertEqual(self.sd.InputStream.call_args.kwargs['device'],1)
    def test_realtime(self):
        self.sd.query_devices.return_value=[self.virtual,self.mic]
        open_mic(self.sd,24000,raw=True)
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['samplerate'],24000)
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['device'],1)
