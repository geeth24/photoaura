"""Sends booking reminders during the day in Dallas, at most one a day per booking."""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_
from sqlalchemy.dialects.postgresql import insert

from db.base import session_scope
from db.models import Album, Booking, BookingReminder
from routers.bookings.bookings_router import (
    _client_link,
    _memo,
    _next_payment,
    _picked,
    _zelle_props,
)
from services import email_service, flags, reminders
from services.booking_service import dollars, local_date, long_date, photographer

EVERY_SECONDS = 15 * 60
ABANDONED = timedelta(minutes=10)


def _open() -> bool:
    return reminders.local_now().hour in reminders.SEND_HOURS and flags.is_enabled(reminders.FLAG)


def next_due(session, b: Booking, today):
    """The one reminder this booking should get today, if any."""
    sent = session.query(BookingReminder).filter_by(booking_id=b.id).filter(BookingReminder.sent_at.isnot(None)).all()
    if any(local_date(r.sent_at) == today for r in sent):
        return None
    done = {r.key for r in sent}
    plan = reminders.schedule(b, _next_payment(b), _picked(session, b))
    return next((r for r in plan if r.key not in done and r.due(today)), None)


def _message(session, b: Booking, r, today):
    """(email, props) or None when there's nobody to write to."""
    album = session.get(Album, b.album_id) if b.album_id else None
    to_gallery = r.kind == "picks" and album
    target = _client_link(session, b, f"/albums/{album.slug}" if to_gallery else None)
    if not target:
        return None
    email, name, link = target
    props = {
        "kind": r.kind,
        "fullName": name,
        "link": link,
        "bookingNumber": b.number,
        "eventType": b.event_type,
        "eventDate": long_date(b.event_date),
    }
    if r.kind == "event":
        props |= {
            "daysUntil": (b.event_date - today).days,
            "startTime": b.start_time,
            "endTime": b.end_time,
            "location": b.location,
            "photographer": photographer(b.photographer)["name"],
        }
    elif r.kind == "payment":
        nxt = _next_payment(b)
        props |= {
            "label": nxt["label"],
            "amount": dollars(nxt["amount_cents"]),
            "memo": _memo(b),
            **_zelle_props(b),
        }
    elif r.kind == "picks":
        props["albumName"] = album.name
    return email, props


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _claim(session, booking_id: int, r) -> bool:
    """Taken before sending, so two running copies can't both email the client.
    A claim left behind by a restart can be taken again after a while."""
    now = _now()
    row = insert(BookingReminder).values(booking_id=booking_id, kind=r.kind, key=r.key, claimed_at=now)
    row = row.on_conflict_do_update(
        constraint="uq_booking_reminder",
        set_={"claimed_at": now},
        where=and_(BookingReminder.sent_at.is_(None), BookingReminder.claimed_at < now - ABANDONED),
    ).returning(BookingReminder.id)
    claimed = session.execute(row).first() is not None
    session.commit()
    return claimed


def _send(booking_id: int) -> bool:
    today = reminders.local_now().date()
    with session_scope() as s:
        b = s.get(Booking, booking_id)
        r = next_due(s, b, today) if b else None
        message = _message(s, b, r, today) if r else None
        if not message or not _claim(s, booking_id, r):
            return False
    email, props = message
    ok = email_service.send_template(email, "booking-reminder", props)
    print(f"reminder {r.key} for {props['bookingNumber']}: {'sent' if ok else 'not sent, will retry'}")
    with session_scope() as s:
        mine = s.query(BookingReminder).filter_by(booking_id=booking_id, key=r.key)
        if ok:
            mine.update({"sent_at": _now()})
        else:
            mine.delete()
    return ok


def run_once() -> int:
    if not _open():
        return 0
    with session_scope() as s:
        ids = [
            i for (i,) in s.query(Booking.id)
            .filter(Booking.sent_at.isnot(None), Booking.cancelled_at.is_(None), Booking.reminders_off.is_(False))
            .order_by(Booking.id)
        ]
    count = 0
    for booking_id in ids:
        if not _open():
            break
        try:
            count += _send(booking_id)
        except Exception as e:
            print(f"reminder for booking {booking_id} failed:", e)
    return count


async def loop():
    while True:
        await asyncio.sleep(EVERY_SECONDS)
        try:
            await asyncio.to_thread(run_once)
        except Exception as e:
            print("reminders failed:", e)
