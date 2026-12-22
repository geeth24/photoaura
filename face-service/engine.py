"""Runs the models in one worker process: started when a photo needs it, stopped
after FACE_IDLE_SECONDS without one so the GPU is free for other work."""

import multiprocessing
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool


class BadImage(ValueError):
    pass


class OutOfMemory(RuntimeError):
    pass


# imported inside the worker only, so the web process never touches CUDA
def _load(device):
    import pipeline

    pipeline.load(device)


def _info():
    import pipeline

    return pipeline.info()


def _analyze(data):
    import pipeline

    return pipeline.analyze(data)


class Engine:
    def __init__(self, idle_seconds, load=_load, info=_info, analyze=_analyze):
        self.idle_seconds = idle_seconds
        self._load, self._info, self._analyze = load, info, analyze
        self._lock = threading.Lock()
        self._pool = None
        self._active = 0
        self._last_used = time.monotonic()
        self.loaded = None

    def start(self):
        """Load now, so a broken image fails its rollout, then watch for idle time."""
        with self._lock:
            self._open("gpu")
        if self.idle_seconds > 0:
            threading.Thread(target=self._watch, daemon=True).start()

    def stop(self):
        with self._lock:
            if self._pool:
                self._close()

    def analyze(self, data):
        with self._lock:
            self._active += 1
            try:
                pool = self._pool or self._open("gpu")
                result = pool.submit(self._analyze, data)
            except BaseException:
                self._active -= 1
                raise
        try:
            try:
                return result.result()
            except OutOfMemory:
                # something else has the GPU's memory: slow beats failing the photo
                return self._retry(pool, "cpu", data)
            except BrokenProcessPool:
                return self._retry(pool, "gpu", data)
        finally:
            with self._lock:
                self._active -= 1
                self._last_used = time.monotonic()

    def stop_if_idle(self):
        with self._lock:
            idle = time.monotonic() - self._last_used
            if self._pool is None or self._active or idle < self.idle_seconds:
                return False
            self._close()
            print(f"face models unloaded after {idle:.0f}s idle", flush=True)
            return True

    def _open(self, device):
        started = time.monotonic()
        pool = ProcessPoolExecutor(
            max_workers=1,
            # a forked child can't use CUDA safely
            mp_context=multiprocessing.get_context("spawn"),
            initializer=self._load,
            initargs=(device,),
        )
        try:
            self.loaded = pool.submit(self._info).result()
        except BaseException:
            pool.shutdown(wait=False)
            raise
        self._pool = pool
        self._last_used = time.monotonic()
        print(f"face models loaded on {self.loaded['device']} in {self._last_used - started:.1f}s", flush=True)
        return pool

    def _close(self):
        pool, self._pool, self.loaded = self._pool, None, None
        pool.shutdown(wait=True)

    def _retry(self, dead, device, data):
        with self._lock:
            # another photo may have replaced it already
            if self._pool is dead:
                print(f"face worker lost, restarting on {device}", flush=True)
                self._close()
            result = (self._pool or self._open(device)).submit(self._analyze, data)
        return result.result()

    def _watch(self):
        while True:
            time.sleep(min(15, self.idle_seconds))
            self.stop_if_idle()
