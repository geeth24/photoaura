"""Calendar links: a private feed of shoots per photographer, and one file per booking for its client."""

import secrets

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from db.base import get_session
from db.models import Booking, CalendarFeed, User
from dependencies import require_admin
from routers.auth.auth_router import CLIENT_URL
from services import calendar_feed, flags
from services.booking_service import PHOTOGRAPHERS, photographer

router = APIRouter()
EVERYONE = "all"


def _feeds() -> dict:
    return {EVERYONE: "Everyone", **{key: p["name"] for key, p in PHOTOGRAPHERS.items()}}


def client_event(b: Booking) -> tuple:
    title = f"{b.event_type or 'Photo shoot'} with Reactive Shots"
    return title, [f"Photographer: {photographer(b.photographer)['name']}", f"{CLIENT_URL}/bookings/{b.number}"]


def booking_calendar(b: Booking):
    """The client's "Add to calendar" links, or None while there's nothing to add."""
    if not b.event_date or not b.signed_at or b.cancelled_at or b.delivered_at or not flags.is_enabled(calendar_feed.FLAG):
        return None
    return {
        "file": f"/calendar/booking/{b.number}/{calendar_feed.booking_token(b.number)}.ics",
        "google": calendar_feed.google_link(b, *client_event(b)),
    }


def _studio_event(b: Booking, client: str, everyone: bool) -> list:
    shooter = photographer(b.photographer)["name"]
    unsigned = " (not signed)" if b.status == "sent" else ""
    title = f"{b.event_type or 'Shoot'} · {client}{unsigned}"
    if everyone:
        title = f"{shooter.split()[0]}: {title}"
    return calendar_feed.event(b, title, [
        b.package_name,
        f"Client phone: {b.client_phone}" if b.client_phone else None,
        f"Photographer: {shooter}",
        f"{CLIENT_URL}/bookings/{b.number}",
    ])


def _file(body: str, name: str) -> Response:
    return Response(body, media_type="text/calendar; charset=utf-8", headers={
        "Content-Disposition": f'inline; filename="{name}.ics"',
        "Cache-Control": "private, max-age=300",
        "X-Robots-Tag": "noindex",
    })


def _require_on():
    # a 503 makes calendar apps keep the shoots they already have, a 404 can drop them
    if not flags.is_enabled(calendar_feed.FLAG):
        raise HTTPException(status_code=503, detail="Calendar links are off right now", headers={"Retry-After": "3600"})


def _list(session: Session) -> list:
    names = _feeds()
    session.execute(
        insert(CalendarFeed)
        .values([{"key": key, "token": secrets.token_urlsafe(32)} for key in names])
        .on_conflict_do_nothing(index_elements=["key"])
    )
    session.commit()
    tokens = {f.key: f.token for f in session.query(CalendarFeed)}
    return [{"key": key, "name": name, "path": f"/calendar/{tokens[key]}.ics"} for key, name in names.items()]


@router.get("/api/calendar-feeds")
def list_feeds(_admin=Depends(require_admin), session: Session = Depends(get_session)):
    """Empty while the feature is off."""
    return _list(session) if flags.is_enabled(calendar_feed.FLAG) else []


@router.post("/api/calendar-feeds/{key}/reset")
def reset_feed(key: str, _admin=Depends(require_admin), session: Session = Depends(get_session)):
    """A new link; the old one stops working right away."""
    feed = session.query(CalendarFeed).filter_by(key=key).one_or_none()
    if not feed:
        raise HTTPException(status_code=404, detail="Calendar not found")
    feed.token = secrets.token_urlsafe(32)
    session.commit()
    return _list(session)


@router.get("/api/calendar/{token}.ics")
def feed_file(token: str, session: Session = Depends(get_session)):
    feed = session.query(CalendarFeed).filter_by(token=token).one_or_none()
    names = _feeds()
    if not feed or feed.key not in names:
        raise HTTPException(status_code=404, detail="Calendar not found")
    _require_on()
    everyone = feed.key == EVERYONE
    rows = (
        session.query(Booking, User.full_name)
        .outerjoin(User, User.id == Booking.client_user_id)
        .filter(Booking.sent_at.isnot(None), Booking.cancelled_at.is_(None), Booking.event_date.isnot(None))
    )
    if not everyone:
        rows = rows.filter(Booking.photographer == feed.key)
    events = [_studio_event(b, client or "Client", everyone) for b, client in rows.order_by(Booking.event_date, Booking.id)]
    name = "Reactive Shots" if everyone else f"Reactive Shots · {names[feed.key].split()[0]}"
    return _file(calendar_feed.calendar(events, name), "reactive-shots")


@router.get("/api/calendar/booking/{number}/{token}.ics")
def booking_file(number: str, token: str, session: Session = Depends(get_session)):
    b = session.query(Booking).filter_by(number=number).one_or_none()
    if not calendar_feed.valid_booking_token(number, token) or not b or not booking_calendar(b):
        raise HTTPException(status_code=404, detail="Calendar event not found")
    return _file(calendar_feed.calendar([calendar_feed.event(b, *client_event(b))]), f"reactive-shots-{b.number}")
