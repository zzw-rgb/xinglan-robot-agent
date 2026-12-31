"""QwenDive (千跃) v1.0 — Full-Duplex Edge-Speech + Vision + UIA Desktop Co-Pilot powered by Qwen4-35B.

All 6 Architectural Pillars Integrated:
  [P0.1] On-Device Streaming SenseVoice-Small int8 + Silero VAD v5 (~20-45 ms CPU, 0 KB/s voice WAN, native AED/SER!)
  [P0.2] Zero-LLM Local Everyday Shortcuts (<20 ms local OS actions without touching WAN/35B)
  [P1.1] 5-Second Personal Voiceprint Lock (CAM++ 3D-Speaker ONNX, ~15 ms CPU, blocks strangers/TV/roommates!)
  [P1.2] Vision + Windows Native UI Automation (UIA) Control Tree Fusion (exact clickable coordinates!)
  [P2.1] Fast Mode vs Planning Mode + Non-Blocking Background Sub-Tasks (safe local Shell/CLI!)
  [P2.2] Bidirectional User-and-Agent Screen Draw Mode (Alt+D draw red ink -> composite onto frame -> Qwen4!)
  [P2.3] Persistent Local SQLite Episodic Computer Memory (~/.qwendive/memory.db, time-range & keyword recall!)
  + Privacy-First Tray Standby Default (OS mic handle CLOSED & ffmpeg OFF until woken) + Zero-Drift 1:1 Skydive UI!
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import ctypes
import ctypes.wintypes as wt
import glob
import io
import json
import math
import os
import queue
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice as sd
import websockets
from PIL import Image, ImageDraw, ImageGrab
from PyQt5 import QtCore, QtGui, QtWidgets

# Support launching directly (`python qwendive_app.py`) or as module (`python -m client.qwendive_app`)
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from edge_audio import LocalSenseVoiceEngine, LocalSileroVAD
from local_shortcuts import launch_known_app, try_execute_local_shortcut
from memory_store import LocalMemoryStore
from subtask_runner import BackgroundSubtaskRunner
from uia_inspector import extract_foreground_uia

# ---- 64-Bit Safe Win32 DPI-Aware + Screen Exclusion + Fast BitBlt + Direct Unicode Input ----
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
WDA_EXCLUDEFROMCAPTURE = 0x00000011

try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_MAP: dict[str, int] = {
    "backspace": 0x08, "bs": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12,
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "delete": 0x2E, "del": 0x2E, "win": 0x5B, "lwin": 0x5B, "super": 0x5B, "cmd": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[_c] = ord(_c.upper())

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
        ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("union", _INPUT_UNION)]


def exclude_hwnd_from_capture(hwnd: int) -> None:
    try:
        user32.SetWindowDisplayAffinity(wt.HWND(hwnd), wt.DWORD(WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        pass


def get_screen_size() -> tuple[int, int]:
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def get_cursor_pos() -> tuple[int, int]:
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def is_failsafe_corner() -> bool:
    x, y = get_cursor_pos()
    return x <= 4 and y <= 4


def _get_proc_name_for_hwnd(hwnd: int) -> str:
    try:
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(260)
            sz = wt.DWORD(260)
            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                return os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(hproc)
    except Exception:
        pass
    return ""


def focus_open_window(query: str) -> tuple[bool, str]:
    """Bring ANY already-open/minimized Windows desktop app to foreground in ~5 ms by process name OR title!"""
    q = (query or "").strip().lower()
    if not q:
        return False, "空窗口名"
    # Normalize common aliases / ASR spellings
    q_norm = re.sub(r"[\s\-_\.]+", "", q)
    alias_map = {
        "antigravity": ("antigravity",),
        "安gravity": ("antigravity",),
        "edge": ("msedge", "edge"),
        "浏览器": ("msedge", "chrome"),
        "chrome": ("chrome",),
        "vscode": ("code", "visual studio code"),
        "记事本": ("notepad",),
        "计算器": ("calculator", "calc"),
        "微信": ("wechat", "weixin"),
        "终端": ("windowsterminal", "powershell", "cmd"),
    }
    needles = alias_map.get(q_norm, (q, q_norm))

    matches: list[tuple[int, int, str]] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n < 1 or n > 200:
            return True
        b = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, b, n + 1)
        title = b.value.strip()
        if not title or "QwenDive" in title or title in ("Program Manager", "Default IME"):
            return True
        pname = _get_proc_name_for_hwnd(hwnd)
        p_low = re.sub(r"[\s\-_\.]+", "", pname.lower())
        t_low = re.sub(r"[\s\-_\.]+", "", title.lower())
        for nd in needles:
            nd_c = re.sub(r"[\s\-_\.]+", "", nd.lower())
            if nd_c and (nd_c in p_low or nd_c in t_low):
                # Prefer process-name exact/substring match (score 2) over title match (score 1)
                score = 2 if nd_c in p_low else 1
                matches.append((score, int(hwnd), f"{pname} | {title[:40]}"))
                break
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass

    if not matches:
        return False, f"未找到已打开窗口:{query}"
    matches.sort(key=lambda x: x[0], reverse=True)
    _, hwnd, desc = matches[0]
    try:
        SW_RESTORE = 9
        if user32.IsIconic(wt.HWND(hwnd)):
            user32.ShowWindow(wt.HWND(hwnd), SW_RESTORE)
        # Reliable Windows foreground activation even when called from background process
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(wt.HWND(fg), None) if fg else 0
        tgt_tid = user32.GetWindowThreadProcessId(wt.HWND(hwnd), None)
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        if tgt_tid and tgt_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, tgt_tid, True)
        user32.BringWindowToTop(wt.HWND(hwnd))
        user32.SetForegroundWindow(wt.HWND(hwnd))
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        if tgt_tid and tgt_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, tgt_tid, False)
        return True, desc
    except Exception as e:
        return False, f"切换窗口失败:{e}"


def get_window_context(include_uia: bool = False) -> dict[str, Any]:
    sw, sh = get_screen_size()
    fg_hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(fg_hwnd, buf, 256)
    fg_proc = _get_proc_name_for_hwnd(int(fg_hwnd))
    fg_title = buf.value.strip()
    if fg_proc:
        fg_title = f"{fg_proc} | {fg_title}"

    wins: list[str] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if 1 <= n < 140:
                b = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, b, n + 1)
                t = b.value.strip()
                if t and "QwenDive" not in t and "SkyQwen4" not in t and t not in ("Program Manager", "Default IME"):
                    pn = _get_proc_name_for_hwnd(int(hwnd))
                    entry = f"{pn} | {t[:56]}" if pn else t[:64]
                    if entry not in wins:
                        wins.append(entry)
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        pass
    cx, cy = get_cursor_pos()
    ctx: dict[str, Any] = {
        "screen_w": sw,
        "screen_h": sh,
        "foreground_title": fg_title,
        "open_windows": wins[:14],
        "cursor_xy": [cx, cy],
    }
    if include_uia:
        ctx["uia"] = extract_foreground_uia(max_elements=28, max_depth=16, time_budget_ms=90.0)
    return ctx


def _send_mouse(flags: int, abs_x: int = 0, abs_y: int = 0, data: int = 0) -> None:
    inp = INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=MOUSEINPUT(abs_x, abs_y, data, flags, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _send_vk(vk: int, up: bool = False) -> None:
    inp = INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_unicode_direct(text: str) -> None:
    batch: list[INPUT] = []

    def _flush() -> None:
        if not batch:
            return
        arr = (INPUT * len(batch))(*batch)
        user32.SendInput(len(batch), arr, ctypes.sizeof(INPUT))
        batch.clear()
        time.sleep(0.004)

    for ch in text:
        if ch == "\n":
            _flush()
            _send_vk(0x0D, up=False)
            _send_vk(0x0D, up=True)
            time.sleep(0.006)
            continue
        code = ord(ch)
        if code <= 0xFFFF:
            batch.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0))))
            batch.append(INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))))
            if len(batch) >= 32:
                _flush()
    _flush()


def move_cursor_smooth(tx: int, ty: int, steps: int = 5) -> None:
    sx, sy = get_cursor_pos()
    sw, sh = get_screen_size()
    for i in range(1, steps + 1):
        if is_failsafe_corner():
            raise RuntimeError("已急停 (鼠标移至左上角)")
        px = int(sx + (tx - sx) * (i / steps))
        py = int(sy + (ty - sy) * (i / steps))
        nx = int(px * 65535 / max(1, sw - 1))
        ny = int(py * 65535 / max(1, sh - 1))
        _send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, nx, ny)
        time.sleep(0.004)


def press_hotkey(keys: list[str]) -> None:
    vks = [VK_MAP[k.lower().strip()] for k in keys if k.lower().strip() in VK_MAP]
    if not vks:
        return
    for vk in vks:
        _send_vk(vk, up=False)
        time.sleep(0.008)
    time.sleep(0.016)
    for vk in reversed(vks):
        _send_vk(vk, up=True)
        time.sleep(0.008)


def capture_frame_with_user_ink(strokes_norm: list[list[tuple[float, float]]]) -> tuple[str, Image.Image]:
    """Capture crisp 1920x1080 desktop frame and composite the user's hand-drawn coral-red ink onto it."""
    im = ImageGrab.grab(all_screens=False).convert("RGB")
    if im.size != (1920, 1080):
        im = im.resize((1920, 1080), Image.Resampling.BILINEAR)
    if strokes_norm:
        dr = ImageDraw.Draw(im)
        w, h = im.size
        for stroke in strokes_norm:
            if len(stroke) >= 2:
                pts = [(int(px * w), int(py * h)) for px, py in stroke]
                dr.line(pts, fill=(239, 68, 68), width=5)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=82)
    return base64.b64encode(buf.getvalue()).decode("ascii"), im


