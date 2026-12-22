import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[2] / "face-service"))

from engine import BadImage, Engine, OutOfMemory  # noqa: E402

_device = None


# stand-ins for the models; they run in a real worker process
def _load(device):
    global _device
    _device = device


def _broken_load(device):
    raise RuntimeError("weights missing")


def _info():
    return {"device": _device, "pid": os.getpid()}


def _analyze(data):
    if data == b"bad":
        raise BadImage("not a photo")
    if data == b"big" and _device == "gpu":
        raise OutOfMemory("CUDA out of memory")
    if data.startswith(b"crash:"):
        marker = Path(data[6:].decode())
        if not marker.exists():
            marker.touch()
            os._exit(1)
    if data == b"slow":
        time.sleep(1)
    return {"device": _device, "pid": os.getpid()}


@pytest.fixture
def engine():
    e = Engine(0, _load, _info, _analyze)
    e.start()
    yield e
    e.stop()


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_idle_ends_the_worker_and_the_next_photo_starts_another(engine):
    first = engine.analyze(b"photo")["pid"]
    assert first != os.getpid()
    assert engine.stop_if_idle()
    assert not _alive(first)
    assert engine.loaded is None

    again = engine.analyze(b"photo")
    assert again["pid"] != first
    assert again["device"] == "gpu"


def test_stays_loaded_until_the_idle_time_is_up():
    e = Engine(60, _load, _info, _analyze)
    pid = e.analyze(b"photo")["pid"]
    assert not e.stop_if_idle()
    assert e.analyze(b"photo")["pid"] == pid
    e.idle_seconds = 0
    assert e.stop_if_idle()


def test_never_unloads_mid_photo(engine):
    with ThreadPoolExecutor(1) as threads:
        photo = threads.submit(engine.analyze, b"slow")
        time.sleep(0.3)
        assert not engine.stop_if_idle()
        assert photo.result()["device"] == "gpu"


def test_photos_arriving_together_share_one_worker(engine):
    engine.stop_if_idle()
    with ThreadPoolExecutor(8) as threads:
        results = list(threads.map(engine.analyze, [b"photo"] * 8))
    assert len({r["pid"] for r in results}) == 1


def test_a_full_gpu_falls_back_to_the_cpu_until_the_next_unload(engine):
    with ThreadPoolExecutor(4) as threads:
        results = list(threads.map(engine.analyze, [b"big"] * 4))
    assert {r["device"] for r in results} == {"cpu"}
    engine.stop_if_idle()
    assert engine.analyze(b"photo")["device"] == "gpu"


def test_a_crashed_worker_is_replaced(engine, tmp_path):
    assert engine.analyze(f"crash:{tmp_path / 'once'}".encode())["device"] == "gpu"


def test_stop_ends_the_worker(engine):
    pid = engine.analyze(b"photo")["pid"]
    engine.stop()
    assert not _alive(pid)


def test_a_bad_photo_does_not_cost_the_worker(engine):
    pid = engine.analyze(b"photo")["pid"]
    with pytest.raises(BadImage):
        engine.analyze(b"bad")
    assert engine.analyze(b"photo")["pid"] == pid


def test_a_broken_image_fails_at_startup():
    with pytest.raises(Exception):  # noqa: B017
        Engine(60, _broken_load, _info, _analyze).start()
