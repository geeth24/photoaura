import hashlib
import hmac
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from config import settings

FLAG = "calendar_sync"
DALLAS = ZoneInfo("America/Chicago")
TENTATIVE = ("sent", "signed")


def stops(location) -> list:
    return [s.strip() for s in (location or "").split("\n") if s.strip()]


def _clock(value):
    try:
        h, m = (value or "").split(":")[:2]
        return time(int(h), int(m))
    except ValueError:
        return None


def times(b):
    """(start, end) in UTC, or two dates for an all-day event with no start time."""
    start = _clock(b.start_time)
    if not start:
        return b.event_date, b.event_date + timedelta(days=1)
    begins = datetime.combine(b.event_date, start)
    end = _clock(b.end_time)
    if end:
        ends = datetime.combine(b.event_date, end)
        if ends <= begins:
            ends += timedelta(days=1)
    else:
        ends = begins + timedelta(hours=b.hours or 1)
    return tuple(t.replace(tzinfo=DALLAS).astimezone(timezone.utc) for t in (begins, ends))


def _stamp(t) -> str:
    return t.strftime("%Y%m%dT%H%M%SZ") if isinstance(t, datetime) else t.strftime("%Y%m%d")


def _text(value: str) -> str:
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    # lines max out at 75 bytes, and a character can't be split across two
    out, size = [], 0
    for ch in line:
        n = len(ch.encode())
        if size + n > 74:
            out.append("\r\n ")
            size = 1
        out.append(ch)
        size += n
    return "".join(out)


def event(b, title: str, notes: list) -> list:
    start, end = times(b)
    kind = "" if isinstance(start, datetime) else ";VALUE=DATE"
    changed = _stamp((b.updated_at or b.created_at or datetime(2026, 1, 1)))
    lines = [
        "BEGIN:VEVENT",
        f"UID:{b.number}@photoaura.app",
        f"DTSTAMP:{changed}",
        f"LAST-MODIFIED:{changed}",
        f"DTSTART{kind}:{_stamp(start)}",
        f"DTEND{kind}:{_stamp(end)}",
        f"SUMMARY:{_text(title)}",
        f"STATUS:{'TENTATIVE' if b.status in TENTATIVE else 'CONFIRMED'}",
        f"DESCRIPTION:{_text(chr(10).join(n for n in notes if n))}",
    ]
    if stops(b.location):
        lines.append(f"LOCATION:{_text(' → '.join(stops(b.location)))}")
    return [*lines, "END:VEVENT"]


def calendar(events: list, name=None) -> str:
    head = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Reactive Shots//Photo Aura//EN", "CALSCALE:GREGORIAN"]
    if name:
        head += [
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:{_text(name)}",
            "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
            "X-PUBLISHED-TTL:PT1H",
        ]
    lines = [*head, *(line for e in events for line in e), "END:VCALENDAR"]
    return "".join(_fold(line) + "\r\n" for line in lines)


def google_link(b, title: str, notes: list) -> str:
    start, end = times(b)
    return "https://calendar.google.com/calendar/render?" + urlencode({
        "action": "TEMPLATE",
        "text": title,
        "dates": f"{_stamp(start)}/{_stamp(end)}",
        "details": "\n".join(n for n in notes if n),
        "location": " → ".join(stops(b.location)),
    })


def booking_token(number: str) -> str:
    # phones open calendar files from a plain link, with no sign-in header
    return hmac.new(settings.SECRET_KEY.encode(), f"calendar:{number}".encode(), hashlib.sha256).hexdigest()[:32]


def valid_booking_token(number: str, token: str) -> bool:
    return hmac.compare_digest(booking_token(number).encode(), token.encode())
