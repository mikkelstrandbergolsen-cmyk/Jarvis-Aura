"""Dashboard data: weather (MET Norway) and calendar (.ics subscriptions). Cached so the phone can poll freely."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from datetime import time as dtime

import httpx

import config

_cache: dict[str, tuple[float, object]] = {}
_locks: dict[str, asyncio.Lock] = {}


async def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    async with _locks.setdefault(key, asyncio.Lock()):
        hit = _cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
        value = await fn()
        _cache[key] = (time.time() + ttl, value)
        return value


# ------------------------------------------------------------------ weather
def classify(symbol: str) -> str:
    """MET symbol_code (e.g. 'partlycloudy_night', 'lightrainshowers_day') -> icon kind."""
    s = symbol.lower()
    for key, kind in (("thunder", "thunder"), ("snow", "snow"), ("sleet", "sleet"), ("rain", "rain"),
                      ("fog", "fog"), ("partlycloudy", "partly"), ("fair", "partly"), ("clearsky", "clear"), ("cloudy", "cloudy")):
        if key in s:
            return kind
    return "cloudy"


async def weather() -> dict:
    async def fetch():
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": config.MET_USER_AGENT}) as c:
            r = await c.get("https://api.met.no/weatherapi/locationforecast/2.0/compact",
                            params={"lat": round(config.WEATHER_LAT, 4), "lon": round(config.WEATHER_LON, 4)})
            r.raise_for_status()
        now = r.json()["properties"]["timeseries"][0]["data"]
        details = now["instant"]["details"]
        nxt = now.get("next_1_hours") or now.get("next_6_hours") or {}
        symbol = nxt.get("summary", {}).get("symbol_code", "cloudy")
        return {
            "place": config.WEATHER_PLACE,
            "temp": round(details["air_temperature"]),
            "wind": details.get("wind_speed"),
            "precip": nxt.get("details", {}).get("precipitation_amount"),
            "symbol": symbol,
            "kind": classify(symbol),
            "night": symbol.endswith("_night"),
        }
    return await _cached("weather", 600, fetch)


# ------------------------------------------------------------------ calendar
def _parse_ics(data: bytes, start: datetime, end: datetime) -> list[dict]:
    import icalendar
    import recurring_ical_events
    cal = icalendar.Calendar.from_ical(data)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):  # expands RRULE repeats correctly
        s = ev.get("DTSTART").dt
        all_day = not isinstance(s, datetime)
        if all_day:
            s_dt = datetime.combine(s, dtime.min, config.TZ)
        else:
            s_dt = s.astimezone(config.TZ) if s.tzinfo else s.replace(tzinfo=config.TZ)
        out.append({
            "title": str(ev.get("SUMMARY", "")).strip() or "(uten tittel)",
            "start": s_dt.isoformat(),
            "all_day": all_day,
            "location": (str(ev.get("LOCATION", "")).strip() or None),
        })
    return out


def local_calendar_files() -> list:
    """Local .ics files from CALENDAR_FILES. Only plain .ics files directly inside the project folder."""
    root = config.ROOT.parent.resolve()
    out = []
    for name in config.CALENDAR_FILES:
        p = (root / name).resolve()
        if p.suffix.lower() == ".ics" and p.parent == root and p.is_file():
            out.append(p)
    return out


async def agenda(days: int = 2) -> dict:
    files = local_calendar_files()
    if not config.CALENDAR_ICS_URLS and not files:
        return {"configured": False, "events": [], "errors": []}

    async def fetch():
        start = datetime.combine(datetime.now(config.TZ).date(), dtime.min, config.TZ)
        end = start + timedelta(days=days)
        events, errors = [], []
        for p in files:
            try:
                events += await asyncio.to_thread(_parse_ics, p.read_bytes(), start, end)
            except Exception as exc:
                errors.append(f"{p.name}: {type(exc).__name__}")
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            for i, url in enumerate(config.CALENDAR_ICS_URLS):
                try:
                    r = await c.get(url.replace("webcal://", "https://", 1))
                    r.raise_for_status()
                    events += await asyncio.to_thread(_parse_ics, r.content, start, end)
                except Exception as exc:  # one broken calendar must not hide the others
                    errors.append(f"Kalender {i + 1}: {type(exc).__name__}")
        events.sort(key=lambda e: e["start"])
        return {"configured": True, "events": events, "errors": errors}
    return await _cached("agenda", 300, fetch)


def agenda_text(data: dict) -> str:
    """Short plain-text agenda for the brain's context."""
    if not data.get("configured"):
        return "Kalender er ikke koblet til."
    today = datetime.now(config.TZ).date().isoformat()
    lines = []
    for e in data["events"][:12]:
        day = "i dag" if e["start"].startswith(today) else "i morgen"
        when = "hele dagen" if e["all_day"] else e["start"][11:16]
        lines.append(f"  - {day} {when}: {e['title']}" + (f" ({e['location']})" if e["location"] else ""))
    return "Kalender:\n" + ("\n".join(lines) if lines else "  - ingen avtaler i dag eller i morgen")
