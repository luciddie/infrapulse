"""Lifecycle for the independent, opt-in collection engine."""
import logging
from threading import Lock, Thread

from app.services.collection_leadership import collection_leadership
from app.services.collection_profiles import load_profiles
from app.services.collection_scheduler import CollectionEngine

logger = logging.getLogger("infrapulse.collection")


class CollectionScheduler:
    def __init__(self, *, leadership=collection_leadership):
        self._leadership = leadership
        self._lock = Lock()
        self.thread = None
        self.engine = None

    def start(self, raw_profiles: str, *, environ=None):
        with self._lock:
            if self.thread is not None and self.thread.is_alive():
                return
            # Validate everything before starting a thread or contacting devices.
            engine = CollectionEngine(load_profiles(raw_profiles), environ=environ)
            self.engine = engine
            if not engine.enabled:
                return
            self.thread = Thread(target=self._loop, args=(engine,),
                                 name="infrapulse-collection", daemon=True)
            self.thread.start()

    def _loop(self, engine):
        stop = engine.stop_event
        while not stop.is_set():
            try:
                with self._leadership() as owns:
                    if owns is not None:
                        while not stop.is_set() and owns():
                            engine.run_due(can_dispatch=owns)
                            if not owns():
                                break
                            delay = engine.seconds_until_due()
                            if stop.wait(min(5.0, max(0.1, delay if delay is not None else 5.0))):
                                break
            except Exception:
                logger.warning("Collection leadership unavailable; dispatch suspended")
            stop.wait(5)

    def stop(self):
        with self._lock:
            if self.engine is not None:
                self.engine.stop_event.set()
            if self.thread is not None:
                self.thread.join()
                self.thread = None


collection_scheduler = CollectionScheduler()
