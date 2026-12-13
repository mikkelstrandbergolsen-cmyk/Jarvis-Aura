"""
The Jarvis brain: Claude with a FIXED set of tools.

Security model
- Claude can only call the tools below. Every tool validates its arguments again in Python.
- launch_app only accepts app ids the desktop client itself announced (and the client re-checks them).
- E-mail is two-step: draft_email only creates a draft. send_email_draft refuses unless the user's CURRENT message
  is a plain confirmation ("ja, send") and the draft was created in an EARLIER turn, so the model can never
  draft-and-send on its own. The app also has Send/Avbryt buttons on the draft.
- sok_pa_internett returns its answer DIRECTLY to the user (like read_emails): web text never reaches a model
  that has tools, so a web page can't trigger e-mail, WhatsApp or Mac commands.
- Mac/PC control is structured (app id / app name / http(s) URL). The desktop client re-validates and never
  uses a shell.
- WhatsApp goes only to the owner's own number (CallMeBot can't send to anyone else).
- read_emails / morning_report return their text DIRECTLY to the user and end the turn. E-mail content
  is therefore never fed back into a model that has tools, so a malicious e-mail can't boot/shut down the PC.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime

import config
import integrations
import messaging
import search
import widgets
from devices import DeviceHub
from power import SmartPlug
from store import LogBus, Store

SYSTEM = """Du er J.A.R.V.I.S., Mikkels personlige assistent. Du svarer på naturlig, presis norsk bokmål,
med en lun, britisk butler-aktig tone. Svarene blir LEST HØYT: maks 2–3 korte setninger, ingen markdown,
ingen lister, ingen emojier. Bruk verktøyene når brukeren ber om en handling. Ikke påstå at noe er gjort
før verktøyet har bekreftet det. Hvis noe feiler, si kort hva som skjedde.
E-post: lag alltid et utkast med draft_email, les kort opp mottaker og emne, og spør «Skal jeg sende den?».
Kall send_email_draft bare når brukeren har svart ja i en ny melding. Send aldri uten bekreftelse.
Bilder: bruk generate_image; bildet sendes automatisk til WhatsApp med mindre brukeren sier noe annet.
Nettet: bruk sok_pa_internett for alt som krever ferske opplysninger (vær andre steder, nyheter, sportsresultater,
åpningstider, fakta du er usikker på). Gjett aldri på resultater eller nyheter.
Mac/PC: «åpne Spotify» = launch_app (bruk app-id hvis den finnes i tilstanden, ellers appnavnet).
«Åpne en Google-fane» = open_url med https://www.google.com (eller et søk: https://www.google.com/search?q=...).

