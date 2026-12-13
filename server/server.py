"""
J.A.R.V.I.S. Cloud Brain

Run locally:   uvicorn server:app --app-dir server --reload
Production:    see render.yaml (ONE worker: device sockets and the scheduler live in this process)

HTTP (all require  Authorization: Bearer <JARVIS_APP_TOKEN>  unless noted)
  GET  /api/state               features, devices, latest report, token totals
  POST /api/command             {"text": "..."} -> {"reply", "actions"}   (speech is done in the browser)
  POST /api/transcribe          raw audio body -> {"text"}
  POST /api/push/subscribe      PushSubscription JSON
  POST /api/push/test
  POST /api/report/run          generate + push the morning report now
  POST /api/game/task           {"instruction": "..."} -> starts the game agent (one job at a time)
  GET  /api/game/jobs           recent jobs          GET /api/game/jobs/{id}   one job incl. log + review
  POST /api/game/jobs/{id}/cancel
  GET  /api/game/files          file list            GET /api/game/file?path=  one file (text)
  GET  /api/game/download       the whole game folder as a zip
  POST /api/image               {"prompt", "whatsapp": bool} -> {"url", "sent"}
  POST /api/whatsapp/test
  GET  /api/email/drafts        POST /api/email/drafts/{id}/send   DELETE /api/email/drafts/{id}
  GET  /img/{token}.png         (no header: 43-char random capability URL, so WhatsApp can open it)
WebSockets
  /ws/ui      first message {"token": APP_TOKEN}            -> live logs/metrics
  /ws/device  first message {"type":"hello","token": DEVICE_TOKEN, ...}
"""
from __future__ import annotations

import asyncio
import hmac
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
import integrations
import widgets
from brain import Jarvis
from devices import DeviceHub
from game_agent import GameAgent, WorkspaceError
import messaging
from power import SmartPlug
from store import LogBus, Store

problems = config.check()
if problems:
    sys.exit("Jarvis kan ikke starte:\n  - " + "\n  - ".join(problems))

store = Store(config.DATA_DIR)
bus = LogBus()
hub = DeviceHub(bus)
plug = SmartPlug()
light = SmartPlug(device_id=config.SHELLY_LIGHT_DEVICE_ID, channel=config.SHELLY_LIGHT_CHANNEL)
images = messaging.Images(store, bus)
mailer = messaging.Mailer(store, bus)
jarvis = Jarvis(store, bus, hub, plug, light, images=images, mailer=mailer)
game = GameAgent(bus, tracker=jarvis.track)
jarvis.game = game


