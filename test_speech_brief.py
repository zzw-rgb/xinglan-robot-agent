"""Offline checks for Xinglan streaming, with no sound device or GPU."""
import unittest
from unittest.mock import patch
import speech_brief as voice

QUIET = bytes(480)
TONE = b'\x00\x10' * 240

class TestBrief(unittest.TestCase):
    def test_packet_boundary(self):
        job = voice.AudioBuffer(('测试',4))
        job.feed(QUIET*64,.35)
        job.feed(QUIET*4+TONE*50+QUIET*10,.70)
        self.assertEqual(job.pcm,QUIET*6+TONE*50)
        self.assertEqual(len(next(job.blocks())),1920)
        job.feed(QUIET*6+TONE*58,1.05)
        job.done=True
        self.assertEqual(b''.join(job.blocks()),QUIET*6+TONE*50+QUIET*16+TONE*58)

    def test_slow_generator_and_interrupt(self):
        job = voice.AudioBuffer(('测试',4))
        job.feed(TONE*64,.67)
        self.assertGreater(job.threshold,len(job.pcm))
        self.assertEqual(list(job.blocks(lambda:False)),[])
        job.cancelled=True
        self.assertEqual(list(job.blocks()),[])

    def test_prefetch_does_not_override_priority(self):
        with patch.object(voice,'request') as request:
            self.assertFalse(voice.prepare('正在分析',4))
            self.assertFalse(voice.prepare('你好，我是星澜。',4))
            request.assert_not_called()
            self.assertTrue(voice.prepare('已经收到你的消息。',4))
            request.assert_called_once_with('已经收到你的消息。',4,background=True)
        self.assertEqual(voice.brief('已经收到你的消息。设备未连接。'),'设备未连接。')

    def test_cache_is_voice_specific(self):
        with patch.object(voice,'_cache',voice.OrderedDict({('你好',4):TONE,('你好',3):QUIET})):
            self.assertEqual(b''.join(voice.request('你好',4).blocks()),TONE)
            self.assertEqual(b''.join(voice.request('你好',3).blocks()),QUIET)
