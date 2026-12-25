from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from services import flags, reminders

SIGNED = datetime(2026, 12, 1, 18)
RETAINER = {"kind": "retainer", "due": True}
FINAL = {"kind": "final", "due": True}


def booking(**over):
    base = dict(
        sent_at=datetime(2026, 11, 30, 18), contract_rendered_at=None, signed_at=SIGNED, event_date=date(2027, 1, 20),
        delivered_at=None, cancelled_at=None, reminders_off=False, album_id=None, revisions=2, payments=[],
    )
    return SimpleNamespace(**{**base, **over})


def plan(b, nxt=None, picked=False):
    return [(r.kind, r.on) for r in reminders.schedule(b, nxt, picked)]


def test_unsigned_contract_is_nudged_three_and_seven_days_after_sending():
    b = booking(signed_at=None)
    assert plan(b) == [("sign", date(2026, 12, 3)), ("sign", date(2026, 12, 7))]


def test_no_signing_nudge_on_or_after_the_event():
    assert plan(booking(signed_at=None, event_date=date(2026, 12, 7))) == [("sign", date(2026, 12, 3))]


def test_a_late_signing_nudge_never_lands_on_the_event_day():
    r = reminders.schedule(booking(signed_at=None, event_date=date(2026, 12, 4)), None, False)[0]
    assert r.due(date(2026, 12, 3))
    assert not r.due(date(2026, 12, 4))


def test_two_on_the_same_day_are_listed_on_the_days_they_go_out():
    b = booking(event_date=date(2026, 12, 7))
    todo = reminders.schedule(b, RETAINER, False)
    listed = [(day, r.kind) for day, r in reminders.upcoming(todo, date(2026, 12, 4))]
    assert listed == [(date(2026, 12, 4), "event"), (date(2026, 12, 5), "payment"), (date(2026, 12, 8), "payment")]


def test_one_that_runs_out_of_days_is_not_listed():
    todo = reminders.schedule(booking(), None, False)
    assert reminders.upcoming(todo, todo[0].last + timedelta(days=1)) == []


def test_a_revised_agreement_restarts_the_wait_with_new_keys():
    before = reminders.schedule(booking(signed_at=None), None, False)
    after = reminders.schedule(booking(signed_at=None, contract_rendered_at=datetime(2026, 12, 5, 18)), None, False)
    assert after[0].on == date(2026, 12, 8)
    assert not {r.key for r in before} & {r.key for r in after}


def test_shoot_reminder_is_three_days_before():
    assert plan(booking()) == [("event", date(2027, 1, 17))]


def test_booked_inside_three_days_gets_no_shoot_reminder():
    assert plan(booking(event_date=date(2026, 12, 3))) == []


def test_unpaid_retainer_counts_from_signing():
    assert plan(booking(event_date=None), RETAINER) == [("payment", date(2026, 12, 4)), ("payment", date(2026, 12, 8))]


def test_a_payment_that_is_not_due_yet_stays_quiet():
    assert plan(booking(event_date=None), {"kind": "event_day", "due": False}) == []


def test_after_delivery_final_payment_then_favorites():
    b = booking(event_date=None, delivered_at=datetime(2026, 12, 10, 18), album_id=5)
    assert plan(b, FINAL) == [
        ("payment", date(2026, 12, 13)), ("payment", date(2026, 12, 20)), ("picks", date(2026, 12, 17)),
    ]
    assert plan(b, None, picked=True) == []


def test_a_late_charge_starts_its_own_clock():
    extra = SimpleNamespace(kind="extra", created_at=datetime(2027, 2, 1, 18), received_cents=0, amount_cents=5000)
    b = booking(event_date=None, delivered_at=datetime(2026, 12, 10, 18), payments=[extra])
    assert plan(b, {"kind": "extra", "due": True})[0] == ("payment", date(2027, 2, 4))


@pytest.mark.parametrize("over", [{"cancelled_at": SIGNED}, {"reminders_off": True}, {"sent_at": None}])
def test_quiet_bookings(over):
    assert plan(booking(**over), RETAINER) == []


def test_goes_out_up_to_two_days_late_then_is_dropped():
    r = reminders.schedule(booking(), None, False)[0]
    assert [r.due(r.on + timedelta(days=n)) for n in (-1, 0, 2, 3)] == [False, True, True, False]


class _Reply:
    def __init__(self, found):
        self.found = found

    def raise_for_status(self):
        pass

    def json(self):
        return {"flags": self.found}


@pytest.fixture
def switchbase(monkeypatch):
    monkeypatch.setattr(flags, "KEY", "k")
    monkeypatch.setattr(flags, "_flags", {})
    monkeypatch.setattr(flags, "_checked_at", float("-inf"))
    return monkeypatch


def test_flags_are_off_without_a_key(monkeypatch):
    monkeypatch.setattr(flags, "KEY", "")
    assert not flags.is_enabled("booking_reminders")


def test_flags_follow_switchbase(switchbase):
    found = {"a": {"value": True, "reason": "default"}, "b": {"value": True, "reason": "error"}}
    switchbase.setattr(flags.requests, "post", lambda *a, **k: _Reply(found))
    assert flags.is_enabled("a")
    assert not flags.is_enabled("b")
    assert not flags.is_enabled("missing")


def test_an_outage_reads_as_off_and_is_not_retried_every_time(switchbase):
    calls = []

    def down(*a, **k):
        calls.append(1)
        raise ConnectionError

    switchbase.setattr(flags.requests, "post", down)
    assert not flags.is_enabled("a")
    assert not flags.is_enabled("a")
    assert len(calls) == 1


def test_an_outage_turns_off_a_flag_that_was_on(switchbase):
    found = {"a": {"value": True, "reason": "default"}}
    switchbase.setattr(flags.requests, "post", lambda *a, **k: _Reply(found))
    assert flags.is_enabled("a")
    switchbase.setattr(flags, "_checked_at", float("-inf"))
    switchbase.setattr(flags.requests, "post", lambda *a, **k: 1 / 0)
    assert not flags.is_enabled("a")