# ------------------------------------------------------------------ auth
def _ok(given: str, expected: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


async def require_app(authorization: str = Header(default="")) -> None:
    if not _ok(authorization.removeprefix("Bearer ").strip(), config.APP_TOKEN):
        await asyncio.sleep(0.5)  # slows brute force
        raise HTTPException(401, "unauthorized")


# ------------------------------------------------------------------ morning report scheduler
async def run_morning_report(source: str) -> str:
    text, usage = await jarvis.get_report(force=True)
    if usage:
        jarvis.track(usage, 1)
    if config.VAPID_PRIVATE_KEY:
        first = text.split(". ")[0][:170]
        sent, failed = await integrations.push_all(store, "God morgen – morgenrapport", first, "/?report=1")
        bus.log(f"Morgenrapport ({source}): push sendt til {sent} enhet(er), {failed} feilet", "ok" if sent else "warn")
    return text


async def scheduler() -> None:
    hh, mm = (int(x) for x in config.REPORT_TIME.split(":"))
    while True:
        now = datetime.now(config.TZ)
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        bus.log(f"Neste morgenrapport: {nxt:%a %d.%m %H:%M}", "dim")
        await asyncio.sleep((nxt - now).total_seconds())
        if store.get("last_scheduled_report") == nxt.date().isoformat():
            continue  # already ran today (e.g. restart at 06:05)
        store.set("last_scheduled_report", nxt.date().isoformat())
        try:
            await run_morning_report("planlagt")
        except Exception as exc:
            bus.log(f"Morgenrapport feilet: {type(exc).__name__}: {exc}", "error")
        await asyncio.sleep(61)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(scheduler())
    feats = config.features()
    bus.log("J.A.R.V.I.S. Cloud Brain online · " + " ".join(f"{k}:{'✓' if v else '–'}" for k, v in feats.items()), "ok")
    yield
    task.cancel()


app = FastAPI(title="J.A.R.V.I.S.", lifespan=lifespan, docs_url=None, redoc_url=None)


# ------------------------------------------------------------------ API
class Command(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@app.get("/api/state", dependencies=[Depends(require_app)])
async def state():
    return {
        "features": config.features(),
        "devices": hub.snapshot(),
        "report": store.get("report"),
        "totals": store.get("token_totals", {"input": 0, "output": 0, "requests": 0}),
        "vapid_public_key": config.VAPID_PUBLIC_KEY,
        "report_time": config.REPORT_TIME,
        "user_name": config.USER_NAME,
        "timezone": str(config.TZ),
        "game": {"dir": str(config.GAME_DIR), "model": config.GAME_MODEL, "review_model": config.OPENAI_REVIEW_MODEL,
                 "running": game.running() is not None},
    }


@app.get("/api/weather", dependencies=[Depends(require_app)])
async def weather():
    try:
        return await widgets.weather()
    except Exception as exc:
        raise HTTPException(502, f"Værdata utilgjengelig: {type(exc).__name__}")


@app.get("/api/calendar", dependencies=[Depends(require_app)])
async def calendar():
    return await widgets.agenda()


@app.get("/api/toggles", dependencies=[Depends(require_app)])
async def toggles():
    lys = {"available": light.configured, "on": None}
    if light.configured:
        try:
            lys["on"] = bool((await light.status())["on"])
        except Exception as exc:
            lys.update(available=False, error=str(exc)[:120])
    dev = hub.pick(config.DEFAULT_DEVICE)
    d = hub.devices.get(dev) if dev else None
    fokus = {"available": bool(d and d.get("focus_available")), "on": bool(d and d.get("focus"))}
    return {"lys": lys, "fokus": fokus}


class Toggle(BaseModel):
    name: str = Field(pattern="^(lys|fokus)$")
    on: bool


@app.post("/api/toggle", dependencies=[Depends(require_app)])
async def toggle(t: Toggle):
    msg = await (jarvis.set_light(t.on) if t.name == "lys" else jarvis.set_focus(t.on))
    return {"message": msg, **(await toggles())}


@app.post("/api/command", dependencies=[Depends(require_app)])
async def command(cmd: Command):
    bus.log(f"Kommando: {cmd.text[:120]}")
    return await jarvis.handle(cmd.text.strip())


# ------------------------------------------------------------------ game agent
class GameTask(BaseModel):
    instruction: str = Field(min_length=3, max_length=8000)


@app.post("/api/game/task", dependencies=[Depends(require_app)])
async def game_task(t: GameTask):
    if not game.claude:
        raise HTTPException(503, "Spillagenten krever ANTHROPIC_API_KEY")
    try:
        return game.start(t.instruction, source="app")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/game/jobs", dependencies=[Depends(require_app)])
async def game_jobs():
    return {"jobs": game.list_jobs(), "running": game.running() is not None}


@app.get("/api/game/jobs/{job_id}", dependencies=[Depends(require_app)])
async def game_job(job_id: str):
    job = game.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Ukjent jobb")
    return job


@app.post("/api/game/jobs/{job_id}/cancel", dependencies=[Depends(require_app)])
async def game_cancel(job_id: str):
    if not game.cancel(job_id):
        raise HTTPException(409, "Jobben kjører ikke")
    return {"ok": True}


@app.get("/api/game/files", dependencies=[Depends(require_app)])
async def game_files():
    files = game.ws.files()
    return {"dir": str(config.GAME_DIR), "files": files, "bytes": sum(f["size"] for f in files)}


@app.get("/api/game/file", dependencies=[Depends(require_app)])
async def game_file(path: str):
    try:
        # text/plain + nosniff: the browser never renders or runs game code on the Jarvis origin
        return PlainTextResponse(game.ws.read(path), headers={"X-Content-Type-Options": "nosniff"})
    except WorkspaceError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/game/download", dependencies=[Depends(require_app)])
async def game_download():
    data = await asyncio.to_thread(game.ws.zip_bytes)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="mitt-3d-spill.zip"', "Cache-Control": "no-store"})


@app.post("/api/transcribe", dependencies=[Depends(require_app)])
async def transcribe(request: Request):
    if not config.OPENAI_API_KEY:
        raise HTTPException(503, "Tale-til-tekst krever OPENAI_API_KEY")
    audio = await request.body()
    if not audio or len(audio) > 10_000_000:
        raise HTTPException(413, "Lydopptaket er tomt eller for stort")
    text = await integrations.transcribe(audio, request.headers.get("content-type", "audio/mp4"))
    bus.log(f"Hørte: «{text[:120]}»")
    return {"text": text}


@app.post("/api/push/subscribe", dependencies=[Depends(require_app)])
async def push_subscribe(sub: dict):
    if not isinstance(sub.get("endpoint"), str) or not isinstance(sub.get("keys"), dict):
        raise HTTPException(400, "ugyldig subscription")
    store.add_sub({"endpoint": sub["endpoint"], "keys": sub["keys"]})
    bus.log("Push: ny enhet registrert", "ok")
    return {"ok": True}


@app.post("/api/push/test", dependencies=[Depends(require_app)])
async def push_test():
    if not config.VAPID_PRIVATE_KEY:
        raise HTTPException(503, "VAPID-nøkler mangler")
    sent, failed = await integrations.push_all(store, "J.A.R.V.I.S.", "Push-varsler fungerer.", "/")
    return {"sent": sent, "failed": failed}


@app.post("/api/report/run", dependencies=[Depends(require_app)])
async def report_now():
    return {"text": await run_morning_report("manuell")}


# ------------------------------------------------------------------ images, WhatsApp, e-mail
class ImageReq(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    whatsapp: bool = False


@app.post("/api/image", dependencies=[Depends(require_app)])
async def make_image(req: ImageReq):
    try:
        img = await images.generate(req.prompt)
        sent = False
        if req.whatsapp:
            if not img["url"].startswith("http"):
                raise messaging.MessagingError("PUBLIC_BASE_URL mangler, så WhatsApp-lenken kan ikke lages.")
            await messaging.whatsapp_send(f"Jarvis: bildet ditt er klart\n{img['url']}")
            sent = True
        return {"url": img["url"], "sent": sent}
    except messaging.MessagingError as exc:
        raise HTTPException(400, str(exc))


@app.get("/img/{name}")
async def image_file(name: str):
    path = images.path_for(name.removesuffix(".png")) if name.endswith(".png") else None
    if not path:
        await asyncio.sleep(0.3)
        raise HTTPException(404)
    return FileResponse(path, media_type="image/png", headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'", "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex"})


@app.post("/api/whatsapp/test", dependencies=[Depends(require_app)])
async def whatsapp_test():
    try:
        await messaging.whatsapp_send("Jarvis: WhatsApp-varsler fungerer.")
    except messaging.MessagingError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


@app.get("/api/email/drafts", dependencies=[Depends(require_app)])
async def email_drafts():
    return {"drafts": list(mailer.drafts().values()), "configured": mailer.configured}


@app.post("/api/email/drafts/{draft_id}/send", dependencies=[Depends(require_app)])
async def email_send(draft_id: str):
    """The tap on 'Send' in the app IS the user's confirmation."""
    try:
        d = await mailer.send_draft(draft_id)
    except messaging.MessagingError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "to": d["to"], "subject": d["subject"]}


@app.delete("/api/email/drafts/{draft_id}", dependencies=[Depends(require_app)])
async def email_discard(draft_id: str):
    if not mailer.discard(draft_id):
        raise HTTPException(404, "Fant ikke utkastet")
    return {"ok": True}


@app.get("/healthz")
async def healthz():
    return {"ok": True}


# ------------------------------------------------------------------ WebSockets
async def _first_message(ws: WebSocket) -> dict | None:
    try:
        return await asyncio.wait_for(ws.receive_json(), timeout=8)
    except Exception:
        return None


@app.websocket("/ws/ui")
async def ws_ui(ws: WebSocket):
    await ws.accept()
    hello = await _first_message(ws)
    if not hello or not _ok(str(hello.get("token", "")), config.APP_TOKEN):
        await ws.close(code=4401)
        return
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    bus.listeners.add(q)
    try:
        for ev in list(bus.backlog)[-80:]:
            await ws.send_json(ev)
        await ws.send_json({"type": "devices", "devices": hub.snapshot()})
        while True:
            await ws.send_json(await q.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.listeners.discard(q)


@app.websocket("/ws/device")
async def ws_device(ws: WebSocket):
    await ws.accept()
    hello = await _first_message(ws)
    if not hello or hello.get("type") != "hello" or not _ok(str(hello.get("token", "")), config.DEVICE_TOKEN):
        bus.log("Avviste en enhet med feil token", "warn")
        await ws.close(code=4401)
        return
    await hub.serve(ws, hello)


# ------------------------------------------------------------------ PWA (served last, catches "/")
STATIC = config.ROOT / "static"


@app.get("/sw.js")
async def service_worker():  # must be served from "/" so its scope covers the whole app
    return FileResponse(STATIC / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


@app.exception_handler(500)
async def on_error(_req, exc):
    bus.log(f"Serverfeil: {exc}", "error")
    return JSONResponse({"detail": "internal error"}, status_code=500)
