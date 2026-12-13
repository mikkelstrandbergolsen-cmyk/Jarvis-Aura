"""
Registry of connected desktop clients (jarvis_client.py) and request/response over WebSocket.

The server only ever sends structured commands, never command lines:
  {"type": "launch", "app": "discord"}       app id from the client's own apps.json
  {"type": "open_app", "name": "Spotify"}    macOS only, if the client allows it: `open -a Spotify` (no shell)
  {"type": "open_url", "url": "https://…"}   http/https only, opened in the default browser
The client validates everything again on its side.
"""
from __future__ import annotations

import asyncio
import time
import uuid

from fastapi import WebSocket

from store import LogBus

ALLOWED_COMMANDS = {"launch", "shutdown", "cancel_shutdown", "ping", "focus", "open_app", "open_url"}


class DeviceHub:
    def __init__(self, bus: LogBus):
        self.bus = bus
        self.devices: dict[str, dict] = {}  # name -> {"ws", "apps", "platform", "since"}
        self.pending: dict[str, asyncio.Future] = {}
        self.disconnected: dict[str, asyncio.Event] = {}

    def online(self) -> list[str]:
        return list(self.devices)

    def snapshot(self) -> list[dict]:
        return [{"name": n, "platform": d["platform"], "since": d["since"], "stats": d.get("stats"),
                 "focus": d.get("focus", False), "focus_available": d.get("focus_available", False),
                 "any_app": d.get("any_app", False), "can_open_url": d.get("can_open_url", False),
                 "apps": [{"id": a["id"], "name": a.get("name", a["id"])} for a in d["apps"]]}
                for n, d in self.devices.items()]

    def pick(self, name: str | None) -> str | None:
        if name and name in self.devices:
            return name
        return next(iter(self.devices), None)

    def disconnect_event(self, name: str) -> asyncio.Event:
        return self.disconnected.setdefault(name, asyncio.Event())

    async def serve(self, ws: WebSocket, hello: dict) -> None:
        name = str(hello.get("device") or "desktop")[:40]
        apps = [a for a in hello.get("apps", []) if isinstance(a, dict) and isinstance(a.get("id"), str)][:100]
        old = self.devices.get(name)
        if old:  # same device reconnecting: replace the stale socket
            try:
                await old["ws"].close(code=4000)
            except Exception:
                pass
        self.devices[name] = {"ws": ws, "apps": apps, "platform": str(hello.get("platform", "?"))[:40], "since": time.time(),
                              "focus_available": bool(hello.get("focus_available")), "focus": False, "stats": None,
                              "any_app": bool(hello.get("any_app")), "can_open_url": bool(hello.get("can_open_url"))}
        self.disconnect_event(name).clear()
        self.bus.log(f"Uplink: {name} koblet til ({len(apps)} apper)", "ok")
        self.bus.event({"type": "devices", "devices": self.snapshot()})
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("type") == "result" and msg.get("id") in self.pending:
                    fut = self.pending.pop(msg["id"])
                    if not fut.done():
                        fut.set_result(msg)
                elif msg.get("type") == "stats":
                    stats = {k: max(0.0, min(100.0, float(msg[k]))) for k in ("cpu", "ram") if isinstance(msg.get(k), (int, float))}
                    self.devices[name]["stats"] = stats
                    self.bus.event({"type": "stats", "device": name, **stats})
                elif msg.get("type") == "log":
                    self.bus.log(f"{name}: {str(msg.get('msg'))[:300]}", "dim")
        except Exception:
            pass
        finally:
            if self.devices.get(name, {}).get("ws") is ws:
                del self.devices[name]
                self.disconnect_event(name).set()
                self.bus.log(f"Uplink: {name} frakoblet", "warn")
                self.bus.event({"type": "devices", "devices": self.snapshot()})

    async def command(self, name: str, payload: dict, timeout: float = 10) -> dict:
        if payload.get("type") not in ALLOWED_COMMANDS:
            raise ValueError(f"Ukjent kommando {payload.get('type')}")
        dev = self.devices.get(name)
        if not dev:
            raise LookupError(f"{name} er ikke tilkoblet")
        rid = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        await dev["ws"].send_json({**payload, "id": rid})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(rid, None)
