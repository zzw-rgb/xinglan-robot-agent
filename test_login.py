"""UI-only regression tests with no device and no SSH."""
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS
from PyQt5.QtWidgets import QApplication,QDialog
from PyQt5.QtCore import QProcess
from login import Login
from rua_actions import commands
from qwen import skyRoute

class LoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_fail_closed(self):
        for reply,status in [(b'OK',255),(b'',0),(b'OK\nERROR',0),(b'WAIT 20',1),(b'NO',1)]:
            d=Login();p=d.proc=Mock();p.readAllStandardOutput.return_value=reply
            d.finish(p,status)
            self.assertFalse(d.ok)
            self.assertTrue(d.message)
            d.close()
    def test_stale(self):
        d=Login();d.finish(Mock(),0)
        self.assertFalse(d.ok)
        d.close()
    def test_live_control_words(self):
        for t in ('开启真机控制','打开真机控制','启动机械臂控制','打开真机手控'):
            self.assertEqual(commands(t),('live',),t);self.assertEqual(skyRoute(t,True),'console')
        self.assertEqual(commands('关闭真机控制'),('live_off',))
        self.assertEqual(commands('打开真机'),('connect',))
        self.assertFalse(commands('不要开启真机控制'))
