"""Regression tests for desktop configuration, dispatch and approvals."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from client.config import ROOT, resolve_models_dir
from server.approval import contains_sensitive_command, voice_decision


class ApprovalTests(unittest.TestCase):
    def test_only_standalone_replies_grant_approval(self):
        for reply in ("确认执行。", "好！", " YES "):
            self.assertIs(voice_decision(reply), True)
        for reply in ("不要执行", "不可以", "不行", "不同意", "取消"):
            self.assertIs(voice_decision(reply), False)
        for reply in ("执行什么？", "好像有问题", "yesterday", "可以吗？"):
            self.assertIsNone(voice_decision(reply))

    def test_mixed_batch_checks_every_command(self):
        actions = [{"act": "click"}, {"act": "bg_subtask", "cmd": "Get-Date"}]
        self.assertFalse(contains_sensitive_command(actions))
        actions.append({"act": "bg_subtask", "cmd": "Restart-Computer"})
        self.assertTrue(contains_sensitive_command(actions))


class ConfigTests(unittest.TestCase):
    def test_relative_paths_are_checkout_relative(self):
        for value, expected in (("", "client/models"), ("custom", "custom")):
            with patch.dict(os.environ, QWENDIVE_MODELS_DIR=value):
                self.assertEqual(resolve_models_dir(), ROOT / expected)

    def test_absolute_path_is_preserved(self):
        path = Path.home() / "models"
        with patch.dict(os.environ, QWENDIVE_MODELS_DIR=str(path)):
            self.assertEqual(resolve_models_dir(), path)


@unittest.skipUnless(sys.platform == "win32", "Windows shortcut APIs")
class LauncherTests(unittest.TestCase):
    def test_known_apps_and_focus_fallback(self):
        from client.local_shortcuts import launch_known_app

        with patch("subprocess.Popen") as spawn, patch("os.startfile") as start:
            self.assertTrue(launch_known_app("计算器"))
            self.assertEqual(spawn.call_args.args[0], ["calc.exe"])
            self.assertTrue(launch_known_app("settings"))
            start.assert_called_once_with("ms-settings:")
            self.assertFalse(launch_known_app("unknown window"))
            spawn.assert_called_once()
