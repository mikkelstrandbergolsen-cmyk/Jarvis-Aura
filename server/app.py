"""
J.A.R.V.I.S. agent – skyserver (kjører på Render eller lokalt på Macen).

- Serverer nettleser-UI-et (static/index.html).
- POST /api/chat  : tar imot en kommando, lar hjernen (brain.py) bestemme hva som skal gjøres.
- WS  /ws/mac    : Mac-klienten kobler seg hit (bare utgående fra Macen). Serveren sender
                   godkjente handlinger dit, og klienten sender kalenderen opp.

Miljøvariabler:
  JARVIS_TOKEN        påkrevd – samme hemmelighet som i jarvis_config.json på Macen
  ANTHROPIC_API_KEY   valgfri – Claude som hjerne (uten: enkel regelbasert tolking)
  OPENAI_API_KEY      valgfri – for «skriv ... med ChatGPT»
"""
from __future__ import annotations

import asyncio
import hmac
import itertools
import json
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

import brain
import calendar_store

log = logging.getLogger("jarvis")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TOKEN = os.environ.get("JARVIS_TOKEN", "")
STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="J.A.R.V.I.S.")


def token_ok(candidate: str | None) -> bool:
    return bool(TOKEN) and bool(candidate) and hmac.compare_digest(candidate, TOKEN)


# ---------------------------------------------------------------- Mac-forbindelsen
class MacLink:
    def __init__(self) -> None:
        self.ws: WebSocket | None = None
        self.pending: dict[int, asyncio.Future] = {}
        self.ids = itertools.count(1)
        self.name = ""

    @property
    def online(self) -> bool:
        return self.ws is not None

    async def run(self, action: str, args: dict, timeout: float = 30) -> dict:
        if not self.ws:
            return {"ok": False, "message": "Macen er ikke tilkoblet. Start oppstart.py på Macen."}
        rid = next(self.ids)
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        try:
            await self.ws.send_json({"type": "action", "id": rid, "action": action, "args": args})
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "message": "Macen svarte ikke i tide."}
        finally:
            self.pending.pop(rid, None)


mac = MacLink()


# ---------------------------------------------------------------- HTTP
@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/hello")
async def hello():
    # Signatur som oppstart.py bruker for å kjenne igjen riktig server.
    return {"app": "jarvis-agent", "version": 1, "configured": bool(TOKEN)}


@app.get("/healthz")
async def healthz():
    return {"ok": True}


def require_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    if not token_ok(auth.removeprefix("Bearer ").strip()):
        raise HTTPException(401, "Feil eller manglende nøkkel")


@app.get("/api/status")
async def status(request: Request):
    require_token(request)
    return {
        "mac": mac.online,
        "mac_name": mac.name,
        "brain": brain.mode(),
        "chatgpt": brain.chatgpt_available(),
        "calendar": calendar_store.summary(),
        "events": calendar_store.upcoming(days=7)[:8],
    }


@app.post("/api/chat")
async def chat(request: Request):
    require_token(request)
    body = await request.json()
    text = str(body.get("text", "")).strip()[:2000]
    if not text:
        return {"reply": "Jeg hørte ingenting, sir."}
    try:
        reply, actions = await brain.handle(text, mac)
    except Exception as exc:  # aldri krasj UI-et
        log.exception("Hjernefeil")
        reply, actions = f"Noe gikk galt: {exc}", []
    return JSONResponse({"reply": reply, "actions": actions})


@app.post("/api/reset")
async def reset(request: Request):
    require_token(request)
    brain.reset()
    return {"ok": True}


# ---------------------------------------------------------------- WebSocket for Macen
@app.websocket("/ws/mac")
async def ws_mac(ws: WebSocket):
    if not token_ok(ws.query_params.get("token")):
        await ws.close(code=4401)
        return
    await ws.accept()
    if mac.ws is not None:  # ny tilkobling erstatter gammel
        try:
            await mac.ws.close(code=4000)
        except Exception:
            pass
    mac.ws = ws
    mac.name = ws.query_params.get("name", "Mac")
    log.info("Mac tilkoblet: %s", mac.name)
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            kind = msg.get("type")
            if kind == "result":
                fut = mac.pending.get(msg.get("id"))
                if fut and not fut.done():
                    fut.set_result({"ok": bool(msg.get("ok")), "message": str(msg.get("message", ""))})
            elif kind == "calendar":
                count = calendar_store.load(msg.get("name", "kalender.ics"), msg.get("ics", ""))
                await ws.send_json({"type": "calendar_ack", "events": count})
            elif kind == "ping":
                await ws.send_json({"type": "pong"})
    except (WebSocketDisconnect, RuntimeError, json.JSONDecodeError):
        pass
    finally:
        if mac.ws is ws:
            mac.ws = None
            for fut in mac.pending.values():
                if not fut.done():
                    fut.set_result({"ok": False, "message": "Macen koblet fra."})
        log.info("Mac frakoblet")
