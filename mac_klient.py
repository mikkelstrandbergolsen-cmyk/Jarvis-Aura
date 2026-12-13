"""
Mac-klienten: holder en utgående WebSocket til Jarvis-serveren og utfører handlinger.

Sikkerhet: serveren kan bare be om handlingene i ACTIONS under. Ingenting kjøres via shell,
så verken en hacket server eller et feiltolket AI-svar kan kjøre «rm -rf» eller lignende her.

Startes av oppstart.py (som også installerer pakkene). Kan kjøres direkte: python mac_klient.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import socket
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
import websockets

HERE = Path(__file__).resolve().parent
log = logging.getLogger("jarvis-mac")
APP_NAME_RE = re.compile(r"^[\wÆØÅæøå][\wÆØÅæøå .&+'()-]{0,59}$")  # ingen skråstreker, anførselstegn eller ledende «-»
PICTURES = Path.home() / "Pictures" / "Jarvis"


def setup_logging() -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    for h in (RotatingFileHandler(HERE / "jarvis_klient.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"),
              logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)


# ---------------------------------------------------------------- handlinger
def act_open_url(args: dict, cfg: dict) -> str:
    url = str(args.get("url", ""))
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Bare http/https-adresser er tillatt")
    subprocess.run(["open", url], check=True, timeout=15)
    return f"Åpnet {parts.netloc}"


def act_open_app(args: dict, cfg: dict) -> str:
    name = str(args.get("name", "")).strip()
    if not APP_NAME_RE.match(name):
        raise ValueError(f"Ugyldig appnavn: {name!r}")
    r = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        raise RuntimeError(f"Fant ikke appen «{name}» på Macen")
    return f"Startet {name}"


def _copy_image_to_clipboard(png: Path) -> None:
    # AppleScript leser bildefilen og legger den på utklippstavlen som PNG.
    script = f'set the clipboard to (read (POSIX file "{png}") as «class PNGf»)'
    subprocess.run(["osascript", "-e", script], check=True, timeout=15)


def act_whatsapp_dog(args: dict, cfg: dict) -> str:
    data = requests.get("https://dog.ceo/api/breeds/image/random", timeout=10).json()
    img_url = data["message"]
    PICTURES.mkdir(parents=True, exist_ok=True)
    raw = PICTURES / ("hund" + Path(urlsplit(img_url).path).suffix.lower())
    raw.write_bytes(requests.get(img_url, timeout=20).content)
    png = PICTURES / "hund.png"
    subprocess.run(["sips", "-s", "format", "png", str(raw), "--out", str(png)],
                   check=True, capture_output=True, timeout=20)
    _copy_image_to_clipboard(png)

    phone = re.sub(r"[^\d]", "", str(cfg.get("whatsapp_nummer", "")))
    has_app = any(Path(p).exists() for p in ("/Applications/WhatsApp.app", str(Path.home() / "Applications/WhatsApp.app")))
    if has_app:
        target = f"whatsapp://send?phone={phone}" if phone else "whatsapp://"
    else:
        target = f"https://web.whatsapp.com/send?phone={quote(phone)}" if phone else "https://web.whatsapp.com"
    subprocess.run(["open", target], check=True, timeout=15)
    where = "chatten med deg selv" if phone else "WhatsApp (velg chatten din)"
    return (f"Hundebildet ligger på utklippstavlen og {where} er åpnet. "
            "Trykk Cmd+V og Enter for å sende.")


ACTIONS = {"open_url": act_open_url, "open_app": act_open_app, "whatsapp_dog": act_whatsapp_dog}


# ---------------------------------------------------------------- kalender
def calendar_paths(cfg: dict) -> list[Path]:
    names = cfg.get("kalenderfiler") or ["Diverse ting som skjer.ics"]
    out = []
    for n in names:
        p = Path(n).expanduser()
        out.append(p if p.is_absolute() else Path.home() / "Desktop" / n)
    return out


async def calendar_sync(ws, cfg: dict) -> None:
    """Sender kalenderen ved oppkobling og hver gang filen endres på skrivebordet."""
    seen: dict[Path, float] = {}
    while True:
        for path in calendar_paths(cfg):
            try:
                mtime = path.stat().st_mtime
            except FileNotFoundError:
                if path not in seen:
                    log.warning("Finner ikke kalenderfilen %s", path)
                    seen[path] = -1
                continue
            if seen.get(path) != mtime:
                text = path.read_text(encoding="utf-8", errors="replace")
                await ws.send(json.dumps({"type": "calendar", "name": path.name, "ics": text}))
                seen[path] = mtime
                log.info("Sendte kalender %s (%d kB)", path.name, len(text) // 1024)
        await asyncio.sleep(20)


# ---------------------------------------------------------------- hovedløkke
async def handle_messages(ws, cfg: dict) -> None:
    async for raw in ws:
        msg = json.loads(raw)
        if msg.get("type") == "calendar_ack":
            log.info("Serveren leste kalenderen: %s hendelser neste 60 dager", msg.get("events"))
            continue
        if msg.get("type") != "action":
            continue
        name, args = msg.get("action"), msg.get("args") or {}
        fn = ACTIONS.get(name)
        try:
            if fn is None:
                raise ValueError(f"Handlingen «{name}» er ikke tillatt")
            result = await asyncio.to_thread(fn, args, cfg)
            ok = True
        except Exception as exc:
            result, ok = str(exc), False
        log.info("%s %s -> %s", name, args, result)
        await ws.send(json.dumps({"type": "result", "id": msg.get("id"), "ok": ok, "message": result}))


async def run(server_url: str, token: str, cfg: dict) -> None:
    setup_logging()
    base = server_url.rstrip("/")
    ws_url = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    name = quote(socket.gethostname().split(".")[0] or "Mac")
    full = f"{ws_url}/ws/mac?token={quote(token)}&name={name}"
    delay = 2
    while True:
        started = time.monotonic()
        try:
            async with websockets.connect(full, ping_interval=20, ping_timeout=20, max_size=8 * 1024 * 1024) as ws:
                log.info("Tilkoblet %s – Jarvis er klar. (Ctrl+C for å stoppe)", base)
                delay = 2
                tasks = [asyncio.create_task(handle_messages(ws, cfg)), asyncio.create_task(calendar_sync(ws, cfg))]
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in pending:
                    t.cancel()
                for t in done:
                    t.result()
        except websockets.ConnectionClosed as exc:
            if exc.rcvd and exc.rcvd.code == 4401:
                log.error("Serveren avviste nøkkelen. JARVIS_TOKEN på Render må være lik nøkkelen i jarvis_config.json.")
                delay = 30
            else:
                log.warning("Forbindelsen ble brutt (%s)", exc)
        except (OSError, websockets.InvalidHandshake, websockets.InvalidURI) as exc:
            log.warning("Får ikke kontakt med %s (%s)", base, exc)
        if time.monotonic() - started > 60:
            delay = 2
        wait = delay + random.uniform(0, 1)
        log.info("Prøver igjen om %.0f s", wait)
        await asyncio.sleep(wait)
        delay = min(delay * 2, 30)


if __name__ == "__main__":
    cfg = json.loads((HERE / "jarvis_config.json").read_text(encoding="utf-8"))
    try:
        asyncio.run(run(cfg["server_url"], cfg["token"], cfg))
    except KeyboardInterrupt:
        pass