def execute_action_batch(
    actions: list[dict[str, Any]],
    abort_event: threading.Event,
    subtask_runner: BackgroundSubtaskRunner | None = None,
    memory: LocalMemoryStore | None = None,
) -> dict[str, Any]:
    sw, sh = get_screen_size()
    details: list[str] = []
    extra_notes: list[str] = []
    try:
        for a in actions:
            if abort_event.is_set() or is_failsafe_corner():
                return {"ok": False, "error": "已急停"}
            act = str(a.get("act", "")).lower()
            x_n = max(0, min(1000, int(a.get("x", 500))))
            y_n = max(0, min(1000, int(a.get("y", 500))))
            px, py = int(x_n / 1000.0 * sw), int(y_n / 1000.0 * sh)

            if act == "focus_window":
                target = str(a.get("app") or a.get("title") or a.get("label") or "").strip()
                ok_f, desc_f = focus_open_window(target)
                details.append(f"focus:{desc_f if ok_f else 'NOT_FOUND:' + target}")
                time.sleep(0.18)
            elif act == "open_app":
                app_spec = str(a.get("app", "")).strip()
                if not launch_known_app(app_spec):
                    # Preserve focus-first behavior for apps outside the shortcut map.
                    ok_f, desc_f = focus_open_window(app_spec)
                    if ok_f:
                        details.append(f"focus_existing:{desc_f}")
                        time.sleep(0.16)
                        continue
                    os.startfile(app_spec)
                details.append(f"open:{app_spec}")
                time.sleep(0.18)
            elif act == "bg_subtask":
                cmd = str(a.get("cmd", "")).strip()
                title = str(a.get("title") or a.get("label") or "后台子任务")[:36]
                if cmd and subtask_runner is not None:
                    tid = subtask_runner.submit_shell(title=title, command=cmd)
                    details.append(f"bg_subtask:{title}({tid})")
            elif act == "recall_memory":
                if memory is not None:
                    q = str(a.get("query", ""))
                    mins = a.get("minutes")
                    hits = memory.search(query=q, minutes_ago=float(mins) if mins else None, limit=5)
                    summary = "; ".join(f"[{h['time_str'][11:16]} {h['fg_window'][:14]}] {h['user_text'][:28]}" for h in hits)
                    extra_notes.append(summary or "无匹配记录")
                    details.append(f"recall:{len(hits)}")
            elif act == "wait":
                ms = max(40, min(1200, int(a.get("ms", 400))))
                t_end = time.perf_counter() + ms / 1000.0
                while time.perf_counter() < t_end:
                    if abort_event.is_set():
                        return {"ok": False, "error": "已中断"}
                    time.sleep(0.03)
                details.append(f"wait:{ms}ms")
            elif act == "click":
                move_cursor_smooth(px, py)
                _send_mouse(MOUSEEVENTF_LEFTDOWN)
                time.sleep(0.015)
                _send_mouse(MOUSEEVENTF_LEFTUP)
                details.append(f"click({px},{py})")
                time.sleep(0.05)
            elif act == "double_click":
                move_cursor_smooth(px, py)
                for _ in range(2):
                    _send_mouse(MOUSEEVENTF_LEFTDOWN)
                    time.sleep(0.015)
                    _send_mouse(MOUSEEVENTF_LEFTUP)
                    time.sleep(0.03)
                details.append(f"dblclick({px},{py})")
                time.sleep(0.06)
            elif act == "right_click":
                move_cursor_smooth(px, py)
                _send_mouse(MOUSEEVENTF_RIGHTDOWN)
                time.sleep(0.015)
                _send_mouse(MOUSEEVENTF_RIGHTUP)
                details.append(f"rclick({px},{py})")
                time.sleep(0.06)
            elif act == "type":
                click_first = bool(a.get("click_first", True))
                if click_first and (x_n != 500 or y_n != 500):
                    move_cursor_smooth(px, py)
                    _send_mouse(MOUSEEVENTF_LEFTDOWN)
                    time.sleep(0.015)
                    _send_mouse(MOUSEEVENTF_LEFTUP)
                    time.sleep(0.04)
                if a.get("clear"):
                    press_hotkey(["ctrl", "a"])
                    time.sleep(0.02)
                    press_hotkey(["backspace"])
                    time.sleep(0.02)
                txt = str(a.get("text", ""))
                if txt:
                    type_unicode_direct(txt)
                    time.sleep(0.025)
                if a.get("press_enter"):
                    press_hotkey(["enter"])
                    time.sleep(0.04)
                details.append(f"type:{txt[:20]!r}")
            elif act == "hotkey":
                ks = [str(k) for k in (a.get("keys") or [])]
                press_hotkey(ks)
                details.append(f"hotkey:{'+'.join(ks)}")
                time.sleep(0.06)
            elif act == "scroll":
                move_cursor_smooth(px, py, steps=3)
                dy = int(a.get("dy", -400))
                _send_mouse(MOUSEEVENTF_WHEEL, data=ctypes.c_uint32(dy).value)
                details.append(f"scroll:{dy}")
                time.sleep(0.06)

        time.sleep(0.22)
        return {
            "ok": True,
            "detail": ", ".join(details),
            "memory_notes": " | ".join(extra_notes),
            "win_ctx": get_window_context(include_uia=True),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ---- Instant Native Windows SAPI5 Speaker (<20 ms Chinese voice, zero garble!) ----
class InstantWindowsSpeaker:
    def __init__(self, on_state_cb):
        self._on_state = on_state_cb
        self._q: queue.Queue[tuple[str, str]] = queue.Queue()
        self._voice: Any = None
        self._speaking = False
        threading.Thread(target=self._run_sta, daemon=True).start()

    def _run_sta(self):
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            v = win32com.client.Dispatch("SAPI.SpVoice")
            voices = v.GetVoices()
            for i in range(voices.Count):
                desc = voices.Item(i).GetDescription()
                if "Huihui" in desc or "Chinese" in desc or "Xiaoxiao" in desc:
                    v.Voice = voices.Item(i)
                    break
            v.Rate = 2
            v.Volume = 95
            self._voice = v
        except Exception:
            self._voice = None
            return

        while True:
            cmd, text = self._q.get()
            if cmd == "stop":
                try:
                    self._voice.Speak("", 1 | 2)
                except Exception:
                    pass
                if self._speaking:
                    self._speaking = False
                    self._on_state(False)
            elif cmd == "speak" and text:
                self._speaking = True
                self._on_state(True)
                try:
                    self._voice.Speak(text, 2)
                except Exception:
                    pass
                finally:
                    self._speaking = False
                    self._on_state(False)

    def speak(self, text: str) -> None:
        self._q.put(("speak", text))

    def stop(self) -> None:
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        if self._voice is not None:
            try:
                self._voice.Speak("", 1 | 2)
            except Exception:
                pass
        self._q.put(("stop", ""))


# ---- Full-Screen Sky-Blue Border Glow + Bidirectional User/Agent Screen Draw Overlay ----
class QwenDiveOverlay(QtWidgets.QWidget):
    """Click-through transparent overlay when normal; switches to interactive red-ink Draw Mode on Alt+D!"""

    sig_user_drew = QtCore.pyqtSignal(int)  # number of strokes currently on screen

    def __init__(self):
        super().__init__()
        self.setWindowTitle("QwenDive-Overlay")
        self._base_flags = (
            QtCore.Qt.FramelessWindowHint
            | QtCore.Qt.WindowStaysOnTopHint
            | QtCore.Qt.Tool
        )
        self.draw_mode = False
        self.setWindowFlags(self._base_flags | QtCore.Qt.WindowTransparentForInput)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(QtWidgets.QApplication.primaryScreen().geometry())

        self.agent_state = "listening"
        self.rms = 0.0
        self._phase = 0.0
        self._items: list[dict[str, Any]] = []
        self._callouts: list[dict[str, Any]] = []  # Contextual floating multi-line text cards anywhere on screen!
        self._user_strokes: list[list[tuple[float, float]]] = []
        self._cur_stroke: list[tuple[float, float]] | None = None

        t = QtCore.QTimer(self)
        t.timeout.connect(self._tick)
        t.start(33)

    def showEvent(self, ev):
        super().showEvent(ev)
        exclude_hwnd_from_capture(int(self.winId()))

    def set_draw_mode(self, enabled: bool) -> None:
        if self.draw_mode == enabled:
            return
        self.draw_mode = enabled
        was_vis = self.isVisible()
        if enabled:
            self.setWindowFlags(self._base_flags)
            self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, False)
            self.setCursor(QtCore.Qt.CrossCursor)
        else:
            self.setWindowFlags(self._base_flags | QtCore.Qt.WindowTransparentForInput)
            self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            self.unsetCursor()
        if was_vis:
            self.show()
            exclude_hwnd_from_capture(int(self.winId()))
            if enabled:
                self.raise_()
        self.update()

    def get_and_clear_user_strokes(self) -> list[list[tuple[float, float]]]:
        strokes = list(self._user_strokes)
        if strokes:
            self._user_strokes.clear()
            self.update()
            self.sig_user_drew.emit(0)
        return strokes

    def has_user_strokes(self) -> bool:
        return bool(self._user_strokes)

    def clear_user_strokes(self) -> None:
        self._user_strokes.clear()
        self._cur_stroke = None
        self.update()
        self.sig_user_drew.emit(0)

    def mousePressEvent(self, ev):
        if self.draw_mode and ev.button() == QtCore.Qt.LeftButton:
            w, h = max(1, self.width()), max(1, self.height())
            pt = (ev.x() / w, ev.y() / h)
            self._cur_stroke = [pt]
            self._user_strokes.append(self._cur_stroke)
            self.update()
        elif self.draw_mode and ev.button() == QtCore.Qt.RightButton:
            self.set_draw_mode(False)

    def mouseMoveEvent(self, ev):
        if self.draw_mode and self._cur_stroke is not None and (ev.buttons() & QtCore.Qt.LeftButton):
            w, h = max(1, self.width()), max(1, self.height())
            self._cur_stroke.append((ev.x() / w, ev.y() / h))
            self.update()

    def mouseReleaseEvent(self, _ev):
        if self.draw_mode and self._cur_stroke is not None:
            self._cur_stroke = None
            self.sig_user_drew.emit(len(self._user_strokes))
            # Auto-exit interactive pen mode after finishing stroke so user can immediately keep using PC!
            self.set_draw_mode(False)

    def set_state(self, st: str):
        self.agent_state = st

    def set_rms(self, r: float):
        self.rms = r

    def add_annotation(self, x_norm: int, y_norm: int, label: str, kind: str = "circle", duration_ms: int = 2800):
        now = time.perf_counter()
        self._items.append(
            {
                "x": max(0, min(1000, x_norm)) / 1000.0,
                "y": max(0, min(1000, y_norm)) / 1000.0,
                "label": label,
                "kind": kind,
                "born": now,
                "until": now + duration_ms / 1000.0,
            }
        )
        self._items = self._items[-5:]
        self.update()

    def add_callout(
        self,
        x_norm: int,
        y_norm: int,
        title: str,
        text: str,
        circle: bool = True,
        duration_ms: int = 10000,
    ):
        """Spawn a sleek frosted-glass multi-line text card anchored right BESIDE `(x_norm, y_norm)` anywhere on screen!"""
        now = time.perf_counter()
        self._callouts.append(
            {
                "x": max(0, min(1000, x_norm)) / 1000.0,
                "y": max(0, min(1000, y_norm)) / 1000.0,
                "title": (title or "QwenDive").strip()[:32],
                "text": (text or "").strip()[:240],
                "circle": bool(circle),
                "born": now,
                "until": now + max(2500, duration_ms) / 1000.0,
            }
        )
        self._callouts = self._callouts[-3:]
        self.update()

    def clear_annotations(self):
        self._items.clear()
        self._callouts.clear()
        self.clear_user_strokes()
        self.update()

    def _tick(self):
        now = time.perf_counter()
        self._items = [it for it in self._items if it["until"] > now]
        self._callouts = [c for c in self._callouts if c["until"] > now]
        self._phase += 0.07
        self.update()

    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        # Subtle semi-transparent capture scrim ONLY while actively drawing with pen
        if self.draw_mode:
            p.fillRect(0, 0, w, h, QtGui.QColor(15, 23, 42, 24))

        # 1. Full-Screen Inward Sky-Blue Border Glow (amber-coral border when Draw Mode active!)
        if self.agent_state != "idle" or self.draw_mode:
            pulse = 0.65 + 0.35 * math.sin(self._phase)
            boost = min(1.0, self.rms * 14.0) if self.agent_state == "user_speaking" else (0.6 if self.agent_state in ("acting", "speaking") else 0.15)
            alpha_edge = int(min(175, 72 + 55 * pulse + 45 * boost))
            edge_w = int(12 + 4 * pulse)

            if self.draw_mode:
                base_col = QtGui.QColor(239, 68, 68, 175)
            elif self.agent_state == "user_speaking":
                base_col = QtGui.QColor(34, 211, 238, alpha_edge)
            elif self.agent_state == "acting":
                base_col = QtGui.QColor(56, 189, 248, min(195, alpha_edge + 25))
            elif self.agent_state == "speaking":
                base_col = QtGui.QColor(99, 102, 241, alpha_edge)
            else:
                base_col = QtGui.QColor(56, 189, 248, int(alpha_edge * 0.72))
            zero_col = QtGui.QColor(base_col.red(), base_col.green(), base_col.blue(), 0)

            p.setPen(QtCore.Qt.NoPen)
            for rect, gargs in (
                ((0, 0, w, edge_w), (0, 0, 0, edge_w)),
                ((0, h - edge_w, w, edge_w), (0, h, 0, h - edge_w)),
                ((0, 0, edge_w, h), (0, 0, edge_w, 0)),
                ((w - edge_w, 0, edge_w, h), (w, 0, w - edge_w, 0)),
            ):
                g = QtGui.QLinearGradient(*gargs)
                g.setColorAt(0, base_col)
                g.setColorAt(1, zero_col)
                p.fillRect(*rect, g)

        # 2. User Hand-Drawn Red Ink Strokes (Bidirectional Draw Mode!)
        if self._user_strokes:
            p.setBrush(QtCore.Qt.NoBrush)
            p.setPen(QtGui.QPen(QtGui.QColor(239, 68, 68, 240), 3.6, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
            for stroke in self._user_strokes:
                if len(stroke) >= 2:
                    path = QtGui.QPainterPath()
                    path.moveTo(stroke[0][0] * w, stroke[0][1] * h)
                    for px, py in stroke[1:]:
                        path.lineTo(px * w, py * h)
                    p.drawPath(path)

        # 3. AI On-Screen Coral Loop + Curved Blue Arrow + Click Ripples
        now = time.perf_counter()
        for it in self._items:
            cx, cy = int(it["x"] * w), int(it["y"] * h)
            age = max(0.0, now - it["born"])
            if it["kind"] == "circle":
                path = QtGui.QPainterPath()
                rx, ry = 46, 26
                pts = 44
                for i in range(pts + 4):
                    ang = (i / pts) * math.pi * 2.0
                    wobble = 1.0 + 0.06 * math.sin(ang * 3.0 + 0.7) + 0.04 * math.cos(ang * 2.0)
                    px, py = cx + math.cos(ang) * rx * wobble, cy + math.sin(ang) * ry * wobble
                    if i == 0:
                        path.moveTo(px, py)
                    else:
                        path.lineTo(px, py)
                p.setBrush(QtCore.Qt.NoBrush)
                p.setPen(QtGui.QPen(QtGui.QColor(239, 68, 68, 235), 2.8, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
                p.drawPath(path)

                ax0, ay0 = cx + rx + 54, max(40, cy - 38)
                ax1, ay1 = cx + rx + 6, cy - 6
                ap = QtGui.QPainterPath(QtCore.QPointF(ax0, ay0))
                ap.quadTo(QtCore.QPointF(cx + rx + 36, cy - 36), QtCore.QPointF(ax1, ay1))
                p.setPen(QtGui.QPen(QtGui.QColor(59, 130, 246, 235), 2.5, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.drawPath(ap)
                p.drawLine(QtCore.QPointF(ax1, ay1), QtCore.QPointF(ax1 + 10, ay1 - 7))
                p.drawLine(QtCore.QPointF(ax1, ay1), QtCore.QPointF(ax1 + 11, ay1 + 4))
            else:
                prog = min(1.0, age / 0.55)
                rad = int(12 + 26 * prog)
                a_fade = int(220 * (1.0 - prog * 0.7))
                p.setBrush(QtCore.Qt.NoBrush)
                p.setPen(QtGui.QPen(QtGui.QColor(56, 189, 248, a_fade), 2.6))
                p.drawEllipse(QtCore.QPoint(cx, cy), rad, rad)

            lbl = it["label"]
            if lbl:
                font = QtGui.QFont("Microsoft YaHei UI", 9, QtGui.QFont.DemiBold)
                p.setFont(font)
                fm = QtGui.QFontMetrics(font)
                tw = fm.horizontalAdvance(lbl) + 18
                th = 24
                lx = min(w - tw - 18, max(18, cx - tw // 2))
                ly = min(h - th - 18, cy + 32)
                p.setBrush(QtGui.QColor(12, 12, 16, 224))
                p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 42), 1.0))
                p.drawRoundedRect(lx, ly, tw, th, 8, 8)
                p.setPen(QtGui.QColor(248, 250, 252))
                p.drawText(QtCore.QRect(lx, ly, tw, th), QtCore.Qt.AlignCenter, lbl)

        # 4. Anywhere-on-Screen Contextual Floating Callout Cards (beside described area, auto-avoiding edges!)
        for co in self._callouts:
            cx, cy = int(co["x"] * w), int(co["y"] * h)
            rem = max(0.0, co["until"] - now)
            alpha_f = max(0.0, min(1.0, rem / 0.6)) if rem < 0.6 else 1.0

            # Optional hand-drawn coral-red loop around the target being described
            if co["circle"]:
                path = QtGui.QPainterPath()
                rx, ry = 54, 30
                pts = 44
                for i in range(pts + 4):
                    ang = (i / pts) * math.pi * 2.0
                    wobble = 1.0 + 0.055 * math.sin(ang * 3.0 + 0.6) + 0.035 * math.cos(ang * 2.0)
                    px, py = cx + math.cos(ang) * rx * wobble, cy + math.sin(ang) * ry * wobble
                    if i == 0:
                        path.moveTo(px, py)
                    else:
                        path.lineTo(px, py)
                p.setBrush(QtCore.Qt.NoBrush)
                p.setPen(QtGui.QPen(QtGui.QColor(239, 68, 68, int(242 * alpha_f)), 3.0, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
                p.drawPath(path)

            # Measure wrapped multi-line Chinese+English card height cleanly using QTextDocument
            title_font = QtGui.QFont("Microsoft YaHei UI", 10, QtGui.QFont.Bold)
            body_font = QtGui.QFont("Microsoft YaHei UI", 10)
            card_w = min(380, max(250, int(w * 0.26)))
            pad = 15
            wrap_flags = QtCore.Qt.TextWordWrap | QtCore.Qt.TextWrapAnywhere
            fm_body = QtGui.QFontMetrics(body_font)
            body_rect = fm_body.boundingRect(0, 0, card_w - pad * 2, 480, wrap_flags, co["text"])
            title_h = 24 if co["title"] else 0
            card_h = pad * 2 + title_h + body_rect.height() + 10

            # Smart offset placement: sit cleanly BELOW-RIGHT (or ABOVE/LEFT near edges) so we don't cover horizontal text!
            offset_x = 84 if co["circle"] else 20
            if cx + offset_x + card_w <= w - 24:
                bx = cx + offset_x
                anchor_x = bx
            elif cx - offset_x - card_w >= 24:
                bx = cx - offset_x - card_w
                anchor_x = bx + card_w
            else:
                bx = max(24, min(w - card_w - 24, cx - card_w // 2))
                anchor_x = bx + card_w // 2
            pref_y = (cy + 38) if (cy + 38 + card_h <= h - 28) else (cy - card_h - 38)
            by = max(116, min(h - card_h - 24, pref_y))
            anchor_y = by + min(26, card_h // 2)

            # Sleek curved sky-blue connector arrow with open-V arrowhead pointing to circled target
            if co["circle"]:
                tx = cx + (58 if anchor_x > cx else -58)
                ty = cy + 6
                cp_x = (anchor_x + tx) / 2.0
                cp_y = min(anchor_y, ty) - 22
                conn = QtGui.QPainterPath(QtCore.QPointF(anchor_x, anchor_y))
                conn.quadTo(QtCore.QPointF(cp_x, cp_y), QtCore.QPointF(tx, ty))
                p.setBrush(QtCore.Qt.NoBrush)
                p.setPen(QtGui.QPen(QtGui.QColor(56, 189, 248, int(235 * alpha_f)), 2.4, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.drawPath(conn)
                dx_s = 10 if anchor_x > cx else -10
                p.drawLine(QtCore.QPointF(tx, ty), QtCore.QPointF(tx + dx_s, ty - 6))
                p.drawLine(QtCore.QPointF(tx, ty), QtCore.QPointF(tx + dx_s, ty + 7))

            # Frosted dark glass callout card with luminous sky-blue rim
            p.setBrush(QtGui.QColor(11, 16, 28, int(242 * alpha_f)))
            p.setPen(QtGui.QPen(QtGui.QColor(56, 189, 248, int(195 * alpha_f)), 1.5))
            p.drawRoundedRect(bx, by, card_w, card_h, 14, 14)

            cur_y = by + pad
            if co["title"]:
                p.setFont(title_font)
                p.setPen(QtGui.QColor(56, 189, 248, int(255 * alpha_f)))
                p.drawText(QtCore.QRect(bx + pad, cur_y, card_w - pad * 2, title_h), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, f"✦ {co['title']}")
                cur_y += title_h + 4

            p.setFont(body_font)
            p.setPen(QtGui.QColor(248, 250, 252, int(252 * alpha_f)))
            p.drawText(QtCore.QRect(bx + pad, cur_y, card_w - pad * 2, body_rect.height() + 12), wrap_flags, co["text"])


# ---- Iconic 7-Lobe Scalloped QwenDive Cloud Orb ----
class QwenDiveOrb(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(68, 68)
        self.state = "listening"
        self.rms = 0.0
        self._phase = 0.0
        t = QtCore.QTimer(self)
        t.timeout.connect(self._anim)
        t.start(33)

    def _anim(self):
        self._phase += 0.09
        self.update()

    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        cx, cy = 34.0, 34.0
        energy = (
            min(1.0, self.rms * 14.0)
            if self.state == "user_speaking"
            else (0.55 if self.state in ("acting", "speaking") else 0.12)
        )
        base_r = 24.5 + 2.4 * energy + 1.0 * math.sin(self._phase)
        lobe_amp = 2.4 + 0.6 * energy
        rot = self._phase * (0.28 if self.state in ("acting", "speaking") else 0.08)

        cloud = QtGui.QPainterPath()
        for i in range(121):
            th = (i / 120.0) * math.pi * 2.0
            r = base_r + lobe_amp * math.cos(7.0 * (th - rot))
            px, py = cx + math.cos(th) * r, cy + math.sin(th) * r
            if i == 0:
                cloud.moveTo(px, py)
            else:
                cloud.lineTo(px, py)
        cloud.closeSubpath()

        halo = QtGui.QRadialGradient(cx, cy, 33.5)
        if self.state == "user_speaking":
            halo.setColorAt(0.0, QtGui.QColor(34, 211, 238, 175))
            halo.setColorAt(0.65, QtGui.QColor(56, 189, 248, 85))
            halo.setColorAt(1.0, QtGui.QColor(56, 189, 248, 0))
        elif self.state == "speaking":
            halo.setColorAt(0.0, QtGui.QColor(129, 140, 248, 180))
            halo.setColorAt(0.65, QtGui.QColor(56, 189, 248, 85))
            halo.setColorAt(1.0, QtGui.QColor(99, 102, 241, 0))
        else:
            halo.setColorAt(0.0, QtGui.QColor(56, 189, 248, 150))
            halo.setColorAt(0.65, QtGui.QColor(99, 102, 241, 65))
            halo.setColorAt(1.0, QtGui.QColor(56, 189, 248, 0))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QtCore.QPointF(cx, cy), 33.5, 33.5)

        fill_grad = QtGui.QRadialGradient(cx - 5, cy - 6, base_r + 4)
        fill_grad.setColorAt(0.0, QtGui.QColor(255, 255, 255, 252))
        fill_grad.setColorAt(0.45, QtGui.QColor(210, 242, 255, 242))
        fill_grad.setColorAt(0.80, QtGui.QColor(56, 189, 248, 235))
        fill_grad.setColorAt(1.0, QtGui.QColor(99, 102, 241, 235))
        p.setBrush(fill_grad)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 235), 1.8))
        p.drawPath(cloud)

        tri = QtGui.QPainterPath()
        tri.moveTo(cx - 6.5, cy - 7.5)
        tri.lineTo(cx + 8.5, cy - 1.5)
        tri.lineTo(cx + 1.5, cy + 2.2)
        tri.lineTo(cx - 1.5, cy + 8.5)
        tri.closeSubpath()
        p.setBrush(QtGui.QColor(15, 23, 42, 245))
        p.setPen(QtGui.QPen(QtGui.QColor(15, 23, 42, 245), 2.2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        p.drawPath(tri)


class MinimalStopButton(QtWidgets.QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(22, 22)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setToolTip("停止 / 空闲时休眠回托盘 (Esc · 右键菜单)")
        self._hover = False

    def enterEvent(self, ev):
        self._hover = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hover = False
        self.update()
        super().leaveEvent(ev)

    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        bg = QtGui.QColor(239, 68, 68, 245) if self._hover else QtGui.QColor(34, 34, 42, 245)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 45), 1.0))
        p.setBrush(bg)
        p.drawEllipse(1, 1, 20, 20)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, 245))
        p.drawRoundedRect(QtCore.QRectF(7.2, 7.2, 7.6, 7.6), 1.6, 1.6)


def _find_ffmpeg() -> str | None:
    p = shutil.which("ffmpeg")
    if p:
        return p
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        pattern = os.path.join(
            local_app,
            "Microsoft",
            "WinGet",
            "Packages",
            "Gyan.FFmpeg*",
            "ffmpeg-*",
            "bin",
            "ffmpeg.exe",
        )
        matches = sorted(glob.glob(pattern), reverse=True)
        if matches:
            return matches[0]
    return None


# ---- QwenDive Core Edge-Speech + Dual-Channel H.264 + UIA + Memory + Subtask Worker ----
class QwenDiveWorker(QtCore.QObject):
    sig_state = QtCore.pyqtSignal(str, str)
    sig_caption = QtCore.pyqtSignal(str)
    sig_partial = QtCore.pyqtSignal(str)
    sig_log = QtCore.pyqtSignal(str)
    sig_annotate = QtCore.pyqtSignal(int, int, str, str, int)
    sig_callout = QtCore.pyqtSignal(int, int, str, str, bool, int)
    sig_approval = QtCore.pyqtSignal(str)
    sig_clear_approval = QtCore.pyqtSignal()
    sig_rms = QtCore.pyqtSignal(float)
    sig_ignored = QtCore.pyqtSignal(str, str)
    sig_toggle_draw = QtCore.pyqtSignal()
    sig_voiceprint_status = QtCore.pyqtSignal(bool, str)

    def __init__(self, server_wss: str, token: str, overlay: QwenDiveOverlay):
        super().__init__()
        self.server_wss = server_wss
        self.token = token
        self.overlay = overlay
        self.session_id = "qd-" + uuid.uuid4().hex[:10]
        self.out_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=150)
        self.abort_ev = threading.Event()
        self.session_active = threading.Event()  # DEFAULT OFF (Privacy Tray Standby!)
        self.mic_muted = False
        self.ai_playing = False
        self.voice_reply_enabled = False  # DEFAULT SILENT! QwenDive executes quietly & shows pill text (0 speaker echo!)
        self.annotate_only = False
        self.listen_mode = "smart"
        self.safety_mode = "smart"
        self._stop_all = False
        self._ff_proc: subprocess.Popen | None = None
        self._main_ws: Any = None
        self._video_ws: Any = None
        self._main_loop: asyncio.AbstractEventLoop | None = None
        self._video_loop: asyncio.AbstractEventLoop | None = None
        self.mic_stream_open = False
        self._asr_q: queue.Queue[tuple[np.ndarray, float]] = queue.Queue(maxsize=32)

        self.memory = LocalMemoryStore()
        self.edge_asr = LocalSenseVoiceEngine()
        self.local_vad = LocalSileroVAD()
        self.speaker = InstantWindowsSpeaker(self._on_speaker_state)
        self.subtasks = BackgroundSubtaskRunner(self._on_subtask_done)
        self._last_user_text = ""

    def maybe_speak(self, text: str) -> None:
        """Speak aloud ONLY if user explicitly enabled voice replies; default is SILENT visual feedback!"""
        if self.voice_reply_enabled and text.strip():
            self.speaker.speak(text.strip())

    @property
    def is_active(self) -> bool:
        return self.session_active.is_set()

    def _on_subtask_done(self, task_id: str, title: str, ok: bool, summary: str) -> None:
        tag = "完成" if ok else "异常"
        self.sig_log.emit(f"[后台任务{tag} · {title}] {summary}")
        self.memory.record(fg_window="BackgroundSubtask", user_text=title, ai_reply=summary[:200], actions_summary=f"subtask:{task_id}", mode="plan")
        first_line = summary.splitlines()[1] if len(summary.splitlines()) > 1 else summary
        spoken = f"后台任务{title}已{tag}。" if ok else f"后台任务{title}出现异常。"
        if self.session_active.is_set():
            self.sig_caption.emit(f"✓ {title}: {first_line[:16]}")
            self.maybe_speak(spoken)

    def set_active(self, active: bool) -> None:
        if active:
            self.abort_ev.clear()
            self.session_active.set()
            self.sig_state.emit("listening", "连接中...")
            self.enqueue(
                {
                    "type": "config",
                    "listen_mode": self.listen_mode,
                    "annotate_only": self.annotate_only,
                    "safety_mode": self.safety_mode,
                }
            )
        else:
            self.session_active.clear()
            self.abort_ev.set()
            self.speaker.stop()
            self.subtasks.cancel_all()
            self.sig_clear_approval.emit()
            self.sig_rms.emit(0.0)
            while not self.out_q.empty():
                try:
                    self.out_q.get_nowait()
                except queue.Empty:
                    break
            if self._ff_proc is not None:
                try:
                    self._ff_proc.terminate()
                except Exception:
                    pass
                self._ff_proc = None
            for lp, sock in ((self._main_loop, self._main_ws), (self._video_loop, self._video_ws)):
                if lp is not None and sock is not None:
                    try:
                        asyncio.run_coroutine_threadsafe(sock.close(), lp)
                    except Exception:
                        pass
            self.sig_state.emit("idle", "待机中 (已关麦)")

    def shutdown(self) -> None:
        self._stop_all = True
        self.set_active(False)

    def _on_speaker_state(self, playing: bool) -> None:
        self.ai_playing = playing
        if self.session_active.is_set():
            self.enqueue({"type": "tts_state", "playing": playing})
            if not playing:
                self.sig_state.emit("listening", "聆听中")

    def start(self) -> None:
        threading.Thread(target=lambda: asyncio.run(self._ws_main()), daemon=True).start()
        threading.Thread(target=lambda: asyncio.run(self._ws_video_channel()), daemon=True).start()
        threading.Thread(target=self._run_asr_worker, daemon=True).start()
        threading.Thread(target=self._run_local_edge_mic, daemon=True).start()
        threading.Thread(target=self._run_hotkey_watcher, daemon=True).start()

    def _run_asr_worker(self) -> None:
        """Ordered continuous full-duplex ASR queue — guarantees zero dropped/out-of-order sentences while executing!"""
        while not self._stop_all:
            try:
                audio_f32, peak_r = self._asr_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if not self.session_active.is_set():
                continue
            try:
                self._process_local_utterance(audio_f32, peak_r)
            except Exception as e:
                self.sig_log.emit(f"[ASR异常] {e}")

    def enqueue(self, item: dict[str, Any]) -> None:
        try:
            self.out_q.put_nowait(item)
        except queue.Full:
            pass

    def trigger_stop(self) -> None:
        self.abort_ev.set()
        self.speaker.stop()
        self.sig_clear_approval.emit()
        self.enqueue({"type": "manual_barge_in"})
        self.sig_state.emit("listening", "聆听中")
        time.sleep(0.05)
        self.abort_ev.clear()

    def reset_adaptive_voiceprint(self) -> None:
        self.edge_asr.voiceprint.clear_profile()
        self.sig_voiceprint_status.emit(True, self.edge_asr.voiceprint.status_label)
        self.sig_log.emit("🔄 已重置自适应声纹，将自动从您接下来的 2 条指令静默学习。")

    def toggle_adaptive_voiceprint(self) -> None:
        self.edge_asr.voiceprint.enabled = not self.edge_asr.voiceprint.enabled
        self.sig_voiceprint_status.emit(self.edge_asr.voiceprint.enabled, self.edge_asr.voiceprint.status_label)
        self.sig_log.emit(f"🔐 自适应声纹锁：{self.edge_asr.voiceprint.status_label}")

    def _run_hotkey_watcher(self) -> None:
        """Global shortcuts while Active:
          - Double-Esc (or single Esc while speaking/drawing): Stop / Clear Draw
          - Alt+D: Toggle Bidirectional Red-Ink Draw Mode!
        """
        VK_ESCAPE = 0x1B
        VK_MENU = 0x12
        VK_D = 0x44
        prev_esc = False
        prev_alt_d = False
        last_esc = 0.0
        while not self._stop_all:
            if not self.session_active.is_set():
                time.sleep(0.12)
                prev_esc = False
                prev_alt_d = False
                continue
            esc_down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
            if esc_down and not prev_esc:
                t = time.perf_counter()
                if self.overlay.draw_mode or self.overlay.has_user_strokes():
                    self.overlay.set_draw_mode(False)
                    self.overlay.clear_user_strokes()
                elif self.ai_playing or (t - last_esc) < 0.45:
                    self.trigger_stop()
                last_esc = t
            prev_esc = esc_down

            alt_d_down = bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000) and bool(user32.GetAsyncKeyState(VK_D) & 0x8000)
            if alt_d_down and not prev_alt_d:
                self.sig_toggle_draw.emit()
            prev_alt_d = alt_d_down
            time.sleep(0.03)

    def _process_local_utterance(self, audio_f32: np.ndarray, rms_peak: float) -> None:
        """P0+P1 Full-Duplex Edge Pipeline (runs continuously even while actions execute!):
          1. Adaptive 3-Zone CAM++ Voiceprint (~50 ms) -> blocks clear strangers/TV, never rigidly locks out owner!
          2. Local SenseVoice-Small int8 -> ASR + AED (BGM/Laughter/Cough filter)
          3. Local Zero-LLM Everyday Shortcuts (<20 ms) -> instant OS execution + confirms owner voiceprint!
          4. Otherwise sends ~150-byte UTF-8 JSON with `utt_id` to `01` Qwen4-35B (queued seamlessly if busy!).
        """
        et = self.edge_asr.transcribe_and_verify(audio_f32, 16000, is_partial=False)
        txt = et.text.strip()
        low = txt.lower()
        has_wake = any(w in low for w in ("qwendive", "skydive", "千跃", "问跃", "天问", "小云", "助手"))

        # 1. Flexible Adaptive Voiceprint check: block clear strangers (<0.30) unless loud explicit wake call
        if not et.voiceprint_pass and not (has_wake and rms_peak >= 0.040):
            self.sig_ignored.emit(txt or "(非主人语音)", f"声纹过滤({et.voiceprint_score:.2f})")
            return

        # 2. SenseVoice native AED non-speech rejection (BGM / Laughter / Cough / Applause)
        if et.is_non_speech_event:
            ev = ",".join(et.aed_tags) or "非人声"
            self.sig_ignored.emit(txt or f"[{ev}]", f"声学事件:{ev}")
            return

        if not txt:
            return

        utt_id = uuid.uuid4().hex[:8]
        # Stash owner embedding candidate (will auto-learn ONLY once confirmed as a real command!)
        if et.embedding is not None and rms_peak >= 0.022:
            self.edge_asr.voiceprint.stash_candidate(utt_id, et.embedding)

        self.sig_log.emit(
            f"[端侧 {et.asr_ms:.0f}ms | 声纹:{et.voiceprint_zone}({et.voiceprint_score}) | aed={et.aed_tags}] {txt}"
        )

        # 3. Local <20 ms Everyday Shortcut check
        if self.listen_mode != "wake" or has_wake:
            sc = try_execute_local_shortcut(txt, annotate_only=self.annotate_only)
            if sc.matched:
                if self.edge_asr.voiceprint.confirm_owner_utterance(utt_id):
                    self.sig_voiceprint_status.emit(True, self.edge_asr.voiceprint.status_label)
                self.sig_state.emit("acting", f"[{sc.elapsed_ms:.0f}ms] {sc.label}")
                self.sig_log.emit(f"⚡ [本地快捷 {sc.elapsed_ms:.1f}ms · 0大模型] {sc.label}")
                fg = get_window_context(include_uia=False).get("foreground_title", "")
                self.memory.record(fg_window=fg, user_text=txt, ai_reply=sc.speak, actions_summary=sc.label, mode="shortcut")
                self.maybe_speak(sc.speak)
                self.sig_state.emit("listening", "聆听中")
                return

        # Send the transcript, UI context and recent activity without microphone audio.
        self._last_user_text = txt
        ctx = get_window_context(include_uia=True)
        payload: dict[str, Any] = {
            "type": "local_transcript",
            "utt_id": utt_id,
            "text": txt,
            "asr_ms": round(et.asr_ms, 1),
            "aed_tags": et.aed_tags,
            "emotion": et.emotion,
            "voiceprint_score": et.voiceprint_score,
            "voiceprint_zone": et.voiceprint_zone,
            "rms_peak": round(rms_peak, 4),
            "win_ctx": ctx,
            "memory_recent": self.memory.recent_summary(limit=5),
        }
        if self.overlay.has_user_strokes():
            strokes = self.overlay.get_and_clear_user_strokes()
            b64_ink, _im = capture_frame_with_user_ink(strokes)
            payload["draw_overlay_b64"] = b64_ink
            self.sig_log.emit(f"✏️ 已叠加 {len(strokes)} 笔手绘红圈并发送至 Qwen4-35B")

        self.enqueue(payload)

    def _run_local_edge_mic(self) -> None:
        """TRUE Full-Duplex On-Device VAD + Continuous Recording Loop:
          - NEVER drops user speech while QwenDive is thinking, clicking, typing, or running subtasks!
          - Even if optional voice playback is enabled, loud user barge-in immediately ducks TTS & keeps recording!
        """
        while not self._stop_all:
            if not self.session_active.wait(timeout=0.15):
                continue

            pre_roll: deque[np.ndarray] = deque(maxlen=8)
            utt_chunks: list[np.ndarray] = []
            in_utt = [False]
            speech_frames = [0]
            utt_rms_peak = [0.0]
            active_until = [0.0]
            last_partial_t = [0.0]
            barge_frames = [0]
            self.local_vad.reset()

            def _dispatch_final(chunks: list[np.ndarray], peak_r: float) -> None:
                audio_f32 = np.concatenate(chunks).astype(np.float32)
                try:
                    self._asr_q.put_nowait((audio_f32, peak_r))
                except queue.Full:
                    pass

            def _dispatch_partial(chunks: list[np.ndarray]) -> None:
                if not self.edge_asr.ready:
                    return
                audio_f32 = np.concatenate(chunks).astype(np.float32)

                def _run_p():
                    et = self.edge_asr.transcribe_and_verify(audio_f32, 16000, is_partial=True)
                    if et.text and not et.is_non_speech_event:
                        self.sig_partial.emit(et.text)
                        if any(k in et.text for k in ("停一下", "暂停", "立刻停", "别点", "停止", "取消")):
                            self.trigger_stop()

                threading.Thread(target=_run_p, daemon=True).start()

            def _cb(indata, frames, _t, status):
                if (not self.session_active.is_set()) or self.mic_muted:
                    pre_roll.clear()
                    utt_chunks.clear()
                    in_utt[0] = False
                    speech_frames[0] = 0
                    utt_rms_peak[0] = 0.0
                    active_until[0] = 0.0
                    barge_frames[0] = 0
                    self.sig_rms.emit(0.0)
                    return

                f32 = indata[:, 0].astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(f32 * f32) + 1e-12))

                # If optional voice reply happens to be playing, allow loud user barge-in to interrupt & record!
                if self.ai_playing:
                    if rms > 0.048:
                        barge_frames[0] += 1
                        if barge_frames[0] >= 3:
                            self.speaker.stop()
                            barge_frames[0] = 0
                    else:
                        barge_frames[0] = 0
                        pre_roll.append(f32.copy())
                        return

                self.sig_rms.emit(rms)
                now = time.perf_counter()

                # Always feed EVERY 512-sample frame to Silero VAD so its RNN state never starves!
                vad_sp = self.local_vad.is_speech_frame(f32)
                is_sp = (vad_sp and rms > 0.007) or (rms > 0.022)
                if is_sp or (in_utt[0] and rms > 0.012):
                    if not in_utt[0]:
                        in_utt[0] = True
                        speech_frames[0] = 0
                        utt_rms_peak[0] = rms
                        last_partial_t[0] = now
                        self.sig_state.emit("user_speaking", "正在记录你说...")
                        utt_chunks.extend(pre_roll)
                        pre_roll.clear()
                    if rms > utt_rms_peak[0]:
                        utt_rms_peak[0] = rms
                    speech_frames[0] += 1
                    active_until[0] = now + 0.28
                    utt_chunks.append(f32.copy())
                    if speech_frames[0] >= 12 and (now - last_partial_t[0]) >= 0.35:
                        last_partial_t[0] = now
                        _dispatch_partial(list(utt_chunks))
                elif in_utt[0] and now <= active_until[0]:
                    utt_chunks.append(f32.copy())
                else:
                    if in_utt[0]:
                        done_chunks = list(utt_chunks)
                        peak_r = utt_rms_peak[0]
                        sf = speech_frames[0]
                        utt_chunks.clear()
                        in_utt[0] = False
                        speech_frames[0] = 0
                        utt_rms_peak[0] = 0.0
                        if sf >= 4:
                            _dispatch_final(done_chunks, peak_r)
                        else:
                            self.sig_state.emit("listening", "聆听中")
                    pre_roll.append(f32.copy())

            try:
                with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=512, callback=_cb):
                    self.mic_stream_open = True
                    while not self._stop_all and self.session_active.is_set():
                        time.sleep(0.08)
            except Exception as e:
                self.sig_caption.emit(f"麦克风不可用: {e}")
                time.sleep(1.0)
            finally:
                self.mic_stream_open = False
                self.sig_rms.emit(0.0)

    async def _ws_video_channel(self) -> None:
        """Dedicated Parallel Full-HD 1920x1080 AUD H.264 + Windows UIA Channel (Active ONLY when woken!)."""
        self._video_loop = asyncio.get_running_loop()
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        video_wss = self.server_wss.replace("/ws/skydive-native", "/ws/skydive-video")
        url = f"{video_wss.rstrip('/')}?session={self.session_id}&token={self.token}"
        ff_bin = _find_ffmpeg()
        AUD = b"\x00\x00\x00\x01\x09"

        while not self._stop_all:
            if not self.session_active.is_set():
                await asyncio.sleep(0.15)
                continue
            proc = None
            try:
                async with websockets.connect(url, ssl=ssl_ctx, max_size=16 * 1024 * 1024, ping_interval=20, compression=None) as vws:
                    self._video_ws = vws

                    async def _ctx_pump():
                        last_fg = ""
                        tick = 0
                        while not self._stop_all and self.session_active.is_set():
                            try:
                                ctx = await asyncio.to_thread(get_window_context, tick % 3 == 0)
                                fg = ctx.get("foreground_title", "")
                                if fg != last_fg or tick % 4 == 0:
                                    last_fg = fg
                                    await vws.send(json.dumps({"type": "win_ctx", "win_ctx": ctx}, ensure_ascii=False))
                                tick += 1
                            except Exception:
                                break
                            await asyncio.sleep(0.6)

                    ctask = asyncio.create_task(_ctx_pump())
                    try:
                        if ff_bin:
                            cmd = [
                                ff_bin, "-hide_banner", "-loglevel", "error",
                                "-f", "gdigrab", "-framerate", "2", "-draw_mouse", "1", "-i", "desktop",
                                "-vf", "scale=1920:1080:flags=bilinear",
                                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                                "-pix_fmt", "yuv420p", "-crf", "27", "-maxrate", "130k", "-bufsize", "130k",
                                "-x264-params", "repeat-headers=1:annexb=1:aud=1", "-g", "60", "-bf", "0",
                                "-flush_packets", "1", "-f", "h264", "pipe:1",
                            ]
                            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                            proc = subprocess.Popen(
                                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, creationflags=creationflags
                            )
                            self._ff_proc = proc
                            assert proc.stdout is not None
                            fd = proc.stdout.fileno()
                            aud_buf = bytearray()
                            while not self._stop_all and self.session_active.is_set() and proc.poll() is None:
                                chunk = await asyncio.to_thread(os.read, fd, 16384)
                                if not chunk:
                                    break
                                aud_buf.extend(chunk)
                                while True:
                                    first = aud_buf.find(AUD)
                                    if first < 0:
                                        break
                                    if first > 0:
                                        del aud_buf[:first]
                                    nxt = aud_buf.find(AUD, len(AUD))
                                    if nxt < 0:
                                        break
                                    au = bytes(aud_buf[:nxt])
                                    del aud_buf[:nxt]
                                    if len(au) > len(AUD) and self.session_active.is_set():
                                        await vws.send(b"\x05" + au)
                    finally:
                        ctask.cancel()
                        self._video_ws = None
                        if proc is not None:
                            try:
                                proc.terminate()
                            except Exception:
                                pass
                            if self._ff_proc is proc:
                                self._ff_proc = None
            except Exception:
                self._video_ws = None
                if self.session_active.is_set():
                    await asyncio.sleep(1.5)

    async def _ws_main(self) -> None:
        self._main_loop = asyncio.get_running_loop()
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        url = f"{self.server_wss.rstrip('/')}?session={self.session_id}&token={self.token}"

        while not self._stop_all:
            if not self.session_active.is_set():
                await asyncio.sleep(0.15)
                continue
            try:
                async with websockets.connect(
                    url,
                    ssl=ssl_ctx,
                    max_size=16 * 1024 * 1024,
                    ping_interval=20,
                    compression=None,
                ) as ws:
                    self._main_ws = ws

                    async def _sender():
                        while not self._stop_all and self.session_active.is_set():
                            try:
                                item = await asyncio.to_thread(self.out_q.get, True, 0.15)
                            except queue.Empty:
                                continue
                            if not self.session_active.is_set():
                                break
                            await ws.send(json.dumps(item, ensure_ascii=False))

                    stask = asyncio.create_task(_sender())
                    try:
                        async for raw in ws:
                            if not self.session_active.is_set():
                                break
                            msg = json.loads(raw)
                            mtype = msg.get("type", "")
                            if mtype == "ready":
                                self.sig_state.emit("listening", "聆听中")
                                self.sig_log.emit("已连接 QwenDive 云端大脑 (2-GPU Qwen4-35B-A3B-FP8)")
                            elif mtype == "state":
                                self.sig_state.emit(msg.get("state", "listening"), msg.get("caption", "聆听中"))
                            elif mtype == "transcript_final":
                                t = msg.get("text", "").strip()
                                if t:
                                    self.sig_caption.emit(t)
                            elif mtype == "annotate":
                                self.sig_annotate.emit(
                                    int(msg.get("x", 500)),
                                    int(msg.get("y", 500)),
                                    str(msg.get("label", "")),
                                    str(msg.get("kind", "circle")),
                                    int(msg.get("duration_ms", 2800)),
                                )
                            elif mtype == "callout":
                                co_title = str(msg.get("title", "QwenDive"))
                                co_txt = str(msg.get("text", ""))
                                self.sig_callout.emit(
                                    int(msg.get("x", 500)),
                                    int(msg.get("y", 500)),
                                    co_title,
                                    co_txt,
                                    bool(msg.get("circle", True)),
                                    int(msg.get("duration_ms", 14000)),
                                )
                                if co_txt:
                                    self.sig_log.emit(f"✦ [{co_title}] {co_txt}")
                            elif mtype == "steering_ack":
                                stxt = str(msg.get("text", "")).strip()
                                self.sig_caption.emit(f"🧭 已接收纠偏: {stxt[:14]}")
                                self.sig_log.emit(f"🧭 [实时纠偏注入下一步] {stxt}")
                            elif mtype == "capture_now":
                                b64, _ = await asyncio.to_thread(capture_frame_with_user_ink, [])
                                ctx = await asyncio.to_thread(get_window_context, True)
                                self.enqueue({"type": "frame", "image_b64": b64, "win_ctx": ctx})
                            elif mtype == "exec_batch":
                                rid = msg.get("req_id", "")
                                acts = msg.get("actions") or []
                                mode_tag = str(msg.get("mode", "fast"))
                                self.abort_ev.clear()

                                async def _run_exec(req_id=rid, actions=acts, sock=ws, mtg=mode_tag):
                                    res = await asyncio.to_thread(
                                        execute_action_batch, actions, self.abort_ev, self.subtasks, self.memory
                                    )
                                    # Persist trace to local SQLite episodic memory
                                    try:
                                        fg = (res.get("win_ctx") or {}).get("foreground_title", "")
                                        im = await asyncio.to_thread(ImageGrab.grab, all_screens=False)
                                        self.memory.record(
                                            fg_window=fg,
                                            user_text=self._last_user_text,
                                            actions_summary=str(res.get("detail", "")),
                                            mode=mtg,
                                            pil_frame=im.convert("RGB"),
                                        )
                                    except Exception:
                                        pass
                                    try:
                                        await sock.send(json.dumps({"type": "exec_result", "req_id": req_id, **res}, ensure_ascii=False))
                                    except Exception:
                                        pass

                                asyncio.create_task(_run_exec())
                            elif mtype == "approval_request":
                                self.sig_approval.emit(str(msg.get("summary", "敏感操作")))
                            elif mtype == "approval_closed":
                                self.sig_clear_approval.emit()
                            elif mtype == "barge_in":
                                self.abort_ev.set()
                                self.speaker.stop()
                                self.sig_clear_approval.emit()
                            elif mtype == "speak_text":
                                txt = str(msg.get("text", "")).strip()
                                if txt:
                                    # DEFAULT SILENT: display reply cleanly on pill + log; speak ONLY if user opted in!
                                    if self.voice_reply_enabled:
                                        self.sig_state.emit("speaking", txt)
                                        self.speaker.speak(txt)
                                    else:
                                        self.sig_state.emit("listening", txt)
                                        self.sig_log.emit(f"[QwenDive 回复 · 静音模式] {txt}")
                                    if self._last_user_text:
                                        fg = get_window_context(include_uia=False).get("foreground_title", "")
                                        self.memory.record(fg_window=fg, user_text=self._last_user_text, ai_reply=txt, mode="qa")
                            elif mtype == "command_confirmed":
                                uid = str(msg.get("utt_id", ""))
                                if uid and self.edge_asr.voiceprint.confirm_owner_utterance(uid):
                                    self.sig_voiceprint_status.emit(True, self.edge_asr.voiceprint.status_label)
                                    self.sig_log.emit(f"🔐 声纹自动学习更新：{self.edge_asr.voiceprint.status_label}")
                            elif mtype == "queued":
                                qtxt = str(msg.get("text", "")).strip()
                                qlen = int(msg.get("queue_len", 1))
                                self.sig_caption.emit(f"📝 已记录(+{qlen}): {qtxt[:12]}")
                                self.sig_log.emit(f"📝 [全双工排队 #{qlen}] 执行中已记录下一句：{qtxt}")
                            elif mtype == "ignored":
                                self.sig_ignored.emit(str(msg.get("text", "")), str(msg.get("reason", "旁白")))
                    finally:
                        stask.cancel()
                        self._main_ws = None
            except Exception:
                self._main_ws = None
                if self.session_active.is_set():
                    self.sig_state.emit("idle", "重连中...")
                    await asyncio.sleep(1.5)


# ---- Custom 7-Lobe QwenDive Tray Icon (Standby Slate vs Active Sky-Blue + Green Dot!) ----
def make_qwendive_tray_icon(active: bool = False) -> QtGui.QIcon:
    pm = QtGui.QPixmap(64, 64)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    cx, cy = 32.0, 32.0
    cloud = QtGui.QPainterPath()
    for i in range(97):
        th = (i / 96.0) * math.pi * 2.0
        r = 23.0 + 2.6 * math.cos(7.0 * th)
        px, py = cx + math.cos(th) * r, cy + math.sin(th) * r
        if i == 0:
            cloud.moveTo(px, py)
        else:
            cloud.lineTo(px, py)
    cloud.closeSubpath()
    grad = QtGui.QRadialGradient(cx - 5, cy - 6, 28)
    if active:
        grad.setColorAt(0.0, QtGui.QColor(255, 255, 255))
        grad.setColorAt(0.45, QtGui.QColor(186, 230, 253))
        grad.setColorAt(0.85, QtGui.QColor(56, 189, 248))
        grad.setColorAt(1.0, QtGui.QColor(99, 102, 241))
    else:
        grad.setColorAt(0.0, QtGui.QColor(226, 232, 240))
        grad.setColorAt(0.65, QtGui.QColor(148, 163, 184))
        grad.setColorAt(1.0, QtGui.QColor(71, 85, 105))
    p.setBrush(grad)
    p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 225), 2.0))
    p.drawPath(cloud)
    tri = QtGui.QPainterPath()
    tri.moveTo(cx - 6.0, cy - 7.0)
    tri.lineTo(cx + 8.0, cy - 1.5)
    tri.lineTo(cx + 1.5, cy + 2.0)
    tri.lineTo(cx - 1.5, cy + 8.0)
    tri.closeSubpath()
    p.setBrush(QtGui.QColor(15, 23, 42))
    p.setPen(QtCore.Qt.NoPen)
    p.drawPath(tri)
    if active:
        p.setBrush(QtGui.QColor(34, 197, 94))
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255), 2.5))
        p.drawEllipse(QtCore.QPointF(51, 51), 8.5, 8.5)
    p.end()
    return QtGui.QIcon(pm)


