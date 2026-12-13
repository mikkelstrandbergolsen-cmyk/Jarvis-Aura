"""
Image generation, WhatsApp (CallMeBot) and outgoing e-mail (SMTP).

Important facts this module is built around (checked 2026-12-13):
- DALL·E 3 was shut down in the OpenAI API on 12 May 2026. We use the current GPT Image model (IMAGE_MODEL).
- CallMeBot's free WhatsApp API sends TEXT ONLY, and only to your own number. So the image is stored on the
  Render disk and you receive a WhatsApp message with a link to it.
  The link is a long random "capability URL" (/img/<token>.png): anyone who has the link can see that one image,
  nobody can list or guess others. Images are deleted after IMAGE_TTL_DAYS.
- E-mail is never sent directly by the model. draft_email() only creates a draft; sending needs either a tap on
  "Send" in the app, or a separate spoken/typed "ja, send" from you AFTER the draft was shown (see brain.py).
"""
from __future__ import annotations

import asyncio
import base64
import re
import secrets
import smtplib
import ssl
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

import httpx

import config
from store import LogBus, Store

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class MessagingError(RuntimeError):
    """Message is safe to show to the user / model."""


# ======================================================================= images
class Images:
    def __init__(self, store: Store, bus: LogBus):
        self.store, self.bus = store, bus
        self.dir = config.DATA_DIR / "images"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.client = None
        if config.OPENAI_API_KEY:
            from openai import AsyncOpenAI
            self.client = AsyncOpenAI(api_key=config.OPENAI_API_KEY, timeout=180)

    def path_for(self, token: str):
        if not TOKEN_RE.match(token or ""):
            return None
        p = self.dir / f"{token}.png"
        return p if p.is_file() else None

    def url_for(self, token: str) -> str:
        base = config.PUBLIC_BASE_URL.rstrip("/")
        return f"{base}/img/{token}.png" if base else f"/img/{token}.png"

    def cleanup(self) -> int:
        cutoff = time.time() - config.IMAGE_TTL_DAYS * 86400
        removed = 0
        for p in self.dir.glob("*.png"):
            if p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
                removed += 1
        return removed

    def _count_today(self, add: int = 0) -> int:
        key = f"images_{datetime.now(config.TZ).date().isoformat()}"
        n = int(self.store.get(key, 0)) + add
        if add:
            self.store.set(key, n)
        return n

    async def generate(self, prompt: str) -> dict:
        if not self.client:
            raise MessagingError("Bildegenerering krever OPENAI_API_KEY.")
        prompt = (prompt or "").strip()
        if not 3 <= len(prompt) <= 4000:
            raise MessagingError("Beskrivelsen av bildet må være mellom 3 og 4000 tegn.")
        if self._count_today() >= config.IMAGE_DAILY_LIMIT:
            raise MessagingError(f"Dagens grense på {config.IMAGE_DAILY_LIMIT} bilder er nådd (IMAGE_DAILY_LIMIT).")
        self.cleanup()
        self.bus.log(f"Bilde: genererer med {config.IMAGE_MODEL} …", "node")
        kwargs = {"model": config.IMAGE_MODEL, "prompt": prompt, "n": 1}
        if config.IMAGE_SIZE:
            kwargs["size"] = config.IMAGE_SIZE
        try:
            res = await self.client.images.generate(**kwargs)
        except Exception as exc:
            # OpenAI's safety system rejects some prompts with a 400; give the reason, not a stack trace.
            msg = getattr(exc, "message", None) or str(exc)
            raise MessagingError(f"Bildet kunne ikke lages: {msg[:200]}") from None
        item = res.data[0]
        if getattr(item, "b64_json", None):
            data = base64.b64decode(item.b64_json)
        elif getattr(item, "url", None):  # older models returned a temporary URL
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.get(item.url)
                r.raise_for_status()
                data = r.content
        else:
            raise MessagingError("Bilde-API-et returnerte ikke noe bilde.")
        token = secrets.token_urlsafe(32)
        (self.dir / f"{token}.png").write_bytes(data)
        self._count_today(add=1)
        self.bus.log(f"Bilde: lagret ({len(data) // 1024} KB)", "ok")
        return {"token": token, "url": self.url_for(token), "prompt": prompt}


# ======================================================================= WhatsApp (CallMeBot, text only)
async def whatsapp_send(text: str) -> None:
    if not (config.WHATSAPP_PHONE and config.WHATSAPP_APIKEY):
        raise MessagingError("WhatsApp er ikke satt opp (WHATSAPP_PHONE og WHATSAPP_APIKEY).")
    text = (text or "").strip()[:1500]
    if not text:
        raise MessagingError("Tom WhatsApp-melding.")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get("https://api.callmebot.com/whatsapp.php",
                        params={"phone": config.WHATSAPP_PHONE, "text": text, "apikey": config.WHATSAPP_APIKEY})
    body = re.sub(r"<[^>]+>", " ", r.text)
    body = re.sub(r"\s+", " ", body).strip()
    # CallMeBot answers 200 with an HTML page; errors are only visible in the text.
    if r.status_code != 200 or re.search(r"\b(error|invalid|not (active|allowed)|wrong)\b", body, re.I):
        raise MessagingError(f"CallMeBot avviste meldingen: {body[:160] or r.status_code}")


