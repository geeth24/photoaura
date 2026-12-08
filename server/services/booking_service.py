"""Booking packages, the payment schedule and contract rendering."""

import hashlib
import os
import re
from datetime import date, datetime, time, timezone
from typing import Optional

CONTRACTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "contracts")
TEMPLATE_PATH = os.path.join(CONTRACTS_DIR, "photography_services.md")
LOGO_PATH = os.path.join(CONTRACTS_DIR, "rs-logo.png")

PAYMENT_METHODS = ["Zelle", "Cash", "Check"]
METHODS = {"zelle": "Zelle", "cash": "Cash", "check": "Check", "other": "Other"}
CONSENT_TEXT = (
    "I agree to sign this agreement electronically, and that typing my name below is my signature."
)
# who shoots the booking; rates override the package's hourly rate
PHOTOGRAPHERS = {
    "geeth": {"name": "Geeth Gunnampalli", "email": "geeth@reactiveshots.com", "phone": "+1 (972) 829-5173",
              "rates": {}, "zelle": ["zelle@reactiveshots.com", "(972) 829-5173"]},
    # until he's 18: overtime only by mutual agreement, never past midnight, and Geeth co-signs
    "kevin": {"name": "Kevin Gunnampalli", "email": "kevin@reactiveshots.com", "phone": "+1 (214) 972-6158",
              "rates": {"event-photo": 7000}, "overtime_cents": 8500, "born": date(2009, 5, 27),
              "zelle": ["(214) 972-6158"]},
}
DEFAULT_PHOTOGRAPHER = "geeth"


def photographer(key: Optional[str]) -> dict:
    return PHOTOGRAPHERS.get(key or DEFAULT_PHOTOGRAPHER) or PHOTOGRAPHERS[DEFAULT_PHOTOGRAPHER]


def zelle_handles(shooter: Optional[str]) -> list:
    """Where clients send Zelle on this photographer's bookings, first choice first."""
    return photographer(shooter)["zelle"]


def is_minor(shooter: Optional[str], on: Optional[date]) -> bool:
    """Whether the photographer is still under 18 on the event day (today if it isn't set)."""
    born = photographer(shooter).get("born")
    if not born:
        return False
    on = on or date.today()
    eighteen = born.replace(year=born.year + 18)
    return on < eighteen


def package_rate(pkg: dict, shooter: Optional[str]) -> Optional[int]:
    return photographer(shooter)["rates"].get(pkg.get("key"), pkg.get("rate_cents"))

# mirrors reactiveshots.com pricing
BOOKING_PACKAGES = [
    {"key": "event-photo", "category": "Event", "name": "Photos Only", "pricing": "hourly",
     "rate_cents": 15000, "min_hours": 3, "includes_video": False, "revisions": 2},
    {"key": "event-photo-video", "category": "Event", "name": "Photo + Video", "pricing": "hourly",
     "rate_cents": 30000, "min_hours": 3, "includes_video": True, "revisions": 2},
    {"key": "portrait-essential", "category": "Portrait", "name": "Essential (1 hr)", "pricing": "flat",
     "rate_cents": 20000, "min_hours": None, "includes_video": False, "revisions": 1},
    {"key": "portrait-extended", "category": "Portrait", "name": "Extended (2 hr)", "pricing": "flat",
     "rate_cents": 35000, "min_hours": None, "includes_video": False, "revisions": 2},
    {"key": "auto-quick", "category": "Automotive", "name": "Quick Shoot (30 min)", "pricing": "flat",
     "rate_cents": 15000, "min_hours": None, "includes_video": False, "revisions": 1},
    {"key": "auto-photo", "category": "Automotive", "name": "Photos Only (1 hr)", "pricing": "flat",
     "rate_cents": 25000, "min_hours": None, "includes_video": False, "revisions": 1},
    {"key": "auto-photo-video", "category": "Automotive", "name": "Photo & Video (1 hr)", "pricing": "flat",
     "rate_cents": 40000, "min_hours": None, "includes_video": True, "revisions": 1},
    {"key": "re-basic", "category": "Real Estate", "name": "Basic", "pricing": "flat",
     "rate_cents": 20000, "min_hours": None, "includes_video": False, "revisions": 1},
    {"key": "re-premium", "category": "Real Estate", "name": "Premium", "pricing": "flat",
     "rate_cents": 30000, "min_hours": None, "includes_video": False, "revisions": 2},
    {"key": "re-luxury", "category": "Real Estate", "name": "Luxury", "pricing": "flat",
     "rate_cents": 45000, "min_hours": None, "includes_video": False, "revisions": 3},
    {"key": "custom", "category": "Custom", "name": "Custom", "pricing": "flat",
     "rate_cents": None, "min_hours": None, "includes_video": False, "revisions": None},
]
PACKAGES_BY_KEY = {p["key"]: p for p in BOOKING_PACKAGES}