# ---- QwenDive Background Control & Telemetry Console ----
class QwenDiveConsole(QtWidgets.QWidget):
    def __init__(self, on_toggle_active, on_enroll_vp, on_toggle_draw, on_recenter, on_quit):
        super().__init__()
        self.setWindowTitle("QwenDive (千跃) · 后台控制台")
        self.setWindowIcon(make_qwendive_tray_icon(False))
        self.resize(520, 350)
        self.setStyleSheet(
            "QWidget { background: #0B0F19; color: #E2E8F0; font-family: 'Microsoft YaHei UI'; }"
            "QPlainTextEdit { background: #111827; color: #CBD5E1; border: 1px solid #1E293B; border-radius: 8px; padding: 6px; font: 12px 'Consolas'; }"
            "QPushButton { background: #1E293B; color: #F8FAFC; border: 1px solid #334155; border-radius: 8px; padding: 6px 11px; font: 600 11.5px 'Microsoft YaHei UI'; }"
            "QPushButton:hover { background: #334155; }"
        )
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        top = QtWidgets.QHBoxLayout()
        hdr = QtWidgets.QLabel("QwenDive (千跃) · 端侧声纹 + 全双工桌面副驾驶")
        hdr.setStyleSheet("font: 700 13.5px 'Microsoft YaHei UI'; color: #38BDF8;")
        self.badge = QtWidgets.QLabel("● 待机中 (已关麦/已关屏)")
        self.badge.setStyleSheet("font: 600 11.5px 'Microsoft YaHei UI'; color: #94A3B8;")
        top.addWidget(hdr)
        top.addStretch(1)
        top.addWidget(self.badge)
        lay.addLayout(top)

        self.sub_info = QtWidgets.QLabel("端侧引擎：SenseVoice-int8 · CAM++ 声纹锁 · UIA 控件树 · 本地 SQLite 记忆")
        self.sub_info.setStyleSheet("font: 11px 'Microsoft YaHei UI'; color: #64748B;")
        lay.addWidget(self.sub_info)

        self.log_box = QtWidgets.QPlainTextEdit()
        self.log_box.setReadOnly(True)
        lay.addWidget(self.log_box, 1)

        row = QtWidgets.QHBoxLayout()
        self.btn_toggle = QtWidgets.QPushButton("🎙️ 唤醒 QwenDive")
        self.btn_toggle.setStyleSheet("background:#0284C7; color:#FFFFFF; border:none; border-radius:8px; padding:6px 13px; font:600 12px 'Microsoft YaHei UI';")
        self.btn_toggle.clicked.connect(on_toggle_active)

        self.btn_vp = QtWidgets.QPushButton("🔇 语音回复:关(默认)")
        self.btn_vp.clicked.connect(on_enroll_vp)

        btn_draw = QtWidgets.QPushButton("✏️ 屏幕画笔 (Alt+D)")
        btn_draw.clicked.connect(on_toggle_draw)

        btn_center = QtWidgets.QPushButton("🎯 居中")
        btn_center.clicked.connect(on_recenter)

        btn_quit = QtWidgets.QPushButton("✕ 退出")
        btn_quit.setStyleSheet("background:#DC2626; color:#FFFFFF; border:none; border-radius:8px; padding:6px 12px; font:600 12px 'Microsoft YaHei UI';")
        btn_quit.clicked.connect(on_quit)

        for b in (self.btn_toggle, self.btn_vp, btn_draw, btn_center, btn_quit):
            row.addWidget(b)
        lay.addLayout(row)

    def set_active_ui(self, active: bool):
        if active:
            self.badge.setText("● 已唤醒 (本地语音+2卡大脑)")
            self.badge.setStyleSheet("font: 600 11.5px 'Microsoft YaHei UI'; color: #34D399;")
            self.btn_toggle.setText("💤 休眠关麦")
            self.btn_toggle.setStyleSheet("background:#475569; color:#FFFFFF; border:none; border-radius:8px; padding:6px 13px; font:600 12px 'Microsoft YaHei UI';")
        else:
            self.badge.setText("● 待机中 (已关麦/已关屏)")
            self.badge.setStyleSheet("font: 600 11.5px 'Microsoft YaHei UI'; color: #94A3B8;")
            self.btn_toggle.setText("🎙️ 唤醒 QwenDive")
            self.btn_toggle.setStyleSheet("background:#0284C7; color:#FFFFFF; border:none; border-radius:8px; padding:6px 13px; font:600 12px 'Microsoft YaHei UI';")

    def showEvent(self, ev):
        super().showEvent(ev)
        exclude_hwnd_from_capture(int(self.winId()))

    def closeEvent(self, ev):
        ev.ignore()
        self.hide()

    def append_log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{ts}] {msg}")


