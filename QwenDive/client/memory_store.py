"""QwenDive P2 — Persistent Local SQLite Episodic Computer Memory (200+ Traces & Time-Range Recall).

Inspired by MiniSkydive's persistent local computer memory:
  - Stores timestamped user utterances, AI replies, executed actions, foreground windows, and
    compact thumbnail paths in `~/.qwendive/memory.db`
  - Supports instant time-range recall ("刚才 / 10分钟前 / 今天上午") and keyword lookup across
    sessions and applications!
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from PIL import Image

MEM_DIR = Path.home() / ".qwendive"
DB_PATH = MEM_DIR / "memory.db"
THUMB_DIR = MEM_DIR / "thumbs"


class LocalMemoryStore:
    def __init__(self, db_path: Path = DB_PATH, thumb_dir: Path = THUMB_DIR):
        self.db_path = db_path
        self.thumb_dir = thumb_dir
        self._lock = threading.Lock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    time_str TEXT NOT NULL,
                    fg_window TEXT DEFAULT '',
                    user_text TEXT DEFAULT '',
                    ai_reply TEXT DEFAULT '',
                    actions_summary TEXT DEFAULT '',
                    mode TEXT DEFAULT 'fast',
                    thumb_path TEXT DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_episodes_ts ON episodes(ts DESC)")
            conn.commit()

    def record(
        self,
        fg_window: str,
        user_text: str,
        ai_reply: str = "",
        actions_summary: str = "",
        mode: str = "fast",
        pil_frame: Image.Image | None = None,
    ) -> int:
        now = time.time()
        tstr = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        tpath = ""
        if pil_frame is not None:
            try:
                fn = f"ep_{int(now * 1000)}.jpg"
                p = self.thumb_dir / fn
                thumb = pil_frame.copy()
                thumb.thumbnail((640, 360), Image.Resampling.BILINEAR)
                thumb.save(p, format="JPEG", quality=68)
                tpath = str(p)
                self._prune_thumbs(max_keep=220)
            except Exception:
                tpath = ""

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO episodes (ts, time_str, fg_window, user_text, ai_reply, actions_summary, mode, thumb_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, tstr, fg_window[:120], user_text[:500], ai_reply[:500], actions_summary[:500], mode, tpath),
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def _prune_thumbs(self, max_keep: int = 220) -> None:
        try:
            files = sorted(self.thumb_dir.glob("ep_*.jpg"), key=lambda x: x.stat().st_mtime, reverse=True)
            for old in files[max_keep:]:
                try:
                    old.unlink()
                except Exception:
                    pass
        except Exception:
            pass

    def count(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM episodes").fetchone()
            return int(row["c"]) if row else 0

    def recent_summary(self, limit: int = 6) -> list[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT time_str, fg_window, user_text, ai_reply, actions_summary FROM episodes ORDER BY ts DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out: list[str] = []
        for r in reversed(rows):
            hhmm = r["time_str"][11:16]
            bits = [f"[{hhmm} {r['fg_window'][:18]}] U:{r['user_text'][:40]}"]
            if r["actions_summary"]:
                bits.append(f"Act:{r['actions_summary'][:45]}")
            if r["ai_reply"]:
                bits.append(f"AI:{r['ai_reply'][:36]}")
            out.append(" | ".join(bits))
        return out

    def search(self, query: str = "", minutes_ago: float | None = None, limit: int = 8) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if minutes_ago is not None and minutes_ago > 0:
            clauses.append("ts >= ?")
            params.append(time.time() - minutes_ago * 60.0)
        if query.strip():
            q = f"%{query.strip()}%"
            clauses.append("(user_text LIKE ? OR ai_reply LIKE ? OR fg_window LIKE ? OR actions_summary LIKE ?)")
            params.extend([q, q, q, q])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT id, ts, time_str, fg_window, user_text, ai_reply, actions_summary, mode, thumb_path FROM episodes {where} ORDER BY ts DESC LIMIT ?"
        params.append(limit)
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
