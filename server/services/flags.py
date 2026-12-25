"""Feature flags from Switchbase. Anything unknown or unreachable reads as off."""

import os
import threading
import time

import requests

URL = os.environ.get("SWITCHBASE_URL", "https://switchbase.radsoft.tech").rstrip("/")
KEY = os.environ.get("SWITCHBASE_CLIENT_KEY", "")
TTL = 60

_lock = threading.Lock()
_flags: dict = {}
_checked_at = float("-inf")


def _refresh():
    global _flags, _checked_at
    # stamped first, so an outage costs one short wait a minute and not one per request
    _checked_at = time.monotonic()
    try:
        r = requests.post(
            f"{URL}/v1/evaluate",
            json={"context": {"key": "photoaura-api", "platform": "server"}},
            headers={"Authorization": f"Bearer {KEY}"},
            timeout=2,
        )
        r.raise_for_status()
        _flags = r.json()["flags"]
    except Exception as e:
        _flags = {}
        print("switchbase unreachable, every flag is off:", type(e).__name__)


def is_enabled(flag: str) -> bool:
    if not KEY:
        return False
    with _lock:
        if time.monotonic() - _checked_at > TTL:
            _refresh()
        found = _flags.get(flag) or {}
    return found.get("reason") != "error" and found.get("value") is True