Nåværende tilstand:
{state}"""

TOOLS = [
    {"name": "boot_pc", "description": "Skru på den stasjonære PC-en via smartpluggen.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "shutdown_pc", "description": "Slå av en tilkoblet PC trygt (Windows avslutter, deretter kuttes pluggen). Kan avbrytes i 60 sekunder.",
     "input_schema": {"type": "object", "properties": {"device": {"type": "string"}}}},
    {"name": "cancel_shutdown", "description": "Avbryt en planlagt avslutning.",
     "input_schema": {"type": "object", "properties": {"device": {"type": "string"}}}},
    {"name": "launch_app", "description": "Åpne et program på en tilkoblet Mac/PC. 'app' er en app-id fra tilstanden, "
     "eller (på Mac som tillater det) programnavnet slik det heter i Programmer-mappen, f.eks. 'Spotify'.",
     "input_schema": {"type": "object", "properties": {"app": {"type": "string"}, "device": {"type": "string"}}, "required": ["app"]}},
    {"name": "open_url", "description": "Åpne en nettside (ny fane) i standardnettleseren på en tilkoblet Mac/PC. Bare http/https.",
     "input_schema": {"type": "object", "properties": {"url": {"type": "string"}, "device": {"type": "string"}}, "required": ["url"]}},
    {"name": "sok_pa_internett", "description": "Søk på internett og svar brukeren direkte (vær/Yr, nyheter, fotballresultater, "
     "ferske fakta). Svaret leses opp for brukeren og avslutter turen.",
     "input_schema": {"type": "object", "properties": {
         "sporsmal": {"type": "string", "description": "Brukerens spørsmål, presist formulert"},
         "sokeord": {"type": "string", "description": "Gode søkeord, f.eks. 'Brann resultat i går' eller 'yr Vennesla'"},
         "type": {"type": "string", "enum": ["web", "news"], "description": "news for nyheter og sportsresultater"}},
         "required": ["sporsmal", "sokeord"]}},
    {"name": "set_light", "description": "Slå lyset (Lys-pluggen) på eller av.",
     "input_schema": {"type": "object", "properties": {"on": {"type": "boolean"}}, "required": ["on"]}},
    {"name": "set_focus", "description": "Slå fokusmodus på PC-en på (lukker distraksjons-apper) eller av.",
     "input_schema": {"type": "object", "properties": {"on": {"type": "boolean"}}, "required": ["on"]}},
    {"name": "pc_status", "description": "Sjekk om PC-en er på (klient-tilkobling og strømforbruk).",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "read_emails", "description": "Les og oppsummer uleste e-poster høyt.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "generate_image", "description": "Lag et bilde fra en beskrivelse (GPT Image). Som standard sendes en "
     "WhatsApp-melding med lenke til bildet til brukerens egen telefon (send_to_phone=false for å la være).",
     "input_schema": {"type": "object", "properties": {
         "prompt": {"type": "string", "description": "Detaljert bildebeskrivelse, gjerne på engelsk"},
         "send_to_phone": {"type": "boolean"}}, "required": ["prompt"]}},
    {"name": "send_whatsapp", "description": "Send en kort tekstmelding på WhatsApp til brukerens EGEN telefon.",
     "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "draft_email", "description": "Lag et e-postutkast som brukeren må bekrefte før det sendes. Sender IKKE.",
     "input_schema": {"type": "object", "properties": {
         "to": {"type": "array", "items": {"type": "string"}, "description": "E-postadresser"},
         "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "subject", "body"]}},
    {"name": "send_email_draft", "description": "Send et utkast, KUN etter at brukeren har sagt ja i en ny melding.",
     "input_schema": {"type": "object", "properties": {"draft_id": {"type": "string"}}, "required": ["draft_id"]}},
    {"name": "discard_email_draft", "description": "Forkast et e-postutkast.",
     "input_schema": {"type": "object", "properties": {"draft_id": {"type": "string"}}, "required": ["draft_id"]}},
    {"name": "morning_report", "description": "Gi dagens morgenrapport om søvn, restitusjon og trening.",
     "input_schema": {"type": "object", "properties": {"refresh": {"type": "boolean"}}}},
]


class Jarvis:
    def __init__(self, store: Store, bus: LogBus, hub: DeviceHub, plug: SmartPlug, light: SmartPlug | None = None,
                 images=None, mailer=None):
        self.store, self.bus, self.hub, self.plug = store, bus, hub, plug
        self.images = images  # messaging.Images | None
        self.mailer = mailer  # messaging.Mailer | None
        self.turn = 0         # increments per user message; used for the e-mail confirmation rule
        self.user_text = ""   # the CURRENT user message, exactly as typed/spoken
        self.extra: dict = {"images": [], "drafts": []}
        self.light = light or SmartPlug(device_id="")
        self.history: list[dict] = []  # plain text turns only
        self.client = None
        if config.ANTHROPIC_API_KEY:
            from anthropic import AsyncAnthropic
            self.client = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
        self.lock = asyncio.Lock()

    # ------------------------------------------------------------ metrics
    def track(self, usage: dict, seconds: float) -> None:
        totals = self.store.get("token_totals", {"input": 0, "output": 0, "requests": 0})
        totals["input"] += usage["input"]
        totals["output"] += usage["output"]
        totals["requests"] += 1
        self.store.set("token_totals", totals)
        tps = usage["output"] / seconds if seconds > 0 else 0
        self.bus.event({"type": "metrics", "tps": round(tps, 1), "last": usage, "totals": totals})

    def state_text(self, agenda: str = "") -> str:
        devs = self.hub.snapshot()
        lines = [f"- Klokka er {datetime.now(config.TZ):%H:%M, %A %d.%m.%Y}."]
        if devs:
            for d in devs:
                apps = ", ".join(f"{a['id']} ({a['name']})" for a in d["apps"]) or "ingen"
                extra = " Kan også åpne alle installerte Mac-apper ved navn." if d.get("any_app") else ""
                lines.append(f"- Maskin '{d['name']}' ({d['platform']}) er tilkoblet. App-id-er: {apps}.{extra}")
        else:
            lines.append("- Ingen Mac/PC er tilkoblet (av, eller klienten kjører ikke).")
        lines.append(f"- Smartplugg: {'konfigurert' if self.plug.configured else 'ikke konfigurert'}. "
                     f"Lys-plugg: {'konfigurert' if self.light.configured else 'ikke konfigurert'}.")
        if self.mailer:
            for d in self.mailer.drafts().values():
                lines.append(f"- Ventende e-postutkast {d['id']}: til {', '.join(d['to'])}, emne «{d['subject']}» (ikke sendt).")
        if agenda:
            lines.append(agenda)
        return "\n".join(lines)

    # ------------------------------------------------------------ main entry
    async def handle(self, text: str) -> dict:
        if not self.client:
            return {"reply": "Hjernen min mangler ANTHROPIC_API_KEY.", "actions": []}
        async with self.lock:  # one conversation turn at a time keeps history consistent
            t0 = time.perf_counter()
            usage = {"input": 0, "output": 0}
            actions: list[str] = []
            messages = self.history[-8:] + [{"role": "user", "content": text}]
            self.turn += 1
            self.user_text = text
            self.extra = {"images": [], "drafts": []}
            try:
                agenda = widgets.agenda_text(await widgets.agenda())
            except Exception as exc:
                agenda = f"Kalender utilgjengelig ({type(exc).__name__})."
            try:
                w = await widgets.weather()
                agenda += (f"\nVær nå i {w['place']} (MET/Yr): {w['temp']} °C, {w['symbol']}, vind {w['wind']} m/s"
                           f", nedbør neste time {w['precip']} mm. For prognoser eller andre steder: bruk sok_pa_internett.")
            except Exception:
                pass
            self.bus.event({"type": "state", "brain": "thinking"})
            reply = ""
            try:
                for _ in range(5):
                    resp = await self.client.messages.create(
                        model=config.CLAUDE_MODEL, max_tokens=2000,
                        output_config={"effort": config.CLAUDE_EFFORT},  # short spoken answers: low effort is enough
                        system=SYSTEM.format(state=self.state_text(agenda)), tools=TOOLS, messages=messages,
                    )
                    usage["input"] += resp.usage.input_tokens
                    usage["output"] += resp.usage.output_tokens
                    if resp.stop_reason != "tool_use":
                        reply = "".join(b.text for b in resp.content if b.type == "text").strip()
                        break
                    messages.append({"role": "assistant", "content": resp.content})
                    results, final = [], None
                    for block in resp.content:
                        if block.type != "tool_use":
                            continue
                        actions.append(block.name)
                        self.bus.log(f"Verktøy: {block.name} {block.input or ''}", "node")
                        out, is_final, extra = await self.run_tool(block.name, block.input or {})
                        usage["input"] += extra.get("input", 0)
                        usage["output"] += extra.get("output", 0)
                        if is_final:
                            final = out
                        results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
                    if final is not None:
                        reply = final
                        break
                    messages.append({"role": "user", "content": results})
            finally:
                self.bus.event({"type": "state", "brain": "idle"})
            reply = reply or "Beklager, jeg fikk ikke til et svar."
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            self.history = self.history[-12:]
            self.track(usage, time.perf_counter() - t0)
            return {"reply": reply, "actions": actions, **self.extra}

    # ------------------------------------------------------------ tools
    async def run_tool(self, name: str, args: dict) -> tuple[str, bool, dict]:
        """Returns (text, final, usage). final=True: text goes straight to the user."""
        try:
            if name == "boot_pc":
                return await self.boot_pc(), False, {}
            if name == "shutdown_pc":
                return await self.shutdown_pc(args.get("device")), False, {}
            if name == "cancel_shutdown":
                dev = self.hub.pick(args.get("device"))
                if not dev:
                    return "Ingen PC er tilkoblet.", False, {}
                res = await self.hub.command(dev, {"type": "cancel_shutdown"})
                self.store.set("pending_plug_off", False)
                return res.get("message", "Avbrutt."), False, {}
            if name == "open_url":
                return await self.open_url(str(args.get("url", "")), args.get("device")), False, {}
            if name == "sok_pa_internett":
                q = str(args.get("sokeord") or args.get("sporsmal") or "").strip()[:300]
                if not q:
                    return "Mangler søkeord.", False, {}
                kind = "news" if args.get("type") == "news" else "web"
                self.bus.log(f"Søk ({kind}): {q}", "node")
                text, usage, backend = await search.answer(self.client, str(args.get("sporsmal") or q)[:500], q, kind,
                                                           log=self.bus.log)
                self.bus.log(f"Søk besvart via {backend}", "dim")
                return text, True, usage
            if name == "launch_app":
                return await self.launch_app(str(args.get("app", "")), args.get("device")), False, {}
            if name == "pc_status":
                return await self.pc_status(), False, {}
            if name == "set_light":
                return await self.set_light(bool(args.get("on"))), False, {}
            if name == "set_focus":
                return await self.set_focus(bool(args.get("on"))), False, {}
            if name == "generate_image":
                if not self.images:
                    return "Bildegenerering er ikke satt opp.", False, {}
                img = await self.images.generate(str(args.get("prompt", "")))
                self.extra["images"].append(img["url"])
                if args.get("send_to_phone") is False or not (config.WHATSAPP_PHONE and config.WHATSAPP_APIKEY):
                    return "Bildet er laget og vises i appen.", False, {}
                if not img["url"].startswith("http"):
                    return "Bildet er laget, men PUBLIC_BASE_URL mangler, så jeg kan ikke lage en lenke til WhatsApp.", False, {}
                await messaging.whatsapp_send(f"Jarvis: bildet ditt er klart ({img['prompt'][:120]})\n{img['url']}")
                return "Bildet er laget og lenken er sendt til WhatsApp.", False, {}
            if name == "send_whatsapp":
                await messaging.whatsapp_send(str(args.get("text", "")))
                return "Meldingen er sendt på WhatsApp.", False, {}
            if name == "draft_email":
                if not self.mailer:
                    return "E-post er ikke satt opp.", False, {}
                d = self.mailer.create_draft(args.get("to") or [], str(args.get("subject", "")), str(args.get("body", "")), self.turn)
                self.extra["drafts"].append(d)
                return (f"Utkast {d['id']} er laget, IKKE sendt. Les opp mottaker og emne kort, og spør om du skal sende.",
                        False, {})
            if name == "send_email_draft":
                if not self.mailer:
                    return "E-post er ikke satt opp.", False, {}
                d = self.mailer.drafts().get(str(args.get("draft_id", "")))
                if not d:
                    return "Fant ikke utkastet.", False, {}
                if d.get("turn", -1) >= self.turn or not messaging.is_confirmation(self.user_text):
                    return ("Ikke sendt: brukeren må bekrefte med «ja, send» i en egen melding etter å ha hørt utkastet, "
                            "eller trykke Send i appen."), False, {}
                await self.mailer.send_draft(d["id"])
                return f"E-posten til {', '.join(d['to'])} er sendt.", False, {}
            if name == "discard_email_draft":
                ok = self.mailer.discard(str(args.get("draft_id", ""))) if self.mailer else False
                return ("Utkastet er forkastet." if ok else "Fant ikke utkastet."), False, {}
            if name == "read_emails":
                if not config.IMAP_USER:
                    return "E-post er ikke satt opp (IMAP_USER/IMAP_PASSWORD).", True, {}
                mails = await integrations.fetch_unread()
                self.bus.log(f"E-post: {len(mails)} uleste hentet (skrivebeskyttet)")
                text, usage = await integrations.summarize_mail(self.client, mails)
                return text, True, usage
            if name == "morning_report":
                text, usage = await self.get_report(force=bool(args.get("refresh")))
                return text, True, usage
            return f"Ukjent verktøy {name}", False, {}
        except messaging.MessagingError as exc:
            self.bus.log(f"{name}: {exc}", "warn")
            return str(exc), False, {}
        except Exception as exc:
            self.bus.log(f"{name} feilet: {type(exc).__name__}: {exc}", "error")
            return f"Feil: {exc}", False, {}

    async def boot_pc(self) -> str:
        if self.hub.online():
            return "PC-en er allerede på – klienten er tilkoblet."
        if not self.plug.configured:
            return "Ingen smartplugg er konfigurert."
        st = await self.plug.status()
        if st["online"] is False:
            return "Smartpluggen er offline."
        if st["on"]:
            if st["power_w"] is None:
                return "Pluggen er allerede på, og jeg kan ikke lese strømforbruket. Av sikkerhetshensyn slår jeg den ikke av og på."
            if st["power_w"] >= config.PC_ON_WATTS:
                return f"Pluggen trekker {st['power_w']:.0f} W, så PC-en er sannsynligvis på allerede (klienten er bare ikke tilkoblet)."
            await self.plug.set(False)  # PC is off but plug is on: power-cycle so 'Restore on AC loss' triggers
            self.bus.log("Plugg: av (strømsyklus)", "warn")
            await asyncio.sleep(8)
        await self.plug.set(True)
        self.bus.log("Plugg: PÅ – PC-en starter", "ok")
        return "Strømmen er slått på, PC-en starter. Klienten kobler seg til når du er logget inn i Windows."

    async def shutdown_pc(self, device: str | None) -> str:
        dev = self.hub.pick(device)
        if not dev:
            return "Ingen PC er tilkoblet."
        res = await self.hub.command(dev, {"type": "shutdown", "delay": 60})
        if not res.get("ok"):
            return res.get("message", "Klienten avviste avslutningen.")
        self.store.set("pending_plug_off", True)
        asyncio.create_task(self._plug_off_after_shutdown(dev))
        return "Windows slås av om 60 sekunder. Si «avbryt» for å stoppe det. Strømmen kuttes når PC-en er helt av."

    async def _plug_off_after_shutdown(self, dev: str) -> None:
        try:
            await asyncio.wait_for(self.hub.disconnect_event(dev).wait(), timeout=300)
        except asyncio.TimeoutError:
            self.bus.log("PC-en koblet ikke fra innen 5 min – lar pluggen stå på", "warn")
            return
        await asyncio.sleep(config.POWER_OFF_DELAY_S)
        if not self.store.get("pending_plug_off") or dev in self.hub.devices or not self.plug.configured:
            return
        ok, msg = await self.plug.safe_off()
        self.store.set("pending_plug_off", False)
        self.bus.log(msg, "ok" if ok else "warn")

    async def launch_app(self, app: str, device: str | None) -> str:
        dev = self.hub.pick(device or config.DEFAULT_DEVICE)
        if not dev:
            return "Ingen PC er tilkoblet. Skal jeg skru den på først?"
        d = self.hub.devices[dev]
        apps = {a["id"]: a for a in d["apps"]}
        by_name = {a.get("name", "").lower(): a["id"] for a in d["apps"]}
        app_id = app if app in apps else by_name.get(app.lower())
        if app_id:
            res = await self.hub.command(dev, {"type": "launch", "app": app_id})
        elif d.get("any_app"):
            res = await self.hub.command(dev, {"type": "open_app", "name": app.strip()[:60]})
        else:
            return f"'{app}' finnes ikke på {dev}. Tilgjengelige: {', '.join(sorted(apps)) or 'ingen'}."
        return res.get("message", "Startet." if res.get("ok") else "Feilet.")

    async def open_url(self, url: str, device: str | None) -> str:
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")) or len(url) > 2000 or any(c in url for c in "\r\n "):
            return "Jeg åpner bare vanlige nettadresser (http/https)."
        dev = self.hub.pick(device or config.DEFAULT_DEVICE)
        if not dev:
            return "Ingen Mac eller PC er tilkoblet."
        if not self.hub.devices[dev].get("can_open_url"):
            return f"Klienten på {dev} er for gammel til å åpne nettsider. Oppdater jarvis_client.py."
        res = await self.hub.command(dev, {"type": "open_url", "url": url})
        return res.get("message", "Åpnet." if res.get("ok") else "Feilet.")

    async def set_light(self, on: bool) -> str:
        if not self.light.configured:
            return "Ingen lys-plugg er konfigurert (SHELLY_LIGHT_DEVICE_ID)."
        await self.light.set(on)
        self.bus.log(f"Lys: {'PÅ' if on else 'AV'}", "ok")
        self.bus.event({"type": "toggles"})
        return f"Lyset er slått {'på' if on else 'av'}."

    async def set_focus(self, on: bool) -> str:
        dev = self.hub.pick(config.DEFAULT_DEVICE)
        if not dev:
            return "Fokusmodus krever at PC-en er på og tilkoblet."
        res = await self.hub.command(dev, {"type": "focus", "on": on})
        if res.get("ok"):
            self.hub.devices[dev]["focus"] = on
            self.bus.event({"type": "devices", "devices": self.hub.snapshot()})
        return res.get("message", "Ferdig.")

    async def pc_status(self) -> str:
        parts = []
        devs = self.hub.online()
        parts.append(f"Tilkoblet: {', '.join(devs)}." if devs else "Ingen PC-klient er tilkoblet.")
        if self.plug.configured:
            st = await self.plug.status()
            w = "ukjent" if st["power_w"] is None else f"{st['power_w']:.0f} W"
            parts.append(f"Pluggen er {'på' if st['on'] else 'av'}, forbruk {w}.")
        return " ".join(parts)

    async def get_report(self, force: bool = False) -> tuple[str, dict]:
        today = datetime.now(config.TZ).date().isoformat()
        cached = self.store.get("report")
        if cached and cached.get("date") == today and not force:
            return cached["text"], {}
        if not config.ATHLETEDATA_API_KEY:
            return "AthleteData er ikke koblet til (ATHLETEDATA_API_KEY mangler).", {}
        self.bus.log("Morgenrapport: henter data fra AthleteData …")
        text, usage = await integrations.morning_report(self.client)
        self.store.set("report", {"date": today, "text": text, "created": time.time()})
        self.bus.event({"type": "report", "date": today, "text": text})
        return text, usage