PHOTO_OVERTIME_CENTS = 15000
VIDEO_OVERTIME_CENTS = 30000

MEMO_WORDS = {"retainer": "retainer", "event_day": "event day", "final": "final", "extra": "final"}

# retainer / event day / final, as percents of the fee
PAYMENT_PLANS = {
    "standard": (10, 40, 50),
    "full": (100, 0, 0),
    "half": (50, 0, 50),
}


def plan_split(plan: Optional[str], split=None) -> tuple:
    if plan == "custom" and split:
        return tuple(int(x) for x in split)
    return PAYMENT_PLANS.get(plan or "standard", PAYMENT_PLANS["standard"])


def valid_split(split) -> bool:
    """A custom plan: three whole percents adding to 100, with something due on signing."""
    try:
        r, e, f = (int(x) for x in split)
    except (TypeError, ValueError):
        return False
    return min(r, e, f) >= 0 and r > 0 and r + e + f == 100


def schedule_lines(plan: Optional[str], split=None) -> list:
    """(kind, label, percent) for each payment the plan actually asks for."""
    r, e, f = plan_split(plan, split)
    if r == 100:
        return [("retainer", "Payment in full", 100)]
    labels = {"retainer": "Booking retainer", "event_day": "Event-day payment", "final": "Final payment"}
    return [(k, labels[k], pct) for k, pct in (("retainer", r), ("event_day", e), ("final", f)) if pct > 0]


def schedule_amounts(total_fee: int, plan: Optional[str] = None, split=None) -> dict:
    """Each line's share of the fee; the last line absorbs any rounding."""
    lines = schedule_lines(plan, split)
    out = {"retainer": 0, "event_day": 0, "final": 0}
    left = total_fee
    for i, (kind, _, pct) in enumerate(lines):
        amount = left if i == len(lines) - 1 else (total_fee * pct + 50) // 100
        out[kind] = amount
        left -= amount
    return out


# ---- formatting ----

def money(cents: int) -> str:
    """1350.00 dollars -> "1,350.00"."""
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


def dollars(cents: int) -> str:
    return f"${money(cents)}"


def long_date(d) -> str:
    if not d:
        return ""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d.strftime('%A, %B')} {d.day}, {d.year}"


def day(d, short: bool = False) -> str:
    """"October 6, 2026", or "Oct 6, 2026"."""
    if not d:
        return ""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d.strftime('%b' if short else '%B')} {d.day}, {d.year}"


def clock(hhmm: Optional[str]) -> str:
    """"17:00" -> "5:00 PM"."""
    if not hhmm:
        return ""
    h, m = (int(x) for x in hhmm.split(":")[:2])
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def hours_text(hours: Optional[float]) -> str:
    if hours is None:
        return ""
    n = f"{hours:g}"
    return f"{n} hour" if n == "1" else f"{n} hours"


