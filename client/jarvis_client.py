"""
J.A.R.V.I.S. desktop client – keeps a WebSocket uplink to the Cloud Brain and executes ALLOW-LISTED actions.

Security model
- Outbound connection only (wss://). Nothing listens on your PC; no router ports are opened.
- The server can only reference app IDs from apps.json on THIS machine. It never sends command lines,
  so even a compromised server cannot run arbitrary programs here.
- Shutdown uses Windows' own delayed shutdown (60 s) and can be cancelled.

Config: client/.env (JARVIS_URL, JARVIS_DEVICE_TOKEN, JARVIS_DEVICE_NAME) and client/apps.json.
Run:    pythonw jarvis_client.py   (no console window)  – see install_windows.ps1 for autostart.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import os
import platform
import random
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import websockets

try:
    import psutil  # optional: CPU/RAM widget
except ImportError:
    psutil = None

HERE = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env(HERE / ".env")
URL = os.environ.get("JARVIS_URL", "").rstrip("/")            # e.g. wss://jarvis-cloud.onrender.com
TOKEN = os.environ.get("JARVIS_DEVICE_TOKEN", "")
NAME = os.environ.get("JARVIS_DEVICE_NAME", "desktop")
IS_WINDOWS = sys.platform == "win32"

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[RotatingFileHandler(HERE / "jarvis_client.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"),
              logging.StreamHandler()],
)
log = logging.getLogger("jarvis-client")


PROCESS_RE = re.compile(r"^[\w .()-]{1,64}\.exe$", re.I)


def load_focus_list() -> list[str]:
    """apps.json "_focus_close": process names to close in focus mode, e.g. ["Discord.exe", "steam.exe"]."""
    path = HERE / "apps.json"
    if not path.exists():
        return []
    names = json.loads(path.read_text(encoding="utf-8")).get("_focus_close", [])
    return [n for n in names if isinstance(n, str) and PROCESS_RE.match(n)]


def load_apps() -> dict[str, dict]:
    """apps.json: {"discord": {"name": "Discord", "run": [...]} | {"open": "steam://..."}}"""
    path = HERE / "apps.json"
    if not path.exists():
        log.warning("apps.json mangler – ingen apper kan startes")
        return {}
    apps = json.loads(path.read_text(encoding="utf-8"))
    valid = {}
    for app_id, spec in apps.items():
        if app_id.startswith("_"):
            continue  # comments / examples
        if isinstance(spec, dict) and (isinstance(spec.get("run"), list) or isinstance(spec.get("open"), str)):
            valid[app_id] = spec
        else:
            log.warning("Ignorerer ugyldig app-oppføring %s", app_id)
    return valid


def launch(spec: dict) -> None:
    if "run" in spec:
        args = [os.path.expandvars(a) for a in spec["run"]]
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0
        subprocess.Popen(args, shell=False, close_fds=True, creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        target = os.path.expandvars(spec["open"])
        if IS_WINDOWS:
            os.startfile(target)  # URIs (steam://, discord://) and file paths via their registered handler
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])


def handle(msg: dict, apps: dict) -> dict:
    kind = msg.get("type")
    if kind == "ping":
        return {"ok": True, "message": "pong"}
    if kind == "launch":
        app_id = msg.get("app")
        spec = apps.get(app_id)
        if not spec:  # second check, independent of the server
            return {"ok": False, "message": f"'{app_id}' er ikke tillatt på denne maskinen."}
        try:
            launch(spec)
            log.info("Startet %s", app_id)
            return {"ok": True, "message": f"{spec.get('name', app_id)} startes på {NAME}."}
        except Exception as exc:
            log.exception("Kunne ikke starte %s", app_id)
            return {"ok": False, "message": f"Kunne ikke starte {app_id}: {exc}"}
    if kind == "shutdown":
        delay = max(30, min(int(msg.get("delay", 60)), 600))
        if not IS_WINDOWS:
            return {"ok": False, "message": "Fjern-avslutning er bare støttet på Windows."}
        subprocess.run(["shutdown", "/s", "/t", str(delay), "/c", "J.A.R.V.I.S.: avslutter. Kjør 'shutdown /a' for å avbryte."],
                       check=False)
        log.warning("Avslutning planlagt om %ss", delay)
        return {"ok": True, "message": f"{NAME} slås av om {delay} sekunder."}
    if kind == "focus":
        names = load_focus_list()
        if not names:
            return {"ok": False, "message": "Fokusmodus er ikke satt opp (_focus_close i apps.json)."}
        if not msg.get("on"):
            return {"ok": True, "message": "Fokusmodus er av."}
        closed = []
        for name in names:  # names come ONLY from the local apps.json, never from the server
            if IS_WINDOWS:
                r = subprocess.run(["taskkill", "/IM", name], capture_output=True, check=False)  # polite close, no /F
                if r.returncode == 0:
                    closed.append(name)
        log.info("Fokusmodus på – lukket: %s", closed)
        return {"ok": True, "message": f"Fokusmodus på. Lukket {len(closed)} app(er)." if closed else "Fokusmodus på. Ingen distraksjoner var åpne."}
    if kind == "cancel_shutdown":
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/a"], check=False)
        return {"ok": True, "message": "Avslutningen er avbrutt."}
    return {"ok": False, "message": f"Ukjent kommando {kind}"}


async def session(apps: dict) -> None:
    async with websockets.connect(f"{URL}/ws/device", ping_interval=20, ping_timeout=20,
                                  open_timeout=15, max_size=2**20) as ws:
        await ws.send(json.dumps({
            "type": "hello", "token": TOKEN, "device": NAME, "platform": platform.platform(),
            "apps": [{"id": k, "name": v.get("name", k)} for k, v in apps.items()],
            "focus_available": bool(load_focus_list()),
        }))
        log.info("Uplink etablert til %s som '%s' (%d apper)", URL, NAME, len(apps))
        stats_task = asyncio.create_task(send_stats(ws)) if psutil else None
        try:
            await receive_loop(ws, apps)
        finally:
            if stats_task:
                stats_task.cancel()


async def send_stats(ws) -> None:
    psutil.cpu_percent(interval=None)  # first call primes the counter
    while True:
        await asyncio.sleep(5)
        await ws.send(json.dumps({"type": "stats", "cpu": psutil.cpu_percent(interval=None),
                                  "ram": psutil.virtual_memory().percent}))


async def receive_loop(ws, apps: dict) -> None:
    async for raw in ws:
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        result = await asyncio.to_thread(handle, msg, apps)
        await ws.send(json.dumps({"type": "result", "id": msg.get("id"), **result}))


async def main() -> None:
    if not URL.startswith("wss://") and not URL.startswith("ws://localhost") and not URL.startswith("ws://127.0.0.1"):
        sys.exit("JARVIS_URL må starte med wss:// (kryptert). ws:// er bare lov mot localhost.")
    if len(TOKEN) < 24:
        sys.exit("JARVIS_DEVICE_TOKEN mangler i client/.env")
    backoff = 2
    while True:
        apps = load_apps()  # re-read on every reconnect, so editing apps.json needs no restart
        try:
            await session(apps)
            backoff = 2
        except websockets.exceptions.InvalidStatus as exc:
            log.error("Serveren avviste tilkoblingen: %s", exc)
        except Exception as exc:
            if isinstance(exc, websockets.exceptions.ConnectionClosed) and exc.rcvd and exc.rcvd.code == 4401:
                log.error("Feil JARVIS_DEVICE_TOKEN – sjekk client/.env")
                backoff = 300
            else:
                log.warning("Uplink brutt (%s: %s)", type(exc).__name__, exc)
        delay = backoff + random.uniform(0, backoff / 2)
        log.info("Kobler til igjen om %.0f s", delay)
        await asyncio.sleep(delay)
        backoff = min(backoff * 2, 300)


if __name__ == "__main__":
    asyncio.run(main())
