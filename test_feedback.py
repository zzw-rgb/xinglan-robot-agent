import unittest
import sys

@unittest.skipIf(sys.platform=='win32','The feedback adapter runs on Linux')
class FeedbackErrors(unittest.TestCase):
    def test_errors(self):
        from feedback_only import failure
        for message,label in [(b'libfranka: Connection to FCI refused.', '1337'),
                              (b'FR3 already connected.', '占用'),
                              (b'FR3 socket inspection failed', '未能检查'),
                              (b'libfranka: Connection timeout.', '超时'),
                              (b'libfranka: incompatible version', '版本'),
                              (b'docker: unavailable', '容器'),
                              (b'unknown', '设备日志')]:
            with self.subTest(message=message):
                result=failure(message+b' example-internal-path')
                self.assertIn(label,result)
                self.assertNotIn('example-internal-path',result)
