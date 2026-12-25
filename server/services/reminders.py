"""When a booking's client gets a nudge. Dates only; reminder_jobs sends them."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from services.booking_service import local_date

FLAG = "booking_reminders"

LABELS = {
    "sign": "Contract waiting",
    "event": "Shoot coming up",
    "payment": "Payment due",
    "picks": "Pick favorites",
}
SIGN_DAYS = (3, 7)
EVENT_DAYS_BEFORE = 3
PAYMENT_DAYS = {"retainer": (3, 7), "event_day": (2, 7), "final": (3, 10)}
PICKS_DAYS = 7
# how late one may still go out; keeps old bookings quiet when this is first switched on
GRACE_DAYS = 2
SEND_HOURS = range(10, 18)


def local_now() -> datetime:
    return datetime.now(ZoneInfo("America/Chicago"))


@dataclass(frozen=True)
class Reminder:
    kind: str
    key: str
    on: date
    last: date

    def due(self, today: date) -> bool:
        return self.on <= today <= self.last


def _on(kind: str, key: str, on: date, before: Optional[date] = None) -> Reminder:
    last = on + timedelta(days=GRACE_DAYS)
    return Reminder(kind, key, on, min(last, before - timedelta(days=1)) if before else last)


def _after(kind: str, name: str, base: date, days: tuple, before: Optional[date] = None) -> list:
    return [_on(kind, f"{name}-{n}:{base}", base + timedelta(days=n), before) for n in days]


def _payment_base(b, nxt: dict) -> Optional[date]:
    """The day the next payment became due."""
    if nxt["kind"] == "retainer":
        return local_date(b.signed_at)
    if nxt["kind"] == "event_day":
        return b.event_date
    # a charge added after delivery starts its own clock
    added = [
        local_date(p.created_at) for p in b.payments
        if p.kind == "extra" and p.created_at and (p.received_cents or 0) < p.amount_cents
    ]
    return max([local_date(b.delivered_at), *added])


def schedule(b, nxt: Optional[dict], picked: bool) -> list:
    """Every reminder this booking calls for as it stands, most important first."""
    if b.cancelled_at or b.reminders_off or not b.sent_at:
        return []
    if not b.signed_at:
        # a revised agreement restarts the wait
        base = local_date(max(b.sent_at, b.contract_rendered_at or b.sent_at))
        return [r for r in _after("sign", "sign", base, SIGN_DAYS, b.event_date) if r.on <= r.last]

    out = []
    if b.event_date:
        on = b.event_date - timedelta(days=EVENT_DAYS_BEFORE)
        if local_date(b.signed_at) < on:
            out.append(_on("event", f"event:{b.event_date}", on))
    if nxt and nxt["due"]:
        kind = "final" if nxt["kind"] == "extra" else nxt["kind"]
        out += _after("payment", f"pay-{kind}", _payment_base(b, nxt), PAYMENT_DAYS[kind])
    if b.delivered_at and b.album_id and b.revisions != 0 and not picked:
        out.append(_on("picks", "picks", local_date(b.delivered_at) + timedelta(days=PICKS_DAYS)))
    return out


def upcoming(todo: list, start: date) -> list:
    """(day, reminder) as they will go out from that day on, one a day."""
    out, day = [], start
    left = [r for r in todo if r.last >= day]
    while left:
        ready = next((r for r in left if r.due(day)), None)
        if ready:
            out.append((day, ready))
            left.remove(ready)
        day += timedelta(days=1)
        left = [r for r in left if r.last >= day]
        if left:
            day = max(day, min(r.on for r in left))
    return out
