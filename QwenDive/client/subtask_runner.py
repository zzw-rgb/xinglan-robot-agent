"""QwenDive P2 — Async Background Sub-Task & Safe Local Shell/CLI Executor (Planning Mode).

Allows QwenDive to handle complex engineering / file / diagnostic tasks in the background
WITHOUT stealing the user's mouse or blocking ongoing voice conversation:
  - Read-only / safe diagnostic PowerShell & Python tasks run immediately asynchronously
  - The gateway checks batches for sensitive commands before dispatch
  - Streams concise summary back to QwenDive console + optional voice notification when finished!
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
import uuid
from typing import Callable

class BackgroundSubtaskRunner:
    def __init__(self, on_done_cb: Callable[[str, str, bool, str], None]):
        """`on_done_cb(task_id, title, ok, summary_text)` called when background task finishes."""
        self._on_done = on_done_cb
        self._lock = threading.Lock()
        self._active: dict[str, subprocess.Popen] = {}

    def submit_shell(self, title: str, command: str, cwd: str | None = None, timeout_s: int = 35) -> str:
        task_id = uuid.uuid4().hex[:8]
        t = threading.Thread(
            target=self._run_worker,
            args=(task_id, title, command, cwd or os.getcwd(), timeout_s),
            daemon=True,
        )
        t.start()
        return task_id

    def _run_worker(self, task_id: str, title: str, command: str, cwd: str, timeout_s: int) -> None:
        t0 = time.perf_counter()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", command],
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            with self._lock:
                self._active[task_id] = proc
            try:
                out, err = proc.communicate(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                self._on_done(task_id, title, False, f"后台任务超时({timeout_s}s)")
                return
            finally:
                with self._lock:
                    self._active.pop(task_id, None)

            dt_ms = (time.perf_counter() - t0) * 1000.0
            combined = (out.strip() or err.strip() or "(无输出)")
            lines = [ln for ln in combined.splitlines() if ln.strip()]
            preview = "\n".join(lines[:10])[:600]
            ok = proc.returncode == 0
            self._on_done(task_id, title, ok, f"[{dt_ms:.0f}ms rc={proc.returncode}]\n{preview}")
        except Exception as e:
            self._on_done(task_id, title, False, f"后台任务异常: {e}")

    def cancel_all(self) -> None:
        with self._lock:
            procs = list(self._active.values())
            self._active.clear()
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
