from datetime import date
from types import SimpleNamespace

from services.booking_service import (
    contract_fields,
    package_rate,
    PACKAGES_BY_KEY,
    payment_terms,
    render_contract,
    schedule_amounts,
    schedule_lines,
    valid_split,
)


def test_standard_plan_is_ten_forty_fifty():
    assert [pct for _, _, pct in schedule_lines(None)] == [10, 40, 50]
    assert schedule_amounts(45000) == {"retainer": 4500, "event_day": 18000, "final": 22500}


def test_paid_in_full_is_one_line_due_on_signing():
    assert schedule_lines("full") == [("retainer", "Payment in full", 100)]
    assert schedule_amounts(21000, "full") == {"retainer": 21000, "event_day": 0, "final": 0}


def test_half_and_half_skips_event_day():
    assert [kind for kind, _, _ in schedule_lines("half")] == ["retainer", "final"]
    assert schedule_amounts(21001, "half") == {"retainer": 10501, "event_day": 0, "final": 10500}


def test_custom_last_line_absorbs_rounding():
    amounts = schedule_amounts(10001, "custom", [30, 30, 40])
    assert amounts == {"retainer": 3000, "event_day": 3000, "final": 4001}
    assert sum(amounts.values()) == 10001


def test_custom_split_rules():
    assert valid_split([25, 25, 50])
    assert valid_split([100, 0, 0])
    assert not valid_split([0, 50, 50])  # something has to be due on signing
    assert not valid_split([30, 30, 30])
    assert not valid_split([110, -10, 0])
    assert not valid_split(["a", 0, 0])
    assert not valid_split(None)


def test_kevin_shoots_photos_only_at_his_rate():
    pkg = PACKAGES_BY_KEY["event-photo"]
    assert package_rate(pkg, "kevin") == 7000
    assert package_rate(pkg, "geeth") == 15000
    assert package_rate(PACKAGES_BY_KEY["event-photo-video"], "kevin") == 30000


def test_standard_terms_keep_the_original_wording():
    text = payment_terms(None, None, schedule_amounts(45000))
    assert "A non-refundable retainer equal to 10% of the Total Fee ($45.00)" in text
    assert "**Final Payment (50%):** The remaining 50% ($225.00)" in text
    assert "Late Payment" in text


def test_paid_in_full_terms_have_no_final_payment():
    text = payment_terms("full", None, schedule_amounts(21000, "full"))
    assert "**Payment in Full (100%):** The full Total Fee ($210.00) is due upon signing" in text
    assert "Final Payment" not in text and "Late Payment" not in text


def _booking(**kw):
    base = dict(
        total_fee_cents=21000, package_key="event-photo", package_name=None, hours=3, includes_video=False,
        hourly_rate_cents=None, fee_overridden=False, client_phone="", event_type="Birthday", event_date=None,
        location="", start_time=None, end_time=None, photographer="kevin", payment_plan="full", payment_split=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_kevins_contract_names_him_and_his_rate():
    b = _booking()
    fields = contract_fields(b, "Test Client", "client@example.test", "RS-1", date(2026, 12, 7))
    _, md = render_contract(fields, {"video": False, "private": False, "standard": False, "minor": True})
    assert "**Photographer:** Kevin Gunnampalli" in md
    assert "Email: kevin@reactiveshots.com | Phone: +1 (214) 972-6158" in md
    assert "Photos Only (3 hours at $70/hr)" in md
    assert "agreement of both the Client and the Photographer at the event" in md
    assert "$42.50 per 30 minutes, and is billed after the event" in md
    assert "Coverage will not continue past 12:00 AM" in md
    assert "10% of the Total Fee is non-refundable" in md
    assert "{{" not in md


def test_kevin_is_a_minor_until_his_18th_birthday():
    from services.booking_service import is_minor

    assert is_minor("kevin", date(2027, 5, 26))
    assert not is_minor("kevin", date(2027, 5, 27))
    assert not is_minor("geeth", date(2026, 12, 7))