# ======================================================================= e-mail drafts + SMTP
class Mailer:
    def __init__(self, store: Store, bus: LogBus):
        self.store, self.bus = store, bus

    @property
    def configured(self) -> bool:
        return bool(config.SMTP_SERVER and config.EMAIL_ADDRESS and config.EMAIL_PASSWORD)

    # ------------------------------------------------------------ drafts (persisted, expire after 24 h)
    def drafts(self) -> dict[str, dict]:
        d = self.store.get("email_drafts", {}) or {}
        now = time.time()
        live = {k: v for k, v in d.items() if v.get("created", 0) > now - 86400 and v.get("status") == "draft"}
        if len(live) != len(d):
            self.store.set("email_drafts", live)
        return live

    def create_draft(self, to: list[str] | str, subject: str, body: str, turn: int = -1) -> dict:
        if not self.configured:
            raise MessagingError("Sending av e-post er ikke satt opp (SMTP_SERVER, EMAIL_ADDRESS, EMAIL_PASSWORD).")
        rcpts = [to] if isinstance(to, str) else list(to or [])
        clean = []
        for r in rcpts:
            _, addr = parseaddr(str(r).strip())
            if not EMAIL_RE.match(addr):
                raise MessagingError(f"Ugyldig e-postadresse: {r!r}")
            clean.append(addr)
        if not 1 <= len(clean) <= 5:
            raise MessagingError("Oppgi 1–5 mottakere.")
        subject = re.sub(r"[\r\n]+", " ", (subject or "").strip())[:200]
        body = (body or "").strip()
        if not subject or not body:
            raise MessagingError("E-posten må ha både emne og tekst.")
        if len(body) > 20000:
            raise MessagingError("Teksten er for lang (maks 20 000 tegn).")
        draft = {"id": secrets.token_hex(4), "to": clean, "subject": subject, "body": body,
                 "created": time.time(), "turn": turn, "status": "draft"}
        d = self.drafts()
        d[draft["id"]] = draft
        self.store.set("email_drafts", d)
        self.bus.log(f"E-post: utkast {draft['id']} til {', '.join(clean)} venter på bekreftelse", "warn")
        return draft

    def discard(self, draft_id: str) -> bool:
        d = self.drafts()
        if d.pop(draft_id, None) is None:
            return False
        self.store.set("email_drafts", d)
        return True

    async def send_draft(self, draft_id: str) -> dict:
        d = self.drafts()
        draft = d.get(draft_id)
        if not draft:
            raise MessagingError("Fant ikke utkastet (det kan ha utløpt etter 24 timer).")
        await asyncio.to_thread(self._smtp_send, draft)
        d.pop(draft_id, None)
        self.store.set("email_drafts", d)
        sent = self.store.get("email_sent_log", []) or []
        sent.append({"to": draft["to"], "subject": draft["subject"], "ts": time.time()})
        self.store.set("email_sent_log", sent[-50:])
        self.bus.log(f"E-post sendt til {', '.join(draft['to'])}: «{draft['subject']}»", "ok")
        return draft

    def _smtp_send(self, draft: dict) -> None:
        msg = EmailMessage()
        msg["From"] = formataddr((config.EMAIL_FROM_NAME, config.EMAIL_ADDRESS)) if config.EMAIL_FROM_NAME else config.EMAIL_ADDRESS
        msg["To"] = ", ".join(draft["to"])
        msg["Subject"] = draft["subject"]
        msg["Message-ID"] = make_msgid(domain=config.EMAIL_ADDRESS.split("@")[-1])
        msg.set_content(draft["body"])
        ctx = ssl.create_default_context()
        try:
            if config.SMTP_PORT == 465:
                with smtplib.SMTP_SSL(config.SMTP_SERVER, 465, context=ctx, timeout=30) as s:
                    s.login(config.EMAIL_ADDRESS, config.EMAIL_PASSWORD)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT, timeout=30) as s:
                    s.starttls(context=ctx)  # never send the password unencrypted
                    s.login(config.EMAIL_ADDRESS, config.EMAIL_PASSWORD)
                    s.send_message(msg)
        except smtplib.SMTPAuthenticationError:
            raise MessagingError("SMTP-innlogging feilet. Bruk et app-passord (Gmail/iCloud), ikke vanlig passord.") from None
        except (smtplib.SMTPException, OSError) as exc:
            raise MessagingError(f"Kunne ikke sende e-post: {type(exc).__name__}: {str(exc)[:160]}") from None


# A user message that counts as confirming a pending e-mail. Deliberately strict and in its own message.
CONFIRM_RE = re.compile(
    r"^\s*(ja|jepp|jada|yes|ok(ay|ei)?|bekreft(er)?|send(\s+(den|det|e-?posten|mailen|eposten))?)"
    r"([\s,.!]+(send|send den|send e-?posten|takk|bare send|gjør det))*[\s.!]*$", re.I)


def is_confirmation(text: str) -> bool:
    return bool(CONFIRM_RE.match(text or "")) and "ikke" not in (text or "").lower()
