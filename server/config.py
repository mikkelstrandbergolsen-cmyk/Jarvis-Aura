"""All configuration comes from environment variables (Render/Railway dashboard, or a local .env)."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


# --- security (required) -------------------------------------------------------
APP_TOKEN = env("JARVIS_APP_TOKEN")        # phone / PWA / iOS Shortcuts
DEVICE_TOKEN = env("JARVIS_DEVICE_TOKEN")  # desktop clients (different secret on purpose)

# --- storage -------------------------------------------------------------------
DATA_DIR = Path(env("DATA_DIR", str(ROOT.parent / "data")))

# --- brain ---------------------------------------------------------------------
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-sonnet-5-5")
CLAUDE_EFFORT = env("CLAUDE_EFFORT", "low")

# --- speech-to-text (mic button) -----------------------------------------------
OPENAI_API_KEY = env("OPENAI_API_KEY")
STT_MODEL = env("STT_MODEL", "whisper-1")

# --- voice ---------------------------------------------------------------------------
# Speech output is done in the browser (Web Speech API, free). No server-side TTS key needed.

# --- game agent (writes ONLY inside GAME_DIR) --------------------------------------------
GAME_DIR = Path(env("GAME_DIR", str(DATA_DIR / "mitt-3d-spill")))
GAME_MODEL = env("GAME_MODEL", "claude-opus-5-5")
GAME_EFFORT = env("GAME_EFFORT", "high")  # low | medium | high | xhigh | max
OPENAI_REVIEW_MODEL = env("OPENAI_REVIEW_MODEL", "gpt-6.2-sol")
GAME_MAX_ROUNDS = max(1, int(env("GAME_MAX_ROUNDS", "3") or 3))          # write -> check -> review -> fix
GAME_MAX_TOOL_CALLS = max(5, int(env("GAME_MAX_TOOL_CALLS", "80") or 80))
GAME_MAX_TOKENS = max(20_000, int(env("GAME_MAX_TOKENS", "1500000") or 1500000))  # per job, input+output
GAME_MAX_FILE_BYTES = int(float(env("GAME_MAX_FILE_KB", "512") or 512) * 1024)
GAME_MAX_TOTAL_BYTES = int(float(env("GAME_MAX_TOTAL_MB", "2000") or 2000) * 1024 * 1024)

# --- AthleteData (MCP) ---------------------------------------------------------
ATHLETEDATA_API_KEY = env("ATHLETEDATA_API_KEY")
ATHLETEDATA_MCP_URL = env("ATHLETEDATA_MCP_URL", "https://mcp.athletedata.health/mcp")
MCP_BETA = env("MCP_BETA", "mcp-client-2025-11-20")

# --- morning report --------------------------------------------------------------
TZ = ZoneInfo(env("TIMEZONE", "Europe/Oslo"))
REPORT_TIME = env("REPORT_TIME", "06:05")

# --- Web Push --------------------------------------------------------------------
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY")
VAPID_SUBJECT = env("VAPID_SUBJECT", "mailto:admin@example.com")

# --- e-mail -------------------------------------------------------------------------
# Sending uses SMTP. READING needs IMAP (SMTP can only send), so IMAP falls back to the same account:
# IMAP_USER/IMAP_PASSWORD default to EMAIL_ADDRESS/EMAIL_PASSWORD, and IMAP_HOST is derived from SMTP_SERVER
# (smtp.gmail.com -> imap.gmail.com, smtp.mail.me.com -> imap.mail.me.com). Set IMAP_HOST if yours differs.
SMTP_SERVER = env("SMTP_SERVER")
SMTP_PORT = int(env("SMTP_PORT", "587") or 587)   # 587 = STARTTLS, 465 = SSL
EMAIL_ADDRESS = env("EMAIL_ADDRESS")
EMAIL_PASSWORD = env("EMAIL_PASSWORD")             # an APP PASSWORD (Gmail / iCloud), never your normal password
EMAIL_FROM_NAME = env("EMAIL_FROM_NAME")
_imap_default = ("imap." + SMTP_SERVER.split(".", 1)[1]) if SMTP_SERVER.startswith("smtp.") else "imap.gmail.com"
IMAP_HOST = env("IMAP_HOST", _imap_default) or _imap_default
IMAP_USER = env("IMAP_USER") or EMAIL_ADDRESS
IMAP_PASSWORD = env("IMAP_PASSWORD") or EMAIL_PASSWORD

# --- images + WhatsApp -------------------------------------------------------------------
# DALL·E 3 was shut down in the API on 2026-05-12; GPT Image is its replacement.
IMAGE_MODEL = env("IMAGE_MODEL", "gpt-image-2.6-flare")
IMAGE_SIZE = env("IMAGE_SIZE")                    # empty = model default, e.g. "1024x1024"
IMAGE_DAILY_LIMIT = int(env("IMAGE_DAILY_LIMIT", "20") or 20)
IMAGE_TTL_DAYS = int(env("IMAGE_TTL_DAYS", "14") or 14)
WHATSAPP_PHONE = env("WHATSAPP_PHONE")            # your own number incl. country code, e.g. +4791234567
WHATSAPP_APIKEY = env("WHATSAPP_APIKEY")          # from the CallMeBot activation message
# Public address of the app, used in WhatsApp links. Render sets RENDER_EXTERNAL_URL automatically.
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL") or env("RENDER_EXTERNAL_URL")

# --- Shelly smart plug (Shelly Cloud Control API) ------------------------------------
SHELLY_SERVER = env("SHELLY_SERVER").removeprefix("https://").rstrip("/")  # e.g. shelly-103-eu.shelly.cloud
SHELLY_AUTH_KEY = env("SHELLY_AUTH_KEY")
SHELLY_DEVICE_ID = env("SHELLY_DEVICE_ID")
SHELLY_CHANNEL = int(env("SHELLY_CHANNEL", "0") or 0)
# Above this draw (watts) the PC is considered ON, and Jarvis will never cut power.
PC_ON_WATTS = float(env("PC_ON_WATTS", "25"))
POWER_OFF_DELAY_S = int(env("POWER_OFF_DELAY_S", "90"))

DEFAULT_DEVICE = env("DEFAULT_DEVICE", "desktop")

# --- dashboard widgets -----------------------------------------------------------------
USER_NAME = env("USER_NAME", "Mikkel")
WEATHER_PLACE = env("WEATHER_PLACE", "Vennesla")
WEATHER_LAT = float(env("WEATHER_LAT", "58.2687") or 58.2687)
WEATHER_LON = float(env("WEATHER_LON", "7.9716") or 7.9716)
# api.met.no requires an identifying User-Agent with contact info
MET_USER_AGENT = env("MET_USER_AGENT", "jarvis-cloud/1.0 (personal assistant; contact: admin@example.com)")
# Comma-separated .ics / webcal:// URLs (iCloud: share calendar -> "Public Calendar" link, Timegrip export, etc.)
CALENDAR_ICS_URLS = [u.strip() for u in env("CALENDAR_ICS_URLS").split(",") if u.strip()]
# Optional second Shelly plug for the "Lys" toggle
SHELLY_LIGHT_DEVICE_ID = env("SHELLY_LIGHT_DEVICE_ID")
SHELLY_LIGHT_CHANNEL = int(env("SHELLY_LIGHT_CHANNEL", "0") or 0)


def check() -> list[str]:
    """Fatal problems. The server refuses to start without auth secrets."""
    problems = []
    if len(APP_TOKEN) < 24:
        problems.append("JARVIS_APP_TOKEN mangler eller er for kort (kjør tools/gen_secrets.py)")
    if len(DEVICE_TOKEN) < 24:
        problems.append("JARVIS_DEVICE_TOKEN mangler eller er for kort")
    if APP_TOKEN and APP_TOKEN == DEVICE_TOKEN:
        problems.append("JARVIS_APP_TOKEN og JARVIS_DEVICE_TOKEN må være forskjellige")
    try:
        GAME_DIR.resolve().relative_to(DATA_DIR.resolve())
    except ValueError:
        problems.append(f"GAME_DIR ({GAME_DIR}) må ligge inne i DATA_DIR ({DATA_DIR}), ellers lagres den ikke på disken")
    return problems


def features() -> dict:
    return {
        "brain": bool(ANTHROPIC_API_KEY),
        "game": bool(ANTHROPIC_API_KEY),
        "review": bool(OPENAI_API_KEY),
        "stt": bool(OPENAI_API_KEY),
        "athletedata": bool(ATHLETEDATA_API_KEY and ANTHROPIC_API_KEY),
        "push": bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY),
        "email": bool(IMAP_USER and IMAP_PASSWORD),
        "email_send": bool(SMTP_SERVER and EMAIL_ADDRESS and EMAIL_PASSWORD),
        "image": bool(OPENAI_API_KEY),
        "whatsapp": bool(WHATSAPP_PHONE and WHATSAPP_APIKEY),
        "plug": bool(SHELLY_SERVER and SHELLY_AUTH_KEY and SHELLY_DEVICE_ID),
        "calendar": bool(CALENDAR_ICS_URLS),
        "light": bool(SHELLY_SERVER and SHELLY_AUTH_KEY and SHELLY_LIGHT_DEVICE_ID),
    }