def package_label(package_key: str, package_name: Optional[str], hours, rate_cents) -> str:
    """"Event Photography — Photos Only (3 hours at $150/hr)"."""
    pkg = PACKAGES_BY_KEY.get(package_key) or PACKAGES_BY_KEY["custom"]
    if pkg["key"] == "custom":
        return package_name or "Custom Package"
    label = f"{pkg['category']} Photography — {pkg['name']}"
    if pkg["pricing"] == "hourly" and hours:
        if not rate_cents:
            # an agreed fee replaces hours x rate, so the rate isn't quoted
            return label + f" ({hours_text(hours)})"
        rate = f"${rate_cents // 100:,}" if rate_cents % 100 == 0 else dollars(rate_cents)
        label += f" ({hours_text(hours)} at {rate}/hr)"
    return label


def overtime_rate(package_key: str, includes_video: bool, entered: Optional[int], shooter: Optional[str] = None) -> int:
    pkg = PACKAGES_BY_KEY.get(package_key)
    if photographer(shooter).get("overtime_cents"):
        return photographer(shooter)["overtime_cents"]
    if pkg and pkg["pricing"] == "hourly":
        return package_rate(pkg, shooter)
    if entered:
        return entered
    return VIDEO_OVERTIME_CENTS if includes_video else PHOTO_OVERTIME_CENTS


# ---- contract template ----

_COMMENT = re.compile(r"<!--(.*?)-->", re.S)
_SECTION = re.compile(r"\{\{([#^])(\w+)\}\}(.*?)\{\{/\2\}\}", re.S)
_FIELD = re.compile(r"\{\{(\w+)\}\}")


def _template() -> tuple:
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        raw = f.read()
    m = _COMMENT.search(raw)
    version = None
    if m:
        v = re.search(r"version:\s*(\S+)", m.group(1))
        version = v.group(1) if v else None
    body = _COMMENT.sub("", raw, count=1).strip() + "\n"
    return version, body


def template_version() -> Optional[str]:
    return _template()[0]


def render_contract(fields: dict, flags: dict) -> tuple:
    """Fill the master template. Returns (version, markdown)."""
    version, body = _template()

    def section(m):
        on = bool(flags.get(m.group(2)))
        show = on if m.group(1) == "#" else not on
        return m.group(3) if show else ""

    # blocks can nest ({{#video}} inside {{^private}}), so expand until nothing's left
    while True:
        expanded = _SECTION.sub(section, body)
        if expanded == body:
            break
        body = expanded

    def field(m):
        key = m.group(1)
        if key not in fields:
            raise KeyError(f"contract field missing: {key}")
        return str(fields[key] if fields[key] is not None else "")

    return version, _FIELD.sub(field, body)


def contract_hash(markdown: str) -> str:
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


def is_standard_plan(plan: Optional[str], split=None) -> bool:
    return plan_split(plan, split) == PAYMENT_PLANS["standard"]


def payment_terms(plan: Optional[str], split, amounts: dict) -> str:
    """The Payment section's schedule bullets for this booking's plan."""
    if is_standard_plan(plan, split):
        lines = [
            f"- **Booking Retainer (10%):** A non-refundable retainer equal to 10% of the Total Fee (${money(amounts['retainer'])}) is due upon signing to reserve the event date. The date is not secured until both the signed Agreement and the retainer are received.",
            f"- **Event-Day Payment (40%):** 40% of the Total Fee (${money(amounts['event_day'])}) is due upon completion of event coverage.",
        ]
    else:
        lines = []
        for kind, _, pct in schedule_lines(plan, split):
            amount = money(amounts[kind])
            if kind == "retainer" and pct == 100:
                lines.append(f"- **Payment in Full (100%):** The full Total Fee (${amount}) is due upon signing to reserve the event date. The date is not secured until both the signed Agreement and the payment are received.")
            elif kind == "retainer":
                lines.append(f"- **Booking Retainer ({pct}%):** {pct}% of the Total Fee (${amount}) is due upon signing to reserve the event date. The date is not secured until both the signed Agreement and the retainer are received.")
            elif kind == "event_day":
                lines.append(f"- **Event-Day Payment ({pct}%):** {pct}% of the Total Fee (${amount}) is due upon completion of event coverage.")
    _, _, final_pct = plan_split(plan, split)
    if final_pct:
        lines.append(f"- **Final Payment ({final_pct}%):** The remaining {final_pct}% (${money(amounts['final'])}) is due when the gallery preview is delivered. Until the final balance is paid in full, preview images may be watermarked and downloads may be restricted. Unwatermarked high-resolution files and full download access are released once the final payment is received.")
        lines.append("- **Late Payment:** If the final payment is not received within 30 days of gallery delivery, the Photographer may suspend access to the gallery until the balance is paid. Full-resolution files are not released until payment is received in full.")
    return "\n".join(lines)


