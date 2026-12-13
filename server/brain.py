"""
Hjernen: forstår kommandoen og velger handlinger.

- Med ANTHROPIC_API_KEY: Claude med verktøy (forstår fritt språk).
- Uten nøkkel: enkel regelbasert tolking som dekker de vanligste kommandoene.

Alle handlinger på Macen går gjennom en fast liste (se mac_klient.py) – hjernen kan aldri
sende vilkårlige terminalkommandoer til Macen.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from urllib.parse import quote_plus

import calendar_store

log = logging.getLogger("jarvis.brain")

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
CLAUDE_EFFORT = os.environ.get("CLAUDE_EFFORT", "low")
CLAUDE_FALLBACKS = os.environ.get("CLAUDE_FALLBACKS", "on").lower() in ("1", "on", "true", "ja")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-5-mini")
USER_NAME = os.environ.get("USER_NAME", "Mikkel")

_claude = None
_openai = None
_history: list[dict] = []
MAX_HISTORY = 40


def _claude_client():
    global _claude
    if _claude is None and os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic
        _claude = anthropic.AsyncAnthropic()
    return _claude


def _openai_client():
    global _openai
    if _openai is None and os.environ.get("OPENAI_API_KEY"):
        import openai
        _openai = openai.AsyncOpenAI()
    return _openai


def mode() -> str:
    return f"claude ({CLAUDE_MODEL})" if os.environ.get("ANTHROPIC_API_KEY") else "regelbasert (ingen ANTHROPIC_API_KEY)"


def chatgpt_available() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def reset() -> None:
    _history.clear()


# ---------------------------------------------------------------- verktøy
TOOLS = [
    {
        "name": "apne_nettside",
        "description": "Åpner en nettside i en ny fane i nettleseren på Macen. Bruk for «åpne google», «åpne yr.no» osv.",
        "input_schema": {"type": "object", "properties": {"url": {"type": "string", "description": "Full https-adresse"}},
                         "required": ["url"], "additionalProperties": False},
    },
    {
        "name": "sok_pa_nettet",
        "description": "Gjør et Google-søk i nettleseren på Macen og viser resultatene.",
        "input_schema": {"type": "object", "properties": {"sporring": {"type": "string"}},
                         "required": ["sporring"], "additionalProperties": False},
    },
    {
        "name": "apne_app",
        "description": "Starter et program som er installert på Macen, f.eks. Spotify, Notes, WhatsApp.",
        "input_schema": {"type": "object", "properties": {"navn": {"type": "string", "description": "Programnavn slik det heter i Programmer-mappen"}},
                         "required": ["navn"], "additionalProperties": False},
    },
    {
        "name": "send_hundebilde_whatsapp",
        "description": ("Henter et tilfeldig hundebilde, legger det på utklippstavlen og åpner WhatsApp-chatten "
                        "til brukeren selv. Brukeren limer inn (Cmd+V) og trykker Enter for å sende."),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "spor_chatgpt",
        "description": "Sender en oppgave til ChatGPT (OpenAI) og returnerer svaret. Bruk når brukeren ber om noe «med ChatGPT».",
        "input_schema": {"type": "object", "properties": {"oppgave": {"type": "string"}},
                         "required": ["oppgave"], "additionalProperties": False},
    },
    {
        "name": "les_kalender",
        "description": "Leser brukerens kalender (Diverse ting som skjer) for de neste dagene.",
        "input_schema": {"type": "object", "properties": {"dager": {"type": "integer", "minimum": 1, "maximum": 60}},
                         "required": ["dager"], "additionalProperties": False},
    },
]


async def ask_chatgpt(task: str) -> dict:
    client = _openai_client()
    if client is None:
        return {"ok": False, "message": "ChatGPT er ikke satt opp: OPENAI_API_KEY mangler på serveren."}
    try:
        resp = await client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[{"role": "system", "content": "Svar på norsk."}, {"role": "user", "content": task}],
        )
        return {"ok": True, "message": resp.choices[0].message.content or ""}
    except Exception as exc:
        return {"ok": False, "message": f"ChatGPT-feil ({OPENAI_MODEL}): {exc}"}


async def run_tool(name: str, args: dict, mac) -> dict:
    if name == "apne_nettside":
        url = str(args.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        return await mac.run("open_url", {"url": url})
    if name == "sok_pa_nettet":
        q = str(args.get("sporring", ""))
        return await mac.run("open_url", {"url": "https://www.google.com/search?q=" + quote_plus(q)})
    if name == "apne_app":
        return await mac.run("open_app", {"name": str(args.get("navn", ""))})
    if name == "send_hundebilde_whatsapp":
        return await mac.run("whatsapp_dog", {}, timeout=45)
    if name == "spor_chatgpt":
        return await ask_chatgpt(str(args.get("oppgave", "")))
    if name == "les_kalender":
        return {"ok": True, "message": calendar_store.as_text(int(args.get("dager", 7)))}
    return {"ok": False, "message": f"Ukjent verktøy {name}"}


def _system() -> str:
    now = datetime.now(calendar_store.TZ)
    return (
        f"Du er J.A.R.V.I.S., den personlige assistenten til {USER_NAME}. Du snakker norsk bokmål, er kort, "
        "presis og litt britisk-tørr i tonen, og kaller brukeren «sir» av og til. Svarene leses høyt, så hold dem "
        "korte (1–3 setninger) og uten markdown, unntatt når du gjengir et dikt eller en tekst fra ChatGPT – "
        "da gjengir du teksten i sin helhet. Når brukeren ber deg gjøre noe på Macen, bruk verktøyene med en gang "
        "i stedet for å spørre. Si ærlig fra hvis et verktøy feiler. "
        f"Nå er det {now.strftime('%A %d.%m.%Y kl %H:%M')} ({calendar_store.TZ.key})."
    )


async def _handle_claude(text: str, mac) -> tuple[str, list]:
    import anthropic
    client = _claude_client()
    if len(_history) > MAX_HISTORY:
        _history.clear()
    _history.append({"role": "user", "content": text})
    actions: list = []
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if CLAUDE_FALLBACKS else {}
    for _ in range(8):
        try:
            resp = await client.beta.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=8000,
                system=_system(),
                tools=TOOLS,
                output_config={"effort": CLAUDE_EFFORT},
                messages=_history,
                **extra,
            )
        except anthropic.AuthenticationError:
            _history.clear()
            return "ANTHROPIC_API_KEY er ugyldig.", actions
        except anthropic.RateLimitError:
            _history.clear()
            return "Claude er overbelastet akkurat nå, prøv igjen om litt.", actions
        except anthropic.APIStatusError as exc:
            _history.clear()
            return f"Claude-feil {exc.status_code}: {exc.message}", actions
        except anthropic.APIConnectionError:
            _history.clear()
            return "Fikk ikke kontakt med Claude.", actions

        _history.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "refusal":
            _history.clear()
            return "Det kan jeg dessverre ikke hjelpe med.", actions
        if resp.stop_reason != "tool_use":
            reply = "".join(b.text for b in resp.content if b.type == "text").strip()
            return reply or "Utført, sir.", actions

        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            res = await run_tool(block.name, dict(block.input or {}), mac)
            actions.append({"tool": block.name, "input": block.input, **res})
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": res["message"] or ("OK" if res["ok"] else "Feilet"),
                            "is_error": not res["ok"]})
        _history.append({"role": "user", "content": results})
    _history.clear()
    return "Jeg ga opp etter for mange steg.", actions


# ---------------------------------------------------------------- regelbasert reserve
SITES = {"google": "https://www.google.com", "yr": "https://www.yr.no", "youtube": "https://www.youtube.com",
         "vg": "https://www.vg.no", "nrk": "https://www.nrk.no", "gmail": "https://mail.google.com",
         "chatgpt": "https://chatgpt.com", "github": "https://github.com", "netflix": "https://www.netflix.com"}


async def _handle_rules(text: str, mac) -> tuple[str, list]:
    t = text.lower().strip().rstrip(".!?")
    actions = []

    async def do(tool, args):
        res = await run_tool(tool, args, mac)
        actions.append({"tool": tool, "input": args, **res})
        return res

    if "hund" in t and "whatsapp" in t:
        r = await do("send_hundebilde_whatsapp", {})
        return r["message"], actions
    if "chatgpt" in t or "chat gpt" in t:
        task = re.sub(r"\b(med|via|i|bruk)\s+chat\s?gpt\b", "", text, flags=re.I).strip() or text
        r = await do("spor_chatgpt", {"oppgave": task})
        return r["message"], actions
    if "kalender" in t or "hva skjer" in t or "planer" in t:
        days = 1 if "i dag" in t else 7
        r = await do("les_kalender", {"dager": days})
        return r["message"], actions
    m = re.search(r"(?:søk|sok|google)\w*(?:\s+på\s+nettet)?(?:\s+etter|\s+på)?\s+(.+)", t)
    if m:
        r = await do("sok_pa_nettet", {"sporring": m.group(1)})
        return ("Søker etter " + m.group(1) + ".") if r["ok"] else r["message"], actions
    m = re.search(r"åpne\s+(.+)", t)
    if m:
        target = re.sub(r"[- ]?(fane|fanen|siden|nettsiden|appen|programmet)$", "", m.group(1)).strip()
        key = target.split()[0] if target else ""
        if key in SITES or "." in target:
            url = SITES.get(key, target)
            r = await do("apne_nettside", {"url": url})
            return (f"Åpner {target}." if r["ok"] else r["message"]), actions
        r = await do("apne_app", {"navn": target.title() if target.islower() else target})
        return (f"Starter {target}." if r["ok"] else r["message"]), actions
    return ("Uten ANTHROPIC_API_KEY forstår jeg bare enkle kommandoer: «åpne google», «søk etter Yr», "
            "«send et bilde av en hund til WhatsApp», «skriv et dikt med ChatGPT» og «hva står i kalenderen»."), actions


async def handle(text: str, mac) -> tuple[str, list]:
    if _claude_client() is not None:
        return await _handle_claude(text, mac)
    return await _handle_rules(text, mac)
