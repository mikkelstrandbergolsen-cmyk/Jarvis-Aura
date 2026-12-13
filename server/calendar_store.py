"""Holder kalenderen som Mac-klienten sender opp (ingen GitHub-opplasting nødvendig)."""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

log = logging.getLogger("jarvis.calendar")
TZ = ZoneInfo(os.environ.get("TIMEZONE", "Europe/Oslo"))
_cal: dict = {"name": None, "obj": None, "received": None}


def load(name: str, ics_text: str) -> int:
    try:
        cal = icalendar.Calendar.from_ical(ics_text)
    except Exception as exc:
        log.warning("Kunne ikke lese kalender %s: %s", name, exc)
        return 0
    _cal.update(name=name, obj=cal, received=datetime.now(TZ))
    n = len(upcoming(days=60))
    log.info("Kalender mottatt: %s (%d hendelser neste 60 dager)", name, n)
    return n


def _as_dt(value) -> tuple[datetime, bool]:
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=TZ)).astimezone(TZ), False
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=TZ), True
    raise TypeError(value)


def upcoming(days: int = 7) -> list[dict]:
    cal = _cal["obj"]
    if cal is None:
        return []
    now = datetime.now(TZ)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, now + timedelta(days=days)):
        try:
            begin, all_day = _as_dt(ev.get("DTSTART").dt)
        except Exception:
            continue
        end_prop = ev.get("DTEND")
        end = _as_dt(end_prop.dt)[0] if end_prop else begin
        if end < now and not all_day:
            continue
        out.append({
            "title": str(ev.get("SUMMARY", "(uten tittel)")),
            "start": begin.isoformat(),
            "all_day": all_day,
            "location": str(ev.get("LOCATION", "")) or None,
        })
    out.sort(key=lambda e: e["start"])
    return out


def summary() -> dict:
    return {
        "name": _cal["name"],
        "received": _cal["received"].isoformat() if _cal["received"] else None,
    }


def as_text(days: int = 7) -> str:
    events = upcoming(days)
    if _cal["obj"] is None:
        return "Kalenderen er ikke mottatt fra Macen ennå."
    if not events:
        return f"Ingen hendelser de neste {days} dagene."
    lines = []
    for e in events:
        d = datetime.fromisoformat(e["start"])
        when = d.strftime("%a %d.%m") + ("" if e["all_day"] else d.strftime(" kl %H:%M"))
        lines.append(f"- {when}: {e['title']}" + (f" ({e['location']})" if e["location"] else ""))
    return "\n".join(lines)