def contract_fields(b, client_name: str, client_email: str, number: str, agreement_on: date) -> dict:
    """Template values for a booking-like object (a Booking row or a preview)."""
    shooter = getattr(b, "photographer", None)
    plan, split = getattr(b, "payment_plan", None), getattr(b, "payment_split", None)
    amounts = schedule_amounts(b.total_fee_cents or 0, plan, split)
    rate = overtime_rate(b.package_key, b.includes_video, b.hourly_rate_cents, shooter)
    pkg = PACKAGES_BY_KEY.get(b.package_key) or {}
    pkg_rate = package_rate(pkg, shooter) if pkg.get("pricing") == "hourly" else None
    fee = b.total_fee_cents or 0
    list_price = int(round(pkg_rate * b.hours)) if pkg_rate and b.hours else pkg.get("rate_cents") or 0
    overridden = bool(getattr(b, "fee_overridden", False)) and pkg.get("key") != "custom"
    if overridden:
        pkg_rate = None
    return {
        "agreement_date": long_date(agreement_on),
        "client_name": client_name or "",
        "client_email": client_email or "",
        "client_phone": b.client_phone or "",
        "event_type": b.event_type or "",
        "event_date": long_date(b.event_date),
        # several stops are stored one per line; the contract lists them on one line
        "event_location": "; ".join(l.strip() for l in (b.location or "").splitlines() if l.strip()),
        "start_time": clock(b.start_time),
        "end_time": clock(b.end_time),
        "package": package_label(b.package_key, b.package_name, b.hours, pkg_rate or 0),
        "total_fee": money(fee),
        "total_fee_note": f" (discounted from ${money(list_price)})" if overridden and list_price > fee else "",
        "retainer_amount": money(amounts["retainer"]),
        "event_day_amount": money(amounts["event_day"]),
        "final_amount": money(amounts["final"]),
        "payment_terms": payment_terms(plan, split, amounts),
        "overtime_when": "added to the final payment" if amounts["final"] else "billed after the event",
        "photographer_name": photographer(shooter)["name"],
        "photographer_email": photographer(shooter)["email"],
        "photographer_phone": photographer(shooter)["phone"],
        "studio_owner": PHOTOGRAPHERS[DEFAULT_PHOTOGRAPHER]["name"],
        "zelle": " or ".join(zelle_handles(shooter)),
        "hourly_rate": money(rate),
        "overtime_half_hour": money(rate // 2),
        "booking_number": number,
    }


def today_local() -> date:
    """The studio is in Dallas; fall back to UTC if tz data is missing."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Chicago")).date()
    except Exception:
        return datetime.utcnow().date()


def local_noon(d: date) -> datetime:
    """Noon in Dallas on that day, as naive UTC: a back-dated receipt stays on its day."""
    try:
        from zoneinfo import ZoneInfo

        at = datetime.combine(d, time(12), tzinfo=ZoneInfo("America/Chicago"))
        return at.astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:
        return datetime.combine(d, time(12))


def local_date(dt: Optional[datetime]) -> Optional[date]:
    """Dallas calendar date of a stored (naive UTC) timestamp, so an evening
    signature isn't dated tomorrow."""
    if not dt:
        return None
    try:
        from zoneinfo import ZoneInfo

        return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/Chicago")).date()
    except Exception:
        return dt.date()