# ---- Zero-Drift 1:1 Skydive Minimal Head-Unit for QwenDive (千跃) ----
class QwenDiveHeadUnit(QtWidgets.QWidget):
    FIXED_WIDTH = 340

    def __init__(self, worker: QwenDiveWorker, overlay: QwenDiveOverlay):
        super().__init__()
        self.worker = worker
        self.overlay = overlay
        self._drag_pos: QtCore.QPoint | None = None

        self.setWindowTitle("QwenDive")
        self.setWindowFlags(QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.Tool)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(self.FIXED_WIDTH)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(6, 2, 6, 6)
        root.setSpacing(5)
        root.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)

        self.orb = QwenDiveOrb()
        root.addWidget(self.orb, 0, QtCore.Qt.AlignHCenter)

        self.pill = QtWidgets.QFrame()
        self.pill.setFixedHeight(32)
        self.pill.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Fixed)
        self.pill.setStyleSheet(
            "QFrame { background: rgba(12, 12, 16, 232); border: 1px solid rgba(255, 255, 255, 42); border-radius: 16px; }"
        )
        pl = QtWidgets.QHBoxLayout(self.pill)
        pl.setContentsMargins(14, 0, 5, 0)
        pl.setSpacing(10)

        self.status_lbl = QtWidgets.QLabel("聆听中")
        self.status_lbl.setStyleSheet(
            "color: #F8FAFC; font: 600 12.5px 'Microsoft YaHei UI'; border: none; background: transparent;"
        )
        self.status_lbl.setMaximumWidth(260)
        pl.addWidget(self.status_lbl)

        self.stop_btn = MinimalStopButton()
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        pl.addWidget(self.stop_btn)
        root.addWidget(self.pill, 0, QtCore.Qt.AlignHCenter)

        self.approval_bar = QtWidgets.QFrame()
        self.approval_bar.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Fixed)
        self.approval_bar.setStyleSheet(
            "QFrame { background: rgba(14, 14, 20, 240); border: 1px solid rgba(245, 158, 11, 190); border-radius: 14px; }"
        )
        al = QtWidgets.QHBoxLayout(self.approval_bar)
        al.setContentsMargins(12, 4, 8, 4)
        al.setSpacing(8)
        self.approval_lbl = QtWidgets.QLabel("确认执行？")
        self.approval_lbl.setStyleSheet("color: #FDE68A; font: 600 12px 'Microsoft YaHei UI'; border: none;")
        b_ok = QtWidgets.QPushButton("批准")
        b_ok.setStyleSheet("background:#22C55E; color:#052E16; font:bold 11.5px 'Microsoft YaHei UI'; border-radius:9px; padding:3px 10px; border:none;")
        b_ok.clicked.connect(lambda: self._decide(True))
        b_no = QtWidgets.QPushButton("拒绝")
        b_no.setStyleSheet("background:#334155; color:#F8FAFC; font:bold 11.5px 'Microsoft YaHei UI'; border-radius:9px; padding:3px 10px; border:none;")
        b_no.clicked.connect(lambda: self._decide(False))
        al.addWidget(self.approval_lbl)
        al.addWidget(b_ok)
        al.addWidget(b_no)
        self.approval_bar.hide()
        root.addWidget(self.approval_bar, 0, QtCore.Qt.AlignHCenter)

        self.console = QwenDiveConsole(
            self.toggle_session,
            self._toggle_voice_reply,
            self.toggle_draw_mode,
            self.recenter_top,
            self.quit_app,
        )
        self._icon_standby = make_qwendive_tray_icon(active=False)
        self._icon_active = make_qwendive_tray_icon(active=True)
        self._setup_tray()

        worker.sig_state.connect(self._on_state)
        worker.sig_caption.connect(self._on_caption)
        worker.sig_partial.connect(self._on_partial)
        worker.sig_log.connect(self.console.append_log)
        worker.sig_annotate.connect(self.overlay.add_annotation)
        worker.sig_callout.connect(self.overlay.add_callout)
        worker.sig_approval.connect(self._on_approval)
        worker.sig_clear_approval.connect(self._hide_approval)
        worker.sig_rms.connect(self._on_rms)
        worker.sig_ignored.connect(self._on_ignored)
        worker.sig_toggle_draw.connect(self.toggle_draw_mode)
        worker.sig_voiceprint_status.connect(self._on_vp_status)
        overlay.sig_user_drew.connect(self._on_user_drew)

        self._position_top_center()
        self._refresh_sub_info()
        self.console.append_log("QwenDive (千跃) 已在右下角待机（默认静音回复 · 自适应声纹免录入 · 执行中持续全双工记录）。")

    def _refresh_sub_info(self):
        vp_str = self.worker.edge_asr.voiceprint.status_label
        tts_str = "语音播报:开" if self.worker.voice_reply_enabled else "默认静音不说话"
        self.console.sub_info.setText(
            f"SenseVoice:{'就绪' if self.worker.edge_asr.ready else '缺失'} · {tts_str} · 声纹:{vp_str} · 记忆:{self.worker.memory.count()}条"
        )

    def _setup_tray(self):
        self.tray = QtWidgets.QSystemTrayIcon(self._icon_standby, self)
        self.tray.setToolTip("QwenDive (千跃) · 待机中 (默认不说话 · 左键点击唤醒)")
        tmenu = QtWidgets.QMenu()
        tmenu.setStyleSheet(
            "QMenu { background: #11131A; color: #F1F5F9; border: 1px solid #334155; border-radius: 8px; padding: 4px; font: 12px 'Microsoft YaHei UI'; }"
            "QMenu::item { padding: 6px 14px; border-radius: 5px; }"
            "QMenu::item:selected { background: #1E293B; }"
        )
        self._tray_wake_act = tmenu.addAction("🎙️ 唤醒 QwenDive (开启语音与画面)")
        self._tray_wake_act.triggered.connect(self.toggle_session)
        tmenu.addAction("✏️ 屏幕画笔圈选 (Alt+D)").triggered.connect(self.toggle_draw_mode)
        tmenu.addAction("🎯 悬浮球回顶部居中").triggered.connect(self.recenter_top)
        tmenu.addAction("📊 打开后台控制台").triggered.connect(self._show_console)
        tmenu.addSeparator()
        self._tray_tts_act = tmenu.addAction("🔇 语音播报：已关闭(默认不说话 · 点此开启)")
        self._tray_tts_act.triggered.connect(self._toggle_voice_reply)
        self._tray_listen_act = tmenu.addAction("🧠 触发模式：智能辨别 (点此切换)")
        self._tray_listen_act.triggered.connect(self._cycle_listen_mode)
        self._tray_vp_act = tmenu.addAction(f"🔐 自适应声纹：{self.worker.edge_asr.voiceprint.status_label}")
        self._tray_vp_act.triggered.connect(self.worker.toggle_adaptive_voiceprint)
        tmenu.addAction("🔄 重置自适应声纹").triggered.connect(self.worker.reset_adaptive_voiceprint)
        self._tray_ann_act = tmenu.addAction("⭕ 仅画圈指路 (不碰鼠标)")
        self._tray_ann_act.triggered.connect(self._toggle_annotate)
        tmenu.addSeparator()
        tmenu.addAction("✕ 退出 QwenDive").triggered.connect(self.quit_app)
        self.tray.setContextMenu(tmenu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _toggle_voice_reply(self):
        self.worker.voice_reply_enabled = not self.worker.voice_reply_enabled
        if not self.worker.voice_reply_enabled:
            self.worker.speaker.stop()
        self._tray_tts_act.setText(
            "🔊 语音播报：已开启 (点此切回静音)" if self.worker.voice_reply_enabled else "🔇 语音播报：已关闭(默认不说话 · 点此开启)"
        )
        self.console.btn_vp.setText("🔊 语音回复:开" if self.worker.voice_reply_enabled else "🔇 语音回复:关(默认)")
        self._refresh_sub_info()
        self.console.append_log("🔊 已开启 QwenDive 语音播报。" if self.worker.voice_reply_enabled else "🔇 已切回默认静音模式（QwenDive 不说话，仅文字+动作）。")

    def set_session_active(self, active: bool):
        if active:
            self.worker.set_active(True)
            self.overlay.set_state("listening")
            self.overlay.show()
            self.recenter_top()
            self.tray.setIcon(self._icon_active)
            self.tray.setToolTip("QwenDive (千跃) · 语音操控中 (左键点击休眠关麦)")
            self._tray_wake_act.setText("💤 休眠回托盘 (关闭麦克风与录屏)")
            self.console.set_active_ui(True)
            self.console.append_log("已唤醒 QwenDive：端侧 SenseVoice + 2-GPU Qwen4 大脑就绪。")
        else:
            self.overlay.set_draw_mode(False)
            self.worker.set_active(False)
            self.overlay.clear_annotations()
            self.overlay.hide()
            self.hide()
            self.tray.setIcon(self._icon_standby)
            self.tray.setToolTip("QwenDive (千跃) · 待机中 (已关麦/已关屏 · 左键点击唤醒)")
            self._tray_wake_act.setText("🎙️ 唤醒 QwenDive (开启语音与画面)")
            self.console.set_active_ui(False)
            self.console.append_log("已休眠回右下角托盘：麦克风句柄已关闭，录屏已停止。")

    def toggle_session(self):
        self.set_session_active(not self.worker.is_active)

    def toggle_draw_mode(self):
        if not self.worker.is_active:
            self.set_session_active(True)
        new_m = not self.overlay.draw_mode
        self.overlay.set_draw_mode(new_m)
        if new_m:
            self._on_caption("✏️ 拖动鼠标红笔圈选 (松开即完成)")
            self.console.append_log("✏️ 已开启双向红笔圈选模式（按住左键圈出目标，右键或 Esc 退出）")
        else:
            self._on_caption("聆听中")

    def _on_user_drew(self, n_strokes: int):
        if n_strokes > 0:
            self._on_caption(f"✏️ 已圈选({n_strokes}笔) · 请直接说话")

    def _on_vp_status(self, ok: bool, msg: str):
        self._tray_vp_act.setText(f"🔐 自适应声纹：{msg}")
        self._refresh_sub_info()

    def _on_tray_activated(self, reason):
        if reason == QtWidgets.QSystemTrayIcon.Trigger:
            self.toggle_session()
        elif reason == QtWidgets.QSystemTrayIcon.DoubleClick:
            self._show_console()

    def _show_console(self):
        self.console.show()
        self.console.raise_()
        self.console.activateWindow()

    def _cycle_listen_mode(self):
        order = ("smart", "wake", "always")
        labels = {
            "smart": "🧠 触发模式：智能辨别 (只执行对我说的话)",
            "wake": "🔔 触发模式：唤醒词模式 (需喊 QwenDive/千跃)",
            "always": "⚡ 触发模式：自由全听 (每句都执行)",
        }
        self.worker.listen_mode = order[(order.index(self.worker.listen_mode) + 1) % len(order)]
        self.worker.enqueue({"type": "config", "listen_mode": self.worker.listen_mode})
        self._tray_listen_act.setText(labels[self.worker.listen_mode])
        self.console.append_log(f"切换模式 -> {labels[self.worker.listen_mode]}")
        if self.worker.is_active:
            self._on_caption({"smart": "智能辨别模式", "wake": "唤醒词模式", "always": "自由全听模式"}[self.worker.listen_mode])

    def _on_ignored(self, text: str, reason: str):
        self.orb.state = "listening"
        self.overlay.set_state("listening")
        self.console.append_log(f"[已忽略 · {reason}] {text}")
        self.status_lbl.setText(f"已忽略({reason[:9]})")
        self.pill.adjustSize()
        QtCore.QTimer.singleShot(1100, self._restore_listening_label)

    def _restore_listening_label(self):
        if self.worker.is_active and self.orb.state == "listening" and self.status_lbl.text().startswith("已忽略"):
            self.status_lbl.setText("聆听中")
            self.pill.adjustSize()

    def _toggle_annotate(self):
        self.worker.annotate_only = not self.worker.annotate_only
        self.worker.enqueue({"type": "config", "annotate_only": self.worker.annotate_only})
        self._tray_ann_act.setText("🎯 切回实控电脑" if self.worker.annotate_only else "⭕ 仅画圈指路 (不碰鼠标)")
        self._on_caption("仅画圈指路" if self.worker.annotate_only else "聆听中")

    def quit_app(self):
        self.worker.shutdown()
        try:
            self.tray.hide()
        except Exception:
            pass
        QtWidgets.QApplication.quit()

    def showEvent(self, ev):
        super().showEvent(ev)
        exclude_hwnd_from_capture(int(self.winId()))

    def _position_top_center(self):
        self.adjustSize()
        geo = QtWidgets.QApplication.primaryScreen().availableGeometry()
        x = geo.x() + (geo.width() - self.FIXED_WIDTH) // 2
        y = geo.y() + 8
        self.move(x, y)

    def recenter_top(self):
        self._position_top_center()
        if self.worker.is_active:
            self.show()
            self.raise_()

    def _sync_height_only(self):
        self.layout().activate()
        self.setFixedHeight(max(112, self.sizeHint().height()))

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.LeftButton:
            self._drag_pos = ev.globalPos() - self.frameGeometry().topLeft()
        elif ev.button() == QtCore.Qt.RightButton:
            self._show_context_menu(ev.globalPos())

    def mouseMoveEvent(self, ev):
        if self._drag_pos is not None and (ev.buttons() & QtCore.Qt.LeftButton):
            target = ev.globalPos() - self._drag_pos
            geo = QtWidgets.QApplication.primaryScreen().availableGeometry()
            cx = max(geo.left() - self.FIXED_WIDTH // 2 + 40, min(geo.right() - self.FIXED_WIDTH // 2 - 40, target.x()))
            cy = max(geo.top(), min(geo.bottom() - 80, target.y()))
            self.move(cx, cy)

    def mouseReleaseEvent(self, _ev):
        self._drag_pos = None

    def _show_context_menu(self, gpos: QtCore.QPoint):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #11131A; color: #F1F5F9; border: 1px solid #334155; border-radius: 8px; padding: 4px; font: 12px 'Microsoft YaHei UI'; }"
            "QMenu::item { padding: 6px 14px; border-radius: 5px; }"
            "QMenu::item:selected { background: #1E293B; }"
        )
        act_sleep = menu.addAction("💤 休眠回托盘 (关闭麦克风与录屏)")
        act_draw = menu.addAction("✏️ 屏幕红笔圈选 (Alt+D)")
        act_center = menu.addAction("🎯 回到顶部居中")
        act_console = menu.addAction("📊 打开后台控制台")
        menu.addSeparator()
        act_tts = menu.addAction("🔊 关闭语音播报(切回静音)" if self.worker.voice_reply_enabled else "🔇 开启语音播报(默认静音)")
        act_listen = menu.addAction(
            {"smart": "🧠 触发：智能辨别 → 切唤醒词", "wake": "🔔 触发：唤醒词 → 切自由全听", "always": "⚡ 触发：自由全听 → 切智能辨别"}[self.worker.listen_mode]
        )
        act_vp = menu.addAction(f"🔐 自适应声纹({self.worker.edge_asr.voiceprint.status_label}) · 点击开关")
        act_ann = menu.addAction("🎯 切回实控电脑" if self.worker.annotate_only else "⭕ 仅画圈指路 (不碰鼠标)")
        act_safe = menu.addAction("🛡️ 切回智能安全" if self.worker.safety_mode == "strict" else "🛡️ 切为每步确认")
        menu.addSeparator()
        act_quit = menu.addAction("✕ 退出 QwenDive")

        chosen = menu.exec_(gpos)
        if chosen == act_sleep:
            self.set_session_active(False)
        elif chosen == act_draw:
            self.toggle_draw_mode()
        elif chosen == act_center:
            self.recenter_top()
        elif chosen == act_console:
            self._show_console()
        elif chosen == act_tts:
            self._toggle_voice_reply()
        elif chosen == act_listen:
            self._cycle_listen_mode()
        elif chosen == act_vp:
            self.worker.toggle_adaptive_voiceprint()
        elif chosen == act_ann:
            self._toggle_annotate()
        elif chosen == act_safe:
            self.worker.safety_mode = "smart" if self.worker.safety_mode == "strict" else "strict"
            self.worker.enqueue({"type": "config", "safety_mode": self.worker.safety_mode})
        elif chosen == act_quit:
            self.quit_app()

    def _on_stop_clicked(self):
        self.overlay.clear_annotations()
        if self.orb.state in ("acting", "speaking", "user_speaking"):
            self.worker.trigger_stop()
        else:
            self.set_session_active(False)

    def _on_state(self, st: str, cap: str):
        self.orb.state = st
        self.overlay.set_state(st)
        if cap:
            self._on_caption(cap)

    def _on_partial(self, cap: str):
        """Update ONLY floating pill quietly during live partial speech — ZERO console log spam!"""
        full = cap.strip()
        short = full if len(full) <= 22 else (full[:21] + "…")
        self.status_lbl.setText(short)
        self.pill.adjustSize()

    def _on_caption(self, cap: str):
        full = cap.strip()
        short = full if len(full) <= 22 else (full[:21] + "…")
        self.status_lbl.setText(short)
        self.pill.adjustSize()
        self.console.append_log(full)

    def _on_rms(self, r: float):
        self.orb.rms = r
        self.overlay.set_rms(r)

    def _on_approval(self, summary: str):
        self.approval_lbl.setText(f"确认：{summary[:20]}？")
        self.approval_bar.show()
        self._sync_height_only()
        self.console.append_log(f"[安全确认] {summary}")

    def _hide_approval(self):
        self.approval_bar.hide()
        self._sync_height_only()

    def _decide(self, ok: bool):
        self._hide_approval()
        self.worker.enqueue({"type": "approval_decision", "approved": ok})


def main() -> None:
    ap = argparse.ArgumentParser(description="QwenDive (千跃) — Full-Duplex Edge-Speech + Qwen4 Desktop Co-Pilot")
    ap.add_argument(
        "--server",
        default=os.environ.get("QWENDIVE_SERVER", "wss://127.0.0.1:8151/ws/skydive-native"),
        help="Gateway WebSocket URL (or set QWENDIVE_SERVER in .env)",
    )
    ap.add_argument(
        "--token",
        default=os.environ.get("QWENDIVE_TOKEN", "qwendive-dev-token"),
        help="Shared gateway auth token (or set QWENDIVE_TOKEN in .env)",
    )
    ap.add_argument("--wake", action="store_true", help="Wake immediately instead of starting in tray standby")
    args = ap.parse_args()

    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(make_qwendive_tray_icon(active=False))
    app.setQuitOnLastWindowClosed(False)

    overlay = QwenDiveOverlay()
    worker = QwenDiveWorker(args.server, args.token, overlay)
    head = QwenDiveHeadUnit(worker, overlay)
    app.aboutToQuit.connect(worker.shutdown)

    worker.start()
    if args.wake:
        head.set_session_active(True)
    else:
        overlay.hide()
        head.hide()
        head.tray.showMessage(
            "QwenDive (千跃) 已在右下角待机",
            "默认已关麦关屏（0隐私占用）。左键单击右下角云朵图标唤醒，Alt+D 可屏幕红笔圈选。",
            QtWidgets.QSystemTrayIcon.Information,
            3500,
        )
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
