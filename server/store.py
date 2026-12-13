"""Tiny persistent state: SQLite in DATA_DIR (mount a persistent disk there in production)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path


class Store:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(data_dir / "jarvis.db", check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS push_subs (endpoint TEXT PRIMARY KEY, data TEXT NOT NULL, created REAL)")

    def get(self, key: str, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                            (key, json.dumps(value)))

    def add_sub(self, sub: dict) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO push_subs(endpoint,data,created) VALUES(?,?,?)",
                            (sub["endpoint"], json.dumps(sub), time.time()))

    def remove_sub(self, endpoint: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))

    def subs(self) -> list[dict]:
        with self.lock:
            return [json.loads(r[0]) for r in self.db.execute("SELECT data FROM push_subs")]


class LogBus:
    """In-memory event stream for the HUD (logs, metrics, state). Last N events are replayed on connect."""

    def __init__(self, size: int = 300):
        self.backlog: deque[dict] = deque(maxlen=size)
        self.listeners: set = set()

    def log(self, msg: str, level: str = "info") -> None:
        self.event({"type": "log", "level": level, "msg": msg})

    def event(self, ev: dict) -> None:
        ev = {"ts": time.time(), **ev}
        if ev["type"] == "log":
            self.backlog.append(ev)
            print(f"[{ev['level']}] {ev['msg']}", flush=True)
        for q in list(self.listeners):
            try:
                q.put_nowait(ev)
            except Exception:
                pass  # slow listener: drop rather than block the server
