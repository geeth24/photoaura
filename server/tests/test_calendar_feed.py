from datetime import date, datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from services import calendar_feed as cal


def booking(**over):
    base = dict(
        number="RS-1042", status="booked", event_date=date(2026, 7, 11), start_time="15:00", end_time="21:00",
        hours=6, location="Ellis Park Chapel, Dallas\nEllis Park Estate, Dallas",
        updated_at=datetime(2026, 6, 1, 12), created_at=None,
    )
    return SimpleNamespace(**{**base, **over})


def lines(b, title="Wedding", notes=()):
    return cal.event(b, title, list(notes))


def test_times_follow_dallas_daylight_saving():
    assert "DTSTART:20260711T200000Z" in lines(booking())
    assert "DTSTART:20261205T210000Z" in lines(booking(event_date=date(2026, 12, 5)))


def test_ending_after_midnight_lands_on_the_next_day():
    assert "DTEND:20260712T060000Z" in lines(booking(end_time="01:00"))


def test_no_end_time_uses_the_booked_hours():
    assert "DTEND:20260712T020000Z" in lines(booking(end_time=None))


def test_no_start_time_is_an_all_day_event():
    out = lines(booking(start_time=None))
    assert "DTSTART;VALUE=DATE:20260711" in out
    assert "DTEND;VALUE=DATE:20260712" in out


def test_not_confirmed_until_the_date_is_secured():
    assert "STATUS:TENTATIVE" in lines(booking(status="signed"))
    assert "STATUS:CONFIRMED" in lines(booking())


def test_text_cannot_add_its_own_lines_or_events():
    out = lines(booking(location="Hall; A, B\\C"), title="Wedding\r\nEND:VEVENT", notes=["a", None, "b"])
    assert "SUMMARY:Wedding\\nEND:VEVENT" in out
    assert "DESCRIPTION:a\\nb" in out
    assert "LOCATION:Hall\\; A\\, B\\\\C" in out


def test_long_lines_are_folded_without_breaking_characters():
    title = "Boda de María y José → " * 12
    body = cal.calendar([lines(booking(), title=title)], "Shoots")
    raw = body.encode()
    assert all(len(line) <= 75 for line in raw.split(b"\r\n"))
    assert f"SUMMARY:{title}" in body.replace("\r\n ", "")


def test_google_link_carries_the_same_event():
    q = parse_qs(urlparse(cal.google_link(booking(), "Wedding", ["x"])).query)
    assert q["dates"] == ["20260711T200000Z/20260712T020000Z"]
    assert q["location"] == ["Ellis Park Chapel, Dallas → Ellis Park Estate, Dallas"]


def test_a_booking_link_only_opens_its_own_booking():
    token = cal.booking_token("RS-1042")
    assert cal.valid_booking_token("RS-1042", token)
    assert not cal.valid_booking_token("RS-1043", token)
    assert not cal.valid_booking_token("RS-1042", "ñ")
