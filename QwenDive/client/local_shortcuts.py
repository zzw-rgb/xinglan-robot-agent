"""QwenDive P0 — Zero-LLM Everyday Local Shortcuts (<20 ms execution, ZERO WAN RTT, ZERO GPU cost!).

Inspired by OpenSkydive Everyday Shortcuts: common deterministic OS actions (apps, volume,
scroll, clipboard hotkeys, window management, direct web search) execute immediately on the
laptop without round-tripping to the 35B Vision-Language Model.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import subprocess
import time
import urllib.parse
from dataclasses import dataclass

user32 = ctypes.windll.user32
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_KEYUP = 0x0002

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_SNAPSHOT = 0x2C

FAST_APP_MAP: dict[str, list[str] | str] = {
    "notepad": ["notepad.exe"],
    "记事本": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "计算器": ["calc.exe"],
    "msedge": ["cmd", "/c", "start", "", "msedge"],
    "edge": ["cmd", "/c", "start", "", "msedge"],
    "浏览器": ["cmd", "/c", "start", "", "msedge"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
    "谷歌浏览器": ["cmd", "/c", "start", "", "chrome"],
    "explorer": ["explorer.exe"],
    "文件管理器": ["explorer.exe"],
    "资源管理器": ["explorer.exe"],
    "我的电脑": ["explorer.exe"],
    "cmd": ["cmd.exe"],
    "命令提示符": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "终端": ["powershell.exe"],
    "settings": "ms-settings:",
    "设置": "ms-settings:",
    "系统设置": "ms-settings:",
    "taskmgr": ["taskmgr.exe"],
    "任务管理器": ["taskmgr.exe"],
    "paint": ["mspaint.exe"],
    "画图": ["mspaint.exe"],
}

VK_MAP: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "delete": 0x2E, "win": 0x5B, "f4": 0x73, "f5": 0x74, "f11": 0x7A,
    "vol_mute": VK_VOLUME_MUTE, "vol_down": VK_VOLUME_DOWN, "vol_up": VK_VOLUME_UP,
    "media_play": VK_MEDIA_PLAY_PAUSE, "prtsc": VK_SNAPSHOT,
}
for _c in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[_c] = ord(_c.upper())


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("union", _UNION)]


def _tap_vk(vk: int, repeat: int = 1) -> None:
    for _ in range(repeat):
        arr = (_INPUT * 2)(
            _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, 0, 0, 0))),
            _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0))),
        )
        user32.SendInput(2, arr, ctypes.sizeof(_INPUT))
        if repeat > 1:
            time.sleep(0.015)


def _hotkey(keys: list[str]) -> None:
    vks = [VK_MAP[k] for k in keys if k in VK_MAP]
    if not vks:
        return
    for vk in vks:
        inp = _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, 0, 0, 0)))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.008)
    time.sleep(0.015)
    for vk in reversed(vks):
        inp = _INPUT(type=INPUT_KEYBOARD, union=_UNION(ki=_KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0)))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        time.sleep(0.008)


def _scroll(dy: int) -> None:
    inp = _INPUT(type=INPUT_MOUSE, union=_UNION(mi=_MOUSEINPUT(0, 0, ctypes.c_uint32(dy).value, MOUSEEVENTF_WHEEL, 0, 0)))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def launch_known_app(spec: str) -> bool:
    """Launch mapped apps and URLs without passing user text to a command shell."""
    key = spec.strip().lower()
    target = spec if key.startswith(("https://", "http://", "ms-")) else FAST_APP_MAP.get(key)
    if target is None:
        return False
    if isinstance(target, str):
        os.startfile(target)
    else:
        subprocess.Popen(target, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


@dataclass
class ShortcutResult:
    matched: bool
    label: str = ""
    speak: str = ""
    elapsed_ms: float = 0.0


# Strip polite wake prefixes so "QwenDive 帮我打开计算器" matches cleanly!
_PREFIX_RE = re.compile(
    r"^(?:hey\s*)?(?:qwendive|skydive|千跃|问跃|天问|小云|助手|请|麻烦|帮我|给我|帮忙|能不能|可以|把|一下)+\s*",
    re.I,
)
_SUFFIX_RE = re.compile(r"(?:吧|啊|呀|一下|好吗|行吗|谢谢|了)+$")


def _normalize_cmd(text: str) -> str:
    s = re.sub(r"[\s，。！？、,.!?;；：:]+", "", text.strip()).lower()
    prev = None
    while prev != s:
        prev = s
        s = _PREFIX_RE.sub("", s)
        s = _SUFFIX_RE.sub("", s)
    return s


def try_execute_local_shortcut(text: str, annotate_only: bool = False) -> ShortcutResult:
    """Attempt instant (<20 ms) local execution for unambiguous everyday OS shortcuts.

    Returns `ShortcutResult(matched=False)` for any compound/visual/reasoning request so it
    passes seamlessly to `01` `Qwen4-35B-A3B-FP8`!
    """
    if annotate_only:
        return ShortcutResult(matched=False)

    t0 = time.perf_counter()
    raw = text.strip()
    cmd = _normalize_cmd(raw)
    if not cmd or len(cmd) > 28:
        return ShortcutResult(matched=False)

    # 1. Exact single-app launch ONLY (skip compound commands like "打开记事本写你好" -> let Qwen4 batch them!)
    m_open = re.fullmatch(r"(?:打开|启动|开一下|打开一下)(.+)", cmd)
    if m_open:
        app_key = m_open.group(1).strip()
        if app_key in FAST_APP_MAP:
            launch_known_app(app_key)
            return ShortcutResult(True, f"本地秒开:{app_key}", f"已打开{app_key}。", (time.perf_counter() - t0) * 1000.0)

    # 2. Direct web search ("百度搜XXX" / "打开百度搜XXX" / "B站搜XXX")
    m_bd = re.fullmatch(r"(?:打开)?(?:百度|baidu)(?:搜索|搜一下|搜|查一下|查)(.+)", cmd)
    if m_bd and m_bd.group(1):
        q = m_bd.group(1).strip()
        launch_known_app("https://www.baidu.com/s?wd=" + urllib.parse.quote(q))
        return ShortcutResult(True, f"百度搜索:{q}", f"已打开百度搜{q[:10]}。", (time.perf_counter() - t0) * 1000.0)

    m_bili = re.fullmatch(r"(?:打开)?(?:b站|bilibili|哔哩哔哩)(?:搜索|搜一下|搜)(.+)", cmd)
    if m_bili and m_bili.group(1):
        q = m_bili.group(1).strip()
        launch_known_app("https://search.bilibili.com/all?keyword=" + urllib.parse.quote(q))
        return ShortcutResult(True, f"B站搜索:{q}", f"已打开B站搜{q[:10]}。", (time.perf_counter() - t0) * 1000.0)

    # 3. Volume & media controls
    if cmd in ("静音", "取消静音", "声音关掉", "关声音", "静音电脑"):
        _tap_vk(VK_VOLUME_MUTE)
        return ShortcutResult(True, "切换静音", "已切换静音。", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("音量调大", "声音大一点", "大声点", "调大音量", "声音放大", "加音量"):
        _tap_vk(VK_VOLUME_UP, repeat=5)
        return ShortcutResult(True, "音量+10%", "音量调大了。", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("音量调小", "声音小一点", "小声点", "调小音量", "声音放小", "减音量"):
        _tap_vk(VK_VOLUME_DOWN, repeat=5)
        return ShortcutResult(True, "音量-10%", "音量调小了。", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("暂停播放", "继续播放", "播放暂停"):
        _tap_vk(VK_MEDIA_PLAY_PAUSE)
        return ShortcutResult(True, "播放/暂停", "好的。", (time.perf_counter() - t0) * 1000.0)

    # 4. Crisp scrolling
    if cmd in ("往下滑", "向下滚动", "往下滚", "下一页", "往下翻"):
        _scroll(-540)
        return ShortcutResult(True, "向下滚动", "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("往上滑", "向上滚动", "往上滚", "上一页", "往上翻"):
        _scroll(540)
        return ShortcutResult(True, "向上滚动", "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("滑到底部", "滚到底部", "去最下面"):
        _hotkey(["end"])
        return ShortcutResult(True, "跳到底部", "", (time.perf_counter() - t0) * 1000.0)
    if cmd in ("回到顶部", "滚到顶部", "去最上面"):
        _hotkey(["home"])
        return ShortcutResult(True, "回到顶部", "", (time.perf_counter() - t0) * 1000.0)

    # 5. Instant editing / window hotkeys
    hotkeys: dict[str, tuple[list[str], str, str]] = {
        "复制": (["ctrl", "c"], "复制", ""),
        "粘贴": (["ctrl", "v"], "粘贴", ""),
        "剪切": (["ctrl", "x"], "剪切", ""),
        "全选": (["ctrl", "a"], "全选", ""),
        "撤销": (["ctrl", "z"], "撤销", ""),
        "撤回": (["ctrl", "z"], "撤销", ""),
        "保存": (["ctrl", "s"], "保存", "已保存。"),
        "刷新": (["f5"], "刷新", ""),
        "刷新页面": (["ctrl", "r"], "刷新页面", ""),
        "全屏": (["f11"], "切换全屏", ""),
        "退出全屏": (["f11"], "退出全屏", ""),
        "回到桌面": (["win", "d"], "显示桌面", "已回到桌面。"),
        "显示桌面": (["win", "d"], "显示桌面", "已回到桌面。"),
        "切换窗口": (["alt", "tab"], "切换窗口", ""),
        "上一个窗口": (["alt", "tab"], "切换窗口", ""),
        "关闭标签页": (["ctrl", "w"], "关闭标签页", ""),
        "新建标签页": (["ctrl", "t"], "新建标签页", ""),
        "恢复标签页": (["ctrl", "shift", "t"], "恢复标签页", "已恢复刚关的标签页。"),
        "截屏": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
        "截图": (["win", "shift", "s"], "系统截图", "已打开截图工具。"),
    }
    if cmd in hotkeys:
        ks, lbl, spk = hotkeys[cmd]
        _hotkey(ks)
        return ShortcutResult(True, f"本地快捷键:{lbl}", spk, (time.perf_counter() - t0) * 1000.0)

    return ShortcutResult(matched=False)
